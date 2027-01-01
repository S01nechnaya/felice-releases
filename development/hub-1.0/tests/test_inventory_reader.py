"""The primary warehouse capability reads CRM entity 30 without shadow tables."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_inventory_reader as h
from test_entity30_reader import SQLiteSession,scope

class StockCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
    def test_existing_capability_and_native_records(self):
        self.db.movement(1)
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[{'kind':'partial_stock_movement'}]}}
        h.attach(R);f=R.READERS['inventory.movements_saved'];h.attach(R)
        self.assertIs(f,R.READERS['inventory.movements_saved'])
        r=f(self.db,scope())
        self.assertEqual(r['records'][0]['kind'],'partial_stock_movement')
        self.assertEqual(r['records'][1]['kind'],'crm_entity30_movement')
        self.assertEqual(r['records'][1]['data']['unit'],'шт')
        self.assertEqual(r['hub1_native_entity30'][0]['status'],'ok')
        self.assertFalse(any('hub_inventory_verified_' in x[0] for x in self.db.log))
    def test_missing_sales_lines_does_not_block_crm(self):
        self.db.movement(1)
        def fail(s,sc):raise RuntimeError('missing legacy table')
        class R:READERS={'inventory.movements_saved':fail}
        h.attach(R);data=R.READERS['inventory.movements_saved'](self.db,scope())
        self.assertEqual(len([x for x in data['records'] if x['kind']=='crm_entity30_movement']),1)
        self.assertEqual(data['native_movement_page_count'],1)
    def test_absent_native_table_is_technical_error_without_hiding_baseline(self):
        db=SQLiteSession(native=False);self.addCleanup(db.con.close)
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[{'kind':'partial_stock_movement'}]}}
        h.attach(R);data=R.READERS['inventory.movements_saved'](db,scope())
        self.assertEqual(data['records'][0]['kind'],'partial_stock_movement')
        self.assertEqual(data['hub1_native_entity30'][0]['status'],'error')
    def test_exact_warehouse_names_no_numeric_map(self):
        self.db.movement(1,frm='101');self.db.movement(2,frm='102')
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
        h.attach(R);data=R.READERS['inventory.movements_saved'](self.db,scope(warehouses=['Радуга']))
        ids=[x['data']['movement_id'] for x in data['records'] if x['kind']=='crm_entity30_movement']
        self.assertEqual(ids,[2])

if __name__=='__main__':unittest.main()