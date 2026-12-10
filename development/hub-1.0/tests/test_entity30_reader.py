"""Native CRM entity30 assertions; isolated SQLite, no production or CRM API."""
from __future__ import annotations
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
import sys
import sqlite3
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
sys.path.insert(0,str(APP))
import hub1_entity30_reader as n


def scope(a='2026-09-01',b='2026-09-30',**kw):
    s={'domain':'inventory','source':'inventory','dataset':'catalog',
       'warehouses':['ЮГ','Радуга'],
       'entity30_warehouse_ids':{'ЮГ':'101','Радуга':'102'},
       'entity30_timezone':'Asia/Yekaterinburg',
       'entity30_timezone_verified':True,
       'periods':[{'from':a,'to':b}],'objects':[]}
    s.update(kw)
    return s


class SQLiteSession:
    def __init__(self,*,native=True,documents=True,catalog=True,epoch=False,cap=1000):
        self.con=sqlite3.connect(':memory:')
        self.con.row_factory=sqlite3.Row
        self.log=[];self.cap=cap;self.epoch=epoch
        if native:
            self.con.execute('''CREATE TABLE app_entity_30 (
                id INTEGER PRIMARY KEY, field_264 TEXT, field_265 TEXT, field_266 TEXT,
                field_267 TEXT, field_270 TEXT, field_271 TEXT, field_277 TEXT,
                field_906 TEXT, field_711 TEXT)''')
        if documents:
            self.con.execute('''CREATE TABLE app_related_items_30_31 (
                entity_30_items_id INTEGER, entity_31_items_id INTEGER)''')
        if catalog:
            self.con.execute('''CREATE TABLE app_entity_27 (
                id INTEGER PRIMARY KEY,field_236 TEXT,field_233 TEXT,field_237 TEXT,field_896 TEXT)''')
            self.con.execute('INSERT INTO app_entity_27(id,field_236) VALUES(27,?)',('SKU-27',))

    def columns(self,table):
        try:return frozenset(x[0] for x in self.con.execute(f'SELECT * FROM `{table}` WHERE 1=0').description)
        except sqlite3.Error as e:raise RuntimeError('missing schema') from e

    def query(self,sql,args=(),limit=None,label='saved_read'):
        assert sql.strip().upper().startswith('SELECT ') and ';' not in sql
        self.log.append((sql,tuple(args),label))
        cap=min(self.cap,limit or self.cap)
        cur=self.con.execute(sql.replace('%s','?')+' LIMIT '+str(cap),tuple(args))
        vals=[dict(r) for r in cur.fetchall()]
        return vals,len(vals)>=cap

    def movement(self,id,phys='5',meaning='150',qty='2',frm='101',dest=None,day='2026-09-05',article=None,prod='27'):
        stamp=day
        if self.epoch:
            stamp=str(int(datetime.fromisoformat(day+'T11:00:00').replace(tzinfo=ZoneInfo('Asia/Yekaterinburg')).timestamp()))
        self.con.execute('INSERT INTO app_entity_30 VALUES(?,?,?,?,?,?,?,?,?,?)',
            (id,prod,qty,'120',phys,frm,dest,stamp,meaning,article))

    def link(self,movement_id,invoice_id):
        self.con.execute('INSERT INTO app_related_items_30_31 VALUES (?,?)',(movement_id,invoice_id))

class Entity30Tests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)

    def test_native_four_physical_types_preserved_and_related_invoice(self):
        self.db.movement(1,'4','153','8',frm=None,dest='101')
        self.db.movement(2,'5','150','3')
        self.db.movement(3,'6','', '7',frm='101',dest='102')
        self.db.movement(4,'7','', '1',frm=None,dest='101')
        self.db.link(2,887)
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['status'],'observed_complete')
        self.assertEqual(p['movement_count'],4)
        self.assertEqual(p['counts_by_physical_type'],{'4':1,'5':1,'6':1,'7':1})
        self.assertEqual(p['customer_issue_quantity'],'3')
        self.assertEqual([x['movement_kind'] for x in p['movements']],
            ['supplier_receipt','issue_to_customer','transfer','revision'])
        self.assertEqual(p['movements'][1]['document_ids'],['887'])
        self.assertEqual(p['movements'][1]['article'],'SKU-27')
        self.assertEqual(p['movements'][2]['warehouse_from'],'ЮГ')
        self.assertEqual(p['movements'][2]['warehouse_to'],'Радуга')
        self.assertTrue(all(x['unit'] is None for x in p['movements']))

    def test_sale_expense_only_is_customer_demand(self):
        self.db.movement(1,'5','156','6')   # disassembly output
        self.db.movement(2,'4','156','12',frm=None,dest='101')
        self.db.movement(3,'4','397','3',frm=None,dest='101')
        self.db.movement(4,'5','987','9')   # loss/other expense
        self.db.movement(5,'5','150','4')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['customer_issue_quantity'],'4')
        self.assertEqual(sum(m['demand_counted'] for m in p['movements']),1)
        self.assertEqual(p['movements'][0]['movement_kind'],'transformation_out')
        self.assertEqual(p['movements'][2]['movement_kind'],'customer_return')

    def test_scope_and_two_warehouses_and_two_months(self):
        self.db.movement(1,'5','150','2',frm='102',day='2026-09-04')
        self.db.movement(2,'5','150','5',frm='101',day='2026-10-04')
        self.db.movement(3,'5','150','100',frm='300',day='2026-10-05')
        records=n.read_entity30_movements(self.db,scope('2026-09-01','2026-10-31'))[0]['movements']
        self.assertEqual([m['movement_id'] for m in records],[1,2])
        self.assertTrue(any('field_270 IN' in sql for sql,_,label in self.db.log
                            if label=='hub1_entity30_keyset_movements'))
        self.assertFalse(any('app_entity_32' in sql for sql,_,_ in self.db.log))

    def test_unix_timestamp_source_timezone(self):
        self.db.con.close();self.db=SQLiteSession(epoch=True)
        self.addCleanup(self.db.con.close)
        self.db.movement(1,'5','150','1',day='2026-09-02')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['status'],'observed_complete')
        self.assertEqual(p['movements'][0]['movement_date'],'2026-09-02')
        bad=n.read_entity30_movements(self.db,scope(entity30_timezone_verified=False))[0]
        self.assertEqual(bad['status'],'partial')
        self.assertIsNone(bad['customer_issue_quantity'])
        self.assertIn('warehouse_source_timezone_not_verified',bad['warnings'])

    def test_pagination_keyset_and_explicit_cursor(self):
        for k in range(1,8):self.db.movement(k,'5','150','2')
        p=n.read_entity30_movements(self.db,scope(),page_limit=2,max_pages=2)[0]
        self.assertEqual(p['movement_count'],4)
        self.assertEqual(p['status'],'partial')
        self.assertEqual(p['next_after_id'],4)
        self.assertIsNone(p['customer_issue_quantity'])
        more=n.read_entity30_movements(self.db,scope(entity30_after_id=4),page_limit=2,max_pages=3)[0]
        self.assertEqual([m['movement_id'] for m in more['movements']],[5,6,7])
        self.assertIsNone(more['customer_issue_quantity'])
        self.assertEqual(more['status'],'partial')
        self.assertIsNone(more['next_after_id'])

    def test_native_no_connection_is_missing_not_zero(self):
        d=SQLiteSession(native=False);self.addCleanup(d.con.close)
        p=n.read_entity30_movements(d,scope())[0]
        self.assertEqual(p['status'],'missing')
        self.assertIsNone(p['customer_issue_quantity'])
        self.assertIn('app_entity_30',p['reason'])

    def test_no_mapping_no_false_zero(self):
        p=n.read_entity30_movements(self.db,scope(entity30_warehouse_ids=None))[0]
        self.assertEqual(p['status'],'ambiguous')
        self.assertIsNone(p['customer_issue_quantity'])

    def test_no_invoice_link_still_shows_warehouse_movement(self):
        d=SQLiteSession(documents=False);self.addCleanup(d.con.close)
        d.movement(1,'5','150','2')
        p=n.read_entity30_movements(d,scope())[0]
        self.assertEqual(p['movement_count'],1)
        self.assertIn('invoice_link_table_not_available',p['warnings'])

    def test_unknown_type_is_visible_not_demand(self):
        self.db.movement(1,'999','150','2')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['movements'][0]['movement_kind'],'unclassified')
        self.assertFalse(p['movements'][0]['demand_counted'])

    def test_negative_qty_preserves_sign(self):
        self.db.movement(1,'5','150','-2')
        m=n.read_entity30_movements(self.db,scope())[0]['movements'][0]
        self.assertEqual(m['quantity'],'2')
        self.assertEqual(m['source_quantity'],'-2')

    def test_revision_never_inferred_as_customer_sale(self):
        self.db.movement(1,'7','150','4',frm='101')
        r=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(r['customer_issue_quantity'],'0')
        self.assertFalse(r['movements'][0]['demand_counted'])

    def test_duplicate_native_product_id_filter(self):
        self.db.movement(1,'5','150','2',prod='27')
        self.db.movement(2,'5','150','9',prod='28')
        r=n.read_entity30_movements(self.db,scope(objects=['27']))[0]
        self.assertEqual([m['product_id'] for m in r['movements']],['27'])

    def test_invalid_quantity_still_visible_but_not_trusted(self):
        self.db.movement(1,'5','150','bad-quantity')
        p=n.read_entity30_movements(self.db,scope())[0]
        self.assertEqual(p['movement_count'],1)
        self.assertEqual(p['movements'][0]['movement_id'],1)
        self.assertEqual(p['movements'][0]['data_quality'],'invalid_primary_fields')
        self.assertFalse(p['movements'][0]['demand_counted'])
        self.assertIsNone(p['customer_issue_quantity'])
        self.assertEqual(p['status'],'partial')

    def test_keyset_cursor_requires_one_period(self):
        s=scope(entity30_after_id=5,
                periods=[{'from':'2026-09-01','to':'2026-09-30'},
                         {'from':'2026-10-01','to':'2026-10-31'}])
        self.assertEqual(n.read_entity30_movements(self.db,s)[0]['status'],'denied')

    def test_bad_scope_rejected_before_db_access(self):
        for w in ([None],[],['ЮГ','ЮГ']):
            r=n.read_entity30_movements(self.db,scope(warehouses=w))[0]
            self.assertEqual(r['status'],'denied')
        self.assertEqual(n.read_entity30_movements(self.db,scope(domain='direct'))[0]['status'],'denied')

if __name__=='__main__':unittest.main()