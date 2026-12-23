"""Read-only projection of CRM-native movements into an existing management case.

No new source, no authority escalation, no JSON payload for executing proposals.
Only fields needed for displaying a bounded set of source rows are copied.
"""
from __future__ import annotations

SCHEMA = 'felice.hub1.stock_history_ui.v1'
MAX_ROWS = 220


def stock_history(result: dict) -> dict | None:
    scope = (result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain') != 'inventory' or scope.get('source') != 'inventory':
        return None
    if scope.get('dataset') not in ('crm_hardware_materials', 'catalog', 'inventory'):
        return None
    records = (result.get('evidence') or {}).get('records') or []
    if not isinstance(records, list):
        return None
    periods = scope.get('periods') or []
    if not isinstance(periods, list):
        return None
    pages = []
    movements = []
    seen = set()
    for r in records:
        if not isinstance(r, dict) or r.get('source') != 'inventory':
            continue
        if r.get('account_id') != scope.get('account_id') or r.get('dataset') != scope.get('dataset'):
            continue
        period = r.get('period')
        if period not in periods or not isinstance(period, dict):
            continue
        kind = r.get('kind')
        if kind == 'crm_entity30_page':
            page = r.get('data') or {}
            if isinstance(page, dict):
                pages.append({'period': dict(period), 'has_more': page.get('has_more') is True,
                              'next_after_id': page.get('next_after_id') if type(page.get('next_after_id')) is int else None,
                              'complete_read': page.get('complete_read') is True})
            continue
        if kind != 'crm_entity30_movement':
            continue
        if (r.get('provenance') or {}).get('table') != 'app_entity_30':
            continue
        d = r.get('data')
        if not isinstance(d, dict) or d.get('source_table') != 'app_entity_30':
            continue
        mid = d.get('movement_id')
        if type(mid) is not int or mid <= 0 or (period['from'], period['to'], mid) in seen:
            continue
        seen.add((period['from'], period['to'], mid))
        movement = {
            'movement_id': mid,
            'period': dict(period),
            'date': str(d.get('date_display') or d.get('movement_date') or '')[:35],
            'article': str(d.get('article') or '')[:120],
            'product': str(d.get('product_name') or d.get('product_id') or '')[:190],
            'product_id': str(d.get('product_id') or '')[:100],
            'operation': str(d.get('operation_meaning_name') or d.get('physical_type_name') or '')[:120],
            'kind': str(d.get('physical_type_name') or '')[:100],
            'from': str(d.get('warehouse_from') or '')[:120],
            'to': str(d.get('warehouse_to') or '')[:120],
            'quantity': str(d.get('source_quantity') or d.get('quantity') or '')[:100],
            'unit': str(d.get('unit') or '')[:60],
            'invoices': [str(x)[:60] for x in (d.get('invoice_ids') or [])[:5]],
            'orders': [str(x)[:60] for x in (d.get('order_ids') or [])[:5]],
        }
        movements.append(movement)
    if not movements and not pages:
        return None
    movements.sort(key=lambda r: (r['period']['from'], r['movement_id']))
    visible = movements[:MAX_ROWS]
    return {
        'schema': SCHEMA, 'source': 'app_entity_30',
        'rows': visible,
        'shown_rows': len(visible), 'source_rows_in_response': len(movements),
        'limited_on_screen': len(movements) > len(visible),
        # Continue from the last displayed ID, not the last analysed ID;
        # otherwise the saved-but-hidden rows would be skipped by the CRM pager.
        'display_next_after_id': (visible[-1]['movement_id']
            if len(periods)==1 and visible and len(movements)>len(visible) else None),
        'pages': pages,
        'has_more_in_source': any(p['has_more'] for p in pages),
        'after_id': scope.get('entity30_after_id') if type(scope.get('entity30_after_id')) is int else 0,
        'warehouse_filter': list(scope.get('warehouses') or []),
        'product_filter': list(scope.get('objects') or []),
        'scope_hash': (result.get('execution') or {}).get('scope_hash'),
        'periods': list(periods),
        'read_only': True, 'can_execute': False,
    }


def attach_review(original: dict, result: dict) -> dict:
    """Preserve the published management.priorities.v1 schema for existing PHP UI."""
    if not isinstance(original, dict):
        return original
    view = stock_history(result)
    if view is None:
        return original
    review = dict(original)
    review['hub1_inventory_history'] = view
    return review