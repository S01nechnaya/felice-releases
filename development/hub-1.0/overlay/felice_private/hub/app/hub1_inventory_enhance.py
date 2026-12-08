"""Inventory management report: read-only SKU x warehouse signals.

Only consumes an authorized verified movement reader record. A confirmed
consumption forecast does not imply a verified current stock or an order qty.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation


def _n(value):
    if value is None or isinstance(value,bool):return None
    try:
        val=Decimal(str(value))
        if val.is_finite() and val>=0:return val
    except (ValueError,TypeError,InvalidOperation):pass
    return None


def _valid_record(r,scope):
    if not isinstance(r,dict) or r.get('kind')!='verified_inventory_signal':return False
    if r.get('source')!='inventory' or not isinstance(r.get('evidence_id'),str) or not r['evidence_id'].strip():return False
    proof=r.get('provenance') or {}
    if proof.get('kind')!='hub_verified_movement_ledger' or proof.get('table')!='hub_inventory_verified_movements':return False
    if scope.get('dataset')!=r.get('dataset') or scope.get('account_id')!=r.get('account_id'):return False
    info=r.get('data')
    if not isinstance(info,dict) or info.get('coverage_status')!='verified_source':return False
    if info.get('warehouse_id') not in (scope.get('warehouses') or []):return False
    if str(info.get('product_id'))!=str(r.get('object_id')) or not info.get('sku') or not info.get('unit'):return False
    if (scope.get('objects') and str(info['product_id']) not in {str(x) for x in scope['objects']}):return False
    p=r.get('period') or {}
    if p!=info.get('period') or p not in (scope.get('periods') or []):return False
    if any(_n(info.get(k)) is None for k in ('issue_quantity',)):
        return False
    model=info.get('forecast') or {}
    if model.get('status')=='verified_consumption_baseline':
        if _n(model.get('expected_14d')) is None or _n(model.get('expected_30d')) is None:
            return False
    elif model.get('status')!='unavailable':
        return False
    if info.get('purchase_quantity') is not None or info.get('stock_quantity') is not None:
        return False
    return True


def enhance_inventory(built:dict,result:dict) -> dict:
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain')!='inventory' or scope.get('source')!='inventory':
        return built
    records=(result.get('evidence') or {}).get('records') or []
    if not isinstance(records,list):
        return built
    good=[r for r in records if _valid_record(r,scope)]
    if not good:
        return built
    # The reader returns up to a bounded number of signals; do not infer a full ranking.
    candidates=[]
    for r in good:
        d=r['data'];f=d['forecast'];period=d['period']
        candidates.append({'product_id':d['product_id'],'sku':d['sku'],
            'warehouse':d['warehouse_id'],'unit':d['unit'],
            'period':period,'issued_quantity':d['issue_quantity'],
            'forecast_14d':f.get('expected_14d'),
            'forecast_30d':f.get('expected_30d'),
            'backtest':f.get('backtest'),
            'source':'hub_inventory_verified_movements',
            'evidence_ref':r['evidence_id'],
            'status':'verified_consumption_baseline' if f['status']=='verified_consumption_baseline' else 'verified_history_insufficient_for_forecast',
            'stock_verified':False,'purchase_quantity':None,'can_execute':False})
    candidates.sort(key=lambda x:(x['sku'],x['warehouse'],x['period']['from']))
    selected=candidates[:5]
    result_built=dict(built)
    result_built['hub1_inventory_signals']=selected
    lead=next((x for x in selected if x['forecast_14d'] is not None),None)
    if lead:
        headline=(f'Подтверждённый количественный расход товара {lead["sku"]} '
                  f'на складе {lead["warehouse"]}: {lead["issued_quantity"]} {lead["unit"]} '
                  f'за {lead["period"]["from"]}—{lead["period"]["to"]}. '
                  f'Ориентировочная потребность по проверенной истории: '
                  f'{lead["forecast_14d"]} {lead["unit"]} за 14 дней; '
                  f'{lead["forecast_30d"]} {lead["unit"]} за 30 дней. '
                  'Остаток и количество закупки не подтверждены.')
    else:
        lead=selected[0]
        headline=(f'Подтверждены складские движения товара {lead["sku"]} '
                  f'на складе {lead["warehouse"]}; достоверной истории для прогноза '
                  'на 14/30 дней пока недостаточно. Остатки и заказ не рассчитаны.')
    result_built['headline']=headline
    desc={
      'code':'hub1_inventory_quantitative_signal','priority':1,'status':'draft',
      'action':f'Проверить предложение по закупке товара {lead["sku"]} для склада {lead["warehouse"]}',
      'rationale':'Спрос взят только из проверенных выдач клиентам; приход и перемещения учтены отдельно.',
      'expected_kpi':'stock_out_risk_reduction',
      'hub1_proposal':{'schema':'felice.hub.inventory_advisory.v1',
          'source':'inventory','object_id':str(lead['product_id']),
          'warehouse_id':lead['warehouse'],'sku':lead['sku'],
          'evidence_refs':[lead['evidence_ref']],
          'expected_14d':lead['forecast_14d'],'expected_30d':lead['forecast_30d'],
          'stock_quantity':None,'purchase_quantity':None,
          'approval_status':'not_requested','execution_status':'not_started',
          'can_execute':False,'read_only':True,
          'pending_checks':['Подтвердить актуальный доступный остаток',
                            'Уточнить срок поставки и страховой запас'],
          'external_writes_performed':False}}
    old=[dict(x) for x in (built.get('priorities') or []) if isinstance(x,dict)]
    result_built['priorities']=[desc]+old[:2]
    for i,rec in enumerate(result_built['priorities'],1):rec['priority']=i
    result_built['read_only']=True
    result_built['external_writes_performed']=False
    result_built['causal_effect_established']=False
    return result_built