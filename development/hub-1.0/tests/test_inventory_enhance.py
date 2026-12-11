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

    def test_group_and_weekly_xyz_from_native_history(self):
        from datetime import date,timedelta
        for i in range(63):
            self.db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        self.db.movement(64,qty='5',prod='28')
        sc=scope('2026-09-01','2026-11-02')
        x=enhance_inventory(self.old,context(self.db,sc))
        s=next(r for r in x['hub1_native_product_warehouse_signals'] if r['product_id']=='27')
        self.assertEqual(s['xyz']['class'],'X')
        self.assertEqual(s['xyz']['complete_weeks'],9)
        self.assertEqual(s['stock_coverage_days'],'9.00')
        self.assertEqual(s['forecast_stock_gap_14d'],'10.00')
        self.assertEqual(s['forecast_stock_gap_30d'],'42.00')
        self.assertIsNone(s['purchase_quantity'])
        groups=x['hub1_native_group_totals']
        self.assertEqual(len(groups),4)
        self.assertTrue(all(g['sale_issue_units_observed']==('126' if g['unit']=='шт' else '5')
            and g['complete_observed_membership'] for g in groups))
        self.db.con.execute("UPDATE app_entity_27 SET field_237=NULL WHERE id=28")
        y=enhance_inventory(self.old,context(self.db,sc))
        self.assertEqual(len(y['hub1_native_group_totals']),3)
        self.assertFalse(next(g for g in y['hub1_native_group_totals']
            if g['level']=='subcategory_id')['complete_observed_membership'])

    def test_weekly_zero_demand_and_partial_history(self):
        from datetime import date,timedelta
        for i in range(0,56,14):
            self.db.movement(i+1,qty='14',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        sc=scope('2026-09-01','2026-10-26')
        ctx=context(self.db,sc)
        s=enhance_inventory(self.old,ctx)['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(s['xyz']['class'],'Z')
        self.assertEqual(s['xyz']['weekly_cv'],'1.0000')
        ctx['evidence']['records']=[r for r in ctx['evidence']['records'] if r.get('kind')!='crm_entity30_page']
        s=enhance_inventory(self.old,ctx)['hub1_native_product_warehouse_signals'][0]
        self.assertIsNone(s['xyz'])
        self.assertIsNone(s['stock_coverage_days'])
        self.assertIsNone(s['forecast_stock_gap_30d'])

    def test_price_change_links_actual_receipts(self):
        self.db.movement(1,'4','153','8',frm=None,dest='101')
        self.db.movement(2,'4','153','8',frm=None,dest='101')
        self.db.con.execute("UPDATE app_entity_30 SET field_266='150' WHERE id=2")
        s=enhance_inventory(self.old,context(self.db,scope()))['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(s['receipt_price_change']['change_percent'],'25.00')
        self.assertEqual(s['receipt_price_change']['previous']['movement_id'],1)
        self.assertEqual(s['receipt_price_change']['latest']['movement_id'],2)

if __name__=='__main__':unittest.main()