"""Verified quantity journal with isolated SQLite, no production data."""
from __future__ import annotations

from datetime import date,timedelta
from pathlib import Path
import sys
import sqlite3
import unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for p in (APP,CORE):sys.path.insert(0,str(p))
import hub1_inventory_reader as h


def scope(start='2026-11-09',end='2026-12-20',warehouse='yug',objects=['27']):
    return {'domain':'inventory','source':'inventory','dataset':'catalog','warehouses':[warehouse],
            'objects':objects,'periods':[{'from':start,'to':end}],'stock_kind':'available'}

class Session:
    def __init__(self, with_tables=True,cap=3000):
        self.con=sqlite3.connect(':memory:')
        self.con.row_factory=sqlite3.Row
        self.calls=[];self.cap=cap
        if with_tables:
            self.con.executescript('''
            CREATE TABLE hub_inventory_verified_movements(
                source_id TEXT,movement_date TEXT,product_id TEXT,sku TEXT,
                warehouse_id TEXT,movement_type TEXT,qty TEXT,unit TEXT,
                primary_verified INTEGER,source_code TEXT);
            CREATE TABLE hub_inventory_verified_coverage(
                warehouse_id TEXT,metric_date TEXT,movement_type TEXT,source_code TEXT,
                collection_complete INTEGER);
            ''')

    def columns(self,table):
        try: return frozenset(x[0] for x in self.con.execute('SELECT * FROM `'+table+'` WHERE 1=0').description)
        except sqlite3.Error as exc:raise RuntimeError('missing schema') from exc

    def query(self,sql,args=(),limit=None,label='saved_read'):
        self.calls.append((sql,tuple(args),label))
        assert sql.strip().startswith('SELECT ') and ';' not in sql
        cap=min(self.cap,limit or self.cap)
        rows=[dict(x) for x in self.con.execute(sql.replace('%s','?')+' LIMIT '+str(cap),tuple(args)).fetchall()]
        return rows,len(rows)>=cap

    def fill_coverage(self,start='2026-11-09',n=42,warehouse='yug',exclude=None,complete=1):
        begin=date.fromisoformat(start)
        items=[(warehouse,(begin+timedelta(days=i)).isoformat(),kind,'inventory',complete)
               for i in range(n) for kind in h.KINDS if kind!=exclude]
        self.con.executemany('INSERT INTO hub_inventory_verified_coverage VALUES (?,?,?,?,?)',items)

    def movement(self,kind='issue_to_customer',qty='2',day='2026-11-09',source_id='m1',
                 warehouse='yug',product='27',sku='ABC-27',unit='шт',primary=1):
        self.con.execute('INSERT INTO hub_inventory_verified_movements VALUES (?,?,?,?,?,?,?,?,?,?)',
                         (source_id,day,product,sku,warehouse,kind,qty,unit,primary,'inventory'))

class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.db=Session()
        self.addCleanup(self.db.con.close)
    def test_confirmed_42_days_baseline_and_backtest(self):
        self.db.fill_coverage()
        for i in range(42):
            day=(date(2026,11,9)+timedelta(days=i)).isoformat()
            self.db.movement(day=day,source_id='m'+str(i),qty='2')
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['status'],'verified')
        item=result['signals'][0]
        self.assertEqual(item['issue_quantity'],'84')
        self.assertEqual(item['forecast']['expected_14d'],'28.00')
        self.assertEqual(item['forecast']['expected_30d'],'60.00')
        self.assertEqual(item['forecast']['backtest']['absolute_error_units'],'0.00')
        self.assertIsNone(item['purchase_quantity'])
        self.assertIsNone(item['stock_quantity'])
    def test_receipts_and_transfers_are_not_customer_demand(self):
        self.db.fill_coverage()
        self.db.movement(kind='receipt',qty='70',source_id='receipt')
        self.db.movement(kind='transfer_out',qty='9',source_id='transout')
        self.db.movement(kind='return_from_customer',qty='7',source_id='return')
        self.db.movement(kind='issue_to_customer',qty='2',source_id='customer')
        result=h.read_verified_inventory(self.db,scope())[0]['signals'][0]
        self.assertEqual(result['issue_quantity'],'2')
        self.assertEqual(result['movement_quantities']['receipt'],'70')
        self.assertEqual(result['movement_quantities']['transfer_out'],'9')
        self.assertEqual(result['forecast']['expected_14d'],'0.67')
    def test_missing_coverage_has_no_verified_signal(self):
        self.db.fill_coverage(exclude='transfer_out')
        self.db.movement()
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['signals'],[])
    def test_partial_duration_avoids_precise_forecast(self):
        self.db.fill_coverage(n=14)
        self.db.movement()
        result=h.read_verified_inventory(self.db,scope('2026-11-09','2026-11-22'))[0]
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['signals'][0]['forecast']['status'],'unavailable')
        self.assertIsNone(result['signals'][0]['forecast']['expected_14d'])
    def test_event_duplicate_delivery_does_not_double_count(self):
        self.db.fill_coverage()
        self.db.movement(source_id='same')
        self.db.movement(source_id='same')
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['signals'][0]['issue_quantity'],'2')
        self.assertEqual(result['signals'][0]['movement_records'],1)
    def test_conflicting_delivery_blocks_result(self):
        self.db.fill_coverage()
        self.db.movement(source_id='same',qty='2')
        self.db.movement(source_id='same',qty='4')
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['status'],'ambiguous')
    def test_unverified_primary_source_refused(self):
        self.db.fill_coverage()
        self.db.movement(primary=0)
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['status'],'ambiguous')
    def test_other_warehouse_not_read(self):
        self.db.fill_coverage(warehouse='yug')
        self.db.fill_coverage(warehouse='rainbow')
        self.db.movement(warehouse='rainbow')
        self.db.movement(warehouse='yug',source_id='yug-event')
        self.assertEqual(h.read_verified_inventory(self.db,scope())[0]['signals'][0]['issue_quantity'],'2')
        event_queries=[args for sql,args,label in self.db.calls if label=='hub1_inventory_movements']
        self.assertEqual(len(event_queries),1)
        self.assertNotIn('rainbow',event_queries[0])
    def test_other_product_not_read(self):
        self.db.fill_coverage()
        self.db.movement(product='other',source_id='wrong')
        self.db.movement(product='27',source_id='right')
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(len(result['signals']),1)
        self.assertEqual(result['signals'][0]['product_id'],'27')
    def test_absent_tables_are_unavailable_not_zero(self):
        other=Session(with_tables=False)
        self.addCleanup(other.con.close)
        result=h.read_verified_inventory(other,scope())[0]
        self.assertEqual(result['status'],'missing')
        self.assertEqual(result['signals'],[])
    def test_bounded_query_cannot_claim_full_result(self):
        self.db.cap=3
        self.db.fill_coverage()
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['signals'],[])
    def test_bad_scope_denied(self):
        self.assertEqual(h.read_verified_inventory(self.db,dict(scope(),warehouses=[]))[0]['status'],'denied')
        self.assertEqual(h.read_verified_inventory(self.db,dict(scope(),domain='sales'))[0]['status'],'denied')
        self.assertEqual(h.read_verified_inventory(self.db,scope('2026-08-01','2026-08-31'))[0]['status'],'denied')
    def test_negative_or_unknown_qty_ambiguous(self):
        self.db.fill_coverage();self.db.movement(qty='-2')
        self.assertEqual(h.read_verified_inventory(self.db,scope())[0]['status'],'ambiguous')
    def test_stock_movements_not_revenue_based(self):
        self.db.fill_coverage();self.db.movement()
        result=h.read_verified_inventory(self.db,scope())[0]
        self.assertEqual(result['signals'][0]['forecast']['model'],'verified_daily_mean_not_seasonal')
        self.assertNotIn('revenue',str(result).lower())
    def test_attach_additive_preserves_baseline(self):
        self.db.fill_coverage();self.db.movement()
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[{'kind':'partial_stock_movement'}],'metrics':[], 'status':'partial'}}
        h.attach(R)
        original=R.READERS['inventory.movements_saved']
        h.attach(R)
        self.assertIs(original,R.READERS['inventory.movements_saved'])
        result=R.READERS['inventory.movements_saved'](self.db,scope())
        self.assertEqual(result['records'][0]['kind'],'partial_stock_movement')
        self.assertEqual(result['records'][1]['kind'],'verified_inventory_signal')
        self.assertEqual(result['hub1_inventory_verified'][0]['status'],'verified')
    def test_missing_source_preserves_baseline(self):
        class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[{'kind':'partial_stock_movement'}]}}
        h.attach(R)
        other=Session(False)
        self.addCleanup(other.con.close)
        result=R.READERS['inventory.movements_saved'](other,scope())
        self.assertEqual(len(result['records']),1)
        self.assertEqual(result['hub1_inventory_verified'][0]['status'],'missing')

if __name__=='__main__':unittest.main()