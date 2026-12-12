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
# A later host integration supplies only owner-validated checkpoint data.
_PREFIX_BATCH = 32
_IDENT = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(session, sql, args, *, label, keys):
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
    if cols and set(keys) <= set(cols) and (
            isinstance(getattr(session, '_hub1_avito_capture', None), dict)
            or isinstance(getattr(session, '_hub1_avito_resume', None), dict)):
        selection = _selection_key(sql, args, label, keys)
        prior = (getattr(session, '_hub1_avito_resume', None) or {}).get(selection)
        if isinstance(prior, dict) and prior.get('selection') == selection and prior.get('label') == label:
            saved = _decode_prefix(prior, cols, keys)
            # If revalidation cannot be executed, propagate ReadFailure.
            # Do not publish an unverified saved prefix as current evidence.
            if saved and _prefix_matches(session, source, args, cols, keys, saved, label):
                rows = saved
                last = tuple(rows[-1][k] for k in keys)
                seen = {tuple(row[k] for k in keys) for row in rows}
                resumed = len(rows)

    def finish(cut):
        _capture(session, selection, cols, keys, label, rows, cut, resumed)
        return rows, cut

    while True:
        where, values = '', list(args)
        if last is not None:
            after, after_args = _key_after(keys, last)
            values.extend(after_args)
            where = ' AND ' + after
        try:
            page, cut = session.query(base + where + order + ordered_keys, values, label=label)
        except ReadFailure:
            if not rows:
                raise
            return finish(True)
        duplicate = False
        for row in page:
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
)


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
    if (not isinstance(marker, dict) or marker.get('version') != 1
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


def _prefix_matches(session, source, args, cols, keys, rows, label):
    """Recheck every saved row and the exact selected prefix membership.

    Each batch returns one aggregate row, charged to the normal read budget.
    Per-row counts (not just one sum) detect a deletion replaced by a duplicate.
    Exact HEX comparisons avoid case-insensitive/PAD SPACE text collations.
    Bounds use the database's ordering, including composite item metric keys.
    """
    lower = None
    for offset in range(0, len(rows), _PREFIX_BATCH):
        batch = rows[offset:offset+_PREFIX_BATCH]
        aggregates, params = [], []
        for i, row in enumerate(batch):
            conditions = []
            for col in cols:
                if row[col] is None:
                    conditions.append(col + ' IS NULL')
                else:
                    conditions.append('HEX(CAST(' + col + ' AS CHAR))=HEX(CAST(%s AS CHAR))')
                    params.append(row[col])
            aggregates.append('COALESCE(SUM(CASE WHEN ' + ' AND '.join(conditions) +
                              ' THEN 1 ELSE 0 END),0) AS m' + str(i))
        upper = tuple(batch[-1][k] for k in keys)
        after_upper, upper_params = _key_after(keys, upper)
        where = ' AND NOT ' + after_upper
        bounds = list(args) + upper_params
        if lower is not None:
            after_lower, lower_params = _key_after(keys, lower)
            where += ' AND ' + after_lower
            bounds += lower_params
        result, cut = session.query(
            'SELECT COUNT(*) AS row_count,' + ','.join(aggregates) +
            ' FROM ' + source + where, params + bounds,
            limit=2, label=label + '_prefix_recheck')
        if (cut or len(result) != 1 or int(result[0]['row_count']) != len(batch)
                or any(int(result[0]['m'+str(i)]) != 1 for i in range(len(batch)))):
            return False
        lower = upper
    return True


def _capture(session, selection, cols, keys, label, rows, cut, resumed):
    captures = getattr(session, '_hub1_avito_capture', None)
    if not isinstance(captures, dict) or not cols or selection is None:
        return
    try:
        # A corrupt page is still reported as partial by the native reader,
        # but cannot become a resumable cursor.
        packed = [{c: _pack(row[c]) for c in cols} for row in rows
                  if set(row) == set(cols)]
        marker = {'version': 1, 'label': label, 'selection': selection,
                  'complete': not cut, 'rows': packed, 'resumed_rows': resumed}
        if len(packed) != len(rows) or (packed and len(_decode_prefix(marker, cols, keys)) != len(rows)):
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
    while True:
        where, values = '', list(args)
        if last is not None:
            alternatives = []
            for i, key in enumerate(keys):
                alternatives.append('(' + ' AND '.join(
                    [k + '=%s' for k in keys[:i]] + [key + '>%s']) + ')')
                values.extend(last[:i+1])
            where = ' AND (' + ' OR '.join(alternatives) + ')'
        try:
            page, cut = session.query(base + where + order + ordered_keys, values, label=label)
        except ReadFailure:
            if not rows:
                raise
            return finish(True)
        duplicate = False
        for row in page:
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
