"""Native CRM data go through the established inventory capability and agent result."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for p in (APP,CORE):sys.path.insert(0,str(p))
import hub1_inventory_reader as h
from hub1_inventory_enhance import enhance_inventory,native_product_warehouse_signals
from test_entity30_reader import SQLiteSession,scope

class NativeOverlayTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
        self.db.movement(1,'4','153','8',frm=None,dest='101')
        self.db.movement(2,'5','150','3')
        self.db.movement(3,'6','', '7',frm='101',dest='102')
        self.db.movement(4,'7','', '2',frm=None,dest='101')
    def _records(self,sc):
        class R:READERS={'inventory.movements_saved':lambda s,scope:{'records':[{'kind':'partial_stock_movement'}]}}
        h.attach(R)
        return R.READERS['inventory.movements_saved'](self.db,sc)
    def test_existing_reader_is_extended_not_replaced(self):
        r=self._records(scope());self.assertEqual(r['records'][0]['kind'],'partial_stock_movement')
        native=[x for x in r['records'] if x.get('kind')=='crm_entity30_movement']
        self.assertEqual(len(native),4)
        self.assertEqual(native[0]['data']['unit'],'шт')
        self.assertEqual(native[2]['data']['warehouse_from'],'ЮГ')
        self.assertEqual(native[2]['data']['warehouse_to'],'Радуга')
        self.assertNotIn('hub1_inventory_verified',r)
        self.assertEqual(r['hub1_native_entity30'][0]['status'],'ok')
        self.assertEqual(len([x for x in r['records'] if x.get('kind')=='crm_entity30_page']),1)
    def test_management_shows_native_facts(self):
        sc=scope();report=self._records(sc)
        result=enhance_inventory({'headline':'Базовый обзор','priorities':[]},
            {'execution':{'request_scope':sc},'evidence':{'records':report['records']}})
        self.assertIn('приход 1',result['headline'])
        self.assertEqual(result['hub1_native_entity30_summary']['by_physical_type']['6'],1)
        self.assertEqual(result['hub1_native_product_warehouse_signals'][0]['unit'],'шт')
        self.assertEqual(len(result['hub1_native_product_warehouse_signals']),2)
        self.assertFalse(result['priorities'][0]['hub1_proposal']['can_execute'])
    def test_transfer_between_two_warehouses_one_primary_record(self):
        sc=scope();report=self._records(sc)
        out=native_product_warehouse_signals(report['records'],sc)
        a=next(x for x in out if x['warehouse']=='ЮГ')
        b=next(x for x in out if x['warehouse']=='Радуга')
        self.assertEqual(a['transfer_out_units'],'7')
        self.assertEqual(b['transfer_in_units'],'7')
        self.assertEqual(a['source_movement_ids'].count(3),1)
    def test_absent_native_table_preserves_baseline(self):
        db=SQLiteSession(native=False);self.addCleanup(db.con.close)
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[{'kind':'partial_stock_movement'}]}}
        h.attach(R);data=R.READERS['inventory.movements_saved'](db,scope())
        self.assertEqual(data['records'][0]['kind'],'partial_stock_movement')
        self.assertEqual(data['hub1_native_entity30'][0]['status'],'error')
        self.assertEqual(len([x for x in data['records'] if x['kind']=='crm_entity30_movement']),0)

if __name__=='__main__':unittest.main()