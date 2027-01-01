"""Saved campaign observations after one verified Direct change.

No live provider read and no advertising write is performed here. The published
daily table does not prove import completeness, so this module never turns its
rows into a verified delta, a causal conclusion, or a confirmed-contact count.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import math
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import hub1_direct_execute_job as execution
import hub1_direct_live_reader as reader
import hub1_direct_read_job as read_job

JOB_TYPE = 'hub1_direct_effect'
JOB_SCHEMA = 'felice.hub1.direct_effect.job.v1'
REQUEST_SCHEMA = 'felice.hub1.direct_effect.request.v1'
RESULT_SCHEMA = 'felice.hub1.direct_effect.result.v1'
OUTCOME_SCHEMA = 'felice.hub1.direct_effect.outcome.v1'
WINDOW_DAYS = 7
MAX_ROWS = 64
MAX_CONSENT_SECONDS = 900
MAX_INTEGER = 9007199254740991
STATUSES = ('waiting_window', 'unverified', 'partial', 'unavailable', 'blocked')
METRICS = (('impressions', 'Показы', 'count', 0), ('clicks', 'Клики', 'count', 0),
           ('spend', 'Расходы', 'RUB', 2), ('conversions', 'Рекламные конверсии', 'count', 4))
canonical_hash = execution.canonical_hash
_HASH = re.compile(r'[a-f0-9]{64}')
_OUTCOME_KEYS = {'schema', 'status', 'reason', 'effect_job_id', 'execute_job_id',
    'execution_request_audit_id', 'execution_result_audit_id', 'operation_sha256',
    'owner_id', 'job_id', 'case_id', 'proposal_id', 'payload_hash', 'source',
    'account_id', 'account_external_id', 'object_id', 'evaluated_at',
    'execution_attempt_started_at', 'execution_observed_at', 'timezone',
    'window_days', 'periods', 'available_after', 'metrics', 'quality',
    'confirmed_contacts', 'causal_effect_established', 'business_effect_measured',
    'external_reads_performed', 'external_writes_performed', 'memory_eligible',
    'assessment_sha256'}


def _stamp(value):
    return read_job._time(value).astimezone(timezone.utc).isoformat(timespec='seconds')


def _value(value, scale):
    if value is None or isinstance(value, bool):
        return None
    try:
        text = str(value)
        if len(text) > 80:
            return None
        number = Decimal(text)
        if not number.is_finite() or number < 0 or number > MAX_INTEGER:
            return None
        precision = Decimal(1).scaleb(-scale)
        if number.quantize(precision) != number:
            return None
        return int(number) if scale == 0 else format(number.quantize(precision), 'f')
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        return None


def _dates(period):
    start, end = date.fromisoformat(period['from']), date.fromisoformat(period['to'])
    if (end - start).days != WINDOW_DAYS - 1:
        raise reader._Blocked('effect_period_invalid')
    return [(start + timedelta(days=n)).isoformat() for n in range(WINDOW_DAYS)]


def _windows(attempt, observed, zone):
    started, verified = read_job._time(attempt), read_job._time(observed)
    if started > verified:
        raise reader._Blocked('effect_execution_time_invalid')
    first, last = started.astimezone(zone).date(), verified.astimezone(zone).date()
    before_end, after_start = first - timedelta(days=1), last + timedelta(days=1)
    after_end = after_start + timedelta(days=WINDOW_DAYS - 1)
    periods = {'before': {'from': (before_end - timedelta(days=WINDOW_DAYS - 1)).isoformat(), 'to': before_end.isoformat()},
        'after': {'from': after_start.isoformat(), 'to': after_end.isoformat()},
        'excluded_from': first.isoformat(), 'excluded_to': last.isoformat()}
    available = datetime.combine(after_end + timedelta(days=1), datetime.min.time(), zone)
    return periods, available.isoformat(timespec='seconds')


def _empty_metric(code, label, unit):
    def period():
        return {'value': None, 'expected_days': WINDOW_DAYS, 'observed_days': 0, 'missing_dates': []}
    return {'code': code, 'label': label, 'unit': unit, 'before': period(), 'after': period(), 'delta': None}


def _base(j, event, d, attempt, observed, now):
    return {'schema': OUTCOME_SCHEMA, 'status': 'unavailable', 'reason': 'effect_not_started',
        'effect_job_id': j['id'], 'execute_job_id': event['execute_job_id'],
        'execution_request_audit_id': event['execution_request_audit_id'],
        'execution_result_audit_id': event['execution_result_audit_id'],
        'operation_sha256': event['operation_sha256'],
        **{key: deepcopy(d[key]) for key in ('owner_id', 'job_id', 'case_id', 'proposal_id',
            'payload_hash', 'source', 'account_id', 'account_external_id', 'object_id')},
        'evaluated_at': now.astimezone(timezone.utc).isoformat(timespec='seconds'),
        'execution_attempt_started_at': _stamp(attempt), 'execution_observed_at': _stamp(observed),
        'timezone': None, 'window_days': WINDOW_DAYS, 'periods': None, 'available_after': None,
        'metrics': [_empty_metric(code, label, unit) for code, label, unit, scale in METRICS],
        'quality': {'day_rows_complete': False, 'metric_coverage_confirmed': False,
            'import_completeness_proven': False, 'truncated': False, 'rows_read': 0,
            'source_table': 'hub_metrics_daily', 'source_snapshot_sha256': None,
            'duplicate_dates': [], 'invalid_dates': [],
            'source_times': {'first': None, 'last': None, 'timestamp_timezone': 'source_or_database_unspecified'},
            'limitations': ['saved_import_completeness_unproven', 'conversion_zero_may_be_normalized',
                'ad_conversion_is_not_confirmed_contact', 'report_date_timezone_unproven',
                'other_changes_and_seasonality_not_controlled']},
        'confirmed_contacts': None, 'causal_effect_established': False,
        'business_effect_measured': False, 'external_reads_performed': False,
        'external_writes_performed': False, 'memory_eligible': False}


def _seal(result):
    result = deepcopy(result)
    result.pop('assessment_sha256', None)
    result['assessment_sha256'] = canonical_hash(result)
    return validate_assessment(result)


def validate_assessment(raw):
    """Strict shared journal/memory validator; a hash alone is not evidence."""
    if (type(raw) is not dict or set(raw) != _OUTCOME_KEYS or raw.get('schema') != OUTCOME_SCHEMA
            or raw.get('status') not in STATUSES or raw.get('source') != reader.SOURCE
            or type(raw.get('reason')) is not str or not re.fullmatch(r'[a-z0-9_]{1,100}', raw['reason'])
            or raw.get('window_days') != WINDOW_DAYS):
        raise reader._Blocked('effect_assessment_invalid')
    for key in ('effect_job_id', 'execute_job_id', 'execution_request_audit_id', 'execution_result_audit_id',
                'owner_id', 'job_id', 'case_id', 'account_id'):
        if not reader._id(raw.get(key)):
            raise reader._Blocked('effect_assessment_invalid')
    for key in ('operation_sha256', 'payload_hash', 'assessment_sha256'):
        if type(raw.get(key)) is not str or not _HASH.fullmatch(raw[key]):
            raise reader._Blocked('effect_assessment_invalid')
    if (not re.fullmatch(r'hp1_[a-f0-9]{20}', str(raw.get('proposal_id')))
            or type(raw.get('account_external_id')) is not str or not 1 <= len(raw['account_external_id']) <= 160
            or type(raw.get('object_id')) is not str or not re.fullmatch(r'[1-9][0-9]{0,15}', raw['object_id'])):
        raise reader._Blocked('effect_assessment_invalid')
    if (any(raw.get(key) is not False for key in ('causal_effect_established', 'business_effect_measured',
             'external_reads_performed', 'external_writes_performed'))
            or raw.get('confirmed_contacts') is not None or type(raw.get('memory_eligible')) is not bool):
        raise reader._Blocked('effect_assessment_claim_invalid')
    evaluated = read_job._time(raw['evaluated_at'])
    attempt, observed = read_job._time(raw['execution_attempt_started_at']), read_job._time(raw['execution_observed_at'])
    if not attempt <= observed <= evaluated:
        raise reader._Blocked('effect_assessment_time_invalid')
    periods = raw['periods']
    if raw['timezone'] is None:
        if periods is not None or raw['available_after'] is not None or raw['status'] != 'unavailable':
            raise reader._Blocked('effect_assessment_period_invalid')
    else:
        try:
            zone = ZoneInfo(raw['timezone'])
        except (ValueError, TypeError, ZoneInfoNotFoundError):
            raise reader._Blocked('effect_assessment_timezone_invalid')
        expected, available = _windows(raw['execution_attempt_started_at'], raw['execution_observed_at'], zone)
        if periods != expected or raw['available_after'] != available:
            raise reader._Blocked('effect_assessment_period_invalid')
        waiting = evaluated < datetime.fromisoformat(available)
        if raw['status'] == 'waiting_window' and not waiting:
            raise reader._Blocked('effect_assessment_wait_invalid')
        if raw['status'] in ('unverified', 'partial') and waiting:
            raise reader._Blocked('effect_assessment_wait_invalid')
    quality = raw.get('quality')
    if (type(quality) is not dict or quality.get('source_table') != 'hub_metrics_daily'
            or quality.get('metric_coverage_confirmed') is not False
            or quality.get('import_completeness_proven') is not False
            or type(quality.get('day_rows_complete')) is not bool or type(quality.get('truncated')) is not bool
            or type(quality.get('rows_read')) is not int or not 0 <= quality['rows_read'] <= MAX_ROWS + 1
            or not isinstance(quality.get('limitations'), list)
            or 'saved_import_completeness_unproven' not in quality['limitations']
            or 'report_date_timezone_unproven' not in quality['limitations']):
        raise reader._Blocked('effect_assessment_quality_invalid')
    snapshot = quality.get('source_snapshot_sha256')
    if snapshot is not None and (type(snapshot) is not str or not _HASH.fullmatch(snapshot)):
        raise reader._Blocked('effect_assessment_quality_invalid')
    metrics = raw.get('metrics')
    if type(metrics) is not list or len(metrics) != len(METRICS):
        raise reader._Blocked('effect_assessment_metrics_invalid')
    both = {'before': False, 'after': False}
    for metric, (code, label, unit, scale) in zip(metrics, METRICS):
        if (type(metric) is not dict or set(metric) != {'code', 'label', 'unit', 'before', 'after', 'delta'}
                or metric.get('code') != code or metric.get('label') != label or metric.get('unit') != unit
                or metric.get('delta') is not None):
            raise reader._Blocked('effect_assessment_metrics_invalid')
        for side in ('before', 'after'):
            cell = metric.get(side)
            if (type(cell) is not dict or set(cell) != {'value', 'expected_days', 'observed_days', 'missing_dates'}
                    or cell.get('expected_days') != WINDOW_DAYS or type(cell.get('observed_days')) is not int
                    or not 0 <= cell['observed_days'] <= WINDOW_DAYS or type(cell.get('missing_dates')) is not list):
                raise reader._Blocked('effect_assessment_metrics_invalid')
            value = cell['value']
            if value is not None:
                if (type(value) is not (int if scale == 0 else str) or _value(value, scale) != value
                        or cell['observed_days'] < 1 or periods is None):
                    raise reader._Blocked('effect_assessment_metrics_invalid')
                both[side] = True
            elif cell['observed_days'] != 0:
                raise reader._Blocked('effect_assessment_metrics_invalid')
            if periods is not None and raw['status'] in ('unverified', 'partial'):
                expected_days = set(_dates(periods[side]))
                missing = cell['missing_dates']
                if (any(type(day) is not str for day in missing) or missing != sorted(set(missing))
                        or not set(missing) <= expected_days or len(missing) + cell['observed_days'] != WINDOW_DAYS):
                    raise reader._Blocked('effect_assessment_metrics_invalid')
    eligible = raw['status'] in ('unverified', 'partial') and all(both.values())
    if raw['memory_eligible'] is not eligible:
        raise reader._Blocked('effect_assessment_memory_invalid')
    if raw['status'] in ('waiting_window', 'unavailable', 'blocked') and any(both.values()):
        raise reader._Blocked('effect_assessment_metrics_invalid')
    if canonical_hash({k: v for k, v in raw.items() if k != 'assessment_sha256'}) != raw['assessment_sha256']:
        raise reader._Blocked('effect_assessment_hash_invalid')
    return deepcopy(raw)


def _safe_raw(value):
    if isinstance(value, dict):
        return {str(k): _safe_raw(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_safe_raw(v) for v in value]
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def evaluate_saved(result, rows):
    """Aggregate only explicit valid cells; no missing-to-zero conversion."""
    out = deepcopy(result);d = out;periods = out['periods']
    expected = set(_dates(periods['before']) + _dates(periods['after']))
    if type(rows) is not list or len(rows) > MAX_ROWS + 1:
        raise reader._Blocked('effect_rows_invalid')
    by_day, invalid = {}, []
    for row in rows:
        if (type(row) is not dict or row.get('source_code') != reader.SOURCE
                or row.get('scope_type') != 'campaign' or row.get('account_external_id') != d['account_external_id']
                or str(row.get('scope_external_id')) != d['object_id'] or str(row.get('campaign_external_id')) != d['object_id']):
            raise reader._Blocked('effect_rows_outside_scope')
        day = str(row.get('metric_date'))
        if day not in expected:
            raise reader._Blocked('effect_rows_outside_period')
        by_day.setdefault(day, []).append(row)
        if row.get('currency') != 'RUB':
            invalid.append(day)
    duplicate = sorted(day for day, entries in by_day.items() if len(entries) != 1)
    invalid = sorted(set(invalid));blocked = set(duplicate + invalid)
    used = {day: entries[0] for day, entries in by_day.items() if day not in blocked}
    source_times = sorted({str(row.get('source_updated_at')) for row in rows if row.get('source_updated_at') is not None})
    normalized_rows = [_safe_raw(row) for row in rows]
    normalized_rows.sort(key=canonical_hash)
    out['quality'].update(day_rows_complete=set(used) == expected, truncated=len(rows) > MAX_ROWS,
        rows_read=len(rows), duplicate_dates=duplicate, invalid_dates=invalid,
        source_snapshot_sha256=canonical_hash({'source': reader.SOURCE, 'account_id': d['account_id'],
            'account_external_id': d['account_external_id'], 'object_id': d['object_id'],
            'timezone': d['timezone'], 'periods': periods, 'window_days': WINDOW_DAYS,
            'import_completeness_proven': False, 'rows': normalized_rows}),
        source_times={'first': source_times[0] if source_times else None, 'last': source_times[-1] if source_times else None,
            'timestamp_timezone': 'source_or_database_unspecified'})
    all_cells = True;any_side = {'before': False, 'after': False}
    for metric, (code, label, unit, scale) in zip(out['metrics'], METRICS):
        for side in ('before', 'after'):
            dates = _dates(periods[side]);cells = {}
            for day in dates:
                value = _value(used.get(day, {}).get(code), scale)
                if value is not None:
                    cells[day] = value
            total = _value(sum((Decimal(str(v)) for v in cells.values()), Decimal(0)), scale) if cells else None
            if total is None:
                cells = {}
            metric[side] = {'value': total, 'expected_days': WINDOW_DAYS, 'observed_days': len(cells),
                'missing_dates': sorted(set(dates) - set(cells))}
            all_cells = all_cells and len(cells) == WINDOW_DAYS
            any_side[side] = any_side[side] or total is not None
    out['status'] = 'unverified' if all_cells and not out['quality']['truncated'] else 'partial'
    out['reason'] = 'saved_import_completeness_unproven' if out['status'] == 'unverified' else 'saved_rows_incomplete_or_invalid'
    out['memory_eligible'] = all(any_side.values())
    return _seal(out)


def _actor(actor, owner, d):
    if (type(actor) is not dict or actor.get('user_id') != owner or type(actor.get('user_id')) is not int
            or actor.get('is_admin') is not True or type(actor.get('group_id')) is not int or actor['group_id'] != 0
            or type(actor.get('permissions')) is not dict
            or any(actor['permissions'].get(key) is not True for key in ('layer_agent', 'agent_manual_request', 'layer_direct'))):
        raise reader._Blocked('effect_actor_unconfirmed')
    pair = {'account_id': d['account_id'], 'account_external_id': d['account_external_id']}
    if (('allowed_sources' in actor and (type(actor['allowed_sources']) is not list or reader.SOURCE not in actor['allowed_sources']))
            or ('allowed_accounts' in actor and (type(actor['allowed_accounts']) is not dict
                or type(actor['allowed_accounts'].get(reader.SOURCE)) is not list or pair not in actor['allowed_accounts'][reader.SOURCE]))):
        raise reader._Blocked('effect_actor_outside_scope')


def _context(runtime, con, d):
    row = runtime['one'](con, "SELECT id,created_by,memory_type,baseline_json,action_json FROM hub_agent_strategy_memory WHERE id=%s AND created_by=%s AND memory_type='management_case' LIMIT 1", (d['case_id'], d['owner_id']))
    if not row or row.get('created_by') != d['owner_id'] or row.get('memory_type') != 'management_case':
        raise reader._Blocked('effect_case_unavailable')
    baseline = reader._object(row.get('baseline_json'));scope = baseline.get('scope')
    if (baseline.get('schema') != 'felice.management_case.baseline.v1' or baseline.get('owner_id') != d['owner_id']
            or type(scope) is not dict or scope.get('domain') != 'direct'
            or any(scope.get(k) != d[k] for k in ('source', 'account_id', 'account_external_id'))):
        raise reader._Blocked('effect_case_scope_changed')
    original = runtime['one'](con, "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='user_request' LIMIT 1", (d['job_id'], d['owner_id']))
    if not original or original.get('status') != 'done':
        raise reader._Blocked('effect_question_unavailable')
    payload = reader._object(original.get('payload_json'), 16777216)
    meta = payload.get('answer_meta') or (payload.get('answer_validation') or {}).get('answer_meta') or {}
    if baseline.get('analysis_job_id') != d['job_id'] and (type(meta) is not dict or meta.get('management_case_id') != d['case_id']):
        raise reader._Blocked('effect_question_case_mismatch')


def _account(runtime, con, d):
    row = runtime['one'](con, "SELECT a.id AS account_id,a.external_id AS account_external_id,a.source_code,a.enabled,a.settings_json,s.enabled AS source_enabled FROM hub_accounts a JOIN hub_sources s ON s.code=a.source_code WHERE a.id=%s AND a.external_id=%s AND a.source_code='yandex_direct' LIMIT 1", (d['account_id'], d['account_external_id']))
    if (not row or row.get('enabled') != 1 or row.get('source_enabled') != 1
            or row.get('account_id') != d['account_id'] or row.get('account_external_id') != d['account_external_id']):
        raise reader._Blocked('effect_account_unavailable')
    settings = reader._object(row.get('settings_json'))
    name = settings.get('timezone')
    try:
        zone = ZoneInfo(name) if type(name) is str and 1 <= len(name) <= 100 else None
    except (ValueError, ZoneInfoNotFoundError):
        zone = None
    return zone


def _history(runtime, con, execute_id, owner):
    original = runtime['one'](con, "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' LIMIT 1", (execute_id, owner))
    if not original or original.get('status') != 'done':
        raise reader._Blocked('effect_execution_unavailable')
    payload = reader._object(original['payload_json'], 262144)
    plan, d = execution._plan(payload.get('plan'))
    if d['owner_id'] != owner or payload.get('schema') != execution.JOB_SCHEMA:
        raise reader._Blocked('effect_execution_unavailable')
    grant_id = payload.get('execution_request_audit_id')
    row = runtime['one'](con, "SELECT id,actor_user_id,status,payload_json FROM hub_agent_action_log WHERE id=%s AND action_type='hub1_direct_execute_request' LIMIT 1", (grant_id,))
    if not row or row.get('actor_user_id') != owner or row.get('status') != 'recorded':
        raise reader._Blocked('effect_execution_consent_invalid')
    grant = reader._object(row['payload_json'], 262144)
    if (grant.get('schema') != execution.REQUEST_SCHEMA or grant.get('execute_job_id') != execute_id
            or grant.get('plan') != plan or grant.get('explicit_execution_consent') is not True):
        raise reader._Blocked('effect_execution_consent_invalid')
    row = execution._latest(runtime, con, 'hub1_direct_execute_result', 'hub1_execute_result:' + str(execute_id))
    if not row or row.get('actor_user_id') != owner or row.get('status') != 'recorded':
        raise reader._Blocked('effect_execution_result_unavailable')
    identity, result = reader._object(row['payload_json']), reader._object(row.get('result_json'), 262144)
    if (identity.get('schema') != execution.RESULT_SCHEMA or identity.get('execute_job_id') != execute_id
            or identity.get('execution_request_audit_id') != grant_id or identity.get('operation_sha256') != plan['operation_sha256']
            or result.get('schema') != execution.OUTCOME_SCHEMA or result.get('status') != 'applied'
            or result.get('execute_job_id') != execute_id or result.get('operation_sha256') != plan['operation_sha256']
            or any(result.get(key) is not True for key in ('update_attempted', 'update_acknowledged', 'application_verified',
                'desired_state_observed', 'external_writes_performed'))
            or result.get('reconciliation_required') is not False or result.get('business_effect_measured') is not False
            or type(result.get('write_requests')) is not int or result['write_requests'] != 1
            or type(result.get('read_requests')) is not int or result['read_requests'] != 2 or result.get('error_codes') != []
            or not execution._equal(result.get('current_terms'), plan['target_terms'])
            or result != payload.get('execution_result')):
        raise reader._Blocked('effect_application_unverified')
    attempt, observed = _stamp(payload.get('execution_attempt_started_at')), _stamp(result.get('observed_at'))
    if not read_job._time(grant.get('requested_at')) <= read_job._time(attempt) <= read_job._time(observed):
        raise reader._Blocked('effect_execution_time_invalid')
    return plan, d, int(row['id']), grant_id, attempt, observed


def _request(runtime, con, j, p, d, result_id, grant_id, plan):
    row = execution._latest(runtime, con, 'hub1_direct_effect_request', 'hub1_effect:' + str(p['execute_job_id']))
    if not row or row.get('id') != p['effect_request_audit_id'] or row.get('actor_user_id') != j['created_by'] or row.get('status') != 'recorded':
        raise reader._Blocked('effect_consent_not_current')
    event = reader._object(row.get('payload_json'), 262144)
    if (event.get('schema') != REQUEST_SCHEMA or event.get('effect_job_id') != j['id']
            or event.get('execute_job_id') != p['execute_job_id'] or event.get('execution_request_audit_id') != grant_id
            or event.get('execution_result_audit_id') != result_id or event.get('operation_sha256') != plan['operation_sha256']
            or event.get('explicit_saved_read_consent') is not True or event.get('window_days') != WINDOW_DAYS):
        raise reader._Blocked('effect_consent_invalid')
    now = datetime.now(timezone.utc);start, end = read_job._time(event.get('requested_at')), read_job._time(event.get('expires_at'))
    if start > now or not 0 < (end - start).total_seconds() <= MAX_CONSENT_SECONDS or end <= now:
        raise reader._Blocked('effect_consent_expired')
    _actor(event.get('actor_context'), d['owner_id'], d)
    return event


def _persist(runtime, con, j, p, result, d, check):
    read_job._probe_actor(runtime, d['owner_id'])
    con.begin()
    try:
        locked = runtime['one'](con, "SELECT id FROM hub_agent_strategy_memory WHERE id=%s AND created_by=%s AND memory_type='management_case' FOR UPDATE", (d['case_id'], d['owner_id']))
        if not locked:
            raise reader._Blocked('effect_case_unavailable')
        # Waiting for the case lock must not preserve a stale admin decision.
        read_job._probe_actor(runtime, d['owner_id'])
        execution._claimed(runtime, con, j, JOB_TYPE)
        check()
        event = {'schema': RESULT_SCHEMA, 'effect_job_id': j['id'], 'effect_request_audit_id': p['effect_request_audit_id'],
            'execute_job_id': p['execute_job_id'], 'execution_result_audit_id': result['execution_result_audit_id'],
            'operation_sha256': result['operation_sha256']}
        message = 'Сохранённые показатели проверены; полнота импорта и причинный эффект не подтверждены.'
        if result['status'] == 'waiting_window':
            message = 'Окно наблюдения после изменения ещё не завершено.'
        if runtime['exec1'](con, "INSERT INTO hub_agent_action_log (action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES(%s,'direct',%s,%s,0,'recorded',%s,'{}',%s,%s,NULL)",
                ('hub1_direct_effect_result', 'hub1_effect_result:' + str(j['id']), j['created_by'], message,
                    reader._json(event), reader._json(result))) != 1:
            raise RuntimeError('effect_result_not_saved')
        saved = deepcopy(p);saved['effect_result'] = result
        if runtime['exec1'](con, "UPDATE hub_agent_jobs SET status='done',payload_json=%s,result_text=%s,error_text=NULL,finished_at=NOW() WHERE id=%s AND created_by=%s AND job_type=%s AND status='running'",
                (reader._json(saved), message, j['id'], j['created_by'], JOB_TYPE)) != 1:
            raise RuntimeError('effect_completion_not_saved')
        con.commit();return result
    except Exception:
        con.rollback();raise


def process_claimed(runtime, con, job):
    j = deepcopy(job)
    try:
        if (type(j) is not dict or not reader._id(j.get('id')) or not reader._id(j.get('created_by')) or j.get('job_type') != JOB_TYPE):
            raise reader._Blocked('effect_job_invalid')
        p = reader._object(j.get('payload_json'), 262144)
        if (set(p) != {'schema', 'effect_request_audit_id', 'execute_job_id'} or p.get('schema') != JOB_SCHEMA
                or not reader._id(p.get('effect_request_audit_id')) or not reader._id(p.get('execute_job_id'))):
            raise reader._Blocked('effect_job_consumed_or_invalid')
        execution._claimed(runtime, con, j, JOB_TYPE)
        execution._no_outer_scope(runtime)
        plan, d, result_id, grant_id, attempt, observed = _history(runtime, con, p['execute_job_id'], j['created_by'])
        event = _request(runtime, con, j, p, d, result_id, grant_id, plan)
        _context(runtime, con, d);read_job._probe_actor(runtime, d['owner_id'])
        zone = _account(runtime, con, d)
        now = datetime.now(timezone.utc)
        if read_job._time(observed) > now:
            raise reader._Blocked('effect_execution_time_invalid')
        result = _base(j, event, d, attempt, observed, now)
        # A restarted/consumed job never silently obtains a second observation.
        saved = dict(p, effect_started_at=now.isoformat(timespec='seconds'));raw = reader._json(saved)
        if runtime['exec1'](con, "UPDATE hub_agent_jobs SET payload_json=%s WHERE id=%s AND created_by=%s AND job_type='hub1_direct_effect' AND status='running'", (raw, j['id'], j['created_by'])) != 1:
            raise RuntimeError('effect_attempt_not_saved')
        p = saved;j['payload_json'] = raw
        if zone is None:
            result.update(status='unavailable', reason='source_timezone_unconfirmed')
            result = _seal(result)
        else:
            result['timezone'] = zone.key
            result['periods'], result['available_after'] = _windows(attempt, observed, zone)
            if now < datetime.fromisoformat(result['available_after']):
                result.update(status='waiting_window', reason='after_window_not_finished');result = _seal(result)
            else:
                try:
                    periods = result['periods']
                    rows = runtime['many'](con, "SELECT metric_date,source_code,scope_type,scope_external_id,account_external_id,campaign_external_id,impressions,clicks,spend,conversions,currency,provenance,source_updated_at,updated_at FROM hub_metrics_daily WHERE source_code='yandex_direct' AND account_external_id=%s AND scope_type='campaign' AND scope_external_id=%s AND campaign_external_id=%s AND ((metric_date BETWEEN %s AND %s) OR (metric_date BETWEEN %s AND %s)) ORDER BY metric_date LIMIT 65", (d['account_external_id'], d['object_id'], d['object_id'], periods['before']['from'], periods['before']['to'], periods['after']['from'], periods['after']['to']))
                    result = evaluate_saved(result, rows)
                except reader._Blocked:
                    raise
                except Exception:
                    result.update(status='unavailable', reason='saved_metrics_unavailable');result = _seal(result)
        def recheck():
            current = _history(runtime, con, p['execute_job_id'], j['created_by'])
            if current != (plan, d, result_id, grant_id, attempt, observed):
                raise reader._Blocked('effect_execution_changed')
            _request(runtime, con, j, p, d, result_id, grant_id, plan)
            _context(runtime, con, d)
            current_zone = _account(runtime, con, d)
            if (current_zone.key if current_zone else None) != (zone.key if zone else None):
                raise reader._Blocked('effect_timezone_changed')
        return _persist(runtime, con, j, p, result, d, recheck)
    except Exception:
        if type(j) is dict and reader._id(j.get('id')) and reader._id(j.get('created_by')):
            try:
                runtime['exec1'](con, "UPDATE hub_agent_jobs SET status='error',error_text=%s,finished_at=NOW() WHERE id=%s AND created_by=%s AND job_type=%s AND status='running'",
                    ('Оценка не сохранена: требуется обновить состояние карточки и выполнить новую проверку.', j['id'], j['created_by'], JOB_TYPE))
            except Exception:
                pass
        return {'schema': OUTCOME_SCHEMA, 'status': 'blocked', 'reason': 'effect_job_unavailable',
            'external_reads_performed': False, 'external_writes_performed': False, 'business_effect_measured': False,
            'causal_effect_established': False, 'memory_eligible': False}


def attach(runtime):
    if type(runtime) is not dict:
        raise ValueError('Existing runtime namespace required')
    name = 'hub1_process_direct_effect_job';existing = runtime.get(name)
    if existing is not None:
        if not getattr(existing, '_hub1_direct_effect', False):
            raise ValueError('Existing effect hook must not be overwritten')
        return
    def run(con, job):
        return process_claimed(runtime, con, job)
    run._hub1_direct_effect = True
    runtime[name] = run
