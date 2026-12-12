"""Existing CRM orders/purchases by product and warehouse, with no new storage."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_entity30_reader as n
from hub1_stock_context import read_stock_context
from test_entity30_reader import SQLiteSession,scope


class StockContextTests(unittest.TestCase):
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
                                             (102,56,'28','8',703,'102'),
                                             (103,57,'27','99',703,'103');
            INSERT INTO app_entity_52 VALUES (55,'101',901,1798761600),
                                             (56,'102',901,1798761600),
                                             (57,'103',901,1798761600);
            INSERT INTO app_entity_53 VALUES (201,55,'27','108','12','2','189.50',0),
                                             (202,56,'28','119','15','0','30',0),
                                             (203,57,'27','108','33','0','39',0);
        ''')
        self.db.movement(1,'5','150','2',prod='27',frm='101')

    def read(self,s=None,limit=250):
        s=s or scope(warehouses=['ЮГ'])
        native=n.read_entity30_movements(self.db,s)
        return read_stock_context(self.db,s,native,limit=limit)

    def test_existing_purchase_and_order_fields_with_status_names(self):
        out=self.read()
        self.assertEqual(out['status'],'ok')
        self.assertEqual(len(out['orders']),1)
        self.assertEqual(len(out['purchases']),1)
        o=out['orders'][0]
        p=out['purchases'][0]
        self.assertEqual((o['line_id'],o['order_id'],o['product_id'],o['warehouse']), (101,55,'27','ЮГ'))
        self.assertEqual(o['status_name'],'Выдан')
        self.assertEqual(o['ordered_quantity'],'5')
        self.assertEqual((p['purchase_id'],p['line_id'],p['warehouse']), (55,201,'ЮГ'))
        self.assertEqual(p['status_name'],'Отправлено')
        self.assertEqual(p['ordered_quantity'],'12')
        self.assertEqual(p['canceled_quantity'],'2')
        self.assertEqual(p['agreed_unit_price'],'189.50')
        self.assertIsNone(p['line_receipt_date'])
        self.assertIsNone(p['line_expected_receipt_date'])
        self.assertEqual(p['ordered_unit'],'108')
        self.assertTrue(out['purchase_read_complete'])
        self.assertEqual(p['expected_receipt_date'],'01.01.2027')
        self.assertTrue(out['read_only'])
        self.assertFalse(out['can_execute'])
        self.assertTrue(out['snapshot_not_period_total'])

    def test_expected_line_date_is_not_actual_receipt(self):
        self.db.con.execute('UPDATE app_entity_53 SET field_1091=1798761600 WHERE id=201')
        p=self.read()['purchases'][0]
        self.assertEqual(p['line_expected_receipt_date'],'01.01.2027')
        self.assertIsNone(p['line_receipt_date'])

    def test_foreign_product_and_warehouse_are_not_read(self):
        out=self.read()
        self.assertEqual([x['product_id'] for x in out['orders']],['27'])
        self.assertEqual([x['warehouse'] for x in out['purchases']],['ЮГ'])
        self.assertTrue(all('field_602 IN (' in q or 'field_1083 IN (' in q
                            for q,args,label in self.db.log if label in
                            ('crm_native_orders_for_selected_products','crm_native_purchases_for_selected_products')))
        self.assertFalse(any('app_entity_33' in q or 'app_entity_35' in q for q,_,_ in self.db.log))

    def test_explicit_product_filter_works_with_empty_movement_page(self):
        s=scope(warehouses=['Радуга'],objects=['28'])
        out=self.read(s)
        self.assertEqual(len(out['orders']),1)
        self.assertEqual(out['orders'][0]['product_id'],'28')
        self.assertEqual(out['purchases'][0]['product_id'],'28')

    def test_purchase_page_size_is_not_total_limit(self):
        self.db.con.execute('INSERT INTO app_entity_53 VALUES(204,55,\'27\',\'108\',\'1\',\'0\',\'39\',0)')
        self.db.con.execute('INSERT INTO app_entity_53 VALUES(205,55,\'27\',\'108\',\'1\',\'0\',\'39\',0)')
        out=self.read(limit=2)
        self.assertEqual([x['line_id'] for x in out['purchases']],[201,204,205])
        self.assertFalse(out['purchase_lines_more'])
        self.assertEqual(out['status'],'ok')
        self.assertEqual(len([q for q,_,label in self.db.log
            if label=='crm_native_purchases_for_selected_products']),2)

    def test_purchase_interruption_is_partial_not_zero(self):
        for i in (204,205):
            self.db.con.execute('INSERT INTO app_entity_53 VALUES(?,?,?,?,?,?,?,?)',
                (i,55,'27','108','1','0','39',0))
        query=self.db.query
        def fail(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_purchases_for_selected_products' and args[-1]>0:
                raise RuntimeError('read budget exhausted')
            return query(sql,args,limit,label)
        self.db.query=fail
        out=self.read(limit=2)
        self.assertEqual([x['line_id'] for x in out['purchases']],[201,204])
        self.assertTrue(out['purchase_lines_more'])
        self.assertFalse(out['purchase_read_complete'])
        self.assertEqual(out['status'],'partial')
        self.assertIn('purchase_lines_read_error',out['reason'])

    def test_existing_movements_survive_missing_document_table(self):
        self.db.con.execute('DROP TABLE app_entity_52')
        out=self.read()
        self.assertEqual(out['status'],'partial')
        self.assertEqual(len(out['orders']),1)
        self.assertEqual(out['purchases'],[])
        self.assertIn('purchase_line_fields_unavailable',out['reason'])
        self.assertFalse(out['purchase_read_complete'])

    def test_request_cannot_extend_inventory_rights(self):
        self.assertEqual(read_stock_context(self.db,scope(domain='direct'),[])['status'],'denied')
        self.assertEqual(read_stock_context(self.db,scope(),[],limit=0)['status'],'denied')
        self.assertEqual(read_stock_context(self.db,scope(),[])['status'],'unavailable')

if __name__=='__main__':unittest.main()