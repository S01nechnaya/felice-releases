"""FELICE HUB 1.0 stock reads use existing CRM entities, not copied ledgers.

This wrapper preserves the existing inventory capability and makes entity 30
movements primary. The warehouse/account scope still comes from HUB permissions.
No tables, stock documents, purchases or external services are changed.
"""
from __future__ import annotations

from hub1_entity30_reader import read_entity30_movements


def attach(readers):
    capability='inventory.movements_saved'
    current=readers.READERS.get(capability)
    if current is None:
        raise RuntimeError('Published HUB inventory capability unavailable')
    if getattr(current,'_hub1_inventory_attached',False):return

    def wrapped(session,scope):
        # The older sales-line reader is a useful auxiliary view, but never a
        # prerequisite for reading the real CRM warehouse journal.
        try:baseline=current(session,scope)
        except Exception:baseline={'status':'partial','records':[],'metrics':[],
                'limitations':['Старый источник строк продаж недоступен.']}
        native=read_entity30_movements(session,scope)
        output=dict(baseline)
        output['hub1_native_entity30']=native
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
                    'complete_read':period.get('complete_read')}})
        output['records']=records
        output['native_movement_page_count']=len(native)
        output['read_only']=True
        return output

    wrapped._hub1_inventory_attached=True
    readers.READERS[capability]=wrapped