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

    def _abc_fixture(self):
        # Four SKUs in pieces, one in sets; no mixing of units or sites.
        for pid in (29,30,31,32):
            self.db.con.execute("INSERT INTO app_entity_27 VALUES(?,?,?,?,?,?,?,?,?,?)",
                (pid,'ABC '+str(pid),'SKU-'+str(pid),108,'шт','5','18','7','25','26'))
        for i,(pid,qty) in enumerate(((27,80),(29,15),(30,5),(31,0),(28,999)),1):
            self.db.movement(i,qty=str(qty),prod=str(pid))
        self.db.movement(6,'6','',qty='900',frm='101',dest='102',prod='32')
        self.db.movement(7,qty='900',frm='102',prod='27')
        return scope('2026-09-01','2026-10-12')

    def test_quantity_abc_is_separate_by_unit_warehouse_and_scope(self):
        sc=self._abc_fixture()
        x=enhance_inventory(self.old,context(self.db,sc))
        s={(p['product_id'],p['warehouse']):p for p in x['hub1_native_product_warehouse_signals']}
        for pid,cls,share in [('27','A','80.00'),('29','B','15.00'),('30','C','5.00'),('32','C','0.00')]:
            abc=s[(pid,'ЮГ')]['abc']
            self.assertEqual((abc['class'],abc['quantity_share_percent']),(cls,share))
            self.assertEqual(abc['cohort_customer_issue_quantity'],'100')
        self.assertEqual(s[('28','ЮГ')]['abc']['cohort_customer_issue_quantity'],'999')
        self.assertEqual(s[('27','Радуга')]['abc']['cohort_customer_issue_quantity'],'900')
        filtered=enhance_inventory(self.old,context(self.db,scope('2026-09-01','2026-10-12',objects=['27'])))
        self.assertTrue(all(p['abc']['filtered_products'] for p in filtered['hub1_native_product_warehouse_signals']))

    def test_quantity_abc_ties_and_quality(self):
        sc=self._abc_fixture()
        self.db.con.execute("UPDATE app_entity_30 SET field_265='10' WHERE id IN (2,3)")
        x=enhance_inventory(self.old,context(self.db,sc))
        s={p['product_id']:p for p in x['hub1_native_product_warehouse_signals'] if p['warehouse']=='ЮГ'}
        self.assertEqual(s['29']['abc']['class'],'B')
        self.assertEqual(s['30']['abc']['class'],'B')
        self.assertEqual(s['29']['abc']['cumulative_share_percent'],'100.00')
        self.db.con.execute("UPDATE app_entity_30 SET field_265='invalid' WHERE id=2")
        x=enhance_inventory(self.old,context(self.db,sc))
        s={p['product_id']:p for p in x['hub1_native_product_warehouse_signals'] if p['warehouse']=='ЮГ'}
        self.assertIsNone(s['27']['abc'])
        self.assertIsNotNone(s['27']['forecast'])
        self.assertEqual(s['28']['abc']['class'],'A')
        # An unknown unit cannot be assigned to any unit-specific cohort.
        self.db.con.execute("DELETE FROM app_entity_27 WHERE id=29")
        x=enhance_inventory(self.old,context(self.db,sc))
        self.assertTrue(all(p['abc'] is None for p in x['hub1_native_product_warehouse_signals'] if p['warehouse']=='ЮГ'))

    def test_quantity_abc_incomplete_period_not_ranked(self):
        sc=self._abc_fixture()
        ctx=context(self.db,sc)
        ctx['evidence']['records']=[r for r in ctx['evidence']['records'] if r['kind']!='crm_entity30_page']
        s=enhance_inventory(self.old,ctx)['hub1_native_product_warehouse_signals']
        self.assertTrue(all(p['abc'] is None for p in s))
        short=enhance_inventory(self.old,context(self.db,scope('2026-09-01','2026-09-10')))
        self.assertTrue(all(p['abc'] is None for p in short['hub1_native_product_warehouse_signals']))

    def test_native_analytics_render_from_actual_report(self):
        import json,os,subprocess
        from datetime import date,timedelta
        from hub1_management_view import attach_review
        for i in range(63):
            self.db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        self.db.movement(64,'4','153','8',frm=None,dest='101')
        self.db.movement(65,'4','153','8',frm=None,dest='101')
        self.db.con.execute("UPDATE app_entity_30 SET field_266='150' WHERE id=65")
        sc=scope('2026-09-01','2026-11-02')
        ctx=context(self.db,sc)
        review=attach_review(enhance_inventory(self.old,ctx),ctx)
        root=Path(os.environ['HUB1_CANDIDATE_DIR']) if os.environ.get('HUB1_CANDIDATE_DIR') else APP.parents[2]
        view=root/'felice_hub/modules/agent/views/hub1_stock_history.php'
        result=subprocess.run(['php','-n','-d','error_reporting=E_ALL','-r',
            'function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,"UTF-8");}'
            '$sr=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);require $argv[1];',str(view)],
            input=json.dumps(review,ensure_ascii=False),text=True,capture_output=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr+result.stdout)
        self.assertFalse(result.stderr,result.stderr)
        for expected in ('<th>ABC</th>','A · 100.00%','X · 9 нед.','9.00','10.00 / 42.00',
                         '25.00% (№64 → №65)','Группы и подгруппы по складам','Полная выбранная история'):
            self.assertIn(expected,result.stdout)
        self.assertNotIn('<form',result.stdout)

if __name__=='__main__':unittest.main()