"""Read the existing Avito saved tables in bounded, deterministic SQL pages.

Only the original, account-scoped SELECT templates call this helper. The
published readers still construct and validate all metric proofs and results.
No API, database writes, or persistence of a new source.
"""
from __future__ import annotations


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
            return rows, True
        duplicate = False
        for row in page:
            key = tuple(row.get(k) for k in keys)
            if None in key or key in seen:
                duplicate = True
            seen.add(key)
        rows.extend(page)
        if duplicate:
            return rows, True
        if not cut:
            return rows, False
        if not page:
            return rows, True
        boundary = tuple(page[-1][k] for k in keys)
        if boundary == last:
            return rows, True
        # The table is normally unique by this key, but never silently skip
        # a split duplicate if the saved schema/fixture lacks that constraint.
        try:
            counts, _ = session.query(
                'SELECT COUNT(*) AS page_boundary_count FROM ' + source +
                ' AND ' + ' AND '.join(k + '=%s' for k in keys),
                list(args) + list(boundary), limit=1, label=label + '_boundary')
        except ReadFailure:
            return rows, True
        if len(counts) != 1 or counts[0].get('page_boundary_count') != 1:
            return rows, True
        last = boundary
