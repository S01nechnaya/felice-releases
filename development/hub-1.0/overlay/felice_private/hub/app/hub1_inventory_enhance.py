"""FELICE HUB 1.0 management report from the CRM's actual entity-30 records.

Ordinary recorded movements, warehouse names and catalog units are facts.
The report does not ask for independent verification labels or shadow tables.
Pagination is a viewing detail and must be displayed distinctly from data facts.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_CEILING
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import re

from hub1_entity30_reader import BALANCE_NUMBER_PATTERN

QUALITY_REASONS = {
    'quantity_unknown': 'неизвестное или некорректное количество',
    'unit_unknown': 'не установлена единица измерения',
    'movement_date_unknown': 'не установлена дата движения',
    'movement_kind_unknown': 'не распознан вид движения',
}


def _decimal(value):
    if value is None or isinstance(value,bool):return None
    try:out=Decimal(str(value).replace(',','.'))
    except (ValueError,TypeError,InvalidOperation):return None
    return out if out.is_finite() else None


def bind_purchase_input(request, question, *, con=None, owner_id=None):
    """Pin explicit input, or restore it from an unchanged owned case on continue.

    Never accept a lead time from classifier output, arbitrary payload fields,
    or a different SKU, warehouse or historical window.
    """
    request=dict(request)
    nested=request.get('scope')
    if isinstance(nested,dict):
        nested=dict(nested)
        nested.pop('purchase_lead_time_days',None)
        request['scope']=nested
    request.pop('purchase_lead_time_days',None)
    text=str(question or '')
    mentions=re.findall(r'(?i)срок[ \t]+поставки',text)
    if not mentions:
        return _restore_owned_purchase_input(request, text, con, owner_id)
    if len(mentions)!=1:return request
    suffix=r'[ \t]*:[ \t]*(-?[0-9]{1,9})[ \t]+(?:календарных[ \t]+)?(?:день|дня|дней)[ \t]*\.?[ \t]*$'
    exact=re.findall(r'(?im)^[ \t]*срок поставки товара ID[ \t]+([1-9][0-9]{0,18}),[ \t]*склад[ \t]+(ЮГ|Радуга)'+suffix,text)
    if len(exact)==1:
        pid,warehouse,days=exact[0]
        raw=dict(request,**(request.get('scope') or {})) if isinstance(request.get('scope'),dict) else request
        if not any(str(raw.get(k) or '').lower() in ('inventory','stock') for k in ('domain','skill','source','platform')):
            return request
        # The explicit line may pin an otherwise unselected SKU, but must
        # never override another SKU or a different/multiple warehouse scope.
        selected=raw.get('objects')
        if selected is None:
            for k in ('selected_object_ids','object_ids','item_ids','listing_ids','campaign_ids','product_ids','chat_ids'):
                if k in raw:
                    selected=raw[k];break
        if selected is None and isinstance(raw.get('selected_objects'),list):
            selected=[r.get('item_id') or r.get('object_id') for r in raw['selected_objects'] if isinstance(r,dict)]
        if selected and (not isinstance(selected,(list,tuple)) or {str(x) for x in selected}!={pid}):return request
        warehouse_scope=raw.get('warehouses') or raw.get('warehouse_code') or raw.get('warehouse')
        if isinstance(warehouse_scope,str):warehouse_scope=[warehouse_scope]
        aliases={'юг':'yug','south':'yug','радуга':'raduga'}
        want=aliases[warehouse.casefold()]
        if not isinstance(warehouse_scope,(list,tuple)) or {aliases.get(str(w).casefold(),str(w).casefold()) for w in warehouse_scope}!={want}:return request
        request['objects']=[pid]
        if isinstance(request.get('scope'),dict):request['scope']['objects']=[pid]
        request['purchase_lead_time_days']=int(days)
        return request
    matches=re.findall(r'(?im)^[ \t]*срок поставки'+suffix,text)
    if len(matches)==1:
        request['purchase_lead_time_days']=int(matches[0])
    return request


def _restore_owned_purchase_input(request, text, con, owner_id):
    # The same narrow continuation vocabulary as the existing inventory
    # checkpoint. A new task or a new explicit lead-time line cannot use it.
    if (con is None or type(owner_id) is not int or owner_id <= 0
            or request.get('management_followup') is not True
            or request.get('management_operation') == 'recheck'):
        return request
    from hub1_inventory_resume import _CONTINUE
    if not _CONTINUE.fullmatch(text):
        return request
    import agent_management
    import agent_management_cases as cases
    try:
        cid = int(request.get('case_id') or request.get('management_case_id') or 0)
    except (TypeError, ValueError):
        return request
    if cid <= 0:
        return request
    # Use the persisted owner-bound baseline, not original_task_text or a
    # client supplied scope. Normal authorization still runs in the host.
    case = cases.load_case(con, cid, owner_id)
    previous = dict((case.get('baseline') or {}).get('scope') or {})
    lead = previous.pop('purchase_lead_time_days', None)
    if previous.get('domain') != 'inventory' or type(lead) is not int:
        return request
    if agent_management.scope_for_request(request) != previous:
        return request
    request['purchase_lead_time_days'] = lead
    if isinstance(request.get('scope'), dict):
        request['scope']['purchase_lead_time_days'] = lead
    return request


def _native_records(records,scope):
    found=[];seen=set();pages=[]
    for r in records:
        if not isinstance(r,dict) or r.get('source')!='inventory':continue
        if r.get('account_id')!=scope.get('account_id') or r.get('dataset')!=scope.get('dataset'):continue
        if r.get('period') not in (scope.get('periods') or []):continue
        if r.get('kind')=='crm_entity30_page':
            if (r.get('provenance') or {}).get('table')=='app_entity_30' and isinstance(r.get('data'),dict):
                pages.append(dict(r['data'], period=r['period']))
            continue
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


def _period_coverage(scope,pages):
    """Each selected period must have its own native completion marker."""
    coverage=[]
    for period in scope.get('periods') or []:
        markers=[p for p in pages if p.get('period')==period]
        marker=markers[0] if len(markers)==1 else {}
        complete=(len(markers)==1 and marker.get('complete_read') is True
                  and marker.get('has_more') is False and marker.get('status')=='ok'
                  and not scope.get('entity30_after_id'))
        coverage.append({'period':period,'complete_read':complete,
            'has_more':any(p.get('has_more') is True for p in markers),
            'next_after_id':marker.get('next_after_id'),
            'reason':marker.get('reason') if len(markers)==1 else
                ('movement_period_marker_missing' if not markers else 'movement_period_marker_ambiguous')})
    return coverage


def native_movement_summary(records,scope):
    rows,pages=_native_records(records,scope)
    if not rows and not pages:return None
    coverage=_period_coverage(scope,pages)
    by_type={code:sum(str(d.get('physical_type_code'))==code for d,_ in rows)
             for code in ('4','5','6','7','145')}
    by_period=[]
    for entry in coverage:
        selected=[d for d,p in rows if p==entry['period']]
        by_period.append(dict(entry,movement_count_observed=len(selected),
            by_physical_type={code:sum(str(d.get('physical_type_code'))==code for d in selected)
                              for code in by_type},
            sale_issue_count=sum(d.get('demand_counted') is True for d in selected)))
    return {'source':'app_entity_30','movement_count_observed':len(rows),
            'movement_ids':[d['movement_id'] for d,_ in rows],
            'by_physical_type':by_type,'by_period':by_period,
            'sale_issue_count':sum(d.get('demand_counted') is True for d,_ in rows),
            'has_more':any(p['has_more'] for p in coverage),
            'next_after_id':next((p['next_after_id'] for p in coverage if p['has_more']),None),
            'complete_selected_period':bool(coverage and all(p['complete_read'] for p in coverage)),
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
        backtests=[]
        for horizon in (14,30):
            # Hold-out uses only days before the test window (28+ training days).
            if count<horizon+28:continue
            cutoff=last-timedelta(days=horizon-1)
            before=(cutoff-first).days
            training=sum((v for d,v in daily.items() if date.fromisoformat(d)<cutoff),Decimal(0))
            predicted=training/Decimal(before)*Decimal(horizon)
            actual=sum((v for d,v in daily.items() if date.fromisoformat(d)>=cutoff),Decimal(0))
            error=actual-predicted
            backtests.append({'days':horizon,'training_period':{'from':first.isoformat(),'to':(cutoff-timedelta(days=1)).isoformat()},
                'actual_period':{'from':cutoff.isoformat(),'to':last.isoformat()},
                'training_days':before,'predicted_quantity':str(predicted.quantize(Decimal('0.01'))),
                'actual_quantity':str(actual),'signed_error_actual_minus_forecast':str(error.quantize(Decimal('0.01'))),
                'absolute_error':str(abs(error).quantize(Decimal('0.01'))),
                'error_cause':'not_established','method':'historical_holdout_not_live_forecast'})
        return {'model':'daily_average_from_crm_entity30','days':count,
                'expected_14d':val(14),'expected_30d':val(30),
                'backtest':next((b for b in backtests if b['days']==14),None),'backtests':backtests}
    except (ValueError,TypeError,KeyError,InvalidOperation,ZeroDivisionError):return None


def _stock_demand_indicators(daily,period,stock,forecast):
    """Weekly XYZ and current stock coverage, not historical turnover.
    Zero-demand weeks count; an incomplete trailing week does not.
    """
    out={'xyz':None,'xyz_reason':'complete_valid_demand_required',
         'stock_coverage_days':None,'forecast_stock_gap_14d':None,
         'forecast_stock_gap_30d':None}
    if forecast is None:return out
    first=date.fromisoformat(period['from'])
    days=forecast['days']
    rate=sum(daily.values(),Decimal(0))/Decimal(days)
    stock=_decimal(stock)
    if stock is not None and stock>=0:
        if rate>0:
            out['stock_coverage_days']=str((stock/rate).quantize(Decimal('0.01')))
        for horizon in (14,30):
            # Gross gap against current balance, never a purchase quantity.
            out[f'forecast_stock_gap_{horizon}d']=str(
                max(Decimal(0),rate*Decimal(horizon)-stock).quantize(Decimal('0.01')))
    weeks=days//7
    if weeks<8:
        out['xyz_reason']='fewer_than_8_complete_weeks'
        return out
    weekly=[Decimal(0)]*weeks
    for day,qty in daily.items():
        w=(date.fromisoformat(day)-first).days//7
        if 0<=w<weeks:weekly[w]+=qty
    mean=sum(weekly,Decimal(0))/Decimal(weeks)
    if mean<=0:
        out['xyz_reason']='no_positive_weekly_demand'
        return out
    cv=(sum(((x-mean)**2 for x in weekly),Decimal(0))/Decimal(weeks)).sqrt()/mean
    out['xyz']={'class':'X' if cv<=Decimal('0.10') else ('Y' if cv<=Decimal('0.25') else 'Z'),
        'weekly_cv':str(cv.quantize(Decimal('0.0001'))),'complete_weeks':weeks,
        'excluded_tail_days':days%7,'method':'population_cv_weekly_issue_0.10_0.25'}
    out['xyz_reason']=None
    return out


def _stock_observations(signal, daily, rows):
    """Review candidates, not an approved maximum stock or a purchase rule.

    The current stock is today's catalog snapshot, not the closing balance of
    the historical training period. Only complete valid history supports a
    zero-demand claim or a statistical movement signal.
    """
    stock, critical = _decimal(signal.get('stock_quantity')), _decimal(signal.get('critical_stock'))
    forecast = signal.get('forecast')
    out = {'stock_status': 'unknown', 'no_customer_issue_with_stock': None,
           'remaining_after_30d': None, 'above_critical_after_30d': None,
           'excess_limit': None, 'demand_spikes': [], 'spike_days_evaluated': 0,
           'demand_history_reason': None,
           'method': 'current_stock_no_receipts_and_prior_28d_positive_day_median'}
    if stock is not None:
        out['stock_status'] = 'negative' if stock < 0 else ('zero' if stock == 0 else 'positive')
    if not forecast:
        out['demand_history_reason'] = 'complete_valid_28_day_history_required'
        return out
    total = _decimal(signal['sale_issue_units_observed'])
    if total is None or total < 0 or any(q < 0 for q in daily.values()):
        out['demand_history_reason'] = 'invalid_customer_issue'
        return out
    if stock is not None and stock >= 0:
        rate = total / Decimal(forecast['days'])
        remaining = max(stock - rate * 30, Decimal(0))
        out['remaining_after_30d'] = str(remaining.quantize(Decimal('0.01')))
        out['no_customer_issue_with_stock'] = bool(stock > 0 and total == 0)
        if critical is not None and critical >= 0:
            out['above_critical_after_30d'] = str(max(remaining - critical, Decimal(0)).quantize(Decimal('0.01')))
    first = date.fromisoformat(signal['period']['from'])
    # Compare each issue day only with the preceding 28 calendar days.
    # Require >=7 positive days and >3× their median; zero-issue days are
    # excluded from the median, not fabricated as movements.
    evidence = {}
    for row in rows:
        if row.get('demand_counted') is True and row.get('warehouse_from') == signal['warehouse']:
            evidence.setdefault(row.get('movement_date'), []).append(row['movement_id'])
    for day, qty in sorted(daily.items()):
        current = date.fromisoformat(day)
        if qty <= 0 or (current-first).days < 28:
            continue
        prior = sorted(daily.get((current-timedelta(days=i)).isoformat(), Decimal(0))
                       for i in range(1,29))
        prior = [q for q in prior if q > 0]
        if len(prior) < 7:
            continue
        out['spike_days_evaluated'] += 1
        n = len(prior)
        median = (prior[(n-1)//2] + prior[n//2]) / 2
        if qty > 3 * median:
            out['demand_spikes'].append({'day': day, 'quantity': str(qty),
                'prior_median': str(median), 'prior_positive_days': n,
                'prior_period': {'from': (current-timedelta(days=28)).isoformat(),
                                 'to': (current-timedelta(days=1)).isoformat()},
                'movement_ids': sorted(evidence.get(day, [])),
                'cause': 'not_established'})
    return out


def _receipt_price_change(prices):
    """Compare two last priced receipts, not an inferred supplier price."""
    if len(prices)<2:return None
    old,new=prices[-2:]
    a,b=_decimal(old['accounting_unit_price']),_decimal(new['accounting_unit_price'])
    if a is None or b is None or a<=0 or b<0:return None
    return {'previous':old,'latest':new,
        'change_percent':str(((b-a)/a*100).quantize(Decimal('0.01')))}


def _supplier_receipt_breakdown(rows,complete):
    """Observed physical receipts; one movement counted once, no monetary totals.
    A known counterparty does not establish a quantity when the unit is unresolved.
    """
    grouped={}
    for row in rows:
        supplier=row.get('supplier_id')
        reason=row.get('supplier_attribution_reason') or (None if supplier else 'invoice_attribution_unavailable')
        if reason:supplier=None
        key=(supplier,reason)
        g=grouped.setdefault(key,{'supplier_id':supplier,'supplier_name':row.get('supplier_name') if supplier else None,
            'reason':reason,'receipt_units_observed':Decimal(0),
            'source_movement_ids':[],'invoice_ids':set(),'unknown_quantity_or_unit_count':0,
            'known_quantity_count':0})
        g['source_movement_ids'].append(row['movement_id'])
        g['invoice_ids'].update(row.get('invoice_ids') or [])
        qty=_decimal(row.get('quantity'))
        if qty is None or row.get('unit_resolved') is not True:
            g['unknown_quantity_or_unit_count']+=1
        else:
            g['receipt_units_observed']+=qty
            g['known_quantity_count']+=1
    fully_attributed=bool(complete and all(g['supplier_id'] and not g['unknown_quantity_or_unit_count']
                                           for g in grouped.values()))
    out=[]
    for g in grouped.values():
        g['receipt_units_observed']=str(g['receipt_units_observed']) if g['known_quantity_count'] else None
        g['invoice_ids']=sorted(g['invoice_ids'])
        g['complete_supplier_breakdown']=fully_attributed
        out.append(g)
    return sorted(out,key=lambda g:(g['supplier_id'] is None,g['supplier_id'] or '',g['reason'] or ''))


def _historical_turnover(rows,period,warehouse,product_id,pages,complete,problems):
    """Customer issues divided by the mean daily closing CRM-formula balance.

    The opening is an independently read aggregate, not today's stock and
    not zero merely because no pre-period movements were returned in the UI.
    Do not add a type 6/7 journal event on top of its 4/5 stock effects.
    """
    out={'historical_turnover':None,'historical_turnover_reason':'movement_read_incomplete'}
    if not complete:return out
    if problems:
        out['historical_turnover_reason']='movement_quantity_unit_or_kind_invalid';return out
    facts=[f for p in pages if p.get('period')==period
           for f in (p.get('opening_balances') or []) if isinstance(f,dict)
           and f.get('product_id')==product_id and f.get('warehouse')==warehouse
           and f.get('as_of')==period['from']]
    if len(facts)!=1:
        out['historical_turnover_reason']='opening_balance_missing_or_ambiguous';return out
    fact=facts[0]
    opening=_decimal(fact.get('opening_quantity'))
    if fact.get('reason') or opening is None:
        out['historical_turnover_reason']=fact.get('reason') or 'opening_balance_missing_or_ambiguous';return out
    try:
        first=date.fromisoformat(period['from']);last=date.fromisoformat(period['to'])
        days=(last-first).days+1
        if not 1<=days<=366:raise ValueError('period')
        delta={};sales=Decimal(0)
        for row in rows:
            typ=str(row.get('physical_type_code'))
            if typ=='4' and row.get('native_to_id')==fact['warehouse_id']:sign=1
            elif typ=='5' and row.get('native_from_id')==fact['warehouse_id']:sign=-1
            else:continue
            raw=str(row.get('source_quantity') or '').strip()
            if not re.fullmatch(BALANCE_NUMBER_PATTERN,raw):raise ValueError('quantity')
            qty=Decimal(raw);day=date.fromisoformat(row['movement_date'])
            if not first<=day<=last:raise ValueError('date')
            delta[day]=delta.get(day,Decimal(0))+sign*qty
            if sign==-1 and row.get('demand_counted') is True:
                if qty<0:raise ValueError('negative customer issue')
                sales+=qty
        balance=opening;total=Decimal(0)
        if balance<0:
            out['historical_turnover_reason']='negative_historical_balance';return out
        for i in range(days):
            balance+=delta.get(first+timedelta(days=i),Decimal(0))
            if balance<0:
                out['historical_turnover_reason']='negative_historical_balance';return out
            total+=balance
        average=total/Decimal(days)
        if average<=0:
            out['historical_turnover_reason']='zero_average_historical_balance';return out
        formatted=lambda n,places:format(n.quantize(Decimal(places)),'f')
        out['historical_turnover']={'method':'crm_4_minus_5_daily_closing_customer_issues',
            'period':period,'days':days,'opening_quantity':format(opening,'f'),
            'closing_quantity':format(balance,'f'),
            'average_daily_closing_quantity':formatted(average,'0.01'),
            'customer_issue_quantity':format(sales,'f'),
            'turns':formatted(sales/average,'0.0001'),
            'days_per_turn':formatted(Decimal(days)*average/sales,'0.01') if sales>0 else None,
            'opening_source_movement_count':fact.get('source_movement_count'),
            'warehouse_id':fact['warehouse_id'],
            'source':'app_entity_30','read_only':True}
        out['historical_turnover_reason']=None
    except (ValueError,KeyError,TypeError,InvalidOperation,OverflowError):
        out['historical_turnover_reason']='movement_quantity_or_date_invalid_for_balance'
    return out


def native_product_warehouse_signals(records,scope,max_signals:int|None=None,*,daily_by_series=None):
    """All product×warehouse aggregates for the fetched page. No artificial top-five source truncation."""
    found,pages=_native_records(records,scope)
    coverage=_period_coverage(scope,pages)
    allowed={str(x).casefold() for x in scope.get('warehouses') or []}
    allowed|={'юг' for x in scope.get('warehouses') or [] if str(x).casefold()=='yug'}
    allowed|={'радуга' for x in scope.get('warehouses') or [] if str(x).casefold()=='raduga'}
    groups={}
    for row,period in found:
        pid=str(row.get('product_id') or '').strip()
        if not pid:continue
        src=row.get('warehouse_from');dest=row.get('warehouse_to')
        # Use the actual warehouse label and its native ID, keeping only selected sides.
        selected={label for label,wid in ((src,row.get('native_from_id')),(dest,row.get('native_to_id')))
                  if label and (str(label).casefold() in allowed or
                                (wid is not None and str(wid).casefold() in allowed))}
        for warehouse in sorted(selected):
            key=(pid,warehouse,period['from'],period['to'])
            g=groups.setdefault(key,{'product_id':pid,'product_name':row.get('product_name'),
                'article':row.get('article'),'unit':row.get('unit'),'warehouse':warehouse,
                'category_id':row.get('category_id'),'subcategory_id':row.get('subcategory_id'),
                'category_name':row.get('category_name'),'subcategory_name':row.get('subcategory_name'),
                'period':period,'records':0,'sale_issue_units_observed':Decimal(0),
                'transfer_in_units':Decimal(0),'transfer_out_units':Decimal(0),
                'receipt_units':Decimal(0),'return_units':Decimal(0),'revision_units':Decimal(0),
                'other_outflow_units':Decimal(0),'source_movement_ids':[],
                'supplier_receipt_prices':[],'receipt_supplier_rows':[],'issue_daily':{},'quality_problems':{},
                'balance_rows':[],
                'critical_stock':row.get('critical_stock'),
                'stock_quantity':(row.get('current_stock_by_warehouse') or {}).get(warehouse)})
            g['records']+=1
            g['balance_rows'].append(row)
            g['source_movement_ids'].append(row['movement_id'])
            if not g['article'] and row.get('article'):g['article']=row['article']
            if not g['unit'] and row.get('unit'):g['unit']=row['unit']
            if not g['product_name'] and row.get('product_name'):g['product_name']=row['product_name']
            qty=_decimal(row.get('quantity'));kind=row.get('movement_kind')
            problems=[]
            if qty is None:problems.append('quantity_unknown')
            if row.get('unit_resolved') is not True:problems.append('unit_unknown')
            if not row.get('movement_date'):problems.append('movement_date_unknown')
            if kind=='other_native_operation':problems.append('movement_kind_unknown')
            for problem in problems:
                g['quality_problems'].setdefault(problem,[]).append(row['movement_id'])
            if kind=='supplier_receipt' and dest==warehouse:
                g['receipt_supplier_rows'].append(row)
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
        complete=any(p['period']==g['period'] and p['complete_read'] for p in coverage)
        prices=sorted(g.pop('supplier_receipt_prices'),key=lambda x:(x.get('day') or '',x['movement_id']))
        g['supplier_receipts']=_supplier_receipt_breakdown(g.pop('receipt_supplier_rows'),complete)
        daily=g.pop('issue_daily')
        if daily_by_series is not None:
            daily_by_series[(g['product_id'],g['warehouse'],g['period']['from'],g['period']['to'])]=daily
        problems=g.pop('quality_problems')
        for k in ('sale_issue_units_observed','receipt_units','return_units','transfer_in_units',
                  'transfer_out_units','revision_units','other_outflow_units'):
            g[k]=str(g[k])
        g['recent_supplier_receipt_price']=prices[-1] if prices else None
        g['previous_supplier_receipt_price']=prices[-2] if len(prices)>1 else None
        # Reading all rows and knowing every quantity/unit are different facts.
        # A bad row blocks only its product and warehouse, never adjacent goods.
        g['read_complete']=complete
        g['data_quality']={'valid_for_forecast':not problems,
            'reasons':sorted(problems),
            'movement_ids_by_reason':{k:sorted(set(v)) for k,v in sorted(problems.items())}}
        g['forecast']=_forecast(daily,g['period']) if complete and not problems else None
        g.update(_stock_demand_indicators(daily,g['period'],g['stock_quantity'],g['forecast']))
        balance_rows = g.pop('balance_rows')
        g['stock_observations'] = _stock_observations(g, daily, balance_rows)
        g.update(_historical_turnover(balance_rows,g['period'],g['warehouse'],
                                     g['product_id'],pages,complete,problems))
        g['receipt_price_change']=_receipt_price_change(prices) if complete and not problems else None
        g['forecast_unavailable_reasons']=sorted(problems)
        if not complete:g['forecast_unavailable_reasons'].append('movement_read_incomplete')
        elif not problems and g['forecast'] is None:
            g['forecast_unavailable_reasons'].append('forecast_history_not_sufficient')
        g['page_only']=not complete
        g['purchase_quantity']=None
        g['can_execute']=False
        g['source']='app_entity_30'
        out.append(g)
    out.sort(key=lambda x:(x['product_name'] or '',x['product_id'],x['warehouse']))
    return out[:max_signals] if max_signals is not None else out


def _with_quantity_abc(signals,scope):
    """ABC by customer-issue quantity, not turnover or money.
    Rank only comparable warehouse/period/unit cohorts of the selected history.
    An unknown unit can affect any cohort; a bad row with a known unit blocks
    that unit's cohort. Equal quantities share a class (no arbitrary ID split).
    """
    cohorts={}; unknown_units=set()
    for s in signals:
        s['abc']=None
        s['abc_reason']='complete_valid_comparable_history_required'
        period=s['period']
        bucket=(s['warehouse'],period['from'],period['to'])
        if not s.get('unit') or 'unit_unknown' in s['data_quality']['reasons']:
            unknown_units.add(bucket)
            continue
        cohorts.setdefault((bucket,s['unit']),[]).append(s)
    for (bucket,unit),items in cohorts.items():
        values=[_decimal(s['sale_issue_units_observed']) for s in items]
        if (bucket in unknown_units or not all(s['read_complete'] and
                s['data_quality']['valid_for_forecast'] for s in items) or
                any(v is None or v<0 for v in values)):
            continue
        days=(date.fromisoformat(bucket[2])-date.fromisoformat(bucket[1])).days+1
        if days<28:
            for s in items:s['abc_reason']='fewer_than_28_days'
            continue
        total=sum(values,Decimal(0))
        if total<=0:
            for s in items:s['abc_reason']='no_positive_customer_issue'
            continue
        ordered=sorted(zip(values,items),key=lambda pair:-pair[0])
        cumulative=Decimal(0)
        # Threshold-crossing quantities remain in the class they enter;
        # equal quantities are classified together, even across a threshold.
        pos=0
        while pos<len(ordered):
            qty=ordered[pos][0]
            end=pos+1
            while end<len(ordered) and ordered[end][0]==qty:end+=1
            previous=cumulative
            cumulative+=qty*(end-pos)
            cls=('C' if qty==0 else 'A' if previous<total*Decimal('0.80')
                 else 'B' if previous<total*Decimal('0.95') else 'C')
            for _,s in ordered[pos:end]:
                s['abc']={'class':cls,'quantity_share_percent':str((qty/total*100).quantize(Decimal('0.01'))),
                    'cumulative_share_percent':str((cumulative/total*100).quantize(Decimal('0.01'))),
                    'cohort_customer_issue_quantity':str(total),'cohort_product_count':len(items),
                    'unit':unit,'history_days':days,'filtered_products':bool(scope.get('objects')),
                    'method':'customer_issue_quantity_80_95_ties_before_boundary'}
                s['abc_reason']=None
            pos=end
    return signals


def native_group_totals(signals,daily_by_series=None):
    """Separate group/subgroup, warehouse, period and unit; never mix units.
    Membership is from the observed movement history, not a catalog census.
    Missing membership or invalid rows make that warehouse/period/level partial.
    """
    fields=('sale_issue_units_observed','receipt_units','return_units',
        'transfer_in_units','transfer_out_units','revision_units','other_outflow_units')
    groups={}; incomplete=set()
    for s in signals:
        period=s['period']
        bucket=(s['warehouse'],period['from'],period['to'])
        valid=s['data_quality']['valid_for_forecast'] and bool(s['unit'])
        for level in ('category_id','subcategory_id'):
            category=s.get('category_id')
            identity=(category,s.get(level)) if level=='subcategory_id' else (category,)
            known=all(identity)
            if not valid or not known or not s['read_complete']:
                incomplete.add((bucket,level))
            if not known or not valid:continue
            key=(bucket,level,identity,s['unit'])
            g=groups.setdefault(key,{'warehouse':s['warehouse'],'period':period,'level':level,
                'category_id':category,'subcategory_id':s.get(level) if level=='subcategory_id' else None,
                'category_name':s.get('category_name'),
                'subcategory_name':s.get('subcategory_name') if level=='subcategory_id' else None,
                'unit':s['unit'],'product_ids':[],'movement_ids':set(),
                **{f:Decimal(0) for f in fields}})
            g['product_ids'].append(s['product_id'])
            g['movement_ids'].update(s['source_movement_ids'])
            for f in fields:g[f]+=_decimal(s[f])
    out=[]
    for (bucket,level,identity,unit),g in groups.items():
        for f in fields:g[f]=str(g[f])
        g['movement_ids']=sorted(g['movement_ids'])
        g['product_ids']=sorted(set(g['product_ids']))
        g['complete_observed_membership']=(bucket,level) not in incomplete
        # Aggregate unrounded daily customer issues, not rounded SKU forecasts.
        # Group membership refers to products observed in the selected movement
        # history, never a current stock snapshot or an assumed catalog census.
        g['forecast']=None
        g['forecast_reason']='group_history_incomplete_or_invalid'
        if g['complete_observed_membership']:
            daily={}
            series_keys=[(pid,*bucket) for pid in g['product_ids']]
            if daily_by_series is None or any(k not in daily_by_series for k in series_keys):
                g['forecast_reason']='group_daily_history_missing'
            else:
                for k in series_keys:
                    for day,qty in daily_by_series[k].items():
                        daily[day]=daily.get(day,Decimal(0))+qty
                if sum(daily.values(),Decimal(0))!=_decimal(g['sale_issue_units_observed']):
                    g['forecast_reason']='group_daily_history_inconsistent'
                elif any(qty<0 for qty in daily.values()):
                    g['forecast_reason']='group_negative_daily_demand'
                else:
                    g['forecast']=_forecast(daily,g['period'])
                    g['forecast_reason']=None if g['forecast'] else 'group_history_not_sufficient'
        out.append(g)
    return sorted(out,key=lambda g:(g['warehouse'],g['period']['from'],g['period']['to'],
        g['level'],g['category_id'] or '',g['subcategory_id'] or '',g['unit']))


def _native_orders_and_purchases(records,scope):
    """Use only documented, same-account entity 37/53 source records.

    Orders and purchase requests are current document facts, not historical
    movement events. Their quantities are never counted as completed stock.
    """
    orders,purchases,context_page=[],[],None
    for r in records:
        if not isinstance(r,dict) or r.get('source')!='inventory':continue
        if r.get('account_id')!=scope.get('account_id') or r.get('dataset')!=scope.get('dataset'):continue
        kind=r.get('kind')
        if kind not in ('crm_order_line','crm_purchase_line','crm_stock_context_page'):continue
        data=r.get('data')
        if not isinstance(data,dict):continue
        table=(r.get('provenance') or {}).get('table')
        if kind=='crm_order_line' and table=='app_entity_37' and data.get('source_table')=='app_entity_37':
            orders.append(data)
        elif kind=='crm_purchase_line' and table=='app_entity_53' and data.get('source_table')=='app_entity_53':
            purchases.append(data)
        elif kind=='crm_stock_context_page' and table=='app_entity_37+app_entity_53':
            context_page=data
    return orders,purchases,context_page


# Existing 52/1065 choices from the CRM schema dated 11.12.2026.
# A confirmed request is a plan, never proof that every ordered unit remains
# unreceived. The schema has no received quantity or exact 53→receipt link.
PURCHASE_STATES = {
    '160': ('draft','Черновик'),
    '161': ('sent','Отправлена поставщику'),
    '162': ('confirmed','Подтверждена'),
    '163': ('closed','Закрыта'),
    '164': ('canceled','Отменена'),
}


def _purchase_plan(rows, unit, complete):
    counts={state:0 for state,_ in PURCHASE_STATES.values()}
    totals={state:Decimal(0) for state in ('draft','sent','confirmed')}
    invalid=[];seen=set();details=[]
    for row in rows:
        line_id=row.get('line_id')
        if type(line_id) is not int or line_id<=0 or line_id in seen:
            invalid.append({'line_id':line_id,'reason':'purchase_line_identity_invalid'})
            continue
        seen.add(line_id)
        code=str(row.get('status_code') or '')
        state,name=PURCHASE_STATES.get(code,('unknown',None))
        label=row.get('status_name')
        if state=='unknown' or (label and label.strip().casefold()!=name.casefold()):
            invalid.append({'line_id':line_id,'reason':'purchase_status_unknown_or_conflicting'})
            state='unknown'
        else:
            counts[state]+=1
        detail={'line_id':line_id,'purchase_id':row.get('purchase_id'),'state':state,
            'status_code':code,'status_name':label or name,
            'ordered_quantity':row.get('ordered_quantity'),'canceled_quantity':row.get('canceled_quantity'),
            'ordered_unit':row.get('ordered_unit'),'net_planned_quantity':None,
            'expected_date':row.get('line_expected_receipt_date') or row.get('expected_receipt_date')}
        details.append(detail)
        if state not in totals:
            continue
        ordered,canceled=_decimal(row.get('ordered_quantity')),_decimal(row.get('canceled_quantity'))
        if ordered is None or canceled is None or ordered<0 or canceled<0 or canceled>ordered:
            invalid.append({'line_id':line_id,'reason':'purchase_quantity_unknown_or_invalid'})
            continue
        line_unit=row.get('ordered_unit')
        if not isinstance(unit,str) or not unit.strip() or not isinstance(line_unit,str) or line_unit.strip().casefold()!=unit.strip().casefold():
            invalid.append({'line_id':line_id,'reason':'purchase_unit_unknown_or_mismatch'})
            continue
        net=ordered-canceled
        detail['net_planned_quantity']=str(net)
        totals[state]+=net
    valid=bool(complete and not invalid)
    # No confirmed positive request is the only case here where the
    # outstanding confirmed amount can be proven zero. Never deduct a
    # planned receipt or a date from stock; partial receipt is not linked.
    confirmed_remaining='0' if valid and totals['confirmed']==0 else None
    return {'document_read_complete':bool(complete),'quantities_complete':valid,
        'state_counts':counts,'unit':unit,
        'planned_quantities_observed':{k:str(v) for k,v in totals.items()},
        'planned_quantities':{k:str(v) if valid else None for k,v in totals.items()},
        'confirmed_remaining_quantity':confirmed_remaining,
        'remaining_reason':None if confirmed_remaining is not None else
            ('purchase_documents_incomplete' if not complete else
             'purchase_data_invalid' if invalid else 'received_quantity_and_exact_receipt_link_missing'),
        'invalid_lines':invalid,'lines':details,'snapshot_not_period_total':True,
        'can_execute':False}


def _replenishment_scenario(signal, lead_days=None, as_of=None):
    """Conditional requirement against today's CRM stock, not an order.

    A positive draft requires explicit lead time and complete zero-open-plan
    context. 52/53 planned dates never establish the lead time of a new order.
    """
    plan=signal['purchase_plan']
    stock,critical=_decimal(signal.get('stock_quantity')),_decimal(signal.get('critical_stock'))
    forecast=signal.get('forecast')
    out={'method':'current_stock_plus_catalog_threshold_14_30',
         'required_to_keep_threshold_14d':None,'required_to_keep_threshold_30d':None,
         'days_until_below_threshold':None,'purchase_quantity':None,'order_date':None,
         'supplier_lead_time_days':lead_days,
         'reasons':(['supplier_lead_time_missing'] if type(lead_days) is not int else
                    ['supplier_lead_time_nonpositive'] if lead_days<1 else
                    ['supplier_lead_time_outside_horizon'] if lead_days>30 else []),
         'can_execute':False,'conditional_no_receipts':True}
    if not plan['quantities_complete']:
        out['reasons'].append('purchase_context_incomplete')
    elif any(_decimal(q)>0 for q in plan['planned_quantities'].values()):
        out['reasons'].append('open_purchase_plan_needs_reconciliation')
    if not forecast:
        out['reasons'].append('complete_valid_forecast_required')
    if stock is None or stock<0 or critical is None or critical<0:
        out['reasons'].append('stock_or_threshold_unknown_or_invalid')
    if not forecast or stock is None or stock<0 or critical is None or critical<0:
        return out
    # Use unrounded rate, not already rounded displayed 14/30 values.
    rate=_decimal(signal['sale_issue_units_observed'])/Decimal(forecast['days'])
    if rate<0:
        out['reasons'].append('negative_customer_demand')
        return out
    for horizon in (14,30):
        out[f'required_to_keep_threshold_{horizon}d']=str(
            max(critical+rate*Decimal(horizon)-stock,Decimal(0)).quantize(Decimal('0.01')))
    if stock<critical:
        out['days_until_below_threshold']=0
    elif rate>0:
        # First whole-day close strictly below the threshold.
        out['days_until_below_threshold']=int(((stock-critical)/rate).to_integral_value(rounding=ROUND_FLOOR))+1
    # Fixed 30-day planning horizon from the current snapshot.
    if out['reasons']:return out
    if not isinstance(as_of,date) or date.fromisoformat(signal['period']['to'])>=as_of:
        out['reasons'].append('purchase_snapshot_date_or_completed_history_required')
        return out
    gap=max(critical+rate*30-stock,Decimal(0))
    breach=out['days_until_below_threshold']
    if gap<=0 or breach is None or breach>30:
        out['reasons'].append('no_projected_30d_shortage')
        return out
    order_offset=max(0,breach-lead_days)
    arrival_offset=order_offset+lead_days
    step=Decimal('1') if str(signal.get('unit') or '').strip().casefold() in ('шт','шт.','компл','компл.') else Decimal('0.01')
    qty=gap.quantize(step,rounding=ROUND_CEILING)
    out.update(purchase_quantity=format(qty,'f'),
        order_date=(as_of+timedelta(days=order_offset)).isoformat(),
        expected_receipt_date=(as_of+timedelta(days=arrival_offset)).isoformat(),
        calculation_date=as_of.isoformat(),purchase_horizon_days=30,
        supplier_lead_time_source='explicit_user_input_not_supplier_confirmation',
        threshold_breach_before_receipt=breach<arrival_offset,
        purchase_quantity_rounding=format(step,'f'),
        purchase_method='current_stock_threshold_30d_zero_open_plans')
    return out


def _blocked_purchase_explanation(scenario):
    """Explain a refused explicit-input draft without inventing order facts."""
    lead=scenario.get('supplier_lead_time_days')
    if type(lead) is not int or scenario.get('purchase_quantity') is not None:
        return ''
    labels={
        'supplier_lead_time_nonpositive':'допустимый срок для расчёта начинается с 1 календарного дня',
        'supplier_lead_time_outside_horizon':'указанный срок превышает горизонт прогноза 30 дней; прогноз на более долгий срок не рассчитан',
        'purchase_context_incomplete':'закупочный контекст неполный или некорректный',
        'open_purchase_plan_needs_reconciliation':'есть положительные открытые планы; необходимо сверить ещё не полученное количество',
        'complete_valid_forecast_required':'нет полного корректного прогноза расхода',
        'stock_or_threshold_unknown_or_invalid':'остаток или критический порог неизвестен либо некорректен',
        'negative_customer_demand':'некорректный отрицательный расход',
        'purchase_snapshot_date_or_completed_history_required':'нет надёжной даты расчёта или история включает незавершённый день',
        'no_projected_30d_shortage':'на 30-дневном горизонте дефицит не прогнозируется',
    }
    details='; '.join(labels.get(code,code) for code in scenario.get('reasons',[]))
    return (f' Срок {lead} дней указан пользователем, поставщиком не подтверждён. '
            f'Проект количества и даты не рассчитан: {details}.')


def _purchase_snapshot_date(result,records,scope):
    # Rebuild from immutable execution time and native page timezone.
    if len(scope.get('periods') or [])!=1:return None
    _,pages=_native_records(records,scope)
    if len(pages)!=1 or not pages[0].get('timezone'):return None
    try:
        stamp=datetime.fromisoformat(str((result.get('execution') or {}).get('started_at')).replace('Z','+00:00'))
        if stamp.tzinfo is None:return None
        return stamp.astimezone(ZoneInfo(pages[0]['timezone'])).date()
    except (ValueError,TypeError,ZoneInfoNotFoundError,OverflowError):return None


def _with_crm_documents(signals,orders,purchases,context_page=None,*,idle=False,lead_days=None,as_of=None):
    by_key={}
    for kind,items in (('orders',orders),('purchases',purchases)):
        for row in items:
            warehouse=row.get('warehouse');product=str(row.get('product_id') or '').strip()
            if warehouse and product:
                by_key.setdefault((product,warehouse),{'orders':[],'purchases':[]})[kind].append(row)
    for s in signals:
        ctx=by_key.get((s['product_id'],s['warehouse'])) or {'orders':[],'purchases':[]}
        # Show actual document rows, not their purported effect on physical stock.
        # Keep full document rows only in the report's single context section.
        s['order_line_ids']=[o.get('line_id') for o in ctx['orders']]
        s['purchase_line_ids']=[p.get('line_id') for p in ctx['purchases']]
        s['purchase_document_ids']=sorted({str(p.get('purchase_id')) for p in ctx['purchases']
                                           if p.get('purchase_id') is not None})
        s['order_line_count_on_page']=len(ctx['orders'])
        s['purchase_line_count_on_page']=len(ctx['purchases'])
        # Legacy movement results have no product list in their marker.
        # Idle rows require the new explicit coverage, never infer zero
        # purchases for a product absent from the queried document scope.
        covered=context_page and context_page.get('purchase_product_ids')
        complete=bool(context_page and context_page.get('purchase_read_complete') is True
                      and ((not idle and covered is None) or s['product_id'] in (covered or [])))
        unit=s.get('unit') if (s.get('unit_resolved') is True if idle else
                              'unit_unknown' not in s['data_quality']['reasons']) else None
        s['purchase_plan']=_purchase_plan(ctx['purchases'],unit,complete)
        if idle:
            s['sale_issue_units_observed']='0'  # full dated period, no dated movements

        stock,critical=_decimal(s.get('stock_quantity')),_decimal(s.get('critical_stock'))
        if stock is not None and critical is not None and stock>=0 and critical>=0:
            shortage=max(critical-stock,Decimal(0))
            s['below_critical_stock']=bool(shortage>0)
            s['gap_to_critical_stock']=str(shortage)
        else:
            s['below_critical_stock']=None
            s['gap_to_critical_stock']=None
        s['replenishment_scenario']=_replenishment_scenario(s,lead_days,as_of)
        s['purchase_quantity']=s['replenishment_scenario']['purchase_quantity']
        s['read_only']=True
    return signals



def _idle_catalog_review(records, scope):
    """Project independent catalog evidence; no invented movement or forecast."""
    found,pages=_native_records(records,scope)
    coverage=_period_coverage(scope,pages)
    selected={str(x) for x in scope.get('objects') or []}
    report=[];markers=[]
    native_page_refs={}
    for period in scope.get('periods') or []:
        complete=any(p['period']==period and p['complete_read'] for p in coverage)
        if not complete:continue
        movement_pages=[p for p in pages if p['period']==period]
        if len(movement_pages)!=1:continue
        names=movement_pages[0].get('warehouse_names') or {}
        observed={(str(m.get('product_id')),str(wid)) for m,p in found if p==period
                  for wid in (m.get('native_from_id'),m.get('native_to_id')) if wid is not None}
        relevant=[r for r in records if isinstance(r,dict) and r.get('source')=='inventory'
                  and r.get('account_id')==scope.get('account_id') and r.get('dataset')==scope.get('dataset')
                  and r.get('period')==period]
        marker=[r for r in relevant if r.get('kind')=='crm_entity27_idle_page'
                and (r.get('provenance') or {}).get('table')=='app_entity_27']
        if len(marker)!=1:continue
        marker=marker[0];data=marker.get('data') or {}
        if data.get('movement_complete') is not True or data.get('warehouse_names')!=names:continue
        fields=data.get('stock_fields') or {}
        markers.append({'period':period,'status':data.get('status'),
                        'catalog_complete':data.get('catalog_complete') is True,
                        'rows_scanned':data.get('rows_scanned'),
                        'next_after_id':data.get('next_after_id'),'reason':data.get('reason'),
                        'missing_requested_products':data.get('missing_requested_products') or []})
        candidates={}
        for r in relevant:
            if r.get('kind')!='crm_entity27_stock_without_movement' or (r.get('provenance') or {}).get('table')!='app_entity_27':continue
            fact=r.get('data') or {}
            pid,wid=str(fact.get('product_id') or ''),str(fact.get('warehouse_id') or '')
            if (not pid.isdecimal() or not wid.isdecimal() or int(pid)<=0 or int(wid)<=0
                or str(r.get('object_id'))!=pid or (selected and pid not in selected)
                or fact.get('source_table')!='app_entity_27' or not names.get(wid)
                or fact.get('warehouse')!=names[wid] or fact.get('stock_field') not in ('field_718','field_965')
                or fields.get(wid)!=fact['stock_field'] or (pid,wid) in observed
                or fact.get('dated_movement_read_complete') is not True or fact.get('dated_movement_count')!=0
                or fact.get('current_snapshot_not_period_balance') is not True):continue
            candidates.setdefault((pid,wid),[]).append(r)
        motion_refs=[r.get('evidence_id') for r in relevant if r.get('kind')=='crm_entity30_page'
                     and (r.get('provenance') or {}).get('table')=='app_entity_30' and r.get('evidence_id')]
        for matches in candidates.values():
            if len(matches)!=1:continue
            r=matches[0];fact=r['data']
            stock,critical=_decimal(fact.get('stock_quantity')),_decimal(fact.get('critical_stock'))
            unit_ok=fact.get('unit_resolved') is True
            days=(date.fromisoformat(period['to'])-date.fromisoformat(period['from'])).days+1
            gap=max(critical-stock,Decimal(0)) if unit_ok and stock is not None and stock>=0 and critical is not None and critical>=0 else None
            candidate=('below_critical' if gap is not None and gap>0 else
                       'negative_stock' if unit_ok and stock is not None and stock<0 else
                       'positive_stock_without_dated_movement' if unit_ok and stock is not None and stock>0 and days>=28 else None)
            # Full dated journal plus an independently read positive opening
            # establishes the same CRM-formula stock for every day in this
            # period. Today's catalog stock alone never establishes this.
            historical=_historical_turnover([],period,fact['warehouse'],fact['product_id'],pages,complete,
                                            [] if unit_ok else ['unit_unknown'])
            turnover=historical['historical_turnover']
            forecast=_forecast({},period) if turnover is not None else None
            reason=(None if forecast is not None else
                    'forecast_history_not_sufficient' if turnover is not None else
                    'historic_stock_presence_not_established')
            report.append(dict(fact,period=period,period_days=days,
                gap_to_critical_stock=str(gap) if gap is not None else None,
                candidate=candidate,forecast=forecast,forecast_reason=reason,
                **historical,
                evidence_refs=[x for x in [r.get('evidence_id'),marker.get('evidence_id'),*motion_refs] if x]))
    return {'rows':report,'pages':markers,'read_only':True,'can_execute':False,
            'catalog_complete':bool(markers and len(markers)==len(scope.get('periods') or [])
                                    and all(m['catalog_complete'] for m in markers))}


def _idle_catalog_project(report,result,draft):
    rows=[r for r in report['rows'] if r['candidate'] and r['evidence_refs']]
    if not rows:return None
    rank={'below_critical':0,'negative_stock':1,'positive_stock_without_dated_movement':2}
    first=min(rows,key=lambda r:(rank[r['candidate']],r['product_id'],r['warehouse_id'],r['period']['from']))
    label=first.get('product_name') or first['product_id']
    action=(f'Проверить остаток без датированных движений: {label} — {first["warehouse"]}')
    reason=(f'Номенклатура CRM №{first["product_id"]}, текущий остаток {first["stock_quantity"]} '
            f'{first["unit"]}; за {first["period"]["from"]} — {first["period"]["to"]} датированных '
            'движений по этому складу не найдено при полном чтении периода. '
            'Количество и дата новой закупки не определены.')
    reason+=_blocked_purchase_explanation(first['replenishment_scenario'])
    if first.get('historical_turnover') is not None:
        t=first['historical_turnover']
        reason+=(f' По формуле CRM начальный и конечный остаток периода: '
                 f'{t["opening_quantity"]} / {t["closing_quantity"]} {first["unit"]}; '
                 'выдач клиентам не было. Проверить причину отсутствия расхода.')
    else:
        reason+=' Не доказано, что товар был в наличии весь период. Проверить историю остатка и документы.'
    if first['candidate']=='below_critical':
        reason+=f' Текущий остаток ниже критического порога на {first["gap_to_critical_stock"]} {first["unit"]}.'
    plan=first['purchase_plan']
    open_ids=sorted({str(row['purchase_id']) for row in plan['lines']
                     if row['state'] in ('draft','sent','confirmed','unknown') and row.get('purchase_id') is not None})
    if open_ids:
        reason+=' Сверить имеющиеся закупки №'+', '.join(open_ids)+': план не является фактом поступления.'
        if first['candidate']=='below_critical':
            action=f'Сверить имеющуюся закупку №{open_ids[0]}: {label} — {first["warehouse"]}'
    if not plan['quantities_complete']:
        reason+=' Закупочный контекст неполный или содержит некорректные данные.'
    elif plan['confirmed_remaining_quantity'] is None:
        reason+=' Неполученное количество неизвестно: нет количества фактического получения по строке закупки.'
    if first['candidate']=='negative_stock':
        reason+=' Текущий остаток отрицательный; необходима сверка.'
    expected='Проверенное объяснение остатка конкретного товара и склада, без изменения CRM.'
    criterion='Сверены карточка товара, текущий остаток и история; внешнее действие не выполнено.'
    step_ids=[s['id'] for s in (result.get('execution') or {}).get('steps',[])
              if s.get('capability')=='inventory.movements_saved' and s.get('finished_at') and s.get('id')]
    purchase_line_ids=set(first['purchase_line_ids'])
    scope=(result.get('execution') or {}).get('request_scope') or {}
    purchase_refs=[r['evidence_id'] for r in (result.get('evidence') or {}).get('records',[])
        if isinstance(r,dict) and r.get('kind')=='crm_purchase_line' and r.get('source')=='inventory'
        and r.get('account_id')==scope.get('account_id') and r.get('dataset')==scope.get('dataset')
        and (r.get('provenance') or {}).get('table')=='app_entity_53'
        and str((r.get('data') or {}).get('product_id'))==first['product_id']
        and (r.get('data') or {}).get('warehouse')==first['warehouse']
        and (r.get('data') or {}).get('line_id') in purchase_line_ids
        and r.get('evidence_id')]
    refs=list(dict.fromkeys(first['evidence_refs']+purchase_refs))[:12]
    code='hub1_crm27_idle_stock_review'
    project=(draft(code,action,reason,expected,criterion,refs,step_ids) if draft is not None else
        {'code':code,'action':action,'reason':reason,'expected_result':expected,'completion_criteria':criterion,
         'evidence_refs':refs,'basis_step_ids':step_ids,'mode':'draft_only','execution_state':'not_executed',
         'external_writes_enabled':False,'requires_confirmation_for_external_actions':True})
    project.update(priority=1,status='draft',rationale=reason,hub1_proposal={
        'schema':'felice.hub.stock_advisory.v2','source':'inventory','object_id':first['product_id'],
        'warehouse':first['warehouse'],'unit':first['unit'],'source_movement_ids':[],
        'catalog_idle_evidence':{k:first[k] for k in ('product_id','warehouse_id','warehouse','stock_field',
            'period','dated_movement_count','dated_movement_read_complete','current_snapshot_not_period_balance')},
        'stock_quantity':first['stock_quantity'],'critical_stock':first['critical_stock'],
        'gap_to_critical_stock':first['gap_to_critical_stock'],'forecast':first['forecast'],
        'purchase_document_ids':first['purchase_document_ids'],'purchase_line_ids':first['purchase_line_ids'],
        'purchase_plan':plan,'replenishment_scenario':first['replenishment_scenario'],
        'purchase_quantity':None,'approval_status':'not_requested','execution_status':'not_started','can_execute':False})
    return project

def enhance_inventory(built:dict,result:dict,draft=None)->dict:
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain')!='inventory' or scope.get('source')!='inventory':return built
    records=(result.get('evidence') or {}).get('records') or []
    if not isinstance(records,list):return built
    summary=native_movement_summary(records,scope)
    if not summary:return built
    orders,purchases,context_page=_native_orders_and_purchases(records,scope)
    daily_by_series={}
    lead=scope.get('purchase_lead_time_days')
    if (type(lead) is not int or not -999999999<=lead<=999999999 or len(scope.get('objects') or [])!=1
        or len(scope.get('warehouses') or [])!=1 or len(scope.get('periods') or [])!=1 or scope.get('entity30_after_id')):
        lead=None
    snapshot=_purchase_snapshot_date(result,records,scope) if lead is not None else None
    signals=_with_crm_documents(native_product_warehouse_signals(records,scope,daily_by_series=daily_by_series),orders,purchases,context_page,
                                lead_days=lead,as_of=snapshot)
    _with_quantity_abc(signals,scope)
    working=dict(built)
    working['hub1_native_entity30_summary']=summary
    working['hub1_native_product_warehouse_signals']=signals
    working['hub1_native_group_totals']=native_group_totals(signals,daily_by_series)
    idle=_idle_catalog_review(records,scope)
    _with_crm_documents(idle['rows'],orders,purchases,context_page,idle=True,lead_days=lead,as_of=snapshot)
    working['hub1_native_idle_catalog']=idle
    quality_limits=[]
    for signal in signals:
        quality=signal['data_quality']
        if quality['valid_for_forecast']:continue
        reasons=[]
        for code in quality['reasons']:
            ids=quality['movement_ids_by_reason'][code]
            shown=', '.join(str(x) for x in ids[:8])
            if len(ids)>8:shown+=f' и ещё {len(ids)-8}'
            reasons.append(f'{QUALITY_REASONS[code]} (движения №{shown})')
        label=signal.get('article') or signal.get('product_name') or signal['product_id']
        quality_limits.append(f'Товар {label}, склад {signal["warehouse"]}: прогноз не рассчитан — '+
                              '; '.join(reasons)+'.')
    if quality_limits:
        # Every affected series retains its exact reasons above; keep the answer
        # compact while making a data-quality failure visible before old limits.
        explanation=' '.join(quality_limits[:5])
        if len(quality_limits)>5:
            explanation+=f' Ещё сочетаний товар/склад с ограничением: {len(quality_limits)-5}.'
        working['limitations']=[explanation]+list(working.get('limitations') or [])
    working['hub1_native_order_purchase_context']={
        'source_tables':['app_entity_37','app_entity_52','app_entity_53'],
        'order_lines_on_page':len(orders),'purchase_lines_on_page':len(purchases),
        'orders':orders,'purchases':purchases,
        'page_status':context_page.get('status') if context_page else 'not_available',
        'purchase_read_complete':bool(context_page and context_page.get('purchase_read_complete') is True),
        'page_limited':bool(context_page and (context_page.get('order_lines_more') or
                                             context_page.get('purchase_lines_more'))),
        'read_only':True,
    }
    working['hub1_native_history_pages']=[{
        'period':page.get('period'),'has_more':bool(page.get('has_more')),
        'next_after_id':page.get('next_after_id'),'complete_read':bool(page.get('complete_read')),
        'warehouse_filter':list(scope.get('warehouses') or []),
        'product_filter':list(scope.get('objects') or []),
        'read_only':True,
    } for page in [r.get('data') or {} for r in records if isinstance(r,dict) and
       r.get('kind')=='crm_entity30_page' and r.get('source')=='inventory' and
       r.get('account_id')==scope.get('account_id') and
       r.get('dataset')==scope.get('dataset')]]
    t=summary['by_physical_type']
    lead=(f'Склад — движения CRM: {summary["movement_count_observed"]}; '
          f'приход {t["4"]}, расход {t["5"]}, перемещения {t["6"]}, '
          f'ревизия {t["7"]}.')
    if len(summary['by_period'])>1:
        lead='Склад — движения CRM по периодам: '+ '; '.join(
            f"{p['period']['from']} — {p['period']['to']}: {p['movement_count_observed']}"
            +(' (прочитано полностью)' if p['complete_read'] else ' (полученная часть)')
            for p in summary['by_period'])+'.'
    if not summary['complete_selected_period']:
        lead+=' История прочитана не полностью; число относится только к полученным строкам, не к полному периоду.'
    elif not summary['movement_count_observed']:
        lead+=' За выбранный период движений нет.'
    if summary['has_more']:
        lead+=' Есть продолжение чтения движений.'
    if orders or purchases:
        lead+=f' Документы текущей выборки: строки заказов {len(orders)}, позиции закупок {len(purchases)}.'
    if idle['pages']:
        lead+=f' Остатки номенклатуры без датированных движений: {len(idle["rows"])} сочетаний товар/склад/период.'
        if not idle['catalog_complete']:lead+=' Отдельное чтение номенклатуры неполное.'
    working['headline']=lead
    if signals:
        # Prefer actual catalog critical-stock alerts; otherwise reported sales.
        first=next((x for x in signals if x['below_critical_stock'] is True),None)
        if first is None:
            first=next((x for x in signals if (_decimal(x['replenishment_scenario']['required_to_keep_threshold_14d']) or Decimal(0))>0),None)
        if first is None:
            first=next((x for x in signals if x['stock_observations']['no_customer_issue_with_stock'] is True),None)
        if first is None:
            first=next((x for x in signals if x['stock_observations']['demand_spikes']),None)
        if first is None:
            first=next((x for x in signals if _decimal(x['sale_issue_units_observed']) and
                        _decimal(x['sale_issue_units_observed'])>0),signals[0])
        stock_gap=first.get('gap_to_critical_stock')
        observed_purchases=first.get('purchase_line_count_on_page',0)
        item_name=first.get('product_name') or first['product_id']
        plan=first['purchase_plan']
        open_ids=sorted({str(row['purchase_id']) for row in plan['lines']
                         if row['state'] in ('sent','confirmed','unknown') and row.get('purchase_id') is not None})
        scenario=first['replenishment_scenario']
        forecast_risk=(_decimal(scenario['required_to_keep_threshold_14d']) or Decimal(0))>0
        if first.get('below_critical_stock') is True and open_ids:
            action=(f'Сверить имеющуюся закупку №{open_ids[0]}: '
                    f'{item_name} — {first["warehouse"]} '
                    f'(остаток ниже порога на {stock_gap} {first.get("unit") or "ед."})')
        elif first.get('below_critical_stock') is True:
            action=(f'Рассмотреть пополнение: {item_name} — {first["warehouse"]} '
                    f'(остаток ниже порога на {stock_gap} {first.get("unit") or "ед."})')
        elif forecast_risk:
            action=(f'{"Сверить имеющуюся закупку №"+open_ids[0] if open_ids else "Подготовить пополнение"}: '
                    f'{item_name} — {first["warehouse"]} (риск снижения ниже порога за 14 дней)')
        elif first['stock_observations']['no_customer_issue_with_stock'] is True:
            action=f'Проверить запас без выдач клиентам: {item_name} — {first["warehouse"]}'
        elif first['stock_observations']['demand_spikes']:
            action=f'Проверить всплеск расхода: {item_name} — {first["warehouse"]}'
        else:
            action=f'Проверить спрос и остатки: {item_name} — {first["warehouse"]}'
        reason=('Движения, остатки и критический порог — из CRM; '
                f'в текущей выборке закупочных позиций: {observed_purchases}. '
                'Согласованное количество новой закупки не рассчитывалось.')
        if scenario['required_to_keep_threshold_14d'] is not None:
            reason+=(f' При отсутствии новых поступлений для сохранения критического остатка '
                     f'требуется дополнительно {scenario["required_to_keep_threshold_14d"]} / '
                     f'{scenario["required_to_keep_threshold_30d"]} {first.get("unit")} за 14 / 30 дней. '
                     'Это условная потребность, не объём заказа.'+
                     (' Срок новой поставки неизвестен.' if scenario['supplier_lead_time_days'] is None else ''))
        if scenario['purchase_quantity'] is not None:
            action=f'Подготовить проект закупки: {item_name} — {first["warehouse"]}, {scenario["purchase_quantity"]} {first.get("unit") or "ед."}'
            reason=(f'Проект на 30 дней от {scenario["calculation_date"]}: '
                    f'{scenario["purchase_quantity"]} {first.get("unit") or "ед."}, дата заказа {scenario["order_date"]}, '
                    f'расчётная дата поступления {scenario["expected_receipt_date"]}. '
                    f'Срок {scenario["supplier_lead_time_days"]} календарных дней указан пользователем, поставщиком не подтверждён. '
                    'По полному чтению нет положительных открытых планов; расчёт по историческому среднему, текущему остатку и критическому порогу. '
                    'Цена, минимальная партия и фактический срок поставщика требуют ручной проверки. Закупка не создана.')
            if scenario['threshold_breach_before_receipt']:
                reason+=' Прогнозируется снижение ниже порога до расчётного поступления: проверить срочную альтернативу.'
        elif scenario['supplier_lead_time_days'] is not None:
            reason+=_blocked_purchase_explanation(scenario)
        if plan['quantities_complete']:
            reason+=f' Подтверждено по заявкам (заказано минус отменено): {plan["planned_quantities"]["confirmed"]} {first.get("unit") or "ед."}. Это план, не факт остатка поставки.'
        if plan['remaining_reason']=='received_quantity_and_exact_receipt_link_missing':
            reason+=' Неполученное количество неизвестно: нет количества фактического получения по строке закупки.'
        elif not plan['quantities_complete']:
            reason+=' Закупочный контекст неполный или содержит некорректные данные.'
        observations=first['stock_observations']
        if observations['no_customer_issue_with_stock'] is True:
            reason+=(f' За полные {first["forecast"]["days"]} дней выдач клиентам не было; '
                     f'текущий запас {first["stock_quantity"]} {first.get("unit")}. '
                     'Это кандидат на проверку избытка, не решение о скидке или списании.')
        if observations['demand_spikes']:
            spike=observations['demand_spikes'][-1]
            reason+=(f' Всплеск {spike["day"]}: расход {spike["quantity"]}, '
                     f'медиана положительных дней предыдущих 28 дней {spike["prior_median"]}; '
                     'причина не установлена.')
        expected='Проверенное решение по выбранному товару и складу с учётом имеющихся документов и ограничений данных.'
        criterion='Товар, склад, исходные движения и остатки указаны; неизвестное количество не заменено нулём; закупка не создана.'
        movement_ids=set(first['source_movement_ids'])
        evidence_refs=[r['evidence_id'] for r in records if isinstance(r,dict)
            and r.get('kind')=='crm_entity30_movement' and r.get('source')=='inventory'
            and r.get('account_id')==scope.get('account_id') and r.get('dataset')==scope.get('dataset')
            and (r.get('data') or {}).get('movement_id') in movement_ids and r.get('evidence_id')]
        step_ids=[s['id'] for s in (result.get('execution') or {}).get('steps',[])
            if s.get('capability')=='inventory.movements_saved' and s.get('finished_at') and s.get('id')]
        if draft is not None:
            project=draft('hub1_crm30_stock_review',action,reason,expected,criterion,evidence_refs,step_ids)
        else:
            project={'code':'hub1_crm30_stock_review','action':action,'reason':reason,
                'expected_result':expected,'completion_criteria':criterion,
                'evidence_refs':list(dict.fromkeys(evidence_refs))[:12],
                'basis_step_ids':list(dict.fromkeys(step_ids)),
                'mode':'draft_only','execution_state':'not_executed','external_writes_enabled':False,
                'requires_confirmation_for_external_actions':True}
        project.update({'priority':1,'status':'draft','rationale':reason,
               'hub1_proposal':{'schema':'felice.hub.stock_advisory.v2',
                    'source':'inventory','object_id':first['product_id'],
                    'warehouse':first['warehouse'],'unit':first.get('unit'),
                    'source_movement_ids':first['source_movement_ids'],
                    'forecast':first['forecast'],'stock_quantity':first.get('stock_quantity'),
                    'critical_stock':first.get('critical_stock'),
                    'gap_to_critical_stock':first.get('gap_to_critical_stock'),
                    'order_line_ids':list(first.get('order_line_ids') or []),
                    'purchase_line_ids':list(first.get('purchase_line_ids') or []),
                    'purchase_document_ids':list(first.get('purchase_document_ids') or []),
                    'purchase_plan':plan,
                    'replenishment_scenario':scenario,
                    'stock_observations':observations,
                    'purchase_quantity':scenario['purchase_quantity'],'approval_status':'not_requested',
                    'execution_status':'not_started','can_execute':False}})
        previous=[dict(x) for x in (working.get('priorities') or [])
                  if isinstance(x,dict) and isinstance(x.get('hub1_proposal'),dict)
                  and x['hub1_proposal'].get('object_id')]
        working['priorities']=[project]+previous[:2]
        for i,p in enumerate(working['priorities'],1):p['priority']=i
    idle_project=_idle_catalog_project(idle,result,draft)
    if idle_project is not None:
        previous=[dict(x) for x in (working.get('priorities') or [])
                  if isinstance(x,dict) and isinstance(x.get('hub1_proposal'),dict)
                  and x['hub1_proposal'].get('object_id')]
        # Preserve the already grounded movement project and add an independent
        # catalogue check. Cross-review ranks its weaker historical evidence.
        working['priorities']=(previous[:2]+[idle_project]) if previous else [idle_project]
        for i,p in enumerate(working['priorities'],1):p['priority']=i
    working['read_only']=True
    working['external_writes_performed']=False
    working['causal_effect_established']=False
    return working
