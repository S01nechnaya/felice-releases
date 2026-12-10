"""FELICE HUB 1.0: read-only native CRM entity 30 warehouse movement reader.

Authoritative native records: app_entity_30. App entity 31/32 are documents,
entity 27 is nomenclature; 31<->30 uses app_related_items_30_31. This is a
bounded, keyset-paginated reader against an ALREADY AUTHORIZED same-database
connection. It never opens a CRM connection, creates tables or writes stock.

Every source row is preserved, including unclassified operation codes. A sale
is recognized ONLY for physical expense 267=5 and meaning 906=150; other
outflows and inter-warehouse transfers are not customer demand.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any
import re

SCHEMA = 'felice.hub.entity30_movements.v1'
MOVEMENTS = 'app_entity_30'
CATALOG = 'app_entity_27'
RELATION = 'app_related_items_30_31'
MANDATORY = frozenset({'id','field_264','field_265','field_267','field_270',
                       'field_271','field_277','field_906'})
TYPES = {'4':'receipt','5':'outflow','6':'transfer','7':'revision'}
MEANINGS = {'150':'sale','153':'supplier_receipt','156':'transformation',
            '397':'customer_return'}
EARLIEST = '2026-09-01'
# Default is deliberately *not* trusted for exact day attribution; see date_basis.
DEFAULT_SOURCE_TZ = 'Asia/Yekaterinburg'
MAX_PER_PAGE = 250
MAX_PAGES = 10


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None
    return v if v.is_finite() and abs(v) <= Decimal('1000000000000') else None


def _code(v: Any) -> str:
    return str(v).strip() if v is not None and not isinstance(v, bool) else ''


def _day(s: Any) -> str:
    if not isinstance(s, str):
        raise ValueError('Expected ISO calendar date')
    d = date.fromisoformat(s)
    if d.isoformat() != s:
        raise ValueError('Non-canonical ISO calendar date')
    return s


def _scope(scope: dict) -> tuple[list[tuple[str,str]], dict[str,str], list[str], int, ZoneInfo, bool]:
    if (not isinstance(scope,dict) or scope.get('domain') != 'inventory' or
        scope.get('source') != 'inventory' or scope.get('dataset') not in ('catalog', 'inventory')):
        raise ValueError('Inventory capability and authorized dataset required')
    warehouses=scope.get('warehouses')
    if (not isinstance(warehouses,list) or not 1<=len(warehouses)<=10 or
        any(not isinstance(w,str) or not 1<=len(w)<=64 for w in warehouses) or
        len(set(warehouses))!=len(warehouses)):
        raise ValueError('Pre-authorized warehouses required')
    alias=scope.get('entity30_warehouse_ids')
    if alias is None:
        native={w:w for w in warehouses}
        mapped=False
    elif (isinstance(alias,dict) and set(alias)==set(warehouses) and
          all(isinstance(v,(str,int)) and not isinstance(v,bool) and
              1<=len(str(v).strip())<=64 for v in alias.values()) and
          len({str(v) for v in alias.values()})==len(alias)):
        native={w:str(alias[w]).strip() for w in warehouses}
        mapped=True
    else:
        raise ValueError('Warehouse ids not mapped to exact authorized scope')
    periods=scope.get('periods')
    if not isinstance(periods,list) or not 1<=len(periods)<=2:
        raise ValueError('One or two periods required')
    windows=[]
    for p in periods:
        if not isinstance(p,dict):
            raise ValueError('Invalid period')
        a,b=_day(p.get('from')),_day(p.get('to'))
        if a<EARLIEST or b<a or (date.fromisoformat(b)-date.fromisoformat(a)).days>365:
            raise ValueError('Invalid warehouse history period')
        windows.append((a,b))
    objects=scope.get('objects') or []
    if (not isinstance(objects,list) or len(objects)>100 or any(
            not isinstance(i,(int,str)) or isinstance(i,bool) or
            not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}',str(i)) for i in objects)):
        raise ValueError('Invalid authorized product IDs')
    cursor=scope.get('entity30_after_id',0)
    if type(cursor) is not int or cursor<0 or (cursor and len(windows)>1):
        raise ValueError('Invalid keyset cursor or continuation of multiple windows')
    zone=scope.get('entity30_timezone') or DEFAULT_SOURCE_TZ
    if not isinstance(zone,str):
        raise ValueError('Invalid source timezone')
    try:
        tz=ZoneInfo(zone)
    except (ZoneInfoNotFoundError,ValueError,TypeError) as exc:
        raise ValueError('Unknown source timezone') from exc
    trusted_zone=(scope.get('entity30_timezone_verified') is True)
    # The setting is a request to read ONLY selected products/warehouses;
    # it does not authorize reading other account or business domains.
    return windows,native,[str(x) for x in objects],cursor,tz,trusted_zone


def _status(status: str, reason: str, *, period: tuple[str,str] | None = None, **extra) -> dict:
    result={'schema':SCHEMA,'source':'crm_entity_30','status':status,'reason':reason,
            'read_only':True,'can_execute':False,'external_writes_performed':False,
            'movements':[],'movement_count':None,'customer_issue_quantity':None,
            'complete_read':False,'next_after_id':None,'coverage':{'complete':False}}
    if period:
        result['period']={'from':period[0],'to':period[1]}
    result.update(extra)
    return result


def _date_mode(session) -> str:
    # MAX(primary key) is a single aggregate row; the subsequent indexed point
    # lookup returns at most one row. Both use a two-row read budget to avoid
    # the published ReadSession's `len(rows)==limit` -> global truncated flag.
    # A naive `ORDER BY id DESC LIMIT 1` sample permanently poisoned the whole
    # management run as truncated; a bounded aggregate+point lookup does not.
    newest,cut=session.query('SELECT MAX(id) AS latest_id FROM `app_entity_30`',
                             limit=2,label='hub1_entity30_latest_movement_id')
    if cut or len(newest)!=1 or type(newest[0].get('latest_id')) is not int:
        return 'unknown'
    rows,cut=session.query('SELECT field_277 FROM `app_entity_30` WHERE id=%s',
                            [newest[0]['latest_id']],limit=2,
                            label='hub1_entity30_date_type')
    if cut or len(rows)!=1:
        return 'unknown'
    value=rows[0].get('field_277')
    if type(value) is int or (isinstance(value,str) and value.isdigit() and len(value)>=9):
        return 'unix_seconds'
    if isinstance(value,(date,datetime)):
        return 'iso_date'
    if isinstance(value,str):
        try:
            date.fromisoformat(value[:10]);return 'iso_date'
        except ValueError:
            pass
    return 'unknown'


def _raw_to_day(v: Any,mode:str,tz:ZoneInfo) -> str | None:
    if mode=='unix_seconds':
        if isinstance(v,bool) or not re.fullmatch(r'\d{9,11}',str(v)):
            return None
        try:return datetime.fromtimestamp(int(v),tz=timezone.utc).astimezone(tz).date().isoformat()
        except (OverflowError, OSError, ValueError):return None
    if isinstance(v,datetime):
        if v.tzinfo is None:
            return v.date().isoformat()
        return v.astimezone(tz).date().isoformat()
    if isinstance(v,date):
        return v.isoformat()
    if isinstance(v,str):
        try:return date.fromisoformat(v[:10]).isoformat()
        except ValueError:return None
    return None


def _bounds(window,mode,tz):
    a,b=window
    end=date.fromisoformat(b)+timedelta(days=1)
    if mode=='unix_seconds':
        def unix(d):return int(datetime.combine(date.fromisoformat(d) if isinstance(d,str) else d,time.min,tzinfo=tz).timestamp())
        return unix(a),unix(end)
    return a,end.isoformat()


def _native_type(row: dict) -> tuple[str,str]:
    typ=_code(row.get('field_267'))
    meaning=_code(row.get('field_906'))
    if typ=='4':
        return ('customer_return' if meaning=='397' else
                'supplier_receipt' if meaning=='153' else
                'transformation_in' if meaning=='156' else 'other_receipt'),meaning
    if typ=='5':
        return ('issue_to_customer' if meaning=='150' else
                'transformation_out' if meaning=='156' else 'other_outflow'),meaning
    if typ=='6':return 'transfer',meaning
    if typ=='7':return 'revision',meaning
    return 'unclassified',meaning


def _record(row,window,scope,native,mode,tz,zone_trusted):
    raw_id=row.get('id')
    if type(raw_id) is not int or raw_id<=0:
        return None,'invalid_movement_id'
    kind,meaning=_native_type(row)
    product=_code(row.get('field_264'))
    qty=_decimal(row.get('field_265'))
    unit_price=_decimal(row.get('field_266'))
    original=_code(row.get('field_270'))
    destination=_code(row.get('field_271'))
    day=_raw_to_day(row.get('field_277'),mode,tz)
    allowed=set(native.values())
    if original not in allowed and destination not in allowed:
        return None,'out_of_authorized_warehouse_scope'
    invalid=not product or qty is None or not day or not window[0]<=day<=window[1]
    wh_by_native={v:k for k,v in native.items()}
    # Preserve exact raw source meaning and original quantity sign for audit.
    movement={
        'movement_id':raw_id,'product_id':product,
        'article':_code(row.get('field_711')) or None,
        'quantity':str(abs(qty)) if qty is not None else None,
        'source_quantity':str(qty) if qty is not None else _code(row.get('field_265')), 
        'movement_date':day,'source_date_value':str(row.get('field_277')),
        'data_quality':'invalid_primary_fields' if invalid else 'observed_source_row',
        'movement_kind':kind,'physical_type_code':_code(row.get('field_267')),
        'operation_meaning_code':meaning,'operation_meaning':MEANINGS.get(meaning,'other_or_unknown'),
        'warehouse_from':wh_by_native.get(original),
        'warehouse_to':wh_by_native.get(destination),
        'native_from_id':original or None,'native_to_id':destination or None,
        'unit':None,  # native 30 field unit has not been established
        'accounting_unit_price':str(unit_price) if unit_price is not None and unit_price>=0 else None,
        'document_ids':[],
        'source_table':MOVEMENTS,'source_id':f'30:{raw_id}',
        'date_basis':'verified_native_zone' if mode=='iso_date' or zone_trusted else 'timezone_not_yet_verified',
        'demand_counted': bool(not invalid and kind=='issue_to_customer' and original in allowed and qty!=0),
    }
    warning='invalid_product_quantity_or_date' if invalid else None
    if movement['physical_type_code'] not in TYPES:
        warning='unknown_physical_movement_code'
    elif kind=='transfer' and (not original or not destination or original==destination):
        warning='transfer_missing_or_identical_warehouse'
    elif kind in ('revision','other_outflow','other_receipt'):
        warning='meaning_or_revision_not_final_demand'
    if qty==0:
        warning='zero_quantity_source_record'
    return movement,warning


def _enrich_documents(session, movements, warnings):
    # Native relation is an optional additional proof; absence never removes
    # an authoritative movement.
    try:
        cols=session.columns(RELATION)
    except Exception:
        warnings.add('invoice_link_table_not_available')
        return
    if not {'entity_31_items_id','entity_30_items_id'}<=set(cols):
        warnings.add('invoice_link_columns_not_available')
        return
    ids=[m['movement_id'] for m in movements]
    for offset in range(0,len(ids),160):
        part=ids[offset:offset+160]
        if not part:continue
        try:
            links,cut=session.query('SELECT entity_30_items_id,entity_31_items_id FROM `'+RELATION+'` '
                'WHERE entity_30_items_id IN ('+','.join(['%s']*len(part))+') '
                'ORDER BY entity_30_items_id,entity_31_items_id',part,
                label='hub1_entity30_invoice_links')
            if cut:
                warnings.add('invoice_links_partially_read')
                continue
            by_id={m['movement_id']:m for m in movements}
            for link in links:
                mid=link.get('entity_30_items_id');doc=link.get('entity_31_items_id')
                if mid in by_id and doc is not None:
                    docs=by_id[mid]['document_ids']
                    if str(doc) not in docs:docs.append(str(doc))
        except Exception:
            warnings.add('invoice_links_partially_read')
            break


def _enrich_products(session,movements,warnings):
    missing={m['product_id'] for m in movements if not m.get('article')}
    if not missing:return
    if len(missing)>200:
        warnings.add('catalog_article_lookup_limit')
        return
    try:
        cols=session.columns(CATALOG)
    except Exception:
        warnings.add('catalog_article_lookup_unavailable');return
    if not {'id','field_236'}<=set(cols):
        warnings.add('catalog_article_fields_unavailable');return
    idlist=sorted(missing)
    try:
        rows,cut=session.query('SELECT id,field_236 FROM `'+CATALOG+'` WHERE id IN ('+
            ','.join('%s' for _ in idlist)+') ORDER BY id',idlist,
            label='hub1_entity30_article_lookup')
        if cut:
            warnings.add('catalog_article_lookup_partial');return
        names={str(row['id']):_code(row.get('field_236')) for row in rows}
        for m in movements:
            if not m['article'] and names.get(m['product_id']):m['article']=names[m['product_id']]
    except Exception:
        warnings.add('catalog_article_lookup_unavailable')


def _read_one(session,window,native,objects,after_id,tz,zone_trusted,*,page_limit,max_pages):
    mode=_date_mode(session)
    if mode=='unknown':
        return _status('partial','native_date_field_277_representation_unknown',period=window)
    start,end=_bounds(window,mode,tz)
    ids=list(native.values())
    marks=','.join(['%s']*len(ids))
    objfilter=' AND field_264 IN ('+','.join(['%s']*len(objects))+')' if objects else ''
    where='field_277 >= %s AND field_277 < %s AND (field_270 IN ('+marks+') OR field_271 IN ('+marks+'))'+objfilter+' AND id>%s'
    order=' ORDER BY id'
    rows_read=0; raw_count=0;last=after_id;all_rows=[];warnings=set()
    complete=False
    for _ in range(max_pages):
        params=[start,end]+ids+ids+objects+[last]
        try:
            cols=session.columns(MOVEMENTS)
            rows,cut=session.query('SELECT id,field_264,field_265,field_267,field_270,field_271,field_277,field_906'+
                (',field_266' if 'field_266' in cols else '')+
                (',field_711' if 'field_711' in cols else '')+
                ' FROM `'+MOVEMENTS+'` WHERE '+where+order,params,limit=page_limit,
                label='hub1_entity30_keyset_movements')
        except Exception:
            warnings.add('bounded_read_interrupted')
            break
        if rows and (any(type(x.get('id')) is not int or x['id']<=last for x in rows)):
            return _status('ambiguous','non_monotonic_or_invalid_movement_id',period=window)
        for row in rows:
            last=row['id'];raw_count+=1
            movement,issue=_record(row,window,None,native,mode,tz,zone_trusted)
            if movement:all_rows.append(movement)
            if issue:warnings.add(issue)
        rows_read+=len(rows)
        if not cut:
            complete=True
            break
    _enrich_documents(session,all_rows,warnings)
    _enrich_products(session,all_rows,warnings)
    known_issues=sum(1 for m in all_rows if m['demand_counted'])
    qty=sum((Decimal(m['quantity']) for m in all_rows if m['demand_counted']),Decimal(0))
    if not complete:warnings.add('continuation_required')
    if after_id>0:warnings.add('continuation_segment_not_complete_history')
    if not zone_trusted and mode=='unix_seconds':warnings.add('warehouse_source_timezone_not_verified')
    status='partial' if not complete or after_id>0 or raw_count!=len(all_rows) or any(m['data_quality']!='observed_source_row' for m in all_rows) or (not zone_trusted and mode=='unix_seconds') else 'observed_complete'
    if raw_count!=len(all_rows):warnings.add('invalid_or_unmatched_primary_records')
    # It proves a complete bounded read of the selected date/warehouse window,
    # NOT a complete historical import or trust of current stock.
    return _status(status,'native_entity30_movements_read',period=window,
        movements=all_rows,movement_count=len(all_rows),
        customer_issue_count=known_issues,
        customer_issue_quantity=str(qty) if status=='observed_complete' else None,
        customer_issue_quantity_observed=str(qty),
        counts_by_physical_type={code:sum(m['physical_type_code']==code for m in all_rows)
                                 for code in sorted(TYPES)},
        total_records_seen=raw_count,complete_read=complete and raw_count==len(all_rows),
        next_after_id=last if not complete else None,
        source_date_mode=mode,timezone=str(tz),timezone_verified=zone_trusted,
        warnings=sorted(warnings),
        coverage={'native_rows_fetched':raw_count,'complete_selected_window':complete,
                  'historical_source_completeness':'not_independently_proven',
                  'unit_verified':False,
                  'read_from_document_source':'app_entity_30_not_sales_lines',
                  'warehouse_map_verified':None})


def read_entity30_movements(session, scope:dict, *, page_limit:int=MAX_PER_PAGE,
                            max_pages:int=MAX_PAGES) -> list[dict]:
    """Use exactly the existing authorized HUB read session; no CRM login.

    If the HUB DB cannot see app_entity_30, return a specific source capability
    status; never use another module's DB or automatically open a new connection.
    """
    try:
        periods,native,objects,cursor,tz,zone_trusted=_scope(scope)
    except (ValueError,TypeError):
        return [_status('denied','authorized_native_inventory_scope_invalid')]
    if type(page_limit) is not int or not 1<=page_limit<=MAX_PER_PAGE or type(max_pages) is not int or not 1<=max_pages<=MAX_PAGES:
        return [_status('denied','native_pagination_limits_invalid')]
    try:
        cols=session.columns(MOVEMENTS)
    except Exception:
        return [_status('missing','app_entity_30_not_visible_in_authorized_hub_connection',period=p)
                for p in periods]
    if not MANDATORY<=set(cols):
        return [_status('ambiguous','entity30_required_field_missing',period=p,
                        absent_fields=sorted(MANDATORY-set(cols))) for p in periods]
    result=[]
    for window in periods:
        try:
            v=_read_one(session,window,native,objects,cursor,tz,zone_trusted,
                        page_limit=page_limit,max_pages=max_pages)
        except Exception:
            v=_status('partial','native_entity30_authorized_read_unavailable',period=window)
        v['coverage']['warehouse_map_verified']=scope.get('entity30_warehouse_ids') is not None
        # When warehouses aren't exact native IDs, no zero-demand claim.
        if not v['coverage']['warehouse_map_verified'] and not v.get('movement_count'):
            v['status']='ambiguous';v['reason']='warehouse_native_id_mapping_unconfirmed'
            v['customer_issue_quantity']=None
        result.append(v)
    return result