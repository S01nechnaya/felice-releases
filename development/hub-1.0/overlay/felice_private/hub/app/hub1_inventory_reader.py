"""FELICE HUB 1.0 stock reads use existing CRM entities, not copied ledgers.

This wrapper preserves the existing inventory capability and makes entity 30
movements primary. The warehouse/account scope still comes from HUB permissions.
No tables, stock documents, purchases or external services are changed.
"""
from __future__ import annotations

from hub1_entity30_reader import read_entity30_movements, read_opening_balances, read_idle_catalog
from hub1_stock_context import read_stock_context


def _lookup_labels(session, table, column, ids, warnings, *, parent=False):
    """Optional current CRM headings, queried only for already observed IDs."""
    ids=sorted({str(i) for i in ids if str(i).isascii() and str(i).isdigit() and int(i)>0})
    result={}
    if not ids:return result
    fields=['id',column]+(['parent_item_id'] if parent else [])
    try:
        if not set(fields)<=session.columns(table):
            warnings.add(table+'_heading_unavailable')
            return result
        for offset in range(0,len(ids),200):
            batch=ids[offset:offset+200]
            rows,cut=session.query('SELECT '+','.join(fields)+' FROM `'+table+'` WHERE id IN ('+
                ','.join(['%s']*len(batch))+') ORDER BY id',batch,limit=len(batch)+1,
                label='crm_native_heading_'+table)
            if cut:
                warnings.add(table+'_heading_partial')
                continue
            for row in rows:
                name=str(row.get(column) or '').strip()
                if name:
                    result[str(row['id'])]=(name,str(row.get('parent_item_id') or ''))
    except Exception:
        warnings.add(table+'_heading_unavailable')
    if len(result)!=len(ids):
        warnings.add(table+'_heading_incomplete')
    return result


def _enrich_headings(session, native):
    # After the quantitative reads: optional headings never consume the
    # budget needed by movements, opening balances, catalog or legacy reader.
    rows=[row for page in native for row in page.get('movements',[])]
    warnings=set()
    categories=_lookup_labels(session,'app_entity_25','field_220',
        [m.get('category_id') for m in rows],warnings)
    subcategories=_lookup_labels(session,'app_entity_26','field_224',
        [m.get('subcategory_id') for m in rows],warnings,parent=True)
    suppliers=_lookup_labels(session,'app_entity_33','field_329',
        [m.get('supplier_id') for m in rows if not m.get('supplier_attribution_reason')],warnings)
    for m in rows:
        # Never reuse headings from a saved prefix after a new read.
        m['category_name']=categories.get(str(m.get('category_id')),(None,''))[0]
        sub=subcategories.get(str(m.get('subcategory_id')))
        m['subcategory_name']=sub[0] if sub and sub[1]==str(m.get('category_id')) else None
        if sub and m['subcategory_name'] is None:
            warnings.add('subcategory_parent_mismatch')
        m['supplier_name']=suppliers.get(str(m.get('supplier_id')),(None,''))[0] if not m.get('supplier_attribution_reason') else None
    if warnings:
        for page in native:
            page['warnings']=sorted(set(page.get('warnings') or [])|warnings)


def attach(readers):
    capability='inventory.movements_saved'
    current=readers.READERS.get(capability)
    if current is None:
        raise RuntimeError('Published HUB inventory capability unavailable')
    if getattr(current,'_hub1_inventory_attached',False):return

    def wrapped(session,scope):
        # The older sales-line reader is a useful auxiliary view, but never a
        # prerequisite for reading the real CRM warehouse journal.
        # Give the native journal first use of the existing shared read budget.
        # UI pages do not determine the analytical range.
        # Only the management host attaches an owner-validated checkpoint.
        native=read_entity30_movements(session,scope,resume=getattr(session,'_hub1_inventory_resume',None))
        # Give an owned catalog continuation first use of the remaining budget.
        # Ordinary first reads keep the existing priority for opening balances.
        catalog_resume=getattr(session,'_hub1_catalog_resume',None)
        idle=read_idle_catalog(session,scope,native,resume=catalog_resume) if catalog_resume else None
        # Re-read opening aggregates after any owner-scoped continuation;
        # never reuse an old opening balance from a saved cursor.
        for period in native:
            period['opening_balances']=read_opening_balances(session,period)
        if idle is None:
            idle=read_idle_catalog(session,scope,native)
        # Catalog facts identify additional pairs, not artificial movements.
        # Preserve the priority of the existing movement aggregates and use
        # only remaining read budget for the independent idle openings.
        for period in native:
            matching=[p for p in idle if p['period']==period.get('period') and p['movement_complete']]
            if len(matching)==1:
                period['opening_balances'].extend(
                    read_opening_balances(session,period,idle_facts=matching[0]['facts']))
        # Include the observed idle catalogue in the same read-only document
        # query. Its context cannot take budget away from physical balances.
        context=read_stock_context(session,scope,native,idle_pages=idle)
        try:baseline=current(session,scope)
        except Exception:baseline={'status':'partial','records':[],'metrics':[],
                'limitations':['Старый источник строк продаж недоступен.']}
        _enrich_headings(session,native)
        output=dict(baseline)
        output['hub1_native_entity30']=native
        output['hub1_native_stock_context']=context
        records=list(output.get('records') or [])
        for period in native:
            for row in period.get('movements') or []:
                records.append({'kind':'crm_entity30_movement','source':'inventory',
                    'account_id':scope.get('account_id'),
                    'account_external_id':scope.get('account_external_id'),
                    'dataset':scope.get('dataset'),'object_id':row.get('product_id'),
                    'period':period.get('period'),
                    'provenance':{'kind':'crm_native','table':'app_entity_30'},
                    'data':row})
            records.append({'kind':'crm_entity30_page','source':'inventory',
                'account_id':scope.get('account_id'),'dataset':scope.get('dataset'),
                'period':period.get('period'),'provenance':{'table':'app_entity_30'},
                'data':{'status':period.get('status'),'has_more':period.get('has_more'),
                    'next_after_id':period.get('next_after_id'),
                    'complete_read':period.get('complete_read'),
                    'reason':period.get('reason'),'paging':period.get('paging'),
                    'warehouse_names':period.get('warehouse_names'),'timezone':period.get('timezone'),
                    'opening_balances':period.get('opening_balances',[]),
                    'resumed_verified_rows':period.get('resumed_verified_rows',0),
                    'resume_job_id':period.get('resume_job_id'),
                    'warnings':list(period.get('warnings') or [])}})
        for kind,table,items in (
                ('crm_order_line','app_entity_37',context.get('orders') or []),
                ('crm_purchase_line','app_entity_53',context.get('purchases') or [])):
            for row in items:
                records.append({'kind':kind,'source':'inventory',
                    'account_id':scope.get('account_id'),
                    'account_external_id':scope.get('account_external_id'),
                    'dataset':scope.get('dataset'),'object_id':row.get('product_id'),
                    'period':None,'provenance':{'kind':'crm_native','table':table},
                    'data':row})
        records.append({'kind':'crm_stock_context_page','source':'inventory',
            'account_id':scope.get('account_id'),
            'account_external_id':scope.get('account_external_id'),
            'dataset':scope.get('dataset'),'object_id':None,'period':None,
            'provenance':{'kind':'crm_native','table':'app_entity_37+app_entity_53'},
            'data':{'status':context['status'],'reason':context['reason'],
                'order_lines_more':context['order_lines_more'],
                'purchase_lines_more':context['purchase_lines_more'],
                'purchase_read_complete':context['purchase_read_complete'],
                'purchase_product_ids':context.get('purchase_product_ids',[])}})
        for page in idle:
            for fact in page['facts']:
                records.append({'kind':'crm_entity27_stock_without_movement','source':'inventory',
                    'account_id':scope.get('account_id'),'account_external_id':scope.get('account_external_id'),
                    'dataset':scope.get('dataset'),'object_id':fact['product_id'],
                    'period':page['period'],'provenance':{'kind':'crm_native','table':'app_entity_27'},
                    'data':fact})
            records.append({'kind':'crm_entity27_idle_page','source':'inventory',
                'account_id':scope.get('account_id'),'account_external_id':scope.get('account_external_id'),
                'dataset':scope.get('dataset'),'object_id':None,'period':page['period'],
                'provenance':{'kind':'crm_native','table':'app_entity_27'},
                'data':{k:v for k,v in page.items() if k not in ('period','facts')}})
        output['records']=records
        if any(not period.get('complete_read') for period in native):
            output['status']='partial' if records else output.get('status','error')
            output['limitations']=list(output.get('limitations') or [])+[
                'История движений CRM прочитана не полностью; итоги относятся к полученным строкам, прогноз полного периода не рассчитан.']
            output['truncated']=bool(output.get('truncated') or any(p.get('has_more') for p in native))
        if any(p['movement_complete'] and not p['catalog_complete'] for p in idle):
            output['status']='partial'
            output['limitations']=list(output.get('limitations') or [])+[
                'Отдельное чтение номенклатуры без датированных движений неполное; покрытие движений не изменено.']
        output['native_movement_page_count']=len(native)
        output['read_only']=True
        return output

    wrapped._hub1_inventory_attached=True
    readers.READERS[capability]=wrapped
