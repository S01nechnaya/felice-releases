"""Integrated CRM 30/27/29 plus native order (37) and procurement (52/53) facts."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for path in (APP,CORE):sys.path.insert(0,str(path))
import hub1_inventory_reader
from hub1_inventory_enhance import enhance_inventory
from test_entity30_reader import SQLiteSession,scope


class NativeDocumentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
        self.db.con.executescript('''
            CREATE TABLE app_entity_37(id INTEGER PRIMARY KEY,parent_item_id INTEGER,
              field_602 TEXT,field_606 TEXT,field_604 INTEGER,field_616 TEXT);
            CREATE TABLE app_entity_52(id INTEGER PRIMARY KEY,field_1063 TEXT,
              field_1065 INTEGER,field_1066 BIGINT);
            CREATE TABLE app_entity_53(id INTEGER PRIMARY KEY,parent_item_id INTEGER,
              field_1083 TEXT,field_1086 TEXT,field_1087 TEXT,field_1088 TEXT,
              field_1089 TEXT,field_1091 BIGINT);
            CREATE TABLE app_fields_choices(id INTEGER,fields_id INTEGER,name TEXT);
            INSERT INTO app_fields_choices VALUES (703,604,'Выдан'),(901,1065,'Отправлено');
            INSERT INTO app_entity_37 VALUES (101,55,'27','5',703,'101'),
                                             (102,56,'27','8',703,'102');
            INSERT INTO app_entity_52 VALUES (55,'101',901,1798761600),
                                             (56,'102',901,1798761600);
            INSERT INTO app_entity_53 VALUES (201,55,'27','108','12','2','189.50',0),
                                             (202,56,'27','108','15','0','30',0);
        ''')
        self.db.movement(1,'5','150','2',prod='27',frm='101')
        self.db.con.execute("UPDATE app_entity_27 SET field_718='2' WHERE id=27")
        class R:
            READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
        self.registry=R
        hub1_inventory_reader.attach(R)

    def read(self,s=None):
        sc=s or scope(warehouses=['ЮГ'])
        return self.registry.READERS['inventory.movements_saved'](self.db,sc)

    def test_orders_purchases_integrate_without_changing_primary_movements(self):
        raw=self.read()
        self.assertEqual(len([r for r in raw['records'] if r.get('kind')=='crm_entity30_movement']),1)
        self.assertEqual(len([r for r in raw['records'] if r.get('kind')=='crm_order_line']),1)
        self.assertEqual(len([r for r in raw['records'] if r.get('kind')=='crm_purchase_line']),1)
        ctx=raw['hub1_native_stock_context']
        self.assertEqual(ctx['orders'][0]['status_name'],'Выдан')
        self.assertEqual(ctx['purchases'][0]['purchase_id'],55)
        self.assertTrue(ctx['read_only'])
        self.assertFalse(ctx['can_execute'])
        self.assertEqual(len(ctx['purchases']),1)

    def test_management_priority_uses_crm_threshold_and_shows_existing_purchase(self):
        sc=scope(warehouses=['ЮГ'])
        raw=self.read(sc)
        result=enhance_inventory({'headline':'Было','priorities':[]},
              {'execution':{'request_scope':sc},'evidence':{'records':raw['records']}})
        first=result['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(first['stock_quantity'],'2')
        self.assertEqual(first['critical_stock'],'5')
        self.assertTrue(first['below_critical_stock'])
        self.assertEqual(first['gap_to_critical_stock'],'3')
        self.assertEqual(first['order_line_count_on_page'],1)
        self.assertEqual(first['purchase_line_count_on_page'],1)
        self.assertEqual(result['hub1_native_order_purchase_context']['purchases'][0]['agreed_unit_price'],'189.50')
        self.assertEqual(result['hub1_native_order_purchase_context']['purchase_lines_on_page'],1)
        self.assertIn('Сверить имеющуюся закупку №55',result['priorities'][0]['action'])
        self.assertIn('закупочных позиций: 1',result['priorities'][0]['rationale'])
        self.assertIsNone(result['priorities'][0]['hub1_proposal']['purchase_quantity'])
        self.assertFalse(result['priorities'][0]['hub1_proposal']['can_execute'])
        self.assertTrue(result['hub1_native_history_pages'][0]['read_only'])

    def test_context_does_not_cross_warehouse(self):
        sc=scope(warehouses=['Радуга'])
        self.db.movement(2,'5','150','3',frm='102',prod='27')
        raw=self.read(sc)
        ctx=raw['hub1_native_stock_context']
        self.assertEqual([x['line_id'] for x in ctx['orders']],[102])
        self.assertEqual([x['line_id'] for x in ctx['purchases']],[202])
        built=enhance_inventory({'headline':'Было','priorities':[]},
            {'execution':{'request_scope':sc},'evidence':{'records':raw['records']}})
        self.assertEqual(built['hub1_native_product_warehouse_signals'][0]['warehouse'],'Радуга')
        self.assertFalse(built['hub1_native_product_warehouse_signals'][0]['below_critical_stock'])

    def test_missing_orders_and_purchases_do_not_hide_movement(self):
        self.db.con.execute('DROP TABLE app_entity_52')
        self.db.con.execute('DROP TABLE app_entity_37')
        raw=self.read()
        self.assertEqual(raw['hub1_native_stock_context']['status'],'partial')
        self.assertEqual(len([x for x in raw['records'] if x.get('kind')=='crm_entity30_movement']),1)
        self.assertTrue(raw['read_only'])

if __name__=='__main__':unittest.main()