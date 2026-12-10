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



def native_movement_summary(records:list[dict],scope:dict) -> dict | None:
    """Report typed CRM-30 movements without claiming complete import or unit.

    This is independent of normalized-coverage tables. One raw movement ID is
    counted once, including a transfer between two warehouses. It does NOT
    manufacture product units, stock balances or purchase orders.
    """
    keys=set();records_found=[]
    for r in records:
        if not isinstance(r,dict) or r.get('kind')!='crm_entity30_movement' or r.get('source')!='inventory':
            continue
        if scope.get('account_id')!=r.get('account_id') or scope.get('dataset')!=r.get('dataset'):
            continue
        if r.get('provenance',{}).get('table')!='app_entity_30':continue
        period=r.get('period')
        if period not in (scope.get('periods') or []):continue
        d=r.get('data')
        if not isinstance(d,dict) or d.get('source_table')!='app_entity_30':continue
        mid=d.get('movement_id')
        if type(mid) is not int or mid<=0:continue
        if not (d.get('warehouse_from') in scope.get('warehouses',[]) or
                d.get('warehouse_to') in scope.get('warehouses',[])):continue
        if scope.get('objects') and str(d.get('product_id')) not in {str(x) for x in scope['objects']}:
            continue
        key=(tuple(sorted(period.items())),mid)
        if key in keys:continue
        keys.add(key);records_found.append(d)
    if not records_found:return None
    by_type={str(code):sum(str(d.get('physical_type_code'))==str(code) for d in records_found)
             for code in (4,5,6,7)}
    demand=[d for d in records_found if d.get('demand_counted') is True
            and d.get('physical_type_code')=='5'
            and d.get('operation_meaning_code')=='150']
    # Quantity here is an observed numeric amount; the product unit has not
    # been verified in native entity 30 and aggregation across products invalid.
    return {'source':'app_entity_30','movement_count_observed':len(records_found),
            'movement_ids':[d['movement_id'] for d in records_found[:10]],
            'by_physical_type':by_type,'observed_sale_issue_count':len(demand),
            'verified_complete_history':False,'units_verified':False,
            'current_stock_verified':False,'purchase_quantity':None,
            'read_only':True,'can_execute':False,
            'note':'Сохранены первичные движения (30) всех типов; учётная единица и полнота доступной истории не подтверждены.'}


def native_product_warehouse_signals(records:list[dict],scope:dict,max_signals:int=5) -> list[dict]:
    """Useful per-product evidence without claiming stock, unit or full ranking.

    One physical transfer adds an outgoing leg to its source warehouse and an
    incoming leg to its destination; its native movement_id is never duplicated
    within the underlying movement history. All raw movements remain separate
    evidence.records for the paginated detail view.
    """
    groups={};seen=set()
    allowed=set(scope.get('warehouses') or [])
    for r in records:
        if not isinstance(r,dict) or r.get('kind')!='crm_entity30_movement':continue
        if r.get('source')!='inventory' or r.get('dataset')!=scope.get('dataset') or r.get('account_id')!=scope.get('account_id'):continue
        if (r.get('provenance') or {}).get('table')!='app_entity_30':continue
        d=r.get('data')
        if not isinstance(d,dict) or d.get('source_table')!='app_entity_30':continue
        if r.get('period') not in (scope.get('periods') or []):continue
        mid=d.get('movement_id');pid=str(d.get('product_id') or '').strip()
        if type(mid) is not int or mid<=0 or not pid:continue
        if scope.get('objects') and pid not in {str(x) for x in scope['objects']}:continue
        event=(mid,tuple(sorted(r['period'].items())))
        if event in seen:continue
        seen.add(event)
        origin=d.get('warehouse_from');dest=d.get('warehouse_to')
        warehouses={x for x in (origin,dest) if x in allowed}
        if not warehouses:continue
        q=_n(d.get('quantity'))
        for warehouse in warehouses:
            key=(pid,warehouse)
            item=groups.setdefault(key,{'product_id':pid,'article':d.get('article'),
                'warehouse':warehouse,'records':0,'sale_issue_units_observed':Decimal(0),
                'transfer_in_units':Decimal(0),'transfer_out_units':Decimal(0),
                'receipt_units':Decimal(0),'return_units':Decimal(0),
                'source_movement_ids':[], 'supplier_receipt_prices':[]})
            item['records']+=1
            if not item['article'] and d.get('article'):item['article']=d['article']
            if len(item['source_movement_ids'])<20:item['source_movement_ids'].append(mid)
            kind=d.get('movement_kind')
            if q is not None:
                if kind=='issue_to_customer' and origin==warehouse and d.get('demand_counted') is True:
                    item['sale_issue_units_observed']+=q
                elif kind=='transfer' and origin==warehouse:
                    item['transfer_out_units']+=q
                elif kind=='transfer' and dest==warehouse:
                    item['transfer_in_units']+=q
                elif kind=='supplier_receipt' and dest==warehouse:
                    item['receipt_units']+=q
                elif kind=='customer_return' and dest==warehouse:
                    item['return_units']+=q
            if kind=='supplier_receipt' and dest==warehouse:
                price=_n(d.get('accounting_unit_price'))
                if price is not None:
                    item['supplier_receipt_prices'].append({'movement_id':mid,
                        'day':d.get('movement_date'),'accounting_unit_price':str(price)})
    signals=[]
    for item in groups.values():
        prices=sorted(item.pop('supplier_receipt_prices'),
                      key=lambda x:(str(x['day']),x['movement_id']))
        for k in ('sale_issue_units_observed','transfer_in_units','transfer_out_units',
                  'receipt_units','return_units'):
            item[k]=str(item[k])
        item.update({'recent_supplier_receipt_price':prices[-1] if prices else None,
                     'previous_supplier_receipt_price':prices[-2] if len(prices)>1 else None,
                     'unit_verified':False,'stock_quantity':None,
                     'forecast_14d':None,'forecast_30d':None,
                     'purchase_quantity':None,'sample_limited':True,
                     'can_execute':False,'source':'app_entity_30'})
        signals.append(item)
    signals.sort(key=lambda item:(-item['records'],item['product_id'],item['warehouse']))
    return signals[:max_signals]

def enhance_inventory(built:dict,result:dict) -> dict:
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain')!='inventory' or scope.get('source')!='inventory':
        return built
    records=(result.get('evidence') or {}).get('records') or []
    if not isinstance(records,list):
        return built
    native=native_movement_summary(records,scope)
    product_signals=native_product_warehouse_signals(records,scope) if native else []
    working=dict(built)
    if native:
        working['hub1_native_entity30_summary']=native
        working['hub1_native_product_warehouse_signals']=product_signals
        working['headline']=(f'Склад: в первичной сущности 30 прочитано {native["movement_count_observed"]} '
            f'движений (приход: {native["by_physical_type"]["4"]}; '
            f'расход: {native["by_physical_type"]["5"]}; '
            f'перемещение: {native["by_physical_type"]["6"]}; '
            f'ревизия: {native["by_physical_type"]["7"]}). '
            'Это прочитанные записи, а не утверждение о полноте истории. '
            +str(working.get('headline') or ''))
    good=[r for r in records if _valid_record(r,scope)]
    if not good:
        return working if native else built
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
    result_built=dict(working)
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