"""Native source integration into the existing authorized stock reader and strategy."""
from pathlib import Path
import sys
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for p in (APP,CORE):sys.path.insert(0,str(p))
import hub1_inventory_reader as h
import hub1_inventory_enhance as enh
from test_entity30_reader import SQLiteSession,scope


class NativeOverlayTests(unittest.TestCase):
    def setUp(self):
        self.s=SQLiteSession();self.addCleanup(self.s.con.close)
        self.s.movement(1,'4','153','8',frm=None,dest='101')
        self.s.movement(2,'5','150','3')
        self.s.movement(3,'6','', '7',frm='101',dest='102')
        self.s.movement(4,'7','', '2',frm=None,dest='101')

    def test_existing_reader_is_not_replaced_and_native_rows_exposed(self):
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'status':'partial','records':[
            {'kind':'partial_stock_movement','data':{'source':'saved_sales_lines'}}]}}
        h.attach(R)
        report=R.READERS['inventory.movements_saved'](self.s,scope())
        self.assertEqual(report['records'][0]['kind'],'partial_stock_movement')
        native=[r for r in report['records'] if r['kind']=='crm_entity30_movement']
        self.assertEqual(len(native),4)
        self.assertEqual(native[1]['data']['movement_id'],2)
        self.assertEqual(native[2]['data']['movement_kind'],'transfer')
        self.assertEqual(report['hub1_native_entity30'][0]['status'],'observed_complete')
        self.assertEqual(report['hub1_inventory_verified'][0]['status'],'missing')
        self.assertTrue(all(not r['data'].get('stock_quantity') for r in native))

    def test_inventory_management_summarizes_primary_native_records(self):
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
        h.attach(R)
        read=R.READERS['inventory.movements_saved'](self.s,scope())
        recs=[]
        for i,r in enumerate(read['records']):
            recs.append(dict(r,evidence_id='proof-'+str(i)))
        result={'execution':{'request_scope':scope()},'evidence':{'records':recs}}
        base={'headline':'Складские строки сохранённого источника','priorities':[]}
        enriched=enh.enhance_inventory(base,result)
        info=enriched['hub1_native_entity30_summary']
        self.assertEqual(info['movement_count_observed'],4)
        self.assertEqual(info['observed_sale_issue_count'],1)
        self.assertEqual(info['by_physical_type']['6'],1)
        self.assertIsNone(info['purchase_quantity'])
        self.assertNotIn('прогноз',enriched['headline'].lower())

    def test_native_per_product_warehouse_signals_from_primary_movements(self):
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
        h.attach(R)
        details=R.READERS['inventory.movements_saved'](self.s,scope())
        ctx={'execution':{'request_scope':scope()},
             'evidence':{'records':[dict(x,evidence_id='native-test-'+str(i))
                                    for i,x in enumerate(details['records'])]}}
        signals=enh.enhance_inventory({'headline':'Было','priorities':[]},ctx)['hub1_native_product_warehouse_signals']
        bywh={x['warehouse']:x for x in signals}
        self.assertEqual(bywh['ЮГ']['sale_issue_units_observed'],'3')
        self.assertEqual(bywh['ЮГ']['receipt_units'],'8')
        self.assertEqual(bywh['ЮГ']['transfer_out_units'],'7')
        self.assertEqual(bywh['Радуга']['transfer_in_units'],'7')
        self.assertEqual(bywh['ЮГ']['recent_supplier_receipt_price']['accounting_unit_price'],'120')
        self.assertIsNone(bywh['ЮГ']['purchase_quantity'])
        self.assertFalse(bywh['ЮГ']['unit_verified'])

    def test_empty_source_no_synthetic_zero_management(self):
        s=SQLiteSession();self.addCleanup(s.con.close)
        report=h.read_entity30_movements(s,scope()) if hasattr(h,'read_entity30_movements') else []
        self.assertIsNone(report[0]['customer_issue_quantity'])
        self.assertIn(report[0]['status'],('partial','ambiguous'))
        # When even the date representation cannot be sampled, no zero is proven.
        self.assertEqual(report[0]['movements'],[])

if __name__=='__main__':unittest.main()