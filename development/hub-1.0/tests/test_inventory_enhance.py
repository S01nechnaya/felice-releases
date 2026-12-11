"""Management proposals from existing CRM records, not an invented ledger."""
from pathlib import Path
import sys,unittest
APP=Path(__file__).resolve().parents[1]/'overlay/felice_private/hub/app'
CORE=Path(__file__).resolve().parents[1]/'core'
for p in (APP,CORE):sys.path.insert(0,str(p))
import hub1_inventory_reader as h
from hub1_inventory_enhance import enhance_inventory
from test_entity30_reader import SQLiteSession,scope

def context(db,sc):
    class R:READERS={'inventory.movements_saved':lambda s,sc:{'records':[]}}
    h.attach(R)
    report=R.READERS['inventory.movements_saved'](db,sc)
    return {'execution':{'request_scope':sc},'evidence':{'records':report['records']}}

class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.db=SQLiteSession();self.addCleanup(self.db.con.close)
        self.old={'headline':'Old','priorities':[]}
    def test_consumption_42_days_baseline_and_real_unit(self):
        from datetime import date,timedelta
        for i in range(42):
            day=(date(2026,9,1)+timedelta(days=i)).isoformat()
            self.db.movement(i+1,qty='2',day=day)
        sc=scope('2026-09-01','2026-10-12')
        x=enhance_inventory(self.old,context(self.db,sc))
        item=x['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(item['unit'],'шт')
        self.assertEqual(item['sale_issue_units_observed'],'84')
        self.assertEqual(item['forecast']['expected_14d'],'28.00')
        self.assertEqual(item['forecast']['expected_30d'],'60.00')
        self.assertEqual(item['forecast']['backtest']['absolute_error'],'0.00')
        self.assertEqual(item['stock_quantity'],'18')
        self.assertIsNone(x['priorities'][0]['hub1_proposal']['purchase_quantity'])
    def test_short_period_preserves_recorded_quantity(self):
        self.db.movement(1)
        x=enhance_inventory(self.old,context(self.db,scope()))
        self.assertEqual(x['hub1_native_product_warehouse_signals'][0]['sale_issue_units_observed'],'2')
    def test_transfer_not_demand(self):
        self.db.movement(1,phys='6',meaning='',qty='15',frm='101',dest='102')
        x=enhance_inventory(self.old,context(self.db,scope()))
        for item in x['hub1_native_product_warehouse_signals']:
            self.assertEqual(item['sale_issue_units_observed'],'0')
    def test_wrong_domain_does_not_override(self):
        self.db.movement(1)
        ctx=context(self.db,scope());ctx['execution']['request_scope']['domain']='direct'
        self.assertIs(enhance_inventory(self.old,ctx),self.old)
    def test_empty_complete_period_is_explicit_zero_not_legacy(self):
        x=enhance_inventory(self.old,context(self.db,scope()))
        self.assertEqual(x['hub1_native_entity30_summary']['movement_count_observed'],0)
        self.assertTrue(x['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertIn('движений нет',x['headline'])
        self.assertEqual(x['hub1_native_product_warehouse_signals'],[])

    def test_unavailable_source_is_not_empty_complete(self):
        db=SQLiteSession(native=False);self.addCleanup(db.con.close)
        x=enhance_inventory(self.old,context(db,scope()))
        self.assertFalse(x['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertNotIn('движений нет',x['headline'])
        self.assertIn('не полностью',x['headline'])

    def test_period_coverage_independent_and_missing_marker_not_complete(self):
        from datetime import date,timedelta
        for i in range(84):
            self.db.movement(i+1,day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        first={'from':'2026-09-01','to':'2026-10-12'}
        second={'from':'2026-10-13','to':'2026-11-23'}
        sc=scope(periods=[first,second])
        ctx=context(self.db,sc)
        full=enhance_inventory(self.old,ctx)
        self.assertEqual([p['movement_count_observed'] for p in full['hub1_native_entity30_summary']['by_period']],[42,42])
        self.assertTrue(all(x['forecast'] for x in full['hub1_native_product_warehouse_signals']))
        ctx['evidence']['records']=[r for r in ctx['evidence']['records']
            if not (r.get('kind')=='crm_entity30_page' and r.get('period')==second)]
        x=enhance_inventory(self.old,ctx)
        signals={s['period']['from']:s for s in x['hub1_native_product_warehouse_signals']}
        self.assertEqual(signals[first['from']]['forecast']['expected_14d'],'28.00')
        self.assertIsNone(signals[second['from']]['forecast'])
        self.assertFalse(x['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertIn('полученная часть',x['headline'])

    def test_cursor_suffix_is_not_complete_history(self):
        for i in range(1,8):self.db.movement(i)
        sc=scope(entity30_after_id=3)
        x=enhance_inventory(self.old,context(self.db,sc))
        self.assertEqual(x['hub1_native_entity30_summary']['movement_ids'],[4,5,6,7])
        self.assertFalse(x['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertIsNone(x['hub1_native_product_warehouse_signals'][0]['forecast'])
        self.assertIn('не полностью',x['headline'])

    def test_native_warehouse_id_keeps_only_selected_transfer_side(self):
        self.db.movement(1,phys='6',meaning='',qty='15',frm='101',dest='102')
        sc=scope(warehouses=['101'])
        x=enhance_inventory(self.old,context(self.db,sc))
        signals=x['hub1_native_product_warehouse_signals']
        self.assertEqual(len(signals),1)
        self.assertEqual(signals[0]['warehouse'],'ЮГ')
        self.assertEqual(signals[0]['transfer_out_units'],'15')

if __name__=='__main__':unittest.main()