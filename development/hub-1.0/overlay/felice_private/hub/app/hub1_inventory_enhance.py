"""FELICE HUB 1.0 management report from the CRM's actual entity-30 records.

Ordinary recorded movements, warehouse names and catalog units are facts.
The report does not ask for independent verification labels or shadow tables.
Pagination is a viewing detail and must be displayed distinctly from data facts.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def _decimal(value):
    if value is None or isinstance(value,bool):return None
    try:out=Decimal(str(value).replace(',','.'))
    except (ValueError,TypeError,InvalidOperation):return None
    return out if out.is_finite() else None


def _native_records(records,scope):
    found=[];seen=set();pages=[]
    for r in records:
        if not isinstance(r,dict) or r.get('source')!='inventory':continue
        if r.get('account_id')!=scope.get('account_id') or r.get('dataset')!=scope.get('dataset'):continue
        if r.get('period') not in (scope.get('periods') or []):continue
        if r.get('kind')=='crm_entity30_page':
            pages.append(r.get('data') or {});continue
        if r.get('kind')!='crm_entity30_movement':continue
        if (r.get('provenance') or {}).get('table')!='app_entity_30':continue
        d=r.get('data')
        if not isinstance(d,dict) or d.get('source_table')!='app_entity_30':continue
        mid=d.get('movement_id')
        if type(mid) is not int or mid<=0:continue
        if scope.get('objects') and str(d.get('product_id')) not in {str(x) for x in scope['objects']}:continue
        k=(mid,tuple(sorted(r['period'].items())))
        if k not in seen:seen.add(k);found.append((d,r['period']))
    return found,pages


def native_movement_summary(records,scope):
    rows,pages=_native_records(records,scope)
    if not rows:return None
    by_type={code:sum(str(d.get('physical_type_code'))==code for d,_ in rows)
             for code in ('4','5','6','7','145')}
    return {'source':'app_entity_30','movement_count_observed':len(rows),
            'movement_ids':[d['movement_id'] for d,_ in rows],
            'by_physical_type':by_type,
            'sale_issue_count':sum(d.get('demand_counted') is True for d,_ in rows),
            'has_more':any(p.get('has_more') for p in pages),
            'next_after_id':next((p.get('next_after_id') for p in pages if p.get('has_more')),None),
            'complete_selected_period':bool(pages and all(p.get('complete_read') for p in pages)),
            'read_only':True,'can_execute':False,'purchase_quantity':None}


def _forecast(daily:dict,period:dict):
    if not isinstance(period,dict):return None
    try:
        first=date.fromisoformat(period['from']);last=date.fromisoformat(period['to'])
        count=(last-first).days+1
        if count<28 or count>366:return None
        total=sum((_decimal(v) or Decimal(0) for v in daily.values()),Decimal(0))
        rate=total/Decimal(count)
        val=lambda n:str((rate*Decimal(n)).quantize(Decimal('0.01')))
        backtest=None
        if count>=42:
            cutoff=last-timedelta(days=13)
            before=(cutoff-first).days
            training=sum((v for d,v in daily.items() if date.fromisoformat(d)<cutoff),Decimal(0))
            predicted=training/Decimal(before)*Decimal(14)
            actual=sum((v for d,v in daily.items() if date.fromisoformat(d)>=cutoff),Decimal(0))
            backtest={'days':14,'predicted_quantity':val(0) if before<1 else str(predicted.quantize(Decimal('0.01'))),
                      'actual_quantity':str(actual),'absolute_error':str(abs(predicted-actual).quantize(Decimal('0.01')))}
        return {'model':'daily_average_from_crm_entity30','days':count,
                'expected_14d':val(14),'expected_30d':val(30),'backtest':backtest}
    except (ValueError,TypeError,KeyError,InvalidOperation,ZeroDivisionError):return None


def native_product_warehouse_signals(records,scope,max_signals:int|None=None):
    """All product×warehouse aggregates for the fetched page. No artificial top-five source truncation."""
    found,pages=_native_records(records,scope)
    complete=bool(pages and all(p.get('complete_read') for p in pages))
    allowed={str(x).casefold() for x in scope.get('warehouses') or []}
    allowed|={'юг' for x in scope.get('warehouses') or [] if str(x).casefold()=='yug'}
    allowed|={'радуга' for x in scope.get('warehouses') or [] if str(x).casefold()=='raduga'}
    groups={}
    for row,period in found:
        pid=str(row.get('product_id') or '').strip()
        if not pid:continue
        src=row.get('warehouse_from');dest=row.get('warehouse_to')
        for warehouse in {w for w in (src,dest) if w and str(w).casefold() in allowed}:
            key=(pid,warehouse,period['from'],period['to'])
            g=groups.setdefault(key,{'product_id':pid,'product_name':row.get('product_name'),
                'article':row.get('article'),'unit':row.get('unit'),'warehouse':warehouse,
                'period':period,'records':0,'sale_issue_units_observed':Decimal(0),
                'transfer_in_units':Decimal(0),'transfer_out_units':Decimal(0),
                'receipt_units':Decimal(0),'return_units':Decimal(0),'revision_units':Decimal(0),
                'other_outflow_units':Decimal(0),'source_movement_ids':[],
                'supplier_receipt_prices':[],'issue_daily':{},
                'critical_stock':row.get('critical_stock'),
                'stock_quantity':(row.get('current_stock_by_warehouse') or {}).get(warehouse)})
            g['records']+=1
            g['source_movement_ids'].append(row['movement_id'])
            if not g['article'] and row.get('article'):g['article']=row['article']
            if not g['unit'] and row.get('unit'):g['unit']=row['unit']
            if not g['product_name'] and row.get('product_name'):g['product_name']=row['product_name']
            qty=_decimal(row.get('quantity'));kind=row.get('movement_kind')
            if qty is None:continue
            if kind=='issue_to_customer' and src==warehouse and row.get('demand_counted'):
                g['sale_issue_units_observed']+=qty
                day=row.get('movement_date')
                if day:g['issue_daily'][day]=g['issue_daily'].get(day,Decimal(0))+qty
            elif kind=='supplier_receipt' and dest==warehouse:
                g['receipt_units']+=qty
                price=_decimal(row.get('accounting_unit_price'))
                if price is not None:g['supplier_receipt_prices'].append({'movement_id':row['movement_id'],
                    'day':row.get('movement_date'),'accounting_unit_price':str(price)})
            elif kind=='customer_return' and dest==warehouse:g['return_units']+=qty
            elif kind=='transfer' and src==warehouse:g['transfer_out_units']+=qty
            elif kind=='transfer' and dest==warehouse:g['transfer_in_units']+=qty
            elif kind=='revision':g['revision_units']+=qty
            elif kind in ('other_outflow','transformation_out') and src==warehouse:g['other_outflow_units']+=qty
    out=[]
    for g in groups.values():
        prices=sorted(g.pop('supplier_receipt_prices'),key=lambda x:(x.get('day') or '',x['movement_id']))
        daily=g.pop('issue_daily')
        for k in ('sale_issue_units_observed','receipt_units','return_units','transfer_in_units',
                  'transfer_out_units','revision_units','other_outflow_units'):
            g[k]=str(g[k])
        g['recent_supplier_receipt_price']=prices[-1] if prices else None
        g['previous_supplier_receipt_price']=prices[-2] if len(prices)>1 else None
        g['forecast']=_forecast(daily,g['period']) if complete else None
        g['page_only']=not complete
        g['purchase_quantity']=None
        g['can_execute']=False
        g['source']='app_entity_30'
        out.append(g)
    out.sort(key=lambda x:(x['product_name'] or '',x['product_id'],x['warehouse']))
    return out[:max_signals] if max_signals is not None else out


def enhance_inventory(built:dict,result:dict)->dict:
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain')!='inventory' or scope.get('source')!='inventory':return built
    records=(result.get('evidence') or {}).get('records') or []
    if not isinstance(records,list):return built
    summary=native_movement_summary(records,scope)
    if not summary:return built
    signals=native_product_warehouse_signals(records,scope)
    working=dict(built)
    working['hub1_native_entity30_summary']=summary
    working['hub1_native_product_warehouse_signals']=signals
    t=summary['by_physical_type']
    lead=(f'Склад — движения CRM: {summary["movement_count_observed"]}; '
          f'приход {t["4"]}, расход {t["5"]}, перемещения {t["6"]}, '
          f'ревизия {t["7"]}.')
    if summary['has_more']:
        lead+=' Есть следующая страница движений.'
    working['headline']=lead
    if signals:
        first=next((x for x in signals if _decimal(x['sale_issue_units_observed']) and
                    _decimal(x['sale_issue_units_observed'])>0),signals[0])
        draft={'code':'hub1_crm30_stock_review','priority':1,'status':'draft',
               'action':f'Проверить спрос и остатки: {first.get("product_name") or first["product_id"]} — {first["warehouse"]}',
               'rationale':'Выборка первичных движений CRM, расходы и перемещения разделены.',
               'hub1_proposal':{'schema':'felice.hub.stock_advisory.v2',
                    'source':'inventory','object_id':first['product_id'],
                    'warehouse':first['warehouse'],'unit':first.get('unit'),
                    'source_movement_ids':first['source_movement_ids'],
                    'forecast':first['forecast'],'stock_quantity':first.get('stock_quantity'),
                    'purchase_quantity':None,'approval_status':'not_requested',
                    'execution_status':'not_started','can_execute':False}}
        previous=[dict(x) for x in (working.get('priorities') or [])
                  if isinstance(x,dict) and isinstance(x.get('hub1_proposal'),dict)
                  and x['hub1_proposal'].get('object_id')]
        working['priorities']=[draft]+previous[:2]
        for i,p in enumerate(working['priorities'],1):p['priority']=i
    working['read_only']=True
    working['external_writes_performed']=False
    working['causal_effect_established']=False
    return working