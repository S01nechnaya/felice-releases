"""FELICE HUB 1.0: verified quantitative stock movement reader (read-only).

Keeps the published `inventory.movements_saved` capability intact. When a trusted
HUB-normalized movement journal is available, adds separate, source-proven
quantity signals. It does NOT create tables, access external sources, request
FINANCE, use payments, move stock, or create purchase orders.

No approximate forecast is called an exact purchase recommendation. Demand =
issue_to_customer; transfers, receipts and returns are never demand.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from agent_evidence import quantitative_demand, EvidenceError
from hub1_entity30_reader import read_entity30_movements

SCHEMA = 'felice.hub.inventory_verified_reader.v1'
EVENT_TABLE = 'hub_inventory_verified_movements'
COVERAGE_TABLE = 'hub_inventory_verified_coverage'
KINDS = ('receipt', 'issue_to_customer', 'return_from_customer',
         'transfer_in', 'transfer_out', 'adjustment_in', 'adjustment_out')
EVENT_REQUIRED = frozenset({
    'source_id','movement_date','product_id','sku','warehouse_id',
    'movement_type','qty','unit','primary_verified','source_code'})
COVERAGE_REQUIRED = frozenset({
    'warehouse_id','metric_date','movement_type','source_code','collection_complete'})
EARLIEST = '2026-09-01'


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value,bool):
        return None
    try:
        v = Decimal(str(value))
        return v if v.is_finite() and 0 <= v <= Decimal('1000000000000') else None
    except (ValueError,TypeError,InvalidOperation):
        return None


def _date(value: Any) -> str:
    if not isinstance(value,str):
        raise ValueError('Date must be a YYYY-MM-DD string')
    dt=date.fromisoformat(value)
    if dt.isoformat()!=value:
        raise ValueError('Date must be explicit ISO without timezone assumption')
    return value


def _requested(scope:dict) -> tuple[list[tuple[str,str]],list[str],list[str]]:
    if not isinstance(scope,dict) or scope.get('domain')!='inventory':
        raise ValueError('Inventory domain required')
    # Warehouse scope is established by the existing HUB authorization layer.
    warehouses=scope.get('warehouses')
    if not isinstance(warehouses,list) or not 1<=len(warehouses)<=10 or any(
            not isinstance(w,str) or not w or len(w)>64 for w in warehouses):
        raise ValueError('Exact pre-authorized warehouse set required')
    if len(set(warehouses))!=len(warehouses):
        raise ValueError('Duplicate warehouse scope')
    periods=scope.get('periods')
    if not isinstance(periods,list) or not 1<=len(periods)<=2:
        raise ValueError('One or two selected periods required')
    result=[]
    for p in periods:
        if not isinstance(p,dict):
            raise ValueError('Period missing')
        start,end=_date(p.get('from')),_date(p.get('to'))
        if start<EARLIEST or end<start or (date.fromisoformat(end)-date.fromisoformat(start)).days>120:
            raise ValueError('Period outside authorized quantitative history')
        result.append((start,end))
    objects=scope.get('objects') or []
    if not isinstance(objects,list) or len(objects)>100 or any(
            not isinstance(p,(int,str)) or isinstance(p,bool) or not str(p).strip() or len(str(p))>64
            for p in objects):
        raise ValueError('Invalid selected product ids')
    return result,warehouses,[str(obj) for obj in objects]


def _state(status: str, reason: str, *, period: tuple[str,str] | None = None,
           sources: list[dict] | None = None, coverage: dict | None = None) -> dict:
    x={'schema':SCHEMA,'status':status,'reason':reason,'signals':sources or [],
       'read_only':True,'can_execute':False,'external_writes_performed':False,
       'coverage':coverage or {'complete':False}}
    if period:
        x['period']={'from':period[0],'to':period[1]}
    return x


def baseline_demand_only(demand:dict, min_days:int=28) -> dict:
    """Project verified issues, even when today's STOCK is unavailable.

    This is a consumption forecast, not an inventory level, purchase quantity or
    promised supplier delivery. When fewer than 28 days are covered it stays
    unavailable rather than generating spurious precise 14/30-day forecasts.
    """
    daily=demand.get('issue_daily')
    if demand.get('complete') is not True or not isinstance(daily,dict) or len(daily)<min_days:
        return {'status':'unavailable','reason':'insufficient_verified_daily_coverage',
                'expected_14d':None,'expected_30d':None,'purchase_quantity':None}
    try:
        history=[_decimal(v) for _,v in sorted(daily.items())]
        if any(v is None for v in history):
            raise ValueError('Invalid daily demand')
    except (ValueError,TypeError):
        return {'status':'unavailable','reason':'invalid_verified_daily_quantity',
                'expected_14d':None,'expected_30d':None,'purchase_quantity':None}
    avg=sum(history,Decimal(0))/Decimal(len(history))
    def fmt(v):
        return str(v.quantize(Decimal('0.01')))
    backtest=None
    if len(history)>=42:
        train,holdout=history[:-14],history[-14:]
        prediction=sum(train,Decimal(0))/Decimal(len(train))*Decimal(14)
        fact=sum(holdout,Decimal(0))
        backtest={'holdout_days':14,'predicted_units':fmt(prediction),
                  'actual_units':fmt(fact),'absolute_error_units':fmt(abs(prediction-fact))}
    return {'status':'verified_consumption_baseline','expected_14d':fmt(avg*14),
            'expected_30d':fmt(avg*30),'covered_days':len(history),
            'backtest':backtest,'purchase_quantity':None,'stock_verified':False,
            'model':'verified_daily_mean_not_seasonal','read_only':True}


def _read_one(session, scope:dict, window:tuple[str,str], warehouses:list[str], objects:list[str]) -> dict:
    start,end=window
    placeholders=','.join(['%s']*len(warehouses))
    params=['inventory']+warehouses+[start,end]
    coverage,ccut=session.query(
       'SELECT warehouse_id,metric_date,movement_type,collection_complete FROM `'+COVERAGE_TABLE+'` '
       'WHERE source_code=%s AND warehouse_id IN ('+placeholders+') AND metric_date BETWEEN %s AND %s '
       'ORDER BY metric_date,warehouse_id,movement_type',params,label='hub1_inventory_coverage')
    object_filter=(' AND product_id IN ('+','.join(['%s']*len(objects))+')') if objects else ''
    events,ecut=session.query(
       'SELECT source_id,movement_date,product_id,sku,warehouse_id,movement_type,qty,unit,primary_verified '
       'FROM `'+EVENT_TABLE+'` WHERE source_code=%s AND warehouse_id IN ('+placeholders+') '
       'AND movement_date BETWEEN %s AND %s'+object_filter+' ORDER BY movement_date,warehouse_id,product_id,source_id',
       params+objects,label='hub1_inventory_movements')
    total_days=(date.fromisoformat(end)-date.fromisoformat(start)).days+1
    if ccut or ecut:
        return _state('partial','bounded_verified_movement_read_truncated',period=window,
           coverage={'complete':False,'expected_days':total_days,'read_truncated':True})
    observations={}
    for r in coverage:
        wh=r.get('warehouse_id');day=str(r.get('metric_date') or '')[:10]
        kind=r.get('movement_type')
        if wh not in warehouses or kind not in KINDS or not start<=day<=end or r.get('collection_complete') not in (True,1,'1'):
            return _state('ambiguous','movement_coverage_not_verified',period=window)
        key=(wh,day,kind)
        if key in observations:
            return _state('ambiguous','duplicate_coverage_rows',period=window)
        observations[key]=True
    all_days={w:[] for w in warehouses}
    for w in warehouses:
        for i in range(total_days):
            day=(date.fromisoformat(start)+timedelta(days=i)).isoformat()
            if all((w,day,k) in observations for k in KINDS):
                all_days[w].append(day)
    coverage_meta={'expected_days':total_days,'required_movement_types':list(KINDS),
                   'by_warehouse':{w:{'verified_days':len(all_days[w]),'expected_days':total_days} for w in warehouses},
                   'complete':all(len(d)==total_days for d in all_days.values())}
    seen={};groups={}; invalid=False
    for row in events:
        wh=row.get('warehouse_id');kind=row.get('movement_type')
        pid=str(row.get('product_id') or '').strip();sku=str(row.get('sku') or '').strip()
        unit=str(row.get('unit') or '').strip();src=row.get('source_id')
        day=str(row.get('movement_date') or '')[:10]
        qty=_decimal(row.get('qty'))
        if (wh not in warehouses or kind not in KINDS or not pid or not sku or not unit or
            not src or len(str(src))>120 or not start<=day<=end or qty is None or qty<=0 or
            row.get('primary_verified') not in (True,1,'1') or (objects and pid not in objects)):
            invalid=True;break
        sig=(wh,day,kind,pid,sku,unit,str(qty))
        key=(str(src),wh,kind,pid)
        if key in seen:
            if seen[key]!=sig:
                invalid=True;break
            continue  # repeated delivery, not extra quantity
        seen[key]=sig
        record=dict(row,sku=sku,warehouse_id=wh,unit=unit,movement_date=day,
            qty=str(qty),source_id=str(src),is_primary_verified=True)
        groups.setdefault((pid,sku,wh,unit),[]).append(record)
    if invalid:
        return _state('ambiguous','source_movement_evidence_invalid',period=window,
                      coverage=coverage_meta)
    if not coverage_meta['complete']:
        return _state('partial','movement_categories_or_days_missing',period=window,
                      coverage=coverage_meta)
    signals=[]
    for (pid,sku,wh,unit),rows in sorted(groups.items()):
        try:
            demand=quantitative_demand(rows,sku=sku,warehouse_id=wh,unit=unit,
                  period_start=start,period_end=end,coverage_days=all_days[wh])
        except (EvidenceError,ValueError,TypeError):
            return _state('ambiguous','quantitative_demand_evidence_invalid',period=window)
        if not demand.get('complete'):
            return _state('ambiguous','source_movement_evidence_conflict',period=window)
        totals={k:sum((_decimal(r['qty']) for r in rows if r['movement_type']==k),Decimal(0)) for k in KINDS}
        fore=baseline_demand_only(demand)
        signals.append({'product_id':pid,'sku':sku,'warehouse_id':wh,'unit':unit,
            'issue_quantity':demand['quantity_complete'],
            'movement_quantities':{k:str(v) for k,v in totals.items()},
            'movement_records':len(rows),'period':{'from':start,'to':end},
            'forecast':fore,'coverage_status':'verified_source',
            'stock_quantity':None,'purchase_quantity':None,
            'source_table':EVENT_TABLE,'read_only':True,'can_execute':False})
    if len(signals)>50:
        return _state('partial','signal_group_limit_reached_no_full_ranking',period=window,
                      coverage=dict(coverage_meta,complete=False))
    return _state('verified','all_selected_warehouse_movement_kinds_and_days_covered',
         period=window,sources=signals[:50],coverage=coverage_meta)


def read_verified_inventory(session,scope:dict) -> list[dict]:
    """Unchanged capability; new verified ledger is additive, not a forced dependency."""
    try:
        periods,warehouses,objects=_requested(scope)
    except (ValueError,TypeError):
        return [_state('denied','authorized_inventory_scope_invalid')]
    try:
        if (not EVENT_REQUIRED<=session.columns(EVENT_TABLE) or
            not COVERAGE_REQUIRED<=session.columns(COVERAGE_TABLE)):
            return [_state('missing','normalized_warehouse_ledger_schema_not_available',period=p)
                    for p in periods]
    except Exception:
        return [_state('missing','normalized_warehouse_ledger_not_connected',period=p)
                for p in periods]
    result=[]
    for p in periods:
        try:
            result.append(_read_one(session,scope,p,warehouses,objects))
        except Exception:
            result.append(_state('partial','bounded_inventory_reader_failed',period=p))
    return result


def attach(readers):
    """Register as an additive adapter to the already authorized reader."""
    capability='inventory.movements_saved'
    current=readers.READERS.get(capability)
    if current is None:
        raise RuntimeError('Published 0.9.84 inventory reader unavailable')
    if getattr(current,'_hub1_inventory_attached',False):
        return
    def wrapped(session,scope):
        original=current(session,scope)
        results=read_verified_inventory(session,scope)
        # Primary warehouse evidence is CRM entity 30, when already visible
        # through the authorized HUB session; the normalized HUB journal is
        # secondary and is NOT a prerequisite for native warehouse reads.
        native=read_entity30_movements(session,scope)
        output=dict(original)
        output['hub1_inventory_verified']=results
        output['hub1_native_entity30']=native
        records=list(output.get('records') or [])
        for p in native:
            for row in p.get('movements') or []:
                records.append({'kind':'crm_entity30_movement',
                    'source':'inventory','account_id':scope.get('account_id'),
                    'account_external_id':scope.get('account_external_id'),
                    'dataset':scope.get('dataset'),'object_id':row['product_id'],
                    'period':p['period'],
                    'provenance':{'kind':'crm_native_movement','table':'app_entity_30',
                                  'invoice_relation':'app_related_items_30_31'},
                    'data':row})
        for p in results:
            if p.get('status')!='verified':
                continue
            for item in p['signals']:
                records.append({'kind':'verified_inventory_signal',
                    'source':'inventory','account_id':scope.get('account_id'),
                    'account_external_id':scope.get('account_external_id'),
                    'dataset':scope.get('dataset'),'object_id':item['product_id'],
                    'period':item['period'],
                    'provenance':{'kind':'hub_verified_movement_ledger','table':EVENT_TABLE},
                    'data':item})
        output['records']=records
        return output
    wrapped._hub1_inventory_attached=True
    readers.READERS[capability]=wrapped