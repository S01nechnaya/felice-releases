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
    def test_historical_turnover_uses_opening_and_daily_closing_not_current_stock(self):
        self.db.movement(1,'4','153','100',frm=None,dest='101',day='2026-08-31')
        self.db.movement(2,'4','153','20',frm=None,dest='101',day='2026-09-01')
        self.db.movement(3,'5','150','10',day='2026-09-01')
        self.db.movement(4,'6','','10',frm='101',dest='102',day='2026-09-01')
        self.db.movement(5,'5','','10',day='2026-09-02')
        self.db.movement(6,'4','397','5',frm=None,dest='101',day='2026-09-03')
        self.db.movement(7,'7','','50',frm=None,dest='101',day='2026-09-03')
        self.db.movement(8,'4','153','1000',frm=None,dest='101',day='2026-10-01')
        self.db.movement(9,'4','153','50',frm=None,dest='102',day='2026-08-31')
        self.db.movement(10,'4','','10',frm=None,dest='102',day='2026-09-02')
        sc=scope('2026-09-01','2026-09-03')
        report=enhance_inventory(self.old,context(self.db,sc))
        signals={s['warehouse']:s for s in report['hub1_native_product_warehouse_signals']}
        t=signals['ЮГ']['historical_turnover']
        self.assertEqual(t['opening_quantity'],'100')
        self.assertEqual(t['closing_quantity'],'105')
        self.assertEqual(t['average_daily_closing_quantity'],'105.00')
        self.assertEqual(t['turns'],'0.0952')
        self.assertEqual(t['days_per_turn'],'31.50')
        self.assertEqual(t['opening_source_movement_count'],1)
        self.assertEqual(signals['ЮГ']['stock_quantity'],'18')
        self.assertEqual(signals['Радуга']['historical_turnover']['closing_quantity'],'60')
        self.assertEqual(signals['Радуга']['historical_turnover']['turns'],'0.0000')
        self.assertIsNone(signals['Радуга']['historical_turnover']['days_per_turn'])
        self.assertNotIn(1,report['hub1_native_entity30_summary']['movement_ids'])
        self.assertNotIn(8,report['hub1_native_entity30_summary']['movement_ids'])

    def test_historical_turnover_rejects_bad_opening_only_for_affected_pair(self):
        self.db.movement(1,'4','153','bad',frm=None,dest='101',day='2026-08-31')
        self.db.movement(2,'4','153','30',frm=None,dest='102',day='2026-08-31')
        self.db.movement(3,'5','150','2',day='2026-09-05')
        self.db.movement(4,'5','150','2',frm='102',day='2026-09-05')
        report=enhance_inventory(self.old,context(self.db,scope()))
        signals={s['warehouse']:s for s in report['hub1_native_product_warehouse_signals']}
        self.assertIsNone(signals['ЮГ']['historical_turnover'])
        self.assertEqual(signals['ЮГ']['historical_turnover_reason'],'opening_quantity_or_date_invalid')
        self.assertIsNotNone(signals['ЮГ']['forecast'])
        self.assertIsNotNone(signals['Радуга']['historical_turnover'])
        self.db.con.execute("UPDATE app_entity_30 SET field_265='100',field_277=0 WHERE id=1")
        signal=next(s for s in enhance_inventory(self.old,context(self.db,scope()))[
            'hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')
        self.assertEqual(signal['historical_turnover_reason'],'opening_quantity_or_date_invalid')

    def test_historical_turnover_incomplete_opening_is_not_zero(self):
        self.db.movement(1,'4','153','100',frm=None,dest='101',day='2026-08-31')
        self.db.movement(2)
        query=self.db.query
        def partial(sql,args=(),limit=None,label='saved_read'):
            rows,cut=query(sql,args,limit,label)
            return (rows,True) if label=='crm_native_opening_balance' else (rows,cut)
        self.db.query=partial
        signal=enhance_inventory(self.old,context(self.db,scope()))['hub1_native_product_warehouse_signals'][0]
        self.assertIsNone(signal['historical_turnover'])
        self.assertEqual(signal['historical_turnover_reason'],'opening_read_incomplete')
        self.assertIsNotNone(signal['forecast'])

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

    def test_catalog_stock_without_movement_is_separate_from_native_movement_totals(self):
        self.db.movement(1,frm='101')
        sc=scope(warehouses=['ЮГ'])
        ctx=context(self.db,sc)
        x=enhance_inventory(self.old,ctx)
        self.assertEqual(x['hub1_native_entity30_summary']['movement_ids'],[1])
        self.assertEqual(len(x['hub1_native_product_warehouse_signals']),1)
        idle=x['hub1_native_idle_catalog']
        self.assertTrue(idle['catalog_complete'])
        self.assertEqual([(r['product_id'],r['warehouse'],r['stock_quantity'],r['candidate'])
                          for r in idle['rows']],[('28','ЮГ','2','below_critical')])
        self.assertIsNone(idle['rows'][0]['forecast'])
        self.assertEqual(idle['rows'][0]['dated_movement_count'],0)
        self.assertNotIn('movement_id',idle['rows'][0])
        # A partial movement range cannot prove absence for another item.
        for r in ctx['evidence']['records']:
            if r['kind']=='crm_entity30_page':r['data']['complete_read']=False
        self.assertEqual(enhance_inventory(self.old,ctx)['hub1_native_idle_catalog']['rows'],[])

    def test_idle_historical_balance_and_forecast_use_opening_not_today(self):
        # Prior stock and later receipts are distinct from the chosen period.
        self.db.movement(1,'4','153','12',frm=None,dest='101',day='2026-08-31',prod='28')
        self.db.movement(2,'4','153','99',frm=None,dest='101',day='2026-11-01',prod='28')
        sc=scope(warehouses=['ЮГ'],objects=['28'])
        ctx=context(self.db,sc)
        # The isolated reader helper does not run the management evidence-ID
        # assignment. Supply fixture IDs to exercise the project projection;
        # the staged integration test exercises the real assignment.
        for i,record in enumerate(ctx['evidence']['records'],1):
            record['evidence_id']=f'fixture:{i}'
        report=enhance_inventory(self.old,ctx)
        self.assertEqual(report['hub1_native_entity30_summary']['movement_ids'],[])
        row=report['hub1_native_idle_catalog']['rows'][0]
        self.assertEqual(row['stock_quantity'],'2')
        t=row['historical_turnover']
        self.assertEqual(t['opening_quantity'],'12')
        self.assertEqual(t['closing_quantity'],'12')
        self.assertEqual(t['average_daily_closing_quantity'],'12.00')
        self.assertEqual(t['turns'],'0.0000')
        self.assertIsNone(t['days_per_turn'])
        self.assertEqual(row['forecast']['expected_14d'],'0.00')
        self.assertEqual(row['forecast']['expected_30d'],'0.00')
        self.assertIsNone(row['forecast_reason'])
        self.assertIn('начальный и конечный остаток периода',report['priorities'][0]['reason'])
        self.assertIsNone(report['priorities'][0]['hub1_proposal']['purchase_quantity'])
        self.assertFalse(report['priorities'][0]['hub1_proposal']['can_execute'])

    def test_idle_openings_are_independent_across_products_and_warehouses(self):
        self.db.movement(1,'4','153','12',frm=None,dest='101',day='2026-08-31',prod='28')
        self.db.movement(2,'4','153','7',frm=None,dest='102',day='2026-08-31',prod='27')
        rows=enhance_inventory(self.old,context(self.db,scope()))['hub1_native_idle_catalog']['rows']
        pairs={(r['product_id'],r['warehouse']):r for r in rows}
        self.assertEqual(len(pairs),4)
        self.assertEqual(pairs['28','ЮГ']['historical_turnover']['opening_quantity'],'12')
        self.assertEqual(pairs['27','Радуга']['historical_turnover']['opening_quantity'],'7')
        for key in (('27','ЮГ'),('28','Радуга')):
            self.assertIsNone(pairs[key]['forecast'])
            self.assertIsNone(pairs[key]['historical_turnover'])
            self.assertEqual(pairs[key]['historical_turnover_reason'],'zero_average_historical_balance')

    def test_idle_opening_unknown_or_partial_never_becomes_zero_forecast(self):
        self.db.movement(1,'4','153','12',frm=None,dest='101',day='2026-08-31',prod='28')
        sc=scope(warehouses=['ЮГ'],objects=['28'])
        query=self.db.query
        def partial(sql,args=(),limit=None,label='saved_read'):
            rows,cut=query(sql,args,limit,label)
            return (rows,True) if label=='crm_native_opening_balance' else (rows,cut)
        self.db.query=partial
        row=enhance_inventory(self.old,context(self.db,sc))['hub1_native_idle_catalog']['rows'][0]
        self.assertIsNone(row['historical_turnover'])
        self.assertEqual(row['historical_turnover_reason'],'opening_read_incomplete')
        self.assertIsNone(row['forecast'])
        self.db.query=query
        self.db.con.execute('UPDATE app_entity_30 SET field_277=0 WHERE id=1')
        row=enhance_inventory(self.old,context(self.db,sc))['hub1_native_idle_catalog']['rows'][0]
        self.assertEqual(row['historical_turnover_reason'],'opening_quantity_or_date_invalid')
        self.assertIsNone(row['forecast'])
        self.db.con.execute('DELETE FROM app_entity_30 WHERE id=1')
        row=enhance_inventory(self.old,context(self.db,sc))['hub1_native_idle_catalog']['rows'][0]
        self.assertEqual(row['historical_turnover_reason'],'zero_average_historical_balance')
        self.assertIsNone(row['forecast'])

    def test_catalog_filter_and_incomplete_read_never_claim_complete(self):
        from hub1_entity30_reader import read_entity30_movements,read_idle_catalog
        sc=scope(warehouses=['ЮГ'],objects=['28'])
        native=read_entity30_movements(self.db,sc)
        result=read_idle_catalog(self.db,sc,native,page_limit=1)[0]
        self.assertTrue(result['catalog_complete'])
        self.assertEqual([r['product_id'] for r in result['facts']],['28'])
        sc=scope(warehouses=['ЮГ'])
        native=read_entity30_movements(self.db,sc)
        query=self.db.query
        def fail(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_idle_catalog' and args[0]>0:raise RuntimeError('test budget')
            return query(sql,args,limit,label)
        self.db.query=fail
        result=read_idle_catalog(self.db,sc,native,page_limit=1)[0]
        self.assertFalse(result['catalog_complete'])
        self.assertEqual(result['next_after_id'],27)
        self.assertEqual([r['product_id'] for r in result['facts']],['27'])

    def test_catalog_resume_rechecks_prefix_and_rebuilds_idle_facts(self):
        from hub1_entity30_reader import read_entity30_movements,read_idle_catalog
        sc=scope(warehouses=['ЮГ'])
        native=read_entity30_movements(self.db,sc)
        query=self.db.query
        def fail(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_idle_catalog' and args[0]>0:raise RuntimeError('test budget')
            return query(sql,args,limit,label)
        self.db.query=fail
        first=read_idle_catalog(self.db,sc,native,page_limit=1)[0]
        self.assertEqual(first['next_after_id'],27)
        prior={(sc['periods'][0]['from'],sc['periods'][0]['to']):{'marker':first,'job_id':123}}
        self.db.query=query
        result=read_idle_catalog(self.db,sc,native,page_limit=1,resume=prior)[0]
        self.assertTrue(result['catalog_complete'])
        self.assertEqual(result['resumed_verified_catalog_rows'],1)
        self.assertEqual(result['catalog_resume_job_id'],123)
        self.assertEqual([r['product_id'] for r in result['facts']],['27','28'])
        # Mutated earlier rows invalidate the prefix rather than combining
        # obsolete current quantities with newly read rows.
        self.db.con.execute("UPDATE app_entity_27 SET field_718='55' WHERE id=27")
        changed=read_idle_catalog(self.db,sc,native,page_limit=1,resume=prior)[0]
        self.assertEqual(changed['resumed_verified_catalog_rows'],0)
        self.assertEqual(changed['facts'][0]['stock_quantity'],'55')
        # A failed verification may not publish stale rows as current.
        def deny(sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_catalog_prefix_recheck':raise RuntimeError('test budget')
            return query(sql,args,limit,label)
        self.db.query=deny
        failed=read_idle_catalog(self.db,sc,native,page_limit=1,resume=prior)[0]
        self.assertFalse(failed['catalog_complete'])
        self.assertTrue(failed['catalog_prefix_recheck_failed'])
        self.assertEqual(failed['facts'],[])

    def test_catalog_only_checkpoint_is_owned_and_preserved_on_failed_retry(self):
        from hub1_inventory_resume import _extract,attach_to_session,preserve_checkpoint_on_failed_resume
        sc=scope(warehouses=['ЮГ'],account_id=1)
        p=sc['periods'][0]
        row={'id':27,'field_235':'test'}
        marker={'movement_complete':True,'catalog_complete':False,'next_after_id':27,
                'last_catalog_id':27,'rows_scanned':1,'catalog_prefix_rows':[row]}
        record={'step_id':'stock','source':'inventory','account_id':1,'dataset':sc['dataset'],
                'period':p,'kind':'crm_entity27_idle_page','provenance':{'table':'app_entity_27'},'data':marker}
        run={'execution':{'steps':[{'id':'stock','capability':'inventory.movements_saved','status':'partial'}]},
             'evidence':{'records':[record]}}
        prior=_extract(run,sc,12,7)
        self.assertEqual(prior['periods'],{})
        self.assertIn((p['from'],p['to']),prior['catalog'])
        attach_to_session(self.db,sc,8,{'hub1_inventory_resume':prior})
        self.assertFalse(hasattr(self.db,'_hub1_catalog_resume'))
        attach_to_session(self.db,sc,7,{'hub1_inventory_resume':prior})
        self.assertTrue(self.db._hub1_catalog_resume)
        self.assertTrue(preserve_checkpoint_on_failed_resume(prior,{'evidence':{'records':[]}}))
        self.assertFalse(preserve_checkpoint_on_failed_resume(prior,run))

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
        self.assertTrue(all(g['forecast'] is None for g in y['hub1_native_group_totals'] if g['level']=='subcategory_id'))
        self.assertEqual({g['unit']:g['forecast']['expected_30d'] for g in groups if g['level']=='category_id'}, {'шт':'60.00','компл':'2.38'})

    def test_group_forecast_uses_exact_daily_demand_and_isolates_units_warehouses(self):
        from datetime import date,timedelta
        self.db.con.execute("UPDATE app_entity_27 SET field_246=108,field_399='шт' WHERE id=28")
        for i in range(63):
            day=(date(2026,9,1)+timedelta(days=i)).isoformat()
            self.db.movement(i+1,qty='2',day=day)
            self.db.movement(i+100,qty='3' if i<33 else '6',day=day,prod='28')
        self.db.movement(200,phys='6',meaning='',qty='1000',frm='101',dest='102')
        self.db.movement(201,qty='9',frm='102')
        sc=scope('2026-09-01','2026-11-02')
        report=enhance_inventory(self.old,context(self.db,sc))
        groups=report['hub1_native_group_totals']
        self.assertEqual(len(groups),4)
        south=next(g for g in groups if g['warehouse']=='ЮГ' and g['level']=='category_id')
        self.assertEqual(south['product_ids'],['27','28'])
        self.assertEqual(south['sale_issue_units_observed'],'405')
        self.assertEqual(south['transfer_out_units'],'1000')
        self.assertEqual(south['forecast']['expected_14d'],'90.00')
        self.assertEqual(south['forecast']['expected_30d'],'192.86')
        check=next(b for b in south['forecast']['backtests'] if b['days']==30)
        self.assertEqual(check['predicted_quantity'],'150.00')
        self.assertEqual(check['actual_quantity'],'240')
        self.assertEqual(check['signed_error_actual_minus_forecast'],'90.00')
        north=next(g for g in groups if g['warehouse']=='Радуга')
        self.assertEqual(north['forecast']['expected_30d'],'4.29')
        self.db.con.execute("UPDATE app_entity_30 SET field_265='bad' WHERE id=100")
        groups=enhance_inventory(self.old,context(self.db,sc))['hub1_native_group_totals']
        south=next(g for g in groups if g['warehouse']=='ЮГ')
        self.assertIsNone(south['forecast'])
        self.assertEqual(south['forecast_reason'],'group_history_incomplete_or_invalid')
        self.assertIsNotNone(next(g for g in groups if g['warehouse']=='Радуга')['forecast'])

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

    def _supplier_fixture(self):
        self.db.con.executescript("""
            CREATE TABLE app_entity_31(id INTEGER PRIMARY KEY,field_314 TEXT,field_306 TEXT);
            INSERT INTO app_entity_31 VALUES(801,'91','101'),(802,'91','101'),
                (803,'92','101'),(804,'93','102'),(805,'92','102');
        """)
        for mid,qty,warehouse in ((1,'8','101'),(2,'5','101'),(3,'7','101'),
                                  (4,'9','101'),(5,'11','102'),(6,'4','101')):
            self.db.movement(mid,'4','153',qty,frm=None,dest=warehouse)
        for mid,invoice in ((1,801),(1,802),(2,803),(3,801),(3,803),(4,804),(5,805)):
            self.db.link(mid,invoice)
        self.db.movement(7,'4','397','100',frm=None,dest='101')
        self.db.link(7,801)
        return scope()

    def test_supplier_receipts_use_native_links_and_never_duplicate_quantity(self):
        sc=self._supplier_fixture()
        report=enhance_inventory(self.old,context(self.db,sc))
        signals={s['warehouse']:s for s in report['hub1_native_product_warehouse_signals']}
        rows=signals['ЮГ']['supplier_receipts']
        known={x['supplier_id']:x for x in rows if x['supplier_id']}
        self.assertEqual(known['91']['receipt_units_observed'],'8')
        self.assertEqual(known['91']['source_movement_ids'],[1])
        self.assertEqual(known['91']['invoice_ids'],['801','802'])
        self.assertEqual(known['92']['receipt_units_observed'],'5')
        unknown={x['reason']:x['receipt_units_observed'] for x in rows if not x['supplier_id']}
        self.assertEqual(unknown,{'invoice_counterparty_conflict':'7',
            'invoice_warehouse_mismatch':'9','invoice_link_missing':'4'})
        self.assertFalse(any(x['complete_supplier_breakdown'] for x in rows))
        self.assertEqual(signals['ЮГ']['receipt_units'],'33')
        self.assertEqual(signals['ЮГ']['return_units'],'100')
        self.assertEqual(signals['Радуга']['supplier_receipts'][0]['receipt_units_observed'],'11')
        self.assertTrue(signals['Радуга']['supplier_receipts'][0]['complete_supplier_breakdown'])

    def _heading_fixture(self):
        self.db.con.executescript("""
            CREATE TABLE app_entity_25(id INTEGER PRIMARY KEY,field_220 TEXT);
            CREATE TABLE app_entity_26(id INTEGER PRIMARY KEY,parent_item_id INTEGER,field_224 TEXT);
            CREATE TABLE app_entity_33(id INTEGER PRIMARY KEY,field_329 TEXT);
            INSERT INTO app_entity_25 VALUES(25,'Группа <тест>');
            INSERT INTO app_entity_26 VALUES(26,25,'Подгруппа тест');
            INSERT INTO app_entity_33 VALUES(91,'Поставщик тест'),(92,'Другой поставщик');
        """)

    def test_current_headings_preserve_native_ids_and_quantity(self):
        sc=self._supplier_fixture()
        self._heading_fixture()
        before=enhance_inventory(self.old,context(self.db,sc))
        g=next(g for g in before['hub1_native_group_totals'] if g['subcategory_id']=='26')
        self.assertEqual((g['category_id'],g['category_name'],g['subcategory_name']),
                         ('25','Группа <тест>','Подгруппа тест'))
        signals={s['warehouse']:s for s in before['hub1_native_product_warehouse_signals']}
        known={x['supplier_id']:x for x in signals['ЮГ']['supplier_receipts'] if x['supplier_id']}
        self.assertEqual((known['91']['supplier_name'],known['91']['receipt_units_observed']),('Поставщик тест','8'))
        self.assertTrue(all(x['supplier_name'] is None for x in signals['ЮГ']['supplier_receipts'] if not x['supplier_id']))
        self.db.con.execute('UPDATE app_entity_26 SET parent_item_id=99 WHERE id=26')
        self.db.con.execute('DELETE FROM app_entity_33 WHERE id=91')
        after=enhance_inventory(self.old,context(self.db,sc))
        g=next(g for g in after['hub1_native_group_totals'] if g['subcategory_id']=='26')
        self.assertIsNone(g['subcategory_name'])
        known={x['supplier_id']:x for s in after['hub1_native_product_warehouse_signals']
               if s['warehouse']=='ЮГ' for x in s['supplier_receipts'] if x['supplier_id']}
        self.assertIsNone(known['91']['supplier_name'])
        self.assertEqual(known['91']['receipt_units_observed'],'8')

    def test_supplier_missing_invoice_and_bad_quantity_are_not_zero(self):
        sc=self._supplier_fixture()
        self.db.con.execute("DELETE FROM app_entity_31 WHERE id=802")
        self.db.con.execute("UPDATE app_entity_30 SET field_265='invalid' WHERE id=2")
        report=enhance_inventory(self.old,context(self.db,sc))
        rows=next(s for s in report['hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')['supplier_receipts']
        self.assertEqual(next(x for x in rows if x['reason']=='invoice_lookup_incomplete')['receipt_units_observed'],'8')
        p=next(x for x in rows if x['supplier_id']=='92')
        self.assertIsNone(p['receipt_units_observed'])
        self.assertEqual(p['unknown_quantity_or_unit_count'],1)
        self.assertFalse(p['complete_supplier_breakdown'])

    def test_supplier_link_budget_failure_does_not_infer_counterparty(self):
        sc=self._supplier_fixture()
        query=self.db.query
        def partial(sql,args=(),limit=None,label='saved_read'):
            rows,cut=query(sql,args,limit,label)
            return (rows[:1],True) if label=='crm_native_related_invoice_ids' else (rows,cut)
        self.db.query=partial
        report=enhance_inventory(self.old,context(self.db,sc))
        rows=next(s for s in report['hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')['supplier_receipts']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['reason'],'invoice_links_incomplete')
        self.assertEqual(rows[0]['receipt_units_observed'],'33')
        self.assertFalse(rows[0]['complete_supplier_breakdown'])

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

    def _purchase_fixture(self):
        self.db.con.executescript("""
            CREATE TABLE app_entity_52(id INTEGER PRIMARY KEY,field_1063 TEXT,field_1065 INTEGER,field_1066 BIGINT);
            CREATE TABLE app_entity_53(id INTEGER PRIMARY KEY,parent_item_id INTEGER,
              field_1083 TEXT,field_1086 TEXT,field_1087 TEXT,field_1088 TEXT,field_1089 TEXT,field_1091 BIGINT);
            CREATE TABLE app_fields_choices(id INTEGER,fields_id INTEGER,name TEXT);
            INSERT INTO app_fields_choices VALUES
                (160,1065,'Черновик'),(161,1065,'Отправлена поставщику'),(162,1065,'Подтверждена'),
                (163,1065,'Закрыта'),(164,1065,'Отменена');
            INSERT INTO app_entity_52 VALUES
                (91,'101',160,0),(92,'101',161,0),(93,'101',162,1798761600),
                (94,'101',163,0),(95,'101',164,0),(96,'102',162,0);
            INSERT INTO app_entity_53 VALUES
                (201,91,'27','шт','10','2','3',0),
                (202,92,'27','шт','20','4','3',0),
                (203,93,'27','шт','30','5','3',1798848000),
                (204,94,'27','шт','90','0','3',0),
                (205,95,'27','шт','99','0','3',0),
                (206,96,'27','шт','12','0','3',0);
        """)
        self.db.movement(1)
        self.db.movement(2,frm='102')
        self.db.con.execute("UPDATE app_entity_27 SET field_718='2' WHERE id=27")
    def test_open_purchase_plan_from_native_documents_separate_from_actual(self):
        self._purchase_fixture()
        report=enhance_inventory(self.old,context(self.db,scope(warehouses=['ЮГ','Радуга'])))
        signals={s['warehouse']:s for s in report['hub1_native_product_warehouse_signals']}
        p=signals['ЮГ']['purchase_plan']
        # Missing order table must not invalidate an independently complete purchase read.
        self.assertTrue(p['quantities_complete'])
        self.assertEqual(p['planned_quantities'],{'draft':'8','sent':'16','confirmed':'25'})
        self.assertEqual(p['state_counts']['closed'],1)
        self.assertEqual(p['state_counts']['canceled'],1)
        self.assertIsNone(p['confirmed_remaining_quantity'])
        self.assertEqual(p['remaining_reason'],'received_quantity_and_exact_receipt_link_missing')
        self.assertEqual(p['lines'][2]['expected_date'],'02.01.2027')
        self.assertEqual(signals['Радуга']['purchase_plan']['planned_quantities']['confirmed'],'12')
        self.assertEqual(signals['ЮГ']['stock_quantity'],'2')
        proposal=report['priorities'][0]['hub1_proposal']
        self.assertIsNone(proposal['purchase_quantity'])
        self.assertEqual(proposal['purchase_plan'],p)
        self.assertIn('№92',report['priorities'][0]['action'])
    def test_unknown_purchase_unit_status_or_partial_read_never_yields_zero(self):
        self._purchase_fixture()
        self.db.con.execute("UPDATE app_entity_53 SET field_1086='кг' WHERE id=203")
        sc=scope(warehouses=['ЮГ'])
        ctx=context(self.db,sc)
        p=enhance_inventory(self.old,ctx)['hub1_native_product_warehouse_signals'][0]['purchase_plan']
        self.assertFalse(p['quantities_complete'])
        self.assertIsNone(p['planned_quantities']['confirmed'])
        self.assertEqual(p['invalid_lines'],[{'line_id':203,'reason':'purchase_unit_unknown_or_mismatch'}])
        self.db.con.execute("UPDATE app_entity_52 SET field_1065=999 WHERE id=93")
        p=enhance_inventory(self.old,context(self.db,sc))['hub1_native_product_warehouse_signals'][0]['purchase_plan']
        self.assertEqual(p['invalid_lines'],[{'line_id':203,'reason':'purchase_status_unknown_or_conflicting'}])
        for record in ctx['evidence']['records']:
            if record['kind']=='crm_stock_context_page':record['data']['purchase_read_complete']=False
        p=enhance_inventory(self.old,ctx)['hub1_native_product_warehouse_signals'][0]['purchase_plan']
        self.assertEqual(p['remaining_reason'],'purchase_documents_incomplete')
        self.assertIsNone(p['confirmed_remaining_quantity'])
    def test_closed_and_canceled_do_not_trigger_open_purchase_review(self):
        self._purchase_fixture()
        self.db.con.execute('DELETE FROM app_entity_53 WHERE id IN (201,202,203)')
        report=enhance_inventory(self.old,context(self.db,scope(warehouses=['ЮГ'])))
        p=report['hub1_native_product_warehouse_signals'][0]['purchase_plan']
        self.assertEqual(p['confirmed_remaining_quantity'],'0')
        self.assertIn('Рассмотреть пополнение',report['priorities'][0]['action'])
        self.assertNotIn('Сверить имеющуюся закупку',report['priorities'][0]['action'])
    def test_replenishment_and_holdouts_from_real_native_rows(self):
        from datetime import date,timedelta
        self._purchase_fixture()
        self.db.con.execute('DELETE FROM app_entity_30')
        self.db.con.execute('DELETE FROM app_entity_53 WHERE id IN (201,202,203)')
        self.db.con.execute("UPDATE app_entity_27 SET field_718='18',field_248='5' WHERE id=27")
        for i in range(60):
            self.db.movement(i+1,qty='2' if i<30 else '4',
                day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        sc=scope('2026-09-01','2026-10-30',warehouses=['ЮГ'])
        result=enhance_inventory(self.old,context(self.db,sc))
        s=result['hub1_native_product_warehouse_signals'][0]
        p=s['replenishment_scenario']
        self.assertEqual(p['required_to_keep_threshold_14d'],'29.00')
        self.assertEqual(p['required_to_keep_threshold_30d'],'77.00')
        self.assertEqual(p['days_until_below_threshold'],5)
        self.assertEqual(p['reasons'],['supplier_lead_time_missing'])
        self.assertIsNone(p['purchase_quantity'])
        self.assertIsNone(p['order_date'])
        self.assertEqual(result['priorities'][0]['hub1_proposal']['replenishment_scenario'],p)
        self.assertIn('Подготовить пополнение',result['priorities'][0]['action'])
        from hub1_inventory_enhance import bind_purchase_input
        request=bind_purchase_input(dict(sc,objects=['27'],purchase_lead_time_days=1),
            'Товар 27, склад ЮГ.\nСрок поставки: 7 дней')
        self.assertEqual(request['purchase_lead_time_days'],7)
        pinned=bind_purchase_input(dict(sc,objects=[]),'Срок поставки товара ID 27, склад ЮГ: 7 дней')
        self.assertEqual(pinned['objects'],['27'])
        self.assertEqual(pinned['purchase_lead_time_days'],7)
        self.assertNotIn('purchase_lead_time_days',bind_purchase_input(dict(sc,objects=['28']),
            'Срок поставки товара ID 27, склад ЮГ: 7 дней'))
        self.assertNotIn('purchase_lead_time_days',bind_purchase_input(request,'Срок поставки неизвестен'))
        self.assertNotIn('purchase_lead_time_days',bind_purchase_input(request,'Срок поставки: 7 дней\nСрок поставки: 3 дня'))
        scoped=context(self.db,request)
        scoped['execution']['started_at']='2026-12-13T04:00:00+00:00'
        draft=enhance_inventory(self.old,scoped)
        p2=draft['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
        self.assertEqual(p2['purchase_quantity'],'77',p2)
        self.assertEqual(p2['order_date'],'2026-12-13')
        self.assertEqual(p2['expected_receipt_date'],'2026-12-20')
        self.assertTrue(p2['threshold_breach_before_receipt'])
        self.assertEqual(p2['supplier_lead_time_source'],'explicit_user_input_not_supplier_confirmation')
        self.assertEqual(draft['priorities'][0]['hub1_proposal']['purchase_quantity'],'77')
        self.assertFalse(draft['priorities'][0]['hub1_proposal']['can_execute'])
        self.assertEqual(enhance_inventory(self.old,scoped),draft)
        # 30 is supported; 31/90 and explicit non-positive values remain
        # facts in scope, never turn into a missing supplier lead time.
        for days,code in [(30,None),(31,'supplier_lead_time_outside_horizon'),
                          (90,'supplier_lead_time_outside_horizon'),(0,'supplier_lead_time_nonpositive'),
                          (-1,'supplier_lead_time_nonpositive')]:
            q=bind_purchase_input(request,f'Срок поставки товара ID 27, склад ЮГ: {days} дней')
            self.assertEqual(q['purchase_lead_time_days'],days)
            ctx=context(self.db,q)
            ctx['execution']['started_at']='2026-12-13T04:00:00+00:00'
            review=enhance_inventory(self.old,ctx)
            scenario=review['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
            self.assertEqual(scenario['supplier_lead_time_days'],days)
            if code is None:
                self.assertEqual(scenario['purchase_quantity'],'77')
            else:
                self.assertIn(code,scenario['reasons'])
                self.assertIsNone(scenario['purchase_quantity'])
                self.assertIsNone(scenario['order_date'])
                rationale=review['priorities'][0]['rationale']
                self.assertIn(f'Срок {days} дней указан пользователем',rationale)
                self.assertNotIn('срок новой поставки неизвестен',rationale.lower())
                if days>30:self.assertIn('превышает горизонт прогноза 30 дней',rationale)
        for record in scoped['evidence']['records']:
            if record['kind']=='crm_stock_context_page':record['data']['purchase_read_complete']=False
        incomplete=enhance_inventory(self.old,scoped)
        refused=incomplete['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
        self.assertIsNone(refused['purchase_quantity'])
        self.assertEqual(refused['supplier_lead_time_days'],7)
        self.assertIn('purchase_context_incomplete',refused['reasons'])
        self.assertIn('закупочный контекст неполный',incomplete['priorities'][0]['rationale'].lower())
        self.assertNotIn('срок новой поставки неизвестен',incomplete['priorities'][0]['rationale'].lower())
        b={x['days']:x for x in s['forecast']['backtests']}
        self.assertEqual(b[30]['training_period'],{'from':'2026-09-01','to':'2026-09-30'})
        self.assertEqual(b[30]['actual_period'],{'from':'2026-10-01','to':'2026-10-30'})
        self.assertEqual(b[30]['predicted_quantity'],'60.00')
        self.assertEqual(b[30]['actual_quantity'],'120')
        self.assertEqual(b[30]['signed_error_actual_minus_forecast'],'60.00')
        self.assertEqual(b[30]['error_cause'],'not_established')
        self.assertEqual(s['forecast']['backtest'],b[14])
        self.db.con.execute("UPDATE app_entity_30 SET field_265='bad' WHERE id=1")
        s=enhance_inventory(self.old,context(self.db,sc))['hub1_native_product_warehouse_signals'][0]
        self.assertIsNone(s['forecast'])
        self.assertIsNone(s['replenishment_scenario']['required_to_keep_threshold_14d'])
    def test_stock_without_demand_and_spike_from_native_rows(self):
        from datetime import date,timedelta
        self.db.con.execute("UPDATE app_entity_27 SET field_718='200' WHERE id=27")
        for i in range(28):
            self.db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        self.db.movement(29,qty='7',day='2026-09-29')
        self.db.movement(30,phys='6',meaning='',qty='200',frm='101',dest='102',day='2026-09-29')
        self.db.movement(31,phys='4',meaning='153',qty='4',frm=None,dest='101',prod='28')
        self.db.con.execute("UPDATE app_entity_27 SET field_718='20' WHERE id=28")
        sc=scope('2026-09-01','2026-10-12',warehouses=['ЮГ'])
        ctx=context(self.db,sc)
        result=enhance_inventory(self.old,ctx)
        signals={s['product_id']:s for s in result['hub1_native_product_warehouse_signals']}
        a=signals['27']['stock_observations']
        b=signals['28']['stock_observations']
        self.assertEqual(a['remaining_after_30d'],'155.00')
        self.assertEqual(a['above_critical_after_30d'],'150.00')
        self.assertIsNone(a['excess_limit'])
        self.assertEqual(a['spike_days_evaluated'],1)
        self.assertEqual(a['demand_spikes'],[{'day':'2026-09-29','quantity':'7',
            'prior_median':'2','prior_positive_days':28,
            'prior_period':{'from':'2026-09-01','to':'2026-09-28'},
            'movement_ids':[29],'cause':'not_established'}])
        self.assertTrue(b['no_customer_issue_with_stock'])
        self.assertEqual(b['remaining_after_30d'],'20.00')
        self.assertEqual(b['above_critical_after_30d'],'17.00')
        self.assertIn('Проверить запас без выдач',result['priorities'][0]['action'])
        self.assertEqual(result['priorities'][0]['hub1_proposal']['object_id'],'28')
        self.assertEqual(result['priorities'][0]['hub1_proposal']['stock_observations'],b)
        self.assertIsNone(result['priorities'][0]['hub1_proposal']['purchase_quantity'])
        self.db.con.execute("UPDATE app_entity_30 SET field_265='bad' WHERE id=29")
        result=enhance_inventory(self.old,context(self.db,sc))
        a=next(s['stock_observations'] for s in result['hub1_native_product_warehouse_signals'] if s['product_id']=='27')
        self.assertIsNone(a['remaining_after_30d'])
        self.assertIsNone(a['no_customer_issue_with_stock'])
        self.assertEqual(a['demand_spikes'],[])
        self.assertEqual(a['spike_days_evaluated'],0)
        self.db.con.execute("UPDATE app_entity_27 SET field_718='0' WHERE id=28")
        b=next(s['stock_observations'] for s in enhance_inventory(self.old,context(self.db,sc))['hub1_native_product_warehouse_signals'] if s['product_id']=='28')
        self.assertEqual(b['stock_status'],'zero')
        self.assertFalse(b['no_customer_issue_with_stock'])

    def test_native_analytics_render_from_actual_report(self):
        import json,os,subprocess
        from datetime import date,timedelta
        from hub1_management_view import attach_review
        self._purchase_fixture()
        self.db.con.execute('DELETE FROM app_entity_30')
        self.db.con.execute("UPDATE app_entity_27 SET field_718='18' WHERE id=27")
        for i in range(63):
            self.db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        self.db.movement(64,'4','153','8',frm=None,dest='101')
        self.db.movement(65,'4','153','8',frm=None,dest='101')
        self.db.con.execute("UPDATE app_entity_30 SET field_266='150' WHERE id=65")
        self.db.con.executescript("CREATE TABLE app_entity_31(id INTEGER PRIMARY KEY,field_314 TEXT,field_306 TEXT);"
                                   "INSERT INTO app_entity_31 VALUES(801,'91','101');")
        self.db.link(64,801)
        self._heading_fixture()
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
                         '25.00% (№64 → №65)','Группы и подгруппы по складам','Полная выбранная история',
                         'Прогноз 14 / 30 дней по группе','<td>28.00 / 60.00</td>',
                         'Поступления по поставщикам','Поставщик тест (ID 91)','Группа &lt;тест&gt; (ID 25)','Подгруппа тест (ID 26)','№64 / №801','Нет связи с накладной',
                         'Открытые закупочные заявки по товарам','Подтверждено (план)','25 шт',
                         'Нет фактического количества получения по строке закупки','02.01.2027',
                         'Нулевой запас, возможный избыток и всплески расхода','Положительный остаток','0.00 / 0.00',
                         'Условная потребность в пополнении','15.00 / 47.00',
                         'Неизвестен срок новой поставки','Необходимо сверить открытые закупки',
                         '30 дн. (2026-10-04 — 2026-11-02): прогноз 60.00, факт 60, отклонение 0.00'):
            self.assertIn(expected,result.stdout)
        self.assertNotIn('<form',result.stdout)

if __name__=='__main__':unittest.main()