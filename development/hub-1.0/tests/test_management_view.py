"""Read-only source projection for PHP history table, no database writes."""
from pathlib import Path
import sys
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_management_view as view
import hub1_inventory_reader as reader
from test_entity30_reader import SQLiteSession,scope as raw_scope


class ManagementHistoryViewTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
        self.sc=raw_scope(dataset='crm_hardware_materials')
        class R:READERS={'inventory.movements_saved':lambda ses,sc:{'status':'ok','records':[],'metrics':[],'limitations':[]}}
        reader.attach(R)
        self.R=R

    def _records(self):
        return self.R.READERS['inventory.movements_saved'](self.db,self.sc)['records']

    def test_native_scope_renders_source_fields_and_case_schema_unchanged(self):
        self.db.movement(1,qty='7');self.db.link(1,330)
        result={'execution':{'request_scope':self.sc,'scope_hash':'a'*64},'evidence':{'records':self._records()}}
        original={'schema':'felice.management.priorities.v1','headline':'existing','priorities':[]}
        enriched=view.attach_review(original,result)
        self.assertEqual(original,{'schema':'felice.management.priorities.v1','headline':'existing','priorities':[]})
        self.assertEqual(enriched['schema'],'felice.management.priorities.v1')
        history=enriched['hub1_inventory_history']
        self.assertEqual(history['source'],'app_entity_30')
        self.assertEqual(history['rows'][0]['movement_id'],1)
        self.assertEqual(history['rows'][0]['product'],'Петля мебельная')
        self.assertEqual(history['rows'][0]['from'],'ЮГ')
        self.assertEqual(history['rows'][0]['invoices'],['330'])
        self.assertTrue(history['read_only'])
        self.assertFalse(history['can_execute'])
        self.assertEqual(history['after_id'],0)
        self.assertEqual(history['scope_hash'],'a'*64)
        self.assertEqual(history['product_filter'],self.sc.get('objects') or [])

    def test_page_navigation_keeps_cursor_and_does_not_inflate_counts(self):
        for i in range(1,261):self.db.movement(i)
        items=self._records()
        v=view.stock_history({'execution':{'request_scope':self.sc,'scope_hash':'a'*64},'evidence':{'records':items}})
        self.assertEqual(v['source_rows_in_response'],260)
        self.assertEqual(v['shown_rows'],220)
        self.assertFalse(v['has_more_in_source'])
        self.assertIsNone(v['pages'][0]['next_after_id'])
        self.assertTrue(v['pages'][0]['complete_read'])
        self.assertTrue(v['limited_on_screen'])
        self.assertEqual(v['display_next_after_id'],220)
        self.assertEqual([x['movement_id'] for x in v['rows']],list(range(1,221)))

    def test_partial_source_cursor_survives_separate_display_limit(self):
        for i in range(1,310):self.db.movement(i)
        query=self.db.query
        def fail(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_movement_page' and args[-1]>0:
                raise RuntimeError('isolated read failure')
            return query(sql,args,limit,label)
        self.db.query=fail
        v=view.stock_history({'execution':{'request_scope':self.sc},'evidence':{'records':self._records()}})
        self.assertEqual(v['source_rows_in_response'],250)
        self.assertEqual(v['shown_rows'],220)
        self.assertTrue(v['has_more_in_source'])
        self.assertFalse(v['pages'][0]['complete_read'])
        self.assertEqual(v['pages'][0]['next_after_id'],250)
        self.assertEqual(v['display_next_after_id'],220)
        self.assertEqual([x['movement_id'] for x in v['rows']],list(range(1,221)))

    def test_wrong_dataset_account_and_provenance_never_enter_view(self):
        self.db.movement(1)
        good=self._records()
        forged=dict(good[0]);forged['dataset']='other-account'
        changed=dict(good[0]);changed['provenance']={'table':'hub_sales_lines'}
        rejected=dict(good[0]);rejected['period']={'from':'2026-10-01','to':'2026-10-31'}
        data={'execution':{'request_scope':self.sc,'scope_hash':'a'*64},'evidence':{'records':[forged,changed,rejected]}}
        self.assertIsNone(view.stock_history(data))
        self.assertIsNone(view.stock_history({'execution':{'request_scope':{**self.sc,'domain':'direct'}},'evidence':{'records':good}}))

    def test_escape_boundary_raw_user_data_must_be_only_data(self):
        self.db.movement(1)
        records=self._records()
        records[0]['data']['product_name']='<script>alert(1)</script>'
        v=view.stock_history({'execution':{'request_scope':self.sc,'scope_hash':'a'*64},'evidence':{'records':records}})
        self.assertEqual(v['rows'][0]['product'],'<script>alert(1)</script>')
        self.assertFalse(v['can_execute'])

    def test_empty_page_and_missing_source_not_invented(self):
        self.db.movement(1)
        rows=self._records()
        sc={**self.sc, 'entity30_after_id':90}
        v=view.stock_history({'execution':{'request_scope':sc},'evidence':{'records':rows}})
        self.assertIsNotNone(v)
        self.assertEqual(v['after_id'],90)
        self.assertEqual(v['shown_rows'],1)
        self.assertIsNone(view.stock_history({'execution':{'request_scope':self.sc,'scope_hash':'a'*64},'evidence':{'records':[]}}))

if __name__=='__main__':unittest.main()