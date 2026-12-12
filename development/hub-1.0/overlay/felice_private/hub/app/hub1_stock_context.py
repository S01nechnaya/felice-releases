"""Read order and purchasing context from existing CRM entities 36/37 and 52/53.

This is strictly an additional, read-only view over the same already-authorized
inventory session. No new schema, foreign service, financial data, or executor.
Selected products and warehouses are inherited from the entity-30 result.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

SCHEMA = 'felice.hub.crm_stock_context.v1'
ORDERS = 'app_entity_37'
PURCHASE_LINES = 'app_entity_53'
PURCHASES = 'app_entity_52'
CHOICES = 'app_fields_choices'
REQUIRED_ORDER = frozenset({'id','parent_item_id','field_602','field_604','field_606','field_616'})
REQUIRED_PURCHASE_LINE = frozenset({'id','parent_item_id','field_1083','field_1087','field_1088','field_1089','field_1091'})
REQUIRED_PURCHASE = frozenset({'id','field_1063','field_1065','field_1066'})


def _text(v):
    return '' if v is None else str(v).strip()


def _quantity(v):
    if v is None or isinstance(v,bool):return None
    try:out=Decimal(str(v).strip().replace(',','.'))
    except (InvalidOperation, ValueError, TypeError):return None
    return str(out) if out.is_finite() else None


def _date(v,zone):
    if v in (None,'',0,'0'):return None
    try:return datetime.fromtimestamp(int(v),tz=timezone.utc).astimezone(zone).strftime('%d.%m.%Y')
    except (ValueError,TypeError,OverflowError,OSError):return None


def _choices(session,codes):
    codes=sorted({_text(code) for field,code in codes if _text(code) and str(field) in ('604','1065')})
    if not codes:return {}
    try:
        if not {'id','fields_id','name'}<=session.columns(CHOICES):return {}
        sql=('SELECT id,fields_id,name FROM `app_fields_choices` WHERE fields_id IN (%s,%s) AND id IN ('+
             ','.join('%s' for _ in codes)+') ORDER BY id')
        rows,cut=session.query(sql,[604,1065]+codes,limit=len(codes)+1,label='crm_order_purchase_status_names')
        if cut:return {}
        return {(str(r['fields_id']),str(r['id'])):_text(r.get('name')) for r in rows}
    except Exception:
        return {}


def _result(status='ok',reason='existing_crm_documents',**extra):
    return {'schema':SCHEMA,'status':status,'reason':reason,'read_only':True,
            'external_writes_performed':False,'can_execute':False,'snapshot_not_period_total':True,
            'orders':[],'purchases':[],'order_lines_more':False,'purchase_lines_more':False,
            'purchase_read_complete':False,
            **extra}


def _read_document_lines(session,products,warehouse_ids,query_for_batch,id_field,label,limit):
    """Keyset batches over the existing ReadSession; preserve any observed prefix."""
    observed=[]
    seen=set()
    for offset in range(0,len(products),200):
        batch=products[offset:offset+200]
        cursor=0
        query=query_for_batch(len(batch))
        for _ in range(80):
            try:
                rows,cut=session.query(query,batch+warehouse_ids+[cursor],limit=limit+1,label=label)
            except Exception:
                return observed,True,'read_error'
            if not rows:
                if cut:return observed,True,'read_budget_exhausted'
                break
            for row in rows[:limit]:
                mid=row.get(id_field)
                if type(mid) is not int or mid<=cursor or mid in seen:
                    return observed,True,'cursor_invalid'
                cursor=mid
                seen.add(mid)
                observed.append(row)
            if len(rows)<=limit and not cut:
                break
        else:
            return observed,True,'page_budget_reached'
    observed.sort(key=lambda r:r[id_field])
    return observed,False,None


def read_stock_context(session,scope,native_pages,*,idle_pages=None,limit=250):
    """Current document facts for the products in the observed movement history.

    The query limit is a batch size, not a document total. These facts are not
    a historical-period aggregate or evidence of receipt/issue merely from status.
    Unread lines are never assumed absent. This remains optional read-only context.
    """
    if (not isinstance(scope,dict) or scope.get('domain')!='inventory' or
        scope.get('source')!='inventory' or not isinstance(native_pages,list)):
        return _result('denied','inventory_scope_invalid')
    if type(limit) is not int or limit<1 or limit>500:
        return _result('denied','context_page_limit_invalid')
    pages=[p for p in native_pages if isinstance(p,dict) and p.get('source')=='app_entity_30'
           and p.get('status') in ('ok','partial')]
    if not pages:return _result('unavailable','no_readable_native_movement_page')
    pairs={(_text(m.get('product_id')),p.get('period',{}).get('from'))
           for p in pages for m in p.get('movements',[]) if isinstance(m,dict)}
    names={_text(wid):_text(label) for p in pages for wid,label in (p.get('warehouse_names') or {}).items()}
    selected={_text(x) for x in (scope.get('objects') or []) if _text(x)}
    # Catalog facts are already read through the same inventory session.
    # Include observed no-movement products, not arbitrary catalogue IDs.
    idle_products=set()
    for page in idle_pages or []:
        if not isinstance(page,dict) or page.get('movement_complete') is not True:
            continue
        if not any(p.get('complete_read') is True and p.get('period')==page.get('period')
                   and p.get('warehouse_names')==page.get('warehouse_names') for p in pages):
            continue
        for fact in page.get('facts') or []:
            pid,wid=_text(fact.get('product_id')),_text(fact.get('warehouse_id'))
            if (pid.isdecimal() and int(pid)>0 and (not selected or pid in selected)
                and fact.get('source_table')=='app_entity_27'
                and fact.get('dated_movement_read_complete') is True
                and fact.get('dated_movement_count')==0 and names.get(wid)
                and names[wid]==fact.get('warehouse')):
                idle_products.add(pid)
    products=sorted({pid for pid,_ in pairs if pid}|selected|idle_products)
    warehouse_ids=sorted(k for k in names if k)
    if not products or not warehouse_ids:return _result('ok','no_selected_products_or_warehouses')
    # Use exact IDs from native warehouse resolution; never read unrelated stock sites.
    wmarks=','.join(['%s']*len(warehouse_ids))
    result=_result(product_count=len(products),warehouse_count=len(warehouse_ids),purchase_product_ids=products)
    try:
        tz=ZoneInfo(str(pages[0].get('timezone') or 'Asia/Yekaterinburg'))
    except (KeyError,ValueError,TypeError):
        tz=ZoneInfo('Asia/Yekaterinburg')
    issue=[]
    try:
        if not REQUIRED_ORDER<=session.columns(ORDERS):
            issue.append('order_line_fields_unavailable')
        else:
            def query_for_batch(n):
                return ('SELECT id,parent_item_id,field_602,field_606,field_604,field_616 FROM `app_entity_37` '
                    'WHERE field_602 IN ('+','.join(['%s']*n)+') AND field_616 IN ('+wmarks+') AND id>%s ORDER BY id')
            rows,more,reason=_read_document_lines(session,products,warehouse_ids,
                query_for_batch,'id','crm_native_orders_for_selected_products',limit)
            result['order_lines_more']=more
            if reason:issue.append('order_lines_'+reason)
            result['orders']=[{'line_id':r.get('id'),'order_id':r.get('parent_item_id'),
                  'product_id':_text(r.get('field_602')),'warehouse':names.get(_text(r.get('field_616'))),
                  'warehouse_id':_text(r.get('field_616')),'ordered_quantity':_quantity(r.get('field_606')),
                  'status_code':_text(r.get('field_604')),'status_name':None,
                  'source_table':ORDERS} for r in rows]
    except Exception:
        issue.append('order_lines_read_error')

    try:
        try:
            line_columns=session.columns(PURCHASE_LINES)
            parent_columns=session.columns(PURCHASES)
        except Exception:
            line_columns=parent_columns=set()
        if not REQUIRED_PURCHASE_LINE<=line_columns or not REQUIRED_PURCHASE<=parent_columns:
            issue.append('purchase_line_fields_unavailable')
        else:
            def query_for_batch(n):
                query=('SELECT l.id AS line_id,l.parent_item_id,l.field_1083,l.field_1086,l.field_1087,'
                    'l.field_1088,l.field_1089,l.field_1091,p.field_1063,p.field_1065,p.field_1066 '
                    'FROM `app_entity_53` l JOIN `app_entity_52` p ON p.id=l.parent_item_id '
                    'WHERE l.field_1083 IN ('+','.join(['%s']*n)+') AND p.field_1063 IN ('+wmarks+') '
                    'AND l.id>%s ORDER BY l.id')
                # Unit is optional in schema; only the underlying product 27/246 is authoritative.
                if 'field_1086' not in line_columns:
                    query=query.replace('l.field_1086,','')
                return query
            rows,more,reason=_read_document_lines(session,products,warehouse_ids,
                query_for_batch,'line_id','crm_native_purchases_for_selected_products',limit)
            result['purchase_lines_more']=more
            result['purchase_read_complete']=not more and reason is None
            if reason:issue.append('purchase_lines_'+reason)
            result['purchases']=[{'line_id':r.get('line_id'),'purchase_id':r.get('parent_item_id'),
                  'product_id':_text(r.get('field_1083')),
                  'warehouse':names.get(_text(r.get('field_1063'))),
                  'warehouse_id':_text(r.get('field_1063')),
                  'ordered_quantity':_quantity(r.get('field_1087')),
                  'ordered_unit':_text(r.get('field_1086')) or None,
                  'canceled_quantity':_quantity(r.get('field_1088')),
                  'agreed_unit_price':_quantity(r.get('field_1089')),
                  'status_code':_text(r.get('field_1065')),'status_name':None,
                  'expected_receipt_date':_date(r.get('field_1066'),tz),
                  # 53/1091 is a planned date, not a received-stock fact.
                  'line_expected_receipt_date':_date(r.get('field_1091'),tz),
                  'line_receipt_date':None,
                  'source_table':PURCHASE_LINES} for r in rows]
    except Exception:
        result['purchase_read_complete']=False
        issue.append('purchase_lines_read_error')

    names_by_code=_choices(session,[(604,x['status_code']) for x in result['orders']]+
                                 [(1065,x['status_code']) for x in result['purchases']])
    for r in result['orders']:r['status_name']=names_by_code.get(('604',r['status_code']))
    for r in result['purchases']:r['status_name']=names_by_code.get(('1065',r['status_code']))
    if issue:
        result['status']='partial';result['reason']=';'.join(issue)
    if result['order_lines_more'] or result['purchase_lines_more']:
        result['status']='partial'
        result['reason']='context_page_limit_reached' if not issue else result['reason']
    return result