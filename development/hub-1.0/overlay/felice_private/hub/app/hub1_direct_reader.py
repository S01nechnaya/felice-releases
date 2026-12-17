"""FELICE HUB 1.0 Direct confirmed-contact reader (read-only overlay).

Requires a trusted, normalized HUB-owned event ledger and explicit coverage for
ALL three contact kinds, per day and exact advertising account. Missing tables,
missing coverage or ambiguous attribution never become zero contacts.

This module does NOT create tables, sync external sources or execute campaign
changes. It wraps an existing registered reader without replacing its metrics.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from agent_evidence import EvidenceError, direct_confirmed_contacts

EVENT_TABLE = 'hub_direct_contact_events'
COVERAGE_TABLE = 'hub_direct_contact_coverage'
KINDS = ('form', 'quiz', 'attributed_call')
EVENT_REQUIRED = frozenset({
    'account_id', 'account_external_id', 'event_id', 'event_date', 'occurred_at',
    'kind', 'provider', 'source_code', 'attribution_verified', 'attribution_evidence_id'
})
COVERAGE_REQUIRED = frozenset({
    'account_id', 'account_external_id', 'metric_date', 'kind', 'source_code', 'collection_complete'
})


def _status(status: str, reason: str, *, coverage: dict | None = None,
            known: int | None = None) -> dict:
    return {
        'schema': 'felice.hub.direct_contacts_reader.v1',
        'source': 'yandex_direct', 'status': status, 'reason': reason,
        'confirmed_contacts': known if status == 'verified' else None,
        'coverage': coverage or {'complete': False, 'expected_days': None, 'observed_days': 0},
        'read_only': True, 'external_writes_performed': False,
    }


def _sql_date(v: Any) -> str:
    if not isinstance(v, str):
        raise ValueError('Period must be an explicit ISO date')
    parsed = date.fromisoformat(v)
    if parsed.isoformat() != v:
        raise ValueError('Invalid calendar date')
    return v


def _periods(scope: dict) -> list[tuple[str, str]]:
    periods = scope.get('periods')
    if not isinstance(periods, list) or not periods or len(periods) > 2:
        raise ValueError('Expected one or two authorized periods')
    result = []
    for p in periods:
        if not isinstance(p, dict):
            raise ValueError('Malformed period')
        start, end = _sql_date(p.get('from')), _sql_date(p.get('to'))
        if end < start or (date.fromisoformat(end) - date.fromisoformat(start)).days > 365:
            raise ValueError('Invalid or oversized period')
        result.append((start, end))
    return result


def _read_one(session, scope: dict, start: str, end: str) -> dict:
    aid = scope['account_id']
    ext = scope['account_external_id']
    # Queries always constrain BOTH independently verified account identifiers.
    coverage_rows, coverage_cut = session.query(
        'SELECT metric_date,kind,collection_complete FROM `' + COVERAGE_TABLE + '` '
        'WHERE account_id=%s AND account_external_id=%s AND source_code=%s '
        'AND metric_date BETWEEN %s AND %s ORDER BY metric_date,kind',
        [aid, ext, 'yandex_direct', start, end], label='hub1_direct_contact_coverage')
    events, events_cut = session.query(
        'SELECT event_id,event_date,occurred_at,kind,provider,source_code,attribution_verified,attribution_evidence_id '
        'FROM `' + EVENT_TABLE + '` WHERE account_id=%s AND account_external_id=%s AND source_code=%s '
        'AND event_date BETWEEN %s AND %s ORDER BY event_date,event_id',
        [aid, ext, 'yandex_direct', start, end], label='hub1_direct_contact_events')
    observed: dict[str, set[str]] = {}
    ambiguous = False
    for row in coverage_rows:
        day = str(row.get('metric_date'))[:10]
        if row.get('kind') not in KINDS:
            ambiguous = True
            continue
        try:
            valid_day = _sql_date(day)
        except (ValueError, TypeError):
            ambiguous = True
            continue
        if not start <= valid_day <= end:
            ambiguous = True
            continue
        # Any incomplete conflicting row poisons that day; never assume a later complete observation wins.
        if row.get('collection_complete') not in (1, True, '1'):
            ambiguous = True
            continue
        observed.setdefault(valid_day, set()).add(row['kind'])
    expected_days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    fully_covered = sorted(day for day, kinds in observed.items() if kinds == set(KINDS))
    coverage = {'complete': False, 'expected_days': expected_days,
                'observed_days': len(fully_covered), 'truncated': bool(coverage_cut or events_cut),
                'kinds_required': list(KINDS)}
    if coverage_cut or events_cut:
        return _status('partial', 'bounded_read_truncated', coverage=coverage)
    try:
        # An event's indexed calendar day must match its offset-aware timestamp.
        # MariaDB bool(1) is an int: normalize only exact provider values 0/1.
        normalized = []
        for ev in events:
            from datetime import datetime
            stamp = ev.get('occurred_at')
            if not isinstance(stamp, str):
                return _status('ambiguous', 'event_timestamp_missing_timezone', coverage=coverage)
            try:
                observed_at = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
                if observed_at.tzinfo is None or observed_at.utcoffset() is None:
                    return _status('ambiguous', 'event_timestamp_missing_timezone', coverage=coverage)
            except (TypeError, ValueError):
                return _status('ambiguous', 'event_timestamp_invalid', coverage=coverage)
            if str(ev.get('event_date') or '')[:10] != observed_at.date().isoformat():
                return _status('ambiguous', 'event_index_date_conflicts_with_timestamp', coverage=coverage)
            if ev.get('attribution_verified') not in (True, False, 0, 1):
                return _status('ambiguous', 'event_attribution_flag_invalid', coverage=coverage)
            normalized.append(dict(ev, account_id=ext, source='yandex_direct',
                                   attribution_verified=(ev['attribution_verified'] is True or ev['attribution_verified'] == 1)))
        confirmed = direct_confirmed_contacts(
            normalized, account_id=ext, period_start=start, period_end=end,
            coverage_days=fully_covered)
    except (EvidenceError, ValueError, TypeError):
        return _status('ambiguous', 'invalid_confirmed_event_evidence', coverage=coverage)
    if ambiguous:
        return _status('ambiguous', 'coverage_claim_conflict_or_invalid', coverage=coverage)
    if len(fully_covered) != expected_days:
        return _status('partial', 'daily_contact_kind_coverage_incomplete', coverage=coverage)
    if not confirmed['complete']:
        return _status('ambiguous', 'event_source_or_attribution_ambiguous', coverage=coverage)
    coverage['complete'] = True
    return _status('verified', 'all_contact_kinds_and_days_covered', coverage=coverage,
                   known=confirmed['complete_value'])


def read_verified_direct_contacts(session, scope: dict) -> list[dict]:
    """One independent status per requested period. Never attempts an external API."""
    if not isinstance(scope, dict) or scope.get('domain') != 'direct' or scope.get('source') != 'yandex_direct':
        return [_status('denied', 'direct_scope_not_confirmed')]
    aid = scope.get('account_id')
    ext = scope.get('account_external_id')
    if not isinstance(aid, int) or isinstance(aid, bool) or aid < 1 or not isinstance(ext, str) or not ext.strip():
        return [_status('denied', 'exact_account_identity_missing')]
    try:
        periods = _periods(scope)
    except (ValueError, TypeError):
        return [_status('ambiguous', 'invalid_selected_period')]
    # Scope identity was already validated by agent_management: this does not read other accounts.
    try:
        event_columns = session.columns(EVENT_TABLE)
        cover_columns = session.columns(COVERAGE_TABLE)
    except Exception:
        return [dict(_status('missing', 'confirmed_event_or_coverage_table_unavailable'),
                     period={'from': a, 'to': b}) for a, b in periods]
    if not EVENT_REQUIRED <= event_columns or not COVERAGE_REQUIRED <= cover_columns:
        return [dict(_status('ambiguous', 'event_or_coverage_schema_not_supported'),
                     period={'from': a, 'to': b}) for a, b in periods]
    results = []
    for a, b in periods:
        try:
            results.append(_read_one(session, scope, a, b))
        except Exception:
            # Reader failure is NEVER evidence for a zero. Keep generic sanitized error.
            results.append(_status('partial', 'bounded_saved_reader_failed'))
        results[-1]['period'] = {'from': a, 'to': b}
    return results


def attach(readers):
    """Attach to the exact existing capability registry, without new permissions.

    This is called by the patched agent_management module after its normal
    `import agent_management_readers as readers`. It cannot add any permissions.
    """
    capability = 'direct.metrics_saved'
    current = readers.READERS.get(capability)
    if current is None:
        raise RuntimeError('Published 0.9.84 Direct reader not found; refuse unsafe integration')
    if getattr(current, '_hub1_direct_attached', False):
        return

    def wrapped(session, scope):
        baseline = current(session, scope)
        statuses = read_verified_direct_contacts(session, scope)
        baseline = dict(baseline)
        baseline['hub1_direct_contacts'] = statuses
        metrics = list(baseline.get('metrics') or [])
        for item in statuses:
            period = item.get('period')
            # A denied or invalid scope has no authorized period identity.
            # Preserve the diagnostic, but never manufacture a metric key.
            if period is None:
                continue
            metrics.append({
                'name': 'confirmed_contacts',
                'definition_id': 'direct.confirmed_contacts.v1',
                'value': item.get('confirmed_contacts') if item['status'] == 'verified' else None,
                'state': 'verified' if item['status'] == 'verified' else 'missing',
                'period': period, 'source': 'yandex_direct',
                'account_id': scope.get('account_id'),
                'account_external_id': scope.get('account_external_id'),
                'unit': 'count', 'coverage': item['coverage'],
                'reliability': item['status'],
                'provenance': {'kind': 'saved_verified_contact_event_ledger',
                               'table': EVENT_TABLE, 'coverage_table': COVERAGE_TABLE},
                'limitations': [] if item['status'] == 'verified' else [item['reason']],
            })
        baseline['metrics'] = metrics
        if any(s['status'] == 'verified' for s in statuses) and baseline.get('status') == 'empty':
            # The old advertising-statistics reader can be empty even while the
            # independently verified contact ledger has usable evidence.
            baseline['status'] = 'partial'
        if any(s['status'] != 'verified' for s in statuses):
            baseline['limitations'] = list(dict.fromkeys(list(baseline.get('limitations') or []) + [
                'Обращения Директа: ' + ', '.join(sorted(set(s['reason'] for s in statuses if s['status'] != 'verified')))
            ]))
        return baseline

    wrapped._hub1_direct_attached = True
    readers.READERS[capability] = wrapped