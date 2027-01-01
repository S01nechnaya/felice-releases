"""Read the existing Avito saved tables in bounded, deterministic SQL pages.

Only the original, account-scoped SELECT templates call this helper. The
published readers still construct and validate all metric proofs and results.
No API, database writes, or persistence of a new source.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal

# The cursor is an internal continuation of a specific saved SQL selection,
# not a user-provided offset. Native queries still determine their own scope.
# The existing management host supplies only owner-validated checkpoint data.
# One bounded aggregate per prefix batch, not a row-by-row re-read.
_SQLITE_PREFIX_BATCH = 400
_MARIADB_PREFIX_BATCH = 2000
_FP_COLUMN = '_hub1_saved_fingerprint'
_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')


def _pack(value):
    """JSON-roundtrippable SQL scalar, including MariaDB DATE/DECIMAL."""
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, datetime):
        return {'datetime': value.isoformat()}
    if isinstance(value, date):
        return {'date': value.isoformat()}
    if isinstance(value, Decimal) and value.is_finite():
        return {'decimal': str(value)}
    raise ValueError('unsupported saved Avito scalar')


def _unpack(value):
    if value is None or type(value) in (str, int, float, bool):
        return value
    if isinstance(value, dict) and len(value) == 1:
        if 'datetime' in value:
            return datetime.fromisoformat(value['datetime'])
        if 'date' in value:
            return date.fromisoformat(value['date'])
        if 'decimal' in value:
            number = Decimal(value['decimal'])
            if number.is_finite():
                return number
    raise ValueError('unsupported saved Avito scalar')


def _selection_key(sql, args, label, keys):
    body = json.dumps([sql, [_pack(v) for v in args], label, keys],
                      ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()


def _key_after(keys, values):
    alternatives, args = [], []
    for i, key in enumerate(keys):
        alternatives.append('(' + ' AND '.join(
            [k + '=%s' for k in keys[:i]] + [key + '>%s']) + ')')
        args.extend(values[:i+1])
    return '(' + ' OR '.join(alternatives) + ')', args


def _columns(base):
    # Only the existing literal, simple SELECT columns may become identifiers
    # in the aggregate verification query. Never interpolate marker fields.
    projection = base[7:].partition(' FROM ')[0]
    cols = tuple(c.strip().strip('\x60') for c in projection.split(','))
    if len(set(cols)) != len(cols) or not all(_IDENT.fullmatch(c) for c in cols):
        return ()
    return cols


def _decode_prefix(marker, cols, keys):
    if (not isinstance(marker, dict) or marker.get('version') != 2
            or not isinstance(marker.get('rows'), list) or not cols):
        return []
    output, seen = [], set()
    for packed in marker['rows']:
        if not isinstance(packed, dict) or set(packed) != set(cols):
            return []
        try:
            row = {c: _unpack(packed[c]) for c in cols}
            key = tuple(row[k] for k in keys)
            if None in key or key in seen:
                return []
            seen.add(key)
        except (ValueError, TypeError, KeyError, ArithmeticError):
            return []
        output.append(row)
    return output


def _fingerprint_expr(cols, sqlite):
    """Fingerprint exact SQL values before ReadSession.plain normalizes them.

    DATE/DATETIME and DECIMAL have different textual forms after normalization.
    A raw SQL fingerprint avoids both false restarts and lost decimal precision.
    Hex values cannot contain ':' or '~'; NULL has its own marker.
    """
    parts = ["CASE WHEN " + c + " IS NULL THEN '~' ELSE HEX(CAST(" + c +
             " AS CHAR)) END" for c in cols]
    if sqlite:
        return '(' + " || ':' || ".join(parts) + ')'
    return 'SHA2(CONCAT(' + ",':',".join(parts) + '),256)'


def _prefix_matches(session, source, args, keys, rows, fingerprints, expr, label):
    """Check exact membership of every saved prefix range, with unique keys.

    Every saved fingerprint includes its key. Count, distinct count, and
    membership count jointly prove the set, including a deletion replaced by
    a duplicate. The aggregate itself is charged to the normal read budget.
    """
    if len(fingerprints) != len(rows) or len(set(fingerprints)) != len(rows):
        return False
    size = _SQLITE_PREFIX_BATCH if session.sqlite else _MARIADB_PREFIX_BATCH
    lower = None
    for offset in range(0, len(rows), size):
        batch = rows[offset:offset+size]
        expected = fingerprints[offset:offset+size]
        upper = tuple(batch[-1][k] for k in keys)
        after_upper, upper_params = _key_after(keys, upper)
        where = ' AND NOT ' + after_upper
        bounds = list(args) + upper_params
        if lower is not None:
            after_lower, lower_params = _key_after(keys, lower)
            where += ' AND ' + after_lower
            bounds += lower_params
        result, cut = session.query(
            'SELECT COUNT(*) AS row_count,COUNT(DISTINCT ' + expr +
            ') AS distinct_count,COALESCE(SUM(CASE WHEN ' + expr + ' IN (' +
            ','.join(['%s']*len(expected)) + ') THEN 1 ELSE 0 END),0) AS matching_count' +
            ' FROM ' + source + where, list(expected) + bounds,
            limit=2, label=label + '_prefix_recheck')
        if (cut or len(result) != 1 or any(int(result[0][field]) != len(batch)
                for field in ('row_count','distinct_count','matching_count'))):
            return False
        lower = upper
    return True

def _capture(session, selection, cols, keys, label, rows, fingerprints, cut, resumed):
    captures = getattr(session, '_hub1_avito_capture', None)
    if not isinstance(captures, dict) or not cols or selection is None:
        return
    try:
        # A corrupt page is still reported as partial by the native reader,
        # but cannot become a resumable cursor.
        packed = [{c: _pack(row[c]) for c in cols} for row in rows
                  if set(row) == set(cols)]
        marker = {'version': 2, 'label': label, 'selection': selection,
                  'complete': not cut, 'rows': packed, 'fingerprints': list(fingerprints),
                  'resumed_rows': resumed}
        if (len(packed) != len(rows) or len(fingerprints) != len(rows)
                or any(not isinstance(f, str) or not f for f in fingerprints)
                or len(set(fingerprints)) != len(rows)
                or (packed and len(_decode_prefix(marker, cols, keys)) != len(rows))):
            return
        json.dumps(marker, allow_nan=False)
        captures[selection] = marker
    except (ValueError, TypeError, KeyError, ArithmeticError):
        return


def read_pages(session, sql, args, *, label, keys):
    """Continue while the shared ReadSession has budget; never hide a cut.

    Each full page is followed by a boundary count before advancing the
    lexicographic key. A duplicated/split key is not skipped as if complete.
    A final exactly-full page needs another read to establish exhaustion.
    """
    from agent_management_readers import ReadFailure
    base, order, ordered_keys = sql.rpartition(' ORDER BY ')
    if not order or tuple(ordered_keys.split(',')) != keys or not base.startswith('SELECT '):
        raise RuntimeError('Unexpected saved Avito paging template')
    _, sep, source = base.partition(' FROM ')
    if not sep or ' WHERE ' not in source:
        raise RuntimeError('Expected scoped saved Avito table')
    rows = []
    last = None
    seen = set()
    resumed = 0
    cols = _columns(base)
    selection = None
    fingerprints = []
    expr = None
    select_base = base
    # SQLite and MariaDB are the staged/native HUB drivers. Preserve ordinary
    # reading on other drivers instead of imposing a new SQL dependency.
    if cols and set(keys) <= set(cols) and (session.sqlite or session.native_timeout) and (
            isinstance(getattr(session, '_hub1_avito_capture', None), dict)
            or isinstance(getattr(session, '_hub1_avito_resume', None), dict)):
        expr = _fingerprint_expr(cols, session.sqlite)
        select_base = base.partition(' FROM ')[0] + ', ' + expr + ' AS ' + _FP_COLUMN + ' FROM ' + source
        selection = _selection_key(sql, args, label, keys)
        prior = (getattr(session, '_hub1_avito_resume', None) or {}).get(selection)
        if isinstance(prior, dict) and prior.get('selection') == selection and prior.get('label') == label:
            saved = _decode_prefix(prior, cols, keys)
            # If revalidation cannot be executed, propagate ReadFailure.
            # Do not publish an unverified saved prefix as current evidence.
            old_fingerprints = prior.get('fingerprints')
            if (saved and isinstance(old_fingerprints, list)
                    and all(isinstance(f,str) and f for f in old_fingerprints)
                    and _prefix_matches(session, source, args, keys, saved, old_fingerprints, expr, label)):
                rows = saved
                fingerprints = list(old_fingerprints)
                last = tuple(rows[-1][k] for k in keys)
                seen = {tuple(row[k] for k in keys) for row in rows}
                resumed = len(rows)

    def finish(cut):
        _capture(session, selection, cols, keys, label, rows, fingerprints, cut, resumed)
        return rows, cut

    while True:
        where, values = '', list(args)
        if last is not None:
            after, after_args = _key_after(keys, last)
            values.extend(after_args)
            where = ' AND ' + after
        try:
            page, cut = session.query(select_base + where + order + ordered_keys, values, label=label)
        except ReadFailure:
            if not rows:
                raise
            return finish(True)
        duplicate = False
        for row in page:
            if expr is not None:
                fingerprints.append(row.pop(_FP_COLUMN, None))
            key = tuple(row.get(k) for k in keys)
            if None in key or key in seen:
                duplicate = True
            seen.add(key)
        rows.extend(page)
        if duplicate:
            return finish(True)
        if not cut:
            return finish(False)
        if not page:
            return finish(True)
        boundary = tuple(page[-1][k] for k in keys)
        if boundary == last:
            return finish(True)
        # The table is normally unique by this key, but never silently skip
        # a split duplicate if the saved schema/fixture lacks that constraint.
        try:
            counts, _ = session.query(
                'SELECT COUNT(*) AS page_boundary_count FROM ' + source +
                ' AND ' + ' AND '.join(k + '=%s' for k in keys),
                list(args) + list(boundary), limit=1, label=label + '_boundary')
        except ReadFailure:
            return finish(True)
        if len(counts) != 1 or counts[0].get('page_boundary_count') != 1:
            return finish(True)
        last = boundary


# Canonical records in the existing management result, not a new job or store.
_CHECKPOINT_KIND = 'avito_saved_page_checkpoint'
_TABLES = {'avito_items': 'hub_avito_items',
           'avito_item_metrics': 'hub_avito_item_metric_coverage',
           'avito_account_metrics_saved': 'hub_avito_metric_coverage'}
_CONTINUE = re.compile(
    r'^\s*(?:продолж(?:и|ить|айте|им)(?:\s+(?:полный\s+)?(?:анализ|чтение|расч[её]т)(?:\s+авито)?)?|'
    r'дочитай(?:те)?\s+(?:объявления|статистику объявлений))[\s.!?]*$', re.I)


def is_continue(text):
    return _CONTINUE.fullmatch(str(text or '')) is not None


def attach_to_session(session, scope, actor_id, services):
    if (scope.get('domain') != 'avito' or scope.get('source') != 'avito'
            or scope.get('scope_kind') != 'account' or type(actor_id) is not int or actor_id <= 0):
        return
    session._hub1_avito_capture = {}
    session._hub1_avito_persist = True
    prior = services.get('hub1_avito_resume')
    if (isinstance(prior, dict) and prior.get('scope') == scope and prior.get('owner') == actor_id
            and isinstance(prior.get('avito'), dict)):
        session._hub1_avito_resume = prior['avito']


def checkpoint_records(outcome, session, scope, label):
    if not getattr(session, '_hub1_avito_persist', False):
        return outcome
    from agent_management_readers import _scope_record
    captures = getattr(session, '_hub1_avito_capture', {})
    for marker in captures.values():
        if marker.get('label') == label:
            outcome['records'].append(_scope_record(scope, _TABLES[label], marker, _CHECKPOINT_KIND))
            if marker['resumed_rows']:
                outcome['summary'] += ' Повторно проверено ранее прочитанных строк: %d.' % marker['resumed_rows']
    return outcome


def _reader_steps(result):
    from agent_management_readers import READERS
    # Match the exact native reader registered by the published capability,
    # including its existing capability name rather than a new route.
    out = {}
    for step in (result.get('execution') or {}).get('steps', []):
        reader = READERS.get(step.get('capability'))
        label = getattr(reader, '__name__', '')
        if label in _TABLES:
            out[step['id']] = (step, label)
    return out


def _markers(result, scope):
    steps = _reader_steps(result)
    markers, duplicates = {}, set()
    for record in (result.get('evidence') or {}).get('records') or []:
        if record.get('kind') != _CHECKPOINT_KIND:
            continue
        step, label = steps.get(record.get('step_id'), ({}, None))
        marker = record.get('data')
        if (label not in _TABLES or step.get('status') not in ('ok','partial','empty')
                or record.get('source') != 'avito' or record.get('object_id') is not None
                or record.get('period') is not None
                or any(record.get(k) != scope.get(k) for k in ('account_id','account_external_id','dataset'))
                or (record.get('provenance') or {}).get('table') != _TABLES[label]
                or not isinstance(marker,dict) or marker.get('version') != 2 or marker.get('label') != label
                or type(marker.get('complete')) is not bool
                or not isinstance(marker.get('selection'),str)
                or re.fullmatch(r'[0-9a-f]{64}',marker['selection']) is None
                or not isinstance(marker.get('rows'),list) or not isinstance(marker.get('fingerprints'),list)
                or len(marker['rows']) != len(marker['fingerprints'])):
            continue
        key = marker['selection']
        if key in markers:
            duplicates.add(key)
        markers[key] = marker
    return {k:v for k,v in markers.items() if k not in duplicates}


def extract_owned(prior, scope, job_id, owner):
    # The caller has already revalidated the complete, same-owner execution.
    # A complete catalogue can be retained when later detail exhausts budget.
    steps = _reader_steps(prior)
    retry = any(s.get('truncated') or s.get('status') == 'not_run' for s,_ in steps.values())
    markers = _markers(prior, scope)
    if retry and any(m['rows'] for m in markers.values()):
        return {'scope':scope,'owner':owner,'job_id':job_id,'avito':markers}
    return None


def preserve_failed_resume(prior, result):
    current = _markers(result, prior['scope'])
    # An unsuccessful retry must not overwrite the only usable checkpoint.
    # A changed selection freshly read to completion, even if empty, is valid.
    return any(key not in current or (not current[key]['complete'] and not current[key]['rows'])
               for key, marker in prior['avito'].items() if marker['rows'])
