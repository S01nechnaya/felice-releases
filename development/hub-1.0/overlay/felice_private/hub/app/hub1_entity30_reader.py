"""FELICE HUB 1.0: direct, read-only view of existing Rukovoditel stock entities.

Uses the CRM's own 27 (goods), 29 (warehouses), 30 (movements),
31 (documents), and relationship tables. No synthetic stock ledger, manually
entered warehouse-ID map, 'primary_verified' flag, or new stock storage.
Existing HUB read-session permissions remain authoritative. This file is
code-only development, not an installed release or a writer.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo
import re

SCHEMA = 'felice.hub.crm_native_movements.v2'
MOVEMENTS = 'app_entity_30'
WAREHOUSES = 'app_entity_29'
PRODUCTS = 'app_entity_27'
OPTIONS = 'app_global_lists_choices'
REQUIRED_MOVEMENT_FIELDS = frozenset({
    'id','field_264','field_265','field_266','field_267','field_270',
    'field_271','field_277','field_906'})
EARLIEST = '2026-09-01'
# Existing CRM configuration (CFG_APP_TIMEZONE), from the known CRM schema.
DEFAULT_TZ = 'Asia/Yekaterinburg'
MAX_PER_PAGE = 250
MAX_PAGES = 80  # Existing ReadSession hard ceiling on query count; not a UI limit.
RAW_FIELDS = ('id','field_264','field_265','field_266','field_267','field_270',
              'field_271','field_277','field_906','field_711')
PREFIX_CHECK_BATCH = 1000
MOVEMENT_NAMES = {'4':'Поступление','5':'Списание','6':'Перемещение',
                  '7':'Ревизия','145':'Резервирование'}
OPERATION_NAMES = {'150':'Продажа','153':'Поступление от поставщика',
                   '156':'Расформирование','397':'Возврат клиента'}
RELATIONSHIPS = {
    'invoice_ids': ('app_related_items_30_31','entity_30_items_id','entity_31_items_id'),
    'order_ids': ('app_related_items_30_36','entity_30_items_id','entity_36_items_id'),
    'order_line_ids': ('app_related_items_30_37','entity_30_items_id','entity_37_items_id'),
}


def _decimal(value:Any) -> Decimal | None:
    if value is None or isinstance(value,bool):return None
    try:out=Decimal(str(value).strip().replace(',','.'))
    except (InvalidOperation,TypeError,ValueError):return None
    return out if out.is_finite() else None


def _str(value:Any) -> str:
    return '' if value is None else str(value).strip()


def _periods(scope:dict) -> list[tuple[str,str]]:
    periods=scope.get('periods')
    if not isinstance(periods,list) or not 1<=len(periods)<=2:raise ValueError('periods')
    result=[]
    for p in periods:
        if not isinstance(p,dict):raise ValueError('period')
        a,b=p.get('from'),p.get('to')
        if not isinstance(a,str) or not isinstance(b,str):raise ValueError('date')
        start,end=date.fromisoformat(a),date.fromisoformat(b)
        if (start.isoformat()!=a or end.isoformat()!=b or a<EARLIEST
            or end<start or (end-start).days>365):raise ValueError('range')
        result.append((a,b))
    return result


def _scope(scope:dict):
    if (not isinstance(scope,dict) or scope.get('domain')!='inventory' or
        scope.get('source')!='inventory' or scope.get('dataset') not in ('crm_hardware_materials','catalog','inventory')):
        raise ValueError('scope')
    periods=_periods(scope)
    selected=scope.get('warehouses')
    if (not isinstance(selected,list) or not 1<=len(selected)<=50 or
        any(not isinstance(w,(str,int)) or isinstance(w,bool) or not _str(w) or
            len(_str(w))>100 for w in selected)):
        raise ValueError('warehouses')
    products=scope.get('objects') or []
    if (not isinstance(products,list) or len(products)>100 or any(not isinstance(x,(int,str))
        or isinstance(x,bool) or not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}',_str(x))
        for x in products)):
        raise ValueError('objects')
    after=scope.get('entity30_after_id',0)
    if type(after) is not int or after<0 or (after and len(periods)>1):
        raise ValueError('cursor')
    return periods,selected,[str(x) for x in products],after


def _status(status:str,reason:str,period=None,**extra):
    response={'schema':SCHEMA,'source':'app_entity_30','status':status,'reason':reason,
              'read_only':True,'can_execute':False,'external_writes_performed':False,
              'movements':[],'movement_count':0,'customer_issue_quantity':None,
              'complete_read':False,'has_more':False,'next_after_id':None}
    if period:response['period']={'from':period[0],'to':period[1]}
    response.update(extra)
    return response


def _key(name:str)->str:
    # These are labels/short IDs already used in the HUB UI, never hardcoded PKs.
    val=_str(name).casefold()
    return {'yug':'юг','raduga':'радуга','юг':'юг','радуга':'радуга'}.get(val,val)


def _source_tz(session) -> ZoneInfo:
    try:
        if {'configuration_name','configuration_value'}<=session.columns('app_configuration'):
            rows,_=session.query('SELECT configuration_value FROM app_configuration '
                'WHERE configuration_name=%s',['CFG_APP_TIMEZONE'],limit=2,
                label='crm_native_timezone')
            if len(rows)==1 and rows[0].get('configuration_value'):
                return ZoneInfo(str(rows[0]['configuration_value']))
    except Exception:
        pass
    return ZoneInfo(DEFAULT_TZ)


def _resolve_warehouses(session,selected:list) -> tuple[dict[str,str],list[str]]:
    # 30/270 and 30/271 are foreign-key IDs to entity 29; 29/256 is the label.
    if not {'id','field_256'}<=session.columns(WAREHOUSES):
        raise RuntimeError('entity29_warehouse_fields_missing')
    rows,cut=session.query('SELECT id,field_256 FROM `app_entity_29` ORDER BY id',
        limit=201,label='crm_native_warehouse_names')
    if cut:raise RuntimeError('entity29_warehouse_page_limit')
    known={_str(r.get('id')):_str(r.get('field_256')) for r in rows if _str(r.get('id'))}
    desired={_key(v) for v in selected}
    # Resolve each requested warehouse, not merely any member of the set.
    # Otherwise one missing warehouse silently certifies a partial scope as complete.
    picked=set()
    for wanted in desired:
        matches=[wid for wid,name in known.items() if _key(wid)==wanted or _key(name)==wanted]
        if len(matches)!=1:
            raise RuntimeError('requested_warehouse_absent_or_ambiguous_in_entity29')
        picked.add(matches[0])
    picked=sorted(picked)
    if len(picked)>50:raise RuntimeError('too_many_warehouses')
    return known,picked


def _day(instant:Any,tz:ZoneInfo) -> str|None:
    # 30/277 is BIGINT (fieldtype_input_date_extra) = Unix timestamp in CRM.
    try:
        if isinstance(instant,bool):return None
        value=int(str(instant).strip())
        return datetime.fromtimestamp(value,tz=timezone.utc).astimezone(tz).date().isoformat()
    except (ValueError,TypeError,OverflowError,OSError):
        return None


def _bounds(period,zone):
    a,b=period
    lower=int(datetime.combine(date.fromisoformat(a),time.min,tzinfo=zone).timestamp())
    upper=int(datetime.combine(date.fromisoformat(b)+timedelta(days=1),time.min,tzinfo=zone).timestamp())
    return lower,upper


def _operation(physical,meaning):
    if physical=='4':
        return ('customer_return' if meaning=='397' else
                'supplier_receipt' if meaning=='153' else
                'transformation_in' if meaning=='156' else 'other_receipt')
    if physical=='5':
        return ('issue_to_customer' if meaning=='150' else
                'transformation_out' if meaning=='156' else 'other_outflow')
    if physical=='6':return 'transfer'
    if physical=='7':return 'revision'
    if physical=='145':return 'reservation'
    return 'other_native_operation'


def _read_choice_names(session,ids:list[str],list_id:int)->dict[str,str]:
    if not ids:return {}
    try:
        if not {'id','lists_id','name'}<=session.columns(OPTIONS):return {}
        ids=sorted(set(ids));marks=','.join(['%s']*len(ids))
        rows,cut=session.query('SELECT id,name FROM `app_global_lists_choices` '
            'WHERE lists_id=%s AND id IN ('+marks+') ORDER BY id',
            [list_id]+ids,limit=len(ids)+1,label='crm_native_dropdown_names')
        if cut:return {}
        return {_str(r.get('id')):_str(r.get('name')) for r in rows}
    except Exception:
        return {}


def _product_details(session,movements,warnings):
    # Batch by distinct products, not number of movement rows.
    groups={}
    for movement in movements:
        pid=_str(movement.get('product_id'))
        if pid:groups.setdefault(pid,[]).append(movement)
    ids=sorted(groups)
    for offset in range(0,len(ids),200):
        batch=ids[offset:offset+200]
        _product_details_batch(session,[m for pid in batch for m in groups[pid]],batch,warnings)


def _product_details_batch(session,movements,ids,warnings):
    try:
        cols=session.columns(PRODUCTS)
        if not {'id','field_235','field_236','field_246'}<=cols:return
        fields=['id','field_235','field_236','field_246']
        fields += [x for x in ('field_399','field_248','field_718','field_965','field_233','field_237') if x in cols]
        marks=','.join(['%s']*len(ids))
        rows,cut=session.query('SELECT '+','.join(fields)+' FROM `app_entity_27` '
            'WHERE id IN ('+marks+') ORDER BY id',ids,limit=len(ids)+1,
            label='crm_native_product_lookup')
        if cut:warnings.add('product_lookup_page_limit');return
        products={_str(r['id']):r for r in rows}
        units=_read_choice_names(session,[_str(r.get('field_246')) for r in rows if r.get('field_246')],12)
        for m in movements:
            r=products.get(_str(m['product_id']))
            if not r:continue
            m['product_name']=_str(r.get('field_235')) or None
            m['article']=m['article'] or _str(r.get('field_236')) or None
            code=_str(r.get('field_246'))
            label=units.get(code) or _str(r.get('field_399'))
            # Keep an unresolved native code visible, but do not treat that ID
            # as a known unit for a quantitative forecast.
            m['unit']=label or code or None
            m['unit_resolved']=bool(label and not label.isdecimal())
            if not m['unit_resolved']:warnings.add('source_unit_unresolved')
            m['critical_stock']=_str(r.get('field_248')) or None
            m['category_id']=_str(r.get('field_233')) or None
            m['subcategory_id']=_str(r.get('field_237')) or None
            m['current_stock_by_warehouse']={
                'ЮГ':_str(r.get('field_718')) or None,
                'Радуга':_str(r.get('field_965')) or None,
            }
    except Exception:
        warnings.add('product_lookup_not_available')


def _related(session,movements,warnings):
    ids=sorted({m['movement_id'] for m in movements})
    if not ids:return
    lookup={m['movement_id']:m for m in movements}
    for key,(table,movement_col,related_col) in RELATIONSHIPS.items():
        try:
            if not {movement_col,related_col}<=session.columns(table):continue
            for offset in range(0,len(ids),200):
                part=ids[offset:offset+200];marks=','.join(['%s']*len(part))
                rows,cut=session.query('SELECT '+movement_col+','+related_col+' FROM `'+table+'` '
                    'WHERE '+movement_col+' IN ('+marks+') ORDER BY '+movement_col+','+related_col,
                    part,limit=1200,label='crm_native_related_'+key)
                if cut:
                    warnings.add(key+'_more_links_available');continue
                if key=='invoice_ids':
                    for mid in part:lookup[mid]['invoice_links_complete']=True
                for r in rows:
                    try:m=lookup[int(r.get(movement_col))]
                    except (TypeError,ValueError,KeyError):continue
                    val=_str(r.get(related_col))
                    if val and val not in m[key]:m[key].append(val)
        except Exception:
            warnings.add(key+'_lookup_unavailable')


def _receipt_suppliers(session,movements,warnings):
    """Attribute only supplier receipts via actual movement → invoice → counterparty.
    Multiple invoices with the same counterparty count the movement once.
    A missing or conflicting link never turns into a guessed supplier.
    """
    receipts=[m for m in movements if m['movement_kind']=='supplier_receipt']
    if not receipts:return
    ids=sorted({i for m in receipts if m.get('invoice_links_complete')
                for i in m['invoice_ids'] if re.fullmatch(r'[1-9][0-9]*',i)})
    invoices={}
    if ids:
        try:
            if not {'id','field_314','field_306'}<=session.columns('app_entity_31'):
                raise ValueError('invoice_fields_missing')
            for offset in range(0,len(ids),200):
                part=ids[offset:offset+200]
                rows,cut=session.query('SELECT id,field_314,field_306 FROM `app_entity_31` WHERE id IN ('+
                    ','.join(['%s']*len(part))+') ORDER BY id',part,limit=len(part)+1,
                    label='crm_native_receipt_counterparties')
                if cut:
                    warnings.add('receipt_invoice_lookup_partial')
                    continue
                invoices.update({_str(row['id']):row for row in rows})
        except Exception:
            warnings.add('receipt_invoice_lookup_unavailable')
    for m in receipts:
        links=m['invoice_ids']
        m['supplier_id']=None
        if not m.get('invoice_links_complete'):
            reason='invoice_links_incomplete'
        elif not links:
            reason='invoice_link_missing'
        elif any(i not in invoices for i in links):
            reason='invoice_lookup_incomplete'
        else:
            rows=[invoices[i] for i in links]
            parties={_str(row.get('field_314')) for row in rows}
            if any(_str(row.get('field_306'))!=m['native_to_id'] for row in rows):
                reason='invoice_warehouse_mismatch'
            elif any(not re.fullmatch(r'[1-9][0-9]*',p) for p in parties):
                reason='invoice_counterparty_missing_or_ambiguous'
            elif len(parties)!=1:
                reason='invoice_counterparty_conflict'
            else:
                m['supplier_id']=next(iter(parties))
                reason=None
        m['supplier_attribution_reason']=reason
        if reason:warnings.add('receipt_supplier_unresolved')

_READ_FAILURES = frozenset(('row_budget_exhausted','query_budget_exhausted',
    'deadline_exhausted','statement_timeout','saved_read_failed','saved_schema_unavailable'))


def _failure_code(exc, default):
    code=getattr(exc,'code',None)
    return code if code in _READ_FAILURES else default


def _prefix_matches(session, records, where, params, last):
    """Recheck every saved raw row and detect inserted/deleted IDs in the range.

    Aggregates return one row per batch. Only internal column names and bound
    values are used. These queries consume the current session's normal budget.
    """
    ids = []
    for m in records:
        raw = m.get('source_row')
        if not isinstance(raw,dict) or set(raw)!=set(RAW_FIELDS):
            return False
        mid = raw['id']
        if type(mid) is not int or mid != m.get('movement_id') or mid <= (ids[-1] if ids else 0):
            return False
        ids.append(mid)
    if not ids or ids[-1] != last:
        return False
    lower = 0
    for offset in range(0,len(records),PREFIX_CHECK_BATCH):
        batch = records[offset:offset+PREFIX_CHECK_BATCH]
        cases=[]; values=[]
        for m in batch:
            raw=m['source_row']; conditions=[]; values.append(raw['id'])
            for col in RAW_FIELDS[1:]:
                if raw[col] is None:
                    conditions.append(col+' IS NULL')
                else:
                    # CRM text columns may have case-insensitive, PAD SPACE collations.
                    # Compare exact returned values, not SQL collation equivalence.
                    conditions.append('HEX(CAST('+col+' AS CHAR))=HEX(CAST(%s AS CHAR))'); values.append(raw[col])
            cases.append('WHEN %s THEN CASE WHEN '+' AND '.join(conditions)+' THEN 1 ELSE 0 END')
        upper=batch[-1]['movement_id']
        sql=('SELECT COUNT(*) AS row_count, COALESCE(SUM(CASE id '+' '.join(cases)+
             ' ELSE 0 END),0) AS matching_count FROM `app_entity_30` WHERE '+where+' AND id<=%s')
        rows,cut=session.query(sql,values+params+[lower,upper],limit=2,label='crm_native_prefix_recheck')
        if cut or len(rows)!=1 or int(rows[0]['row_count'])!=len(batch) or int(rows[0]['matching_count'])!=len(batch):
            return False
        lower=upper
    return True


def _reset_enrichment(records):
    # Current stock/catalog/link facts must be read in this session, not copied.
    for m in records:
        m.update(product_name=None,article=_str(m['source_row'].get('field_711')) or None,
                 unit=None,unit_resolved=False,invoice_ids=[],order_ids=[],order_line_ids=[],document_ids=[])
        for key in ('critical_stock','category_id','subcategory_id','current_stock_by_warehouse',
                    'invoice_links_complete','supplier_id','supplier_attribution_reason'):
            m.pop(key,None)


def _read_one(session,period,warehouse_names,native_ids,objects,after,tz,page_limit,max_pages,prior=None):
    start,end=_bounds(period,tz)
    marks=','.join(['%s']*len(native_ids))
    where='field_277 >= %s AND field_277 < %s AND (field_270 IN ('+marks+') OR field_271 IN ('+marks+'))'
    if objects:where+=' AND field_264 IN ('+','.join(['%s']*len(objects))+')'
    where+=' AND id>%s'
    params=[start,end]+native_ids+native_ids+objects
    records=[];warnings=set();last=after;has_more=False;stop_reason=None
    resumed_count=0; resume_job_id=None
    if prior and after==0:
        marker=prior.get('marker') or {}
        saved=prior.get('movements') or []
        paging=marker.get('paging') or {}
        old_last=paging.get('last_id')
        same_context=(marker.get('warehouse_names')=={id:warehouse_names[id] for id in native_ids}
                      and marker.get('timezone')==str(tz) and paging.get('after_id')==0
                      and type(old_last) is int and old_last>0)
        # A failed verification is not a changed prefix. Do not retry the same
        # expensive read within an exhausted session or publish saved rows as fresh.
        try:
            verified=same_context and _prefix_matches(session,saved,where,params,old_last)
        except Exception as exc:
            return _status('error',_failure_code(exc,'crm_prefix_recheck_failed'),period=period,
                           warnings=['saved_prefix_recheck_unavailable'])
        if verified:
            records=deepcopy(saved)
            _reset_enrichment(records)
            if any(m.get('quantity') is None for m in records):
                warnings.add('source_quantity_non_numeric')
            last=old_last; resumed_count=len(records); resume_job_id=prior.get('job_id')
        else:
            warnings.add('saved_prefix_changed_restarted')
    for _ in range(max_pages):
        try:
            rows,cut=session.query('SELECT id,field_264,field_265,field_266,field_267,field_270,field_271,'
                'field_277,field_906,field_711 FROM `app_entity_30` WHERE '+where+' ORDER BY id',
                params+[last],limit=page_limit+1,label='crm_native_movement_page')
        except Exception as exc:
            if not records:raise
            # A real budget/timeout or query failure must not discard prior pages,
            # and must never certify the unread suffix as zero.
            stop_reason=_failure_code(exc,'crm_movement_read_error')
            warnings.add(stop_reason)
            has_more=True
            break
        if not rows:
            has_more=bool(cut)
            break
        # Query returns one extra row solely to determine the continuation marker.
        has_more=len(rows)>page_limit or cut
        for row in rows[:page_limit]:
            mid=row.get('id')
            if type(mid) is not int or mid<=last:raise ValueError('movement_cursor_order_invalid')
            last=mid
            qty=_decimal(row.get('field_265'))
            price=_decimal(row.get('field_266'))
            typ=_str(row.get('field_267'));meaning=_str(row.get('field_906'))
            wh_from=_str(row.get('field_270'));wh_to=_str(row.get('field_271'))
            day=_day(row.get('field_277'),tz)
            item={
                'source_table':MOVEMENTS,'source_id':f'30:{mid}',
                'source_row':{key:row.get(key) for key in RAW_FIELDS},
                'movement_id':mid,'product_id':_str(row.get('field_264')),
                'product_name':None,'article':_str(row.get('field_711')) or None,
                'quantity':str(abs(qty)) if qty is not None else None,
                'source_quantity':_str(row.get('field_265')),
                'unit':None,'unit_resolved':False,
                'accounting_unit_price':str(price) if price is not None else None,
                'movement_date':day,'date_display':datetime.strptime(day,'%Y-%m-%d').strftime('%d.%m.%Y') if day else None,
                'native_date_value':row.get('field_277'),
                'physical_type_code':typ,'physical_type_name':MOVEMENT_NAMES.get(typ,typ),
                'operation_meaning_code':meaning,'operation_meaning_name':OPERATION_NAMES.get(meaning,meaning),
                'movement_kind':_operation(typ,meaning),
                'native_from_id':wh_from or None,'native_to_id':wh_to or None,
                'warehouse_from':warehouse_names.get(wh_from) or (wh_from or None),
                'warehouse_to':warehouse_names.get(wh_to) or (wh_to or None),
                'invoice_ids':[],'order_ids':[],'order_line_ids':[],
                'document_ids':[],
                'demand_counted':bool(qty is not None and qty!=0 and typ=='5' and meaning=='150'),
            }
            if qty is None:warnings.add('source_quantity_non_numeric')
            records.append(item)
        if not has_more:break
    if has_more and stop_reason is None:
        stop_reason='movement_page_budget_reached'
    _product_details(session,records,warnings)
    _related(session,records,warnings)
    _receipt_suppliers(session,records,warnings)
    for m in records:m['document_ids']=list(m['invoice_ids'])
    sales=sum((Decimal(m['quantity']) for m in records if m['demand_counted']),Decimal(0))
    return _status('partial' if has_more or after else 'ok',stop_reason or 'crm_movements',period=period,
        movements=records,movement_count=len(records),
        counts_by_physical_type={code:sum(m['physical_type_code']==code for m in records)
                                 for code in sorted(MOVEMENT_NAMES)},
        customer_issue_quantity=str(sales),
        customer_issue_quantity_is_page_total=bool(has_more or after),
        has_more=has_more,complete_read=not has_more and after==0,
        next_after_id=last if has_more else None,
        warehouse_names={id:warehouse_names[id] for id in native_ids},
        # Entity 27's two current-stock fields are known for these warehouses
        # only. An ambiguous native label cannot resolve a stock column.
        catalog_stock_fields={
            wid: {'юг':'field_718','радуга':'field_965'}[_key(warehouse_names[wid])]
            for wid in native_ids if _key(warehouse_names[wid]) in ('юг','радуга')
            and sum(_key(name)==_key(warehouse_names[wid]) for name in warehouse_names.values())==1},
        timezone=str(tz),warnings=sorted(warnings),
        resumed_verified_rows=resumed_count,resume_job_id=resume_job_id,
        paging={'limit':page_limit,'max_pages':max_pages,'after_id':after,'last_id':last,
                'next_after_id':last if has_more else None})


# CRM formula 27/718,965 -> 30/960,964: type 4 at destination
# minus type 5 at origin, with the original signed quantity. Types 6/7/145
# are journal events, not additional terms of this formula.
# Restrict numeric input before SQL casts; malformed source quantities
# must not silently become zero. Keep the pattern portable to MariaDB/SQLite.
BALANCE_NUMBER_PATTERN = r'^[+-]?[0-9]{1,34}([.][0-9]{1,30})?$'


def read_opening_balances(session,page,*,idle_facts=None):
    """Opening CRM-formula stock at the start of one complete selected period.

    Read only aggregate balances before the requested period, not pre-period
    movement details. Restrict to products and resolved warehouses observed in
    that period, or explicitly selected native idle-catalog pairs. Unknown
    date or numeric value invalidates that exact pair.
    """
    if page.get('complete_read') is not True:return []
    period=page.get('period') or {}
    try:
        lower,_=_bounds((period['from'],period['to']),ZoneInfo(page['timezone']))
    except (ValueError,KeyError,TypeError):return []
    names=page.get('warehouse_names') or {}
    pairs={}
    if idle_facts is None:
        for row in page.get('movements') or []:
            pid=_str(row.get('product_id'))
            if not pid:continue
            for wid in (row.get('native_from_id'),row.get('native_to_id')):
                if wid in names:pairs.setdefault(wid,set()).add(pid)
    else:
        observed={(str(m.get('product_id')),str(wid)) for m in page.get('movements') or []
                  for wid in (m.get('native_from_id'),m.get('native_to_id')) if wid is not None}
        for row in idle_facts:
            pid,wid=_str(row.get('product_id')),_str(row.get('warehouse_id'))
            if (pid.isdecimal() and int(pid)>0 and wid in names
                    and row.get('source_table')==PRODUCTS
                    and row.get('warehouse')==names[wid]
                    and row.get('dated_movement_read_complete') is True
                    and row.get('dated_movement_count')==0 and (pid,wid) not in observed):
                pairs.setdefault(wid,set()).add(pid)
    out=[]
    valid="field_277 > 0 AND TRIM(field_265) REGEXP %s"
    sql_head=("SELECT field_264 AS product_id,COUNT(*) AS movement_count,"
              "COUNT(CASE WHEN "+valid+" THEN 1 END) AS valid_count,"
              "SUM(CASE WHEN "+valid+" THEN CASE WHEN field_267=%s "
              "THEN CAST(TRIM(field_265) AS DECIMAL(65,30)) "
              "ELSE -CAST(TRIM(field_265) AS DECIMAL(65,30)) END END) AS quantity "
              "FROM app_entity_30 WHERE (field_277 < %s OR field_277 IS NULL) "
              "AND ((field_267=%s AND field_271=%s) OR (field_267=%s AND field_270=%s)) ")
    for wid,products in sorted(pairs.items()):
        products=sorted(products)
        for offset in range(0,len(products),100):
            batch=products[offset:offset+100]
            sql=sql_head+"AND field_264 IN ("+','.join(['%s']*len(batch))+") GROUP BY field_264"
            reason=None;by_product={}
            try:
                rows,cut=session.query(sql,[BALANCE_NUMBER_PATTERN,BALANCE_NUMBER_PATTERN,
                    '4',lower,'4',wid,'5',wid]+batch,limit=len(batch)+1,
                    label='crm_native_opening_balance')
                if cut:reason='opening_read_incomplete'
                for row in rows:
                    pid=_str(row.get('product_id'))
                    if pid not in batch or pid in by_product:
                        reason='opening_rows_ambiguous';break
                    by_product[pid]=row
            except Exception:
                reason='opening_read_unavailable'
            for pid in batch:
                fact={'product_id':pid,'warehouse_id':wid,'warehouse':names[wid],
                      'as_of':period['from'],'opening_quantity':None,
                      'source_movement_count':None,'reason':reason}
                if not reason:
                    row=by_product.get(pid)
                    if row is None:
                        fact.update(opening_quantity='0',source_movement_count=0)
                    else:
                        try:
                            n=int(row['movement_count']);v=int(row['valid_count'])
                            amount=_decimal(row['quantity'])
                            if n<=0 or n!=v or amount is None:raise ValueError('invalid')
                            fact.update(opening_quantity=format(amount,'f'),source_movement_count=n)
                        except (ValueError,TypeError,KeyError,OverflowError):
                            fact['reason']='opening_quantity_or_date_invalid'
                out.append(fact)
    return out


def read_entity30_movements(session,scope:dict,*,page_limit:int=MAX_PER_PAGE,
                            max_pages:int=MAX_PAGES,resume=None)->list[dict]:
    try:periods,selected,products,after=_scope(scope)
    except (TypeError,ValueError):return [_status('denied','inventory_scope_invalid')]
    if (type(page_limit) is not int or not 1<=page_limit<=MAX_PER_PAGE or
        type(max_pages) is not int or not 1<=max_pages<=MAX_PAGES):
        return [_status('denied','pagination_limits_invalid')]
    try:
        fields=session.columns(MOVEMENTS)
        if not REQUIRED_MOVEMENT_FIELDS<=fields:
            return [_status('error','crm_movement_schema_missing_columns',period=p)
                    for p in periods]
        known,ids=_resolve_warehouses(session,selected)
        tz=_source_tz(session)
    except Exception:
        return [_status('error','crm_warehouse_or_connection_unavailable',period=p)
                for p in periods]
    output=[]
    for period in periods:
        try:v=_read_one(session,period,known,ids,products,after,tz,page_limit,max_pages,
                        (resume or {}).get(period) if after==0 else None)
        except Exception as exc:
            v=_status('error',_failure_code(exc,'crm_movement_read_error'),period=period)
        output.append(v)
    return output


def _catalog_prefix_matches(session, checkpoint, fields, where, args):
    """Validate all selected catalog rows, including rows with no idle fact."""
    rows=checkpoint.get('catalog_prefix_rows')
    last=checkpoint.get('last_catalog_id')
    if (checkpoint.get('catalog_fields')!=fields or not isinstance(rows,list)
            or not rows or type(last) is not int or last<=0
            or checkpoint.get('rows_scanned')!=len(rows)):
        return False
    ids=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!=set(fields):
            return False
        mid=row['id']
        if type(mid) is not int or mid<=(ids[-1] if ids else 0):
            return False
        ids.append(mid)
    if ids[-1]!=last:
        return False
    lower=0
    for offset in range(0,len(rows),PREFIX_CHECK_BATCH):
        batch=rows[offset:offset+PREFIX_CHECK_BATCH]
        cases=[];values=[]
        for row in batch:
            values.append(row['id'])
            conditions=[]
            for field in fields[1:]:
                if row[field] is None:
                    conditions.append(field+' IS NULL')
                else:
                    conditions.append('HEX(CAST('+field+' AS CHAR))=HEX(CAST(%s AS CHAR))')
                    values.append(row[field])
            cases.append('WHEN %s THEN CASE WHEN '+' AND '.join(conditions)+' THEN 1 ELSE 0 END')
        upper=batch[-1]['id']
        sql=('SELECT COUNT(*) AS row_count, COALESCE(SUM(CASE id '+' '.join(cases)+
             ' ELSE 0 END),0) AS matching_count FROM app_entity_27 WHERE '+where+' AND id<=%s')
        result,cut=session.query(sql,values+[lower]+args+[upper],limit=2,label='crm_native_catalog_prefix_recheck')
        if (cut or len(result)!=1 or int(result[0]['row_count'])!=len(batch)
                or int(result[0]['matching_count'])!=len(batch)):
            return False
        lower=upper
    return True


def read_idle_catalog(session, scope, native_pages, *, page_limit=200, resume=None):
    """Current entity-27 stock for pairs absent from *complete dated* movement periods.

    Do not synthesize movement rows. Catalogue coverage has its own marker and
    cannot invalidate a complete native movement period. Positive current
    balance does not prove stock was present throughout the historic period.
    """
    if type(page_limit) is not int or not 1<=page_limit<=200:
        raise ValueError('catalog_page_limit')
    try:
        _,_,objects,after=_scope(scope)
    except (TypeError,ValueError):
        return []
    output=[]
    eligible=[]
    for page in native_pages:
        period=page.get('period')
        if not period:continue
        names=page.get('warehouse_names') or {}
        fields=page.get('catalog_stock_fields') or {}
        valid={wid:field for wid,field in fields.items()
               if wid in names and field in ('field_718','field_965')}
        item={'period':period,'warehouse_names':names,'stock_fields':valid,
              'status':'movement_incomplete','catalog_complete':False,
              'movement_complete':page.get('status')=='ok' and page.get('complete_read') is True and not after,
              'last_catalog_id':0,'next_after_id':None,'rows_scanned':0,'facts':[],
              'missing_requested_products':[],'reason':'complete_dated_movements_required'}
        output.append(item)
        if not item['movement_complete']:continue
        item['reason']='catalog_stock_columns_unavailable'
        if not valid:
            item['status']='unavailable';continue
        observed={(str(m.get('product_id')),str(wid)) for m in page.get('movements',[])
                  for wid in (m.get('native_from_id'),m.get('native_to_id')) if wid is not None}
        eligible.append((item,observed))
    if not eligible:return output
    # The same selected warehouse scope applies to both periods.
    stock_fields=sorted({f for item,_ in eligible for f in item['stock_fields'].values()})
    try:
        cols=session.columns(PRODUCTS)
    except Exception:
        cols=set()
    if not {'id','field_235','field_236','field_246'}<=cols:
        for item,_ in eligible:item['status']='unavailable';item['reason']='catalog_identity_or_unit_fields_missing'
        return output
    for item,_ in eligible:
        item['stock_fields']={wid:f for wid,f in item['stock_fields'].items() if f in cols}
    stock_fields=[f for f in stock_fields if f in cols]
    if not stock_fields:
        for item,_ in eligible:item['status']='unavailable'
        return output
    fields=['id','field_235','field_236','field_246']+stock_fields
    fields += [f for f in ('field_399','field_248') if f in cols]
    where='id>%s';args=[]
    if objects:
        where+=' AND id IN ('+','.join(['%s']*len(objects))+')';args=objects
    else:
        # Zero/blank stock with no configured threshold is not an actionable
        # unfiltered candidate. Keep malformed nonblank values visible.
        relevant=stock_fields+(['field_248'] if 'field_248' in cols else [])
        where+=' AND ('+' OR '.join("TRIM("+f+") NOT IN ('','0')" for f in relevant)+')'
    cursor=0;seen=set();complete=False;reason='catalog_page_budget_reached'
    prefix=[];verified_rows=0;resume_job_id=None
    # All eligible periods use one catalog selection. Recompute the idle pairs
    # from the current journal, not from stale saved facts or warehouse labels.
    candidates=[(resume or {}).get((item['period']['from'],item['period']['to']))
                for item,_ in eligible]
    candidates=[p for p in candidates if isinstance(p,dict)]
    prior=max(candidates,key=lambda p:p.get('marker',{}).get('last_catalog_id',0),default=None)
    if prior:
        marker=prior['marker']
        try:
            verified=_catalog_prefix_matches(session,marker,fields,where,args)
        except Exception as exc:
            for item,_ in eligible:
                item.update(status='partial',reason=_failure_code(exc,'catalog_prefix_recheck_failed'),
                            catalog_prefix_recheck_failed=True)
            return output
        if verified:
            prefix=deepcopy(marker['catalog_prefix_rows'])
            cursor=prefix[-1]['id'];seen.update(str(row['id']) for row in prefix)
            verified_rows=len(prefix);resume_job_id=prior.get('job_id')
    for _ in range(MAX_PAGES):
        try:
            rows,cut=session.query('SELECT '+','.join(fields)+' FROM app_entity_27 WHERE '+where+' ORDER BY id',
                                   [cursor]+args,limit=page_limit+1,label='crm_native_idle_catalog')
        except Exception as exc:
            reason=_failure_code(exc,'catalog_read_error');break
        if not rows:
            complete=not cut
            reason=None if complete else 'catalog_read_budget_exhausted'
            break
        batch=rows[:page_limit]
        ids=[r.get('id') for r in batch]
        if (any(type(i) is not int or i<=cursor for i in ids) or ids!=sorted(set(ids))):
            reason='catalog_cursor_invalid';break
        cursor=ids[-1];seen.update(str(i) for i in ids)
        prefix.extend({field:row.get(field) for field in fields} for row in batch)
        if len(rows)<=page_limit and not cut:
            complete=True;reason=None;break
    # Enrich the complete verified prefix plus newly read rows together. The
    # fallback unit is still subject to the existing unit-resolved check.
    for offset in range(0,len(prefix),page_limit):
        batch=prefix[offset:offset+page_limit]
        units=_read_choice_names(session,[_str(r.get('field_246')) for r in batch if r.get('field_246')],12)
        for row in batch:
            pid=str(row['id'])
            code=_str(row.get('field_246'))
            label=units.get(code) or _str(row.get('field_399'))
            critical=_str(row.get('field_248')) or None
            for item,observed in eligible:
                for wid,field in sorted(item['stock_fields'].items()):
                    if (pid,wid) in observed:continue
                    raw=_str(row.get(field)) or None
                    quantity,threshold=_decimal(raw),_decimal(critical)
                    if not objects and not ((raw is not None and (quantity is None or quantity!=0))
                                            or (threshold is not None and threshold>0)):
                        continue
                    item['facts'].append({
                        'source_table':PRODUCTS,'product_id':pid,
                        'product_name':_str(row.get('field_235')) or None,
                        'article':_str(row.get('field_236')) or None,
                        'warehouse_id':wid,'warehouse':item['warehouse_names'][wid],
                        'stock_field':field,'stock_quantity':raw,'critical_stock':critical,
                        'unit':label or code or None,'unit_resolved':bool(label and not label.isdecimal()),
                        'dated_movement_count':0,'dated_movement_read_complete':True,
                        'current_snapshot_not_period_balance':True})
    for item,_ in eligible:
        unsupported=set(item['warehouse_names'])-set(item['stock_fields'])
        item.update(last_catalog_id=cursor,rows_scanned=len(seen),
                    catalog_complete=bool(complete and not unsupported),
                    status='ok' if complete and not unsupported else 'partial',
                    next_after_id=cursor if not complete and cursor else None,
                    reason=reason or ('catalog_stock_columns_unavailable' if unsupported else None),
                    missing_requested_products=sorted(set(objects)-seen) if complete else [],
                    catalog_fields=fields,catalog_prefix_rows=prefix,
                    resumed_verified_catalog_rows=verified_rows,catalog_resume_job_id=resume_job_id)
    return output
