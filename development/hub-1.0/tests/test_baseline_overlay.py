"""Exercise the new modules against real published 0.9.84 source in GitHub CI."""
import os
from pathlib import Path
import sys
import unittest

CANDIDATE = os.environ.get('HUB1_CANDIDATE_DIR')
if CANDIDATE:
    app = Path(CANDIDATE) / 'felice_private/hub/app'
    sys.path.insert(0, str(app))

from test_direct_reader import Session, scope


@unittest.skipUnless(CANDIDATE, 'Exact 0.9.84 integration is run in GitHub Actions only')
class BaselineIntegrationTests(unittest.TestCase):
    def test_existing_readsession_with_normalized_verified_ledger(self):
        import agent_management_readers as old
        import hub1_direct_reader as added
        s=Session();s.coverage(['2026-11-09']);s.event('form-a')
        session=old.ReadSession(s.con, budget={'max_rows':200,'max_queries':20,'per_query_rows':100})
        outcome=added.read_verified_direct_contacts(session,scope())
        self.assertEqual(outcome[0]['status'],'verified')
        self.assertEqual(outcome[0]['confirmed_contacts'],1)
        self.assertFalse(session.truncated)

    def test_attached_real_capability_mapping_keeps_previous_reader(self):
        import agent_management_readers as old
        import hub1_direct_reader as added
        from unittest.mock import patch
        import hub1_inventory_reader as stock_added
        # The real management dispatcher may have attached these wrappers in
        # an earlier test. Test the original mappings and idempotence in an
        # isolated registry, restoring the state already used by the worker.
        with patch.dict(old.READERS, {'direct.metrics_saved': old.direct_metrics,
                                     'inventory.movements_saved': old.inventory_movements}):
            original=old.READERS['direct.metrics_saved']
            original_stock=old.READERS['inventory.movements_saved']
            added.attach(old)
            stock_added.attach(old)
            direct=old.READERS['direct.metrics_saved']
            stock=old.READERS['inventory.movements_saved']
            self.assertTrue(direct._hub1_direct_attached)
            self.assertIsNot(direct,original)
            self.assertTrue(stock._hub1_inventory_attached)
            self.assertIsNot(stock,original_stock)
            added.attach(old)
            stock_added.attach(old)
            self.assertIs(old.READERS['direct.metrics_saved'],direct)
            self.assertIs(old.READERS['inventory.movements_saved'],stock)
            self.assertIn('direct.queries_saved',old.READERS)

    def test_baseline_strategy_enriched_only_by_verified_metric(self):
        import agent_hub1_strategy as original
        from test_strategy_enhance import source_data
        context={'execution':{'request_scope':{
            'domain':'direct','source':'yandex_direct','account_id':7,'account_external_id':'direct-1',
            'periods':[{'from':'2026-11-09','to':'2026-11-09'}]},
            'scope_hash':'unit-only','steps':[]},'evidence':{
            'metrics':[source_data(value=7)],'records':[]}}
        def d(*args):return {'code':args[0], 'status':'draft'}
        result=original.build(context,lambda *args:None,lambda *args:[],lambda *args:[],d)
        self.assertIn(': 7.',result['headline'])
        self.assertEqual(result['verified_direct_contacts'][0]['count'],7)
        self.assertFalse(result['external_writes_performed'])

    def test_baseline_strategy_generates_real_avito_object_diff(self):
        import agent_hub1_strategy as original
        from test_hub1_proposals import result, avito
        context=result(records=[avito()])
        context['execution'].update(scope_hash='reproducible',steps=[])
        context['evidence']['metrics']=[]
        d=lambda *args: {'code':args[0],'label':args[1],'status':'draft'}
        built=original.build(context, lambda *args:None, lambda *args:[],lambda *args:[],d)
        p=built['priorities'][0]['hub1_proposal']
        self.assertEqual(p['object_id'],'123')
        self.assertEqual(p['after'],{'title':'Кухни на заказ в Уфе'})
        self.assertFalse(p['can_execute'])
        self.assertFalse(built['external_writes_performed'])

    def test_baseline_strategy_generates_direct_config_diff(self):
        import agent_hub1_strategy as original
        from test_hub1_proposals import result, direct, settings, binding
        context=result('direct',[direct(),settings(),binding()])
        context['execution'].update(scope_hash='reproducible',steps=[])
        context['evidence']['metrics']=[]
        d=lambda *args: {'code':args[0],'label':args[1],'status':'draft'}
        built=original.build(context, lambda *args:None, lambda *args:[],lambda *args:[],d)
        p=built['priorities'][0]['hub1_proposal']
        self.assertEqual(p['object_id'],'c-3')
        self.assertEqual(p['after']['negative_keywords'][-1],'петли для мебели купить')
        self.assertEqual(p['approval_status'],'not_requested')
        self.assertFalse(p['can_execute'])


    def test_staged_native_history_renders_in_original_management_case(self):
        import agent_management as management
        import agent_management_readers as readers
        import hub1_management_view as view
        from test_entity30_reader import SQLiteSession
        raw={'domain':'inventory','source':'inventory',
             'warehouses':['ЮГ'],
             'periods':[{'from':'2026-09-01','to':'2026-09-30'}]}
        parsed=management.scope_for_request(raw)
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(1)
        session=readers.ReadSession(db.con,budget={'max_rows':2000,'max_queries':45,'per_query_rows':400})
        native=readers.READERS['inventory.movements_saved'](session,parsed)
        result={'execution':{'request_scope':parsed},'evidence':{'records':native['records']}}
        old={'schema':'felice.management.priorities.v1','priorities':[],'headline':'Базовый обзор'}
        enhanced=view.attach_review(old,result)
        self.assertIn('hub1_inventory_history',enhanced)
        self.assertEqual(enhanced['hub1_inventory_history']['rows'][0]['from'],'ЮГ')
        self.assertEqual(enhanced['hub1_inventory_history']['rows'][0]['unit'],'шт')
        self.assertFalse(enhanced['hub1_inventory_history']['can_execute'])
        code=(Path(CANDIDATE)/'felice_private/hub/app/agent_management.py').read_text(encoding='utf-8')
        self.assertNotIn("_hub1_management_view.attach_review(result['strategy_review'], result)",code)
        strategy=(Path(CANDIDATE)/'felice_private/hub/app/hub1_strategy_enhance.py').read_text(encoding='utf-8')
        self.assertIn('return _attach_management_view(summary, result)',strategy)
        php=(Path(CANDIDATE)/'felice_hub/modules/agent/views/management_case.php').read_text(encoding='utf-8')
        self.assertEqual(php.count("require __DIR__.'/hub1_stock_history.php'"),1)
        self.assertIn('case_revision',php)
        self.assertIn("$mcFormFields('management_decision')",php)

    def _run_native_inventory_management(self, db, *, end='2026-10-12', budget=None, periods=None):
        """Use the production dispatcher, SQL readers, validator and renderer."""
        import agent_management as management
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ','Радуга'],
                 'periods':periods or [{'from':'2026-09-01','to':end}],
                 'no_state_save':True}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        changes=db.con.total_changes
        result=management.run_management(db.con,request,
            'Покажи движения товаров и прогноз по складам за 1 сентября — 12 октября 2026 года.',
            actor,{},context={'no_state_save':True,
                'budget':budget or {'max_rows':2000,'max_queries':45,'per_query_rows':400}})
        self.assertEqual(db.con.total_changes,changes)
        self.assertEqual(result['validation_errors'],[])
        self.assertEqual(management.validate_execution(result,scope,actor['user_id']),[])
        self.assertNotEqual(result['status'],'error')
        self.assertEqual(result['proposal']['strategy_review'],result['strategy_review'])
        return result

    def test_native_management_renders_project_and_revalidates_history_projection(self):
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(42):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        result=self._run_native_inventory_management(db)
        review=result['strategy_review']
        project=review['priorities'][0]
        self.assertIn(project['reason'],result['answer'])
        self.assertIn(project['completion_criteria'],result['answer'])
        self.assertEqual(project['mode'],'draft_only')
        self.assertEqual(project['execution_state'],'not_executed')
        self.assertFalse(project['external_writes_enabled'])
        self.assertTrue(project['evidence_refs'])
        self.assertTrue(project['basis_step_ids'])
        self.assertEqual(review['hub1_inventory_history']['shown_rows'],42)
        signal=review['hub1_native_product_warehouse_signals'][0]
        self.assertTrue(signal['read_complete'])
        self.assertTrue(signal['data_quality']['valid_for_forecast'])
        self.assertEqual(signal['forecast']['expected_14d'],'28.00')
        self.assertEqual(signal['forecast']['expected_30d'],'60.00')
        self.assertEqual(signal['forecast']['backtest']['absolute_error'],'0.00')
        from copy import deepcopy
        import agent_management as management
        changed=deepcopy(result)
        changed['strategy_review']['hub1_inventory_history']['rows'][0]['quantity']='999'
        self.assertIn('strategy_review_evidence_mismatch',management.validate_execution(
            changed,changed['execution']['request_scope'],1))

    def test_native_management_turnover_survives_validation_and_php_render(self):
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        import json,subprocess
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(1000,'4','153','100',frm=None,dest='101',day='2026-08-31')
        for i in range(42):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        result=self._run_native_inventory_management(db)
        review=result['strategy_review']
        t=review['hub1_native_product_warehouse_signals'][0]['historical_turnover']
        self.assertEqual(t['average_daily_closing_quantity'],'57.00')
        self.assertEqual(t['turns'],'1.4737')
        self.assertEqual(t['closing_quantity'],'16')
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('Историческая оборачиваемость',rendered.stdout)
        self.assertIn('57.00',rendered.stdout)
        self.assertIn('1.4737',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)

    def test_native_management_current_headings_from_exact_schema(self):
        from test_entity30_reader import SQLiteSession
        import json,subprocess
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.con.executescript("""
            CREATE TABLE app_entity_25(id INTEGER PRIMARY KEY,field_220 TEXT);
            CREATE TABLE app_entity_26(id INTEGER PRIMARY KEY,parent_item_id INTEGER,field_224 TEXT);
            CREATE TABLE app_entity_31(id INTEGER PRIMARY KEY,field_314 TEXT,field_306 TEXT);
            CREATE TABLE app_entity_33(id INTEGER PRIMARY KEY,field_329 TEXT);
            INSERT INTO app_entity_25 VALUES(25,'Группа <тест>');
            INSERT INTO app_entity_26 VALUES(26,25,'Подгруппа тест');
            INSERT INTO app_entity_31 VALUES(801,'91','101');
            INSERT INTO app_entity_33 VALUES(91,'Поставщик тест');
        """)
        db.movement(1,'4','153','8',frm=None,dest='101')
        db.link(1,801)
        db.movement(2)
        result=self._run_native_inventory_management(db)
        review=result['strategy_review']
        signal=next(s for s in review['hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')
        self.assertEqual(signal['supplier_receipts'][0]['supplier_name'],'Поставщик тест')
        self.assertEqual(signal['supplier_receipts'][0]['receipt_units_observed'],'8')
        self.assertEqual(signal['sale_issue_units_observed'],'2')
        group=next(g for g in review['hub1_native_group_totals'] if g['subcategory_id']=='26')
        self.assertEqual((group['category_name'],group['subcategory_name']),
                         ('Группа <тест>','Подгруппа тест'))
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        for expected in ('Поставщик тест (ID 91)','Группа &lt;тест&gt; (ID 25)','Подгруппа тест (ID 26)'):
            self.assertIn(expected,rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)
        self.assertNotIn('<тест>',rendered.stdout)

    def test_idle_catalog_native_dispatch_validation_and_php_card(self):
        from test_entity30_reader import SQLiteSession
        import json,subprocess
        db=SQLiteSession();self.addCleanup(db.con.close)
        # No dated movements in the selected period. Independently read a
        # positive opening for one SKU; the other current stocks alone do
        # not establish historical presence.
        db.movement(101,'4','153','12',frm=None,dest='101',day='2026-08-31',prod='28')
        db.movement(102,'4','153','99',frm=None,dest='101',day='2026-11-01',prod='28')
        result=self._run_native_inventory_management(db)
        review=result['strategy_review']
        self.assertEqual(review['hub1_native_entity30_summary']['movement_count_observed'],0)
        idle=review['hub1_native_idle_catalog']
        self.assertTrue(idle['catalog_complete'])
        self.assertEqual(len(idle['rows']),4)
        proved=next(x for x in idle['rows'] if x['product_id']=='28' and x['warehouse']=='ЮГ')
        self.assertEqual(proved['stock_quantity'],'2')
        self.assertEqual(proved['historical_turnover']['opening_quantity'],'12')
        self.assertEqual(proved['historical_turnover']['closing_quantity'],'12')
        self.assertEqual(proved['historical_turnover']['turns'],'0.0000')
        self.assertEqual(proved['forecast']['expected_14d'],'0.00')
        self.assertEqual(proved['forecast']['expected_30d'],'0.00')
        for x in idle['rows']:
            if (x['product_id'],x['warehouse'])!=('28','ЮГ'):
                self.assertIsNone(x['forecast'],repr(x))
                self.assertIsNone(x['historical_turnover'],repr(x))
        proposal=next(p for p in review['priorities'] if p.get('code')=='hub1_crm27_idle_stock_review')
        self.assertTrue(proposal['evidence_refs'])
        self.assertEqual(proposal['hub1_proposal']['source_movement_ids'],[])
        self.assertIsNone(proposal['hub1_proposal']['purchase_quantity'])
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('Номенклатура без датированных движений',rendered.stdout)
        self.assertIn('Ниже критического остатка',rendered.stdout)
        self.assertIn('Начало / конец: 12 / 12',rendered.stdout)
        self.assertIn('обороты: 0.0000',rendered.stdout)
        self.assertIn('0.00 / 0.00 компл',rendered.stdout)
        self.assertIn('Нет положительного исторического остатка',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)
        case={'scope':result['execution']['request_scope'],'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        output=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        cards=json.loads(output.stdout)
        self.assertTrue(cards)
        item=next(iter(cards.values()))
        self.assertTrue(item['evidence_refs'][0].startswith('27:'))
        self.assertFalse(item['can_execute'])
        self.assertIsNone(item['after']['purchase_quantity'])

    def test_idle_catalog_purchase_context_is_scoped_and_rendered(self):
        from test_entity30_reader import SQLiteSession
        import json,subprocess
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.con.executescript("""
            UPDATE app_entity_27 SET field_718='2' WHERE id=27;
            CREATE TABLE app_entity_37 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
                field_602 TEXT,field_606 TEXT,field_604 INTEGER,field_616 TEXT);
            CREATE TABLE app_entity_52 (id INTEGER PRIMARY KEY,field_1063 TEXT,
                field_1065 INTEGER,field_1066 BIGINT);
            CREATE TABLE app_entity_53 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
                field_1083 TEXT,field_1086 TEXT,field_1087 TEXT,field_1088 TEXT,
                field_1089 TEXT,field_1091 BIGINT);
            INSERT INTO app_entity_52 VALUES (55,'101',162,0),(56,'102',162,0),(57,'103',162,0);
            INSERT INTO app_entity_53 VALUES
                (201,55,'27','шт','12','2','189.50',0),
                (202,56,'28','компл','3','0','100',0),
                (203,57,'27','шт','999','0','100',0);
        """)
        result=self._run_native_inventory_management(db)
        review=result['strategy_review']
        self.assertEqual(review['hub1_native_entity30_summary']['movement_count_observed'],0)
        rows={(x['product_id'],x['warehouse']):x for x in review['hub1_native_idle_catalog']['rows']}
        first=rows['27','ЮГ']
        self.assertTrue(first['purchase_plan']['quantities_complete'])
        self.assertEqual(first['purchase_plan']['planned_quantities']['confirmed'],'10')
        self.assertIsNone(first['purchase_plan']['confirmed_remaining_quantity'])
        self.assertEqual(rows['27','Радуга']['purchase_plan']['planned_quantities']['confirmed'],'0')
        self.assertEqual(rows['28','Радуга']['purchase_plan']['planned_quantities']['confirmed'],'3')
        self.assertEqual(first['purchase_document_ids'],['55'])
        self.assertIsNone(first['replenishment_scenario']['purchase_quantity'])
        project=next(p for p in review['priorities'] if p.get('code')=='hub1_crm27_idle_stock_review')
        self.assertIn('№55',project['action'])
        self.assertEqual(project['hub1_proposal']['purchase_document_ids'],['55'])
        self.assertFalse(project['hub1_proposal']['can_execute'])
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('Открытые закупочные заявки по товарам',rendered.stdout)
        self.assertIn('№55 / строка №201',rendered.stdout)
        self.assertNotIn('№57 / строка №203',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)
        case={'scope':result['execution']['request_scope'],'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        output=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        item=next(iter(json.loads(output.stdout).values()))
        self.assertTrue(item['evidence_refs'][0].startswith('27:'))
        self.assertIn('52:55',item['evidence_refs'])
        self.assertFalse(item['can_execute'])
        self.assertIsNone(item['after']['purchase_quantity'])

        # Removing the coverage marker must not turn a missing document
        # scope into a proven zero even when some other product was read.
        import hub1_inventory_enhance as enhance
        old=enhance._with_crm_documents([dict(first)],[],[],
            {'purchase_read_complete':True},idle=True)[0]
        self.assertFalse(old['purchase_plan']['quantities_complete'])
        self.assertIsNone(old['purchase_plan']['planned_quantities']['confirmed'])

    def test_native_management_two_periods_are_independently_covered(self):
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(84):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        periods=[{'from':'2026-09-01','to':'2026-10-12'},
                 {'from':'2026-10-13','to':'2026-11-23'}]
        result=self._run_native_inventory_management(db,periods=periods)
        review=result['strategy_review']
        summary=review['hub1_native_entity30_summary']
        self.assertTrue(summary['complete_selected_period'])
        self.assertEqual(sorted(p['movement_count_observed'] for p in summary['by_period']),[42,42])
        self.assertEqual(sorted(s['forecast']['expected_14d'] for s in review['hub1_native_product_warehouse_signals']),['28.00','28.00'])
        self.assertIn('по периодам',result['answer'])

    def test_native_management_reads_full_long_period_beyond_ui_pages(self):
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_readers as readers
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(101):
            day=(date(2026,9,1)+timedelta(days=i)).isoformat()
            for j in range(3):db.movement(i*3+j+1,qty='2',day=day)
        db.movement(304,'6','',qty='9',frm='101',dest='102',day='2026-12-10')
        db.movement(305,qty='999',day='2026-12-11')
        result=self._run_native_inventory_management(db,end='2026-12-10',
            budget={'max_rows':6000,'max_queries':70,'per_query_rows':400})
        review=result['strategy_review']
        signal=next(s for s in review['hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')
        self.assertTrue(signal['read_complete'])
        self.assertEqual(signal['sale_issue_units_observed'],'606')
        self.assertEqual(signal['transfer_out_units'],'9')
        self.assertEqual(signal['forecast']['expected_14d'],'84.00')
        self.assertEqual(signal['forecast']['expected_30d'],'180.00')
        self.assertEqual(signal['forecast']['backtest']['absolute_error'],'0.00')
        self.assertEqual(review['hub1_native_entity30_summary']['movement_count_observed'],304)
        history=review['hub1_inventory_history']
        self.assertEqual(history['source_rows_in_response'],304)
        self.assertEqual(history['shown_rows'],220)
        self.assertEqual(history['display_next_after_id'],220)
        self.assertFalse(history['has_more_in_source'])
        with self.assertRaises(readers.ReadFailure):
            management.scope_for_request({'domain':'avito','account_id':1,'account_external_id':'123',
                'periods':[{'from':'2026-09-01','to':'2026-12-10'}]})

    def test_owned_analytical_continuation_after_real_read_budget(self):
        import json
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import hub1_inventory_resume as resume
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(101):
            for j in range(3):db.movement(i*3+j+1,qty='2',
                day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ','Радуга'],
                 'periods':[{'from':'2026-09-01','to':'2026-12-10'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        saved=[]
        first=management.run_management(db.con,request,'Анализ склада',actor,{},
            context={'budget':{'max_rows':150,'max_queries':30,'per_query_rows':400}},checkpoint=saved.append)
        self.assertEqual(first['validation_errors'],[])
        self.assertEqual(saved[-1],first)
        self.assertFalse(first['strategy_review']['hub1_native_entity30_summary']['complete_selected_period'])
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        runtime={'one':one}
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume(runtime,db.con,'Продолжи расчёт',followup,case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertIsNone(resume.load_owned_resume(runtime,db.con,'Продолжи расчёт',followup,case,
            dict(actor,user_id=2),scope,management.validate_execution))
        wrong_scope=dict(scope,warehouses=['yug'])
        self.assertIsNone(resume.load_owned_resume(runtime,db.con,'Продолжи расчёт',followup,case,actor,wrong_scope,management.validate_execution))
        self.assertIsNone(resume.load_owned_resume(runtime,db.con,'Продолжи расчёт',dict(followup,management_operation='recheck'),
            case,actor,scope,management.validate_execution))
        resumed=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted},
            context={'budget':{'max_rows':2000,'max_queries':70,'per_query_rows':400}})
        self.assertEqual(management.validate_execution(resumed,scope,1),[])
        review=resumed['strategy_review']
        self.assertTrue(review['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertEqual(review['hub1_native_entity30_summary']['movement_count_observed'],303)
        signal=next(s for s in review['hub1_native_product_warehouse_signals'] if s['warehouse']=='ЮГ')
        self.assertEqual(signal['forecast']['expected_14d'],'84.00')
        self.assertEqual(signal['forecast']['expected_30d'],'180.00')
        marker=next(r['data'] for r in resumed['evidence']['records'] if r.get('kind')=='crm_entity30_page')
        self.assertGreater(marker['resumed_verified_rows'],0)
        self.assertEqual(marker['resume_job_id'],10)
        db.con.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=10")
        self.assertIsNone(resume.load_owned_resume(runtime,db.con,'Продолжи расчёт',followup,case,actor,scope,management.validate_execution))

    def test_owned_catalog_continuation_native_dispatch_and_php(self):
        import json,subprocess
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_readers as readers
        import hub1_inventory_resume as resume
        from unittest.mock import patch
        db=SQLiteSession();self.addCleanup(db.con.close)
        # 202 selected products; a fully read empty journal must still allow
        # the owner's independent catalog checkpoint to be restored.
        for i in range(1000,1200):
            db.con.execute("INSERT INTO app_entity_27 VALUES(?,?,?,?,?,?,?,?,?,?)",
                (i,'Товар '+str(i),'SKU-'+str(i),108,'шт','5','6','0','25','26'))
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ'],
                 'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        original=readers.ReadSession.query
        def interrupted(session,sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_idle_catalog' and args[0]>0:raise RuntimeError('fixture budget interruption')
            return original(session,sql,args,limit=limit,label=label)
        budget={'budget':{'max_rows':4000,'max_queries':70,'per_query_rows':400}}
        with patch.object(readers.ReadSession,'query',interrupted):
            first=management.run_management(db.con,request,'Анализ склада',actor,{},context=budget)
        self.assertEqual(management.validate_execution(first,scope,1),[])
        mark=next(r['data'] for r in first['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(mark['movement_complete'])
        self.assertFalse(mark['catalog_complete'])
        self.assertEqual(mark['rows_scanned'],200)
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertTrue(trusted['catalog'])
        self.assertIsNone(resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,dict(actor,user_id=2),scope,management.validate_execution))
        final=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted},
            context=budget)
        self.assertEqual(management.validate_execution(final,scope,1),[])
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['catalog_complete'],repr(marker.get('reason')))
        self.assertEqual(marker['resumed_verified_catalog_rows'],200)
        self.assertEqual(marker['rows_scanned'],202)
        self.assertEqual(marker['catalog_resume_job_id'],10)
        facts=[r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_stock_without_movement']
        self.assertEqual(len(facts),202)
        self.assertEqual(len({r['product_id'] for r in facts}),202)
        review=final['strategy_review']
        self.assertTrue(review['hub1_native_idle_catalog']['catalog_complete'])
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('Номенклатура без датированных движений',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)

    def test_idle_catalog_checkpoint_before_first_row_can_resume(self):
        import json
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_readers as readers
        import hub1_inventory_resume as resume
        from unittest.mock import patch
        db=SQLiteSession();self.addCleanup(db.con.close)
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ'],
                 'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        original=readers.ReadSession.query
        def interrupted(session,sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_idle_catalog':raise RuntimeError('fixture budget interruption before first row')
            return original(session,sql,args,limit=limit,label=label)
        with patch.object(readers.ReadSession,'query',interrupted):
            first=management.run_management(db.con,request,'Анализ склада',actor,{})
        self.assertEqual(management.validate_execution(first,scope,1),[])
        marker=next(r['data'] for r in first['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['movement_complete'])
        self.assertFalse(marker['catalog_complete'])
        self.assertEqual(marker['rows_scanned'],0)
        self.assertEqual(marker['last_catalog_id'],0)
        self.assertEqual(marker['catalog_prefix_rows'],[])
        self.assertIsNone(marker['next_after_id'])
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertTrue(trusted['catalog'])
        with patch.object(readers.ReadSession,'query',interrupted):
            failed=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted})
        self.assertEqual(management.validate_execution(failed,scope,1),[])
        self.assertTrue(resume.preserve_checkpoint_on_failed_resume(trusted,failed))
        self.assertFalse(failed['strategy_review']['hub1_native_idle_catalog']['catalog_complete'])
        final=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted})
        self.assertEqual(management.validate_execution(final,scope,1),[])
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['catalog_complete'])
        self.assertEqual(marker['rows_scanned'],2)
        self.assertEqual(marker['resumed_verified_catalog_rows'],0)
        self.assertFalse(resume.preserve_checkpoint_on_failed_resume(trusted,final))
        facts=final['strategy_review']['hub1_native_idle_catalog']['rows']
        self.assertEqual({row['product_id'] for row in facts},{'27','28'})
        self.assertIsNone(resume._extract(final,scope,11,1))

    def test_idle_opening_retry_uses_owned_complete_catalog_and_fresh_balance(self):
        import json,subprocess
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_readers as readers
        import hub1_inventory_resume as resume
        from unittest.mock import patch
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(101,'4','153','12',frm=None,dest='101',day='2026-08-31',prod='28')
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ'],
                 'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        original=readers.ReadSession.query
        def interrupted(session,sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_opening_balance':raise RuntimeError('fixture budget interruption')
            return original(session,sql,args,limit=limit,label=label)
        with patch.object(readers.ReadSession,'query',interrupted):
            first=management.run_management(db.con,request,'Анализ склада',actor,{})
        self.assertEqual(management.validate_execution(first,scope,1),[])
        idle=first['strategy_review']['hub1_native_idle_catalog']
        self.assertTrue(idle['catalog_complete'])
        self.assertEqual(first['strategy_review']['hub1_native_entity30_summary']['movement_count_observed'],0)
        row=next(x for x in idle['rows'] if x['product_id']=='28')
        self.assertIsNone(row['forecast'])
        self.assertEqual(row['historical_turnover_reason'],'opening_read_unavailable')
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertFalse(trusted['periods'])
        self.assertTrue(trusted['catalog'])
        self.assertIsNone(resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,dict(actor,user_id=2),scope,management.validate_execution))
        db.con.execute("UPDATE app_entity_30 SET field_265='18' WHERE id=101")
        final=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted})
        self.assertEqual(management.validate_execution(final,scope,1),[])
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['catalog_complete'])
        self.assertEqual(marker['resumed_verified_catalog_rows'],2)
        self.assertEqual(marker['catalog_resume_job_id'],10)
        review=final['strategy_review']
        row=next(x for x in review['hub1_native_idle_catalog']['rows'] if x['product_id']=='28')
        self.assertEqual(row['historical_turnover']['opening_quantity'],'18')
        self.assertEqual(row['historical_turnover']['closing_quantity'],'18')
        self.assertEqual(row['forecast']['expected_14d'],'0.00')
        self.assertIsNone(resume._extract(final,scope,11,1))
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('Начало / конец: 18 / 18',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)

    def test_complete_movement_checkpoint_retries_missing_product_enrichment(self):
        import json
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import hub1_inventory_resume as resume
        import hub1_entity30_reader as reader
        from unittest.mock import patch
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(42):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ'],
                 'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        def no_catalog(session,movements,warnings):
            warnings.add('product_lookup_not_available')
        with patch.object(reader,'_product_details',side_effect=no_catalog):
            first=management.run_management(db.con,request,'Анализ склада',actor,{})
        self.assertEqual(management.validate_execution(first,scope,1),[])
        review=first['strategy_review']
        self.assertTrue(review['hub1_native_entity30_summary']['complete_selected_period'])
        self.assertIsNone(review['hub1_native_product_warehouse_signals'][0]['forecast'])
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        final=management.run_management(db.con,followup,'Продолжи расчёт',actor,
            {'hub1_inventory_resume':trusted})
        self.assertEqual(management.validate_execution(final,scope,1),[])
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity30_page')
        self.assertEqual(marker['resumed_verified_rows'],42)
        signal=final['strategy_review']['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(signal['forecast']['expected_14d'],'28.00')
        self.assertEqual(signal['forecast']['expected_30d'],'60.00')
        self.assertEqual(signal['stock_quantity'],'18')

    def test_complete_movement_checkpoint_retries_only_missing_opening_balance(self):
        import json
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_readers as readers
        import hub1_inventory_resume as resume
        from unittest.mock import patch
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(1000,'4','153','100',frm=None,dest='101',day='2026-08-31')
        for i in range(42):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        request={'domain':'inventory','source':'inventory','warehouses':['ЮГ'],
                 'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        original=readers.ReadSession.query
        def interrupted(session,sql,args=(),limit=None,label='saved_read'):
            if label=='crm_native_opening_balance':raise RuntimeError('fixture budget interruption')
            return original(session,sql,args,limit=limit,label=label)
        with patch.object(readers.ReadSession,'query',interrupted):
            first=management.run_management(db.con,request,'Анализ склада',actor,{})
        self.assertEqual(management.validate_execution(first,scope,1),[])
        signal=first['strategy_review']['hub1_native_product_warehouse_signals'][0]
        self.assertTrue(signal['read_complete'])
        self.assertEqual(signal['forecast']['expected_14d'],'28.00')
        self.assertEqual(signal['historical_turnover_reason'],'opening_read_unavailable')
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        followup=dict(request,management_followup=True,current_job_id=11)
        case={'baseline':{'scope':scope,'analysis_job_id':10}}
        trusted=resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,actor,scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertIsNone(resume.load_owned_resume({'one':one},db.con,'Продолжи расчёт',followup,
            case,dict(actor,user_id=2),scope,management.validate_execution))
        # The opening must be freshly aggregated; the selected movement prefix
        # has not changed, but a pre-period correction has.
        db.con.execute("UPDATE app_entity_30 SET field_265='120' WHERE id=1000")
        final=management.run_management(db.con,followup,'Продолжи расчёт',actor,{'hub1_inventory_resume':trusted})
        self.assertEqual(management.validate_execution(final,scope,1),[])
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity30_page')
        self.assertEqual(marker['resumed_verified_rows'],42)
        signal=final['strategy_review']['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(signal['historical_turnover']['opening_quantity'],'120')
        self.assertEqual(signal['historical_turnover']['closing_quantity'],'36')
        self.assertEqual(signal['historical_turnover']['average_daily_closing_quantity'],'77.00')
        self.assertIsNone(resume._extract(final,scope,11,1))

    def test_failed_owned_resume_keeps_card_and_can_retry(self):
        import json
        from copy import deepcopy
        from datetime import date,timedelta
        from unittest.mock import patch
        from test_entity30_reader import SQLiteSession
        import agent_management as management
        import agent_management_host as host
        import hub1_entity30_reader as reader
        db=SQLiteSession();self.addCleanup(db.con.close)
        for i in range(42):
            db.movement(i+1,qty='2',day=(date(2026,9,1)+timedelta(days=i)).isoformat())
        request={'domain':'inventory','source':'inventory','skill':'inventory','platform':'inventory',
                 'warehouses':['ЮГ'],'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        def no_catalog(session,movements,warnings):
            warnings.add('product_lookup_not_available')
        with patch.object(reader,'_product_details',side_effect=no_catalog):
            first=management.run_management(db.con,request,'Анализ склада',actor,{})
        self.assertEqual(management.validate_execution(first,scope,1),[])
        db.con.execute("CREATE TABLE hub_agent_jobs(id INTEGER PRIMARY KEY,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)")
        db.con.execute("INSERT INTO hub_agent_jobs VALUES(10,1,'user_request','done',?)",
            (json.dumps({'management_run':first},ensure_ascii=False),))
        case={'id':7,'revision':1,'baseline':{'scope':scope,'analysis_job_id':10,'read_policy':{'mode':'saved_only'}},
              'action':{'proposal':first['proposal']}}
        initial=deepcopy(case)
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        def owned(con,cid,owner):
            self.assertEqual((cid,owner),(7,1))
            return deepcopy(case)
        runtime={'one':one}
        question='Продолжи расчёт'
        with patch.object(host.cases,'load_case',side_effect=owned), patch.object(host,'_services',return_value={}), patch.object(host.cases,'save_analysis',return_value={'id':7,'revision':2}) as save:
            followup=host.resume_owned_case(db.con,{'case_id':7},1,question,actor,
                dict(request,user_id=1,actor_context=actor,current_job_id=11,intent='management_insight'))
            self.assertEqual(management.scope_for_request(followup),scope)
            self.assertTrue(followup['management_followup'])
            # Mirror the published worker's post-restore task contract binding.
            original=str(followup.get('original_task_text') or followup.get('original_text') or question)
            followup['task_contract']=host.agent_contracts.build_contract(original,followup)
            followup['tool_request_scope']=host.agent_tool_adapters.request_scope(followup)
            with patch.object(reader,'_prefix_matches',side_effect=RuntimeError('test read failure')):
                body,meta=host.handle(runtime,db.con,question,followup)
            self.assertTrue(meta['inventory_resume_checkpoint_preserved'],meta)
            self.assertEqual((meta['management_case_id'],meta['management_case_revision']),(7,1))
            self.assertFalse(meta.get('analysis_record_saved',False))
            self.assertFalse(meta['internal_write_performed'])
            self.assertIn('Исходная карточка',body)
            self.assertFalse(any(r.get('kind')=='crm_entity30_movement' for r in meta['management_evidence']['records']))
            save.assert_not_called()
            self.assertEqual(case,initial)
            body,meta=host.handle(runtime,db.con,question,dict(followup,current_job_id=12))
            self.assertFalse(meta.get('inventory_resume_checkpoint_preserved',False))
            save.assert_called_once()
            result=save.call_args.args[3]
            self.assertEqual(management.validate_execution(result,scope,1),[])
            signal=result['strategy_review']['hub1_native_product_warehouse_signals'][0]
            self.assertEqual(signal['forecast']['expected_14d'],'28.00')
            self.assertEqual(signal['forecast']['expected_30d'],'60.00')
            self.assertEqual(next(r['data']['resume_job_id'] for r in result['evidence']['records']
                if r.get('kind')=='crm_entity30_page'),10)

    def test_native_management_bad_quantity_or_unit_blocks_only_affected_series(self):
        from datetime import date,timedelta
        from test_entity30_reader import SQLiteSession
        cases=[('missing',None,'quantity_unknown'),('nan','NaN','quantity_unknown'),
               ('infinity','Infinity','quantity_unknown'),('invalid','не число','quantity_unknown'),
               ('unit','2','unit_unknown')]
        for name,quantity,reason in cases:
            with self.subTest(name=name):
                db=SQLiteSession();self.addCleanup(db.con.close)
                db.movement(1,qty=quantity,prod='27',frm='101')
                if reason=='unit_unknown':
                    db.con.execute('UPDATE app_entity_27 SET field_246=999,field_399=NULL WHERE id=27')
                for i in range(42):
                    day=(date(2026,9,1)+timedelta(days=i)).isoformat()
                    db.movement(i+2,qty='2',day=day,prod='28',frm='101')
                    db.movement(i+44,qty='2',day=day,prod='27',frm='102')
                result=self._run_native_inventory_management(db)
                review=result['strategy_review']
                signals={(s['product_id'],s['warehouse']):s
                         for s in review['hub1_native_product_warehouse_signals']}
                affected=signals['27','ЮГ']
                self.assertTrue(affected['read_complete'])
                self.assertFalse(affected['data_quality']['valid_for_forecast'])
                self.assertIn(reason,affected['forecast_unavailable_reasons'])
                self.assertEqual(affected['data_quality']['movement_ids_by_reason'][reason],[1])
                self.assertIsNone(affected['forecast'])
                self.assertIn('SKU-27, склад ЮГ: прогноз не рассчитан',result['answer'])
                self.assertIn('единица измерения' if reason=='unit_unknown' else
                              'неизвестное или некорректное количество',result['answer'])
                valid=signals['28','ЮГ']
                self.assertTrue(valid['data_quality']['valid_for_forecast'])
                self.assertEqual(valid['forecast']['expected_14d'],'28.00')
                self.assertEqual(valid['forecast']['expected_30d'],'60.00')
                self.assertEqual(valid['forecast']['backtest']['absolute_error'],'0.00')
                if reason=='quantity_unknown':
                    self.assertEqual(signals['27','Радуга']['forecast']['expected_14d'],'28.00')
                else:
                    self.assertIsNone(signals['27','Радуга']['forecast'])
                native=[r['data'] for r in result['evidence']['records']
                        if r.get('kind')=='crm_entity30_movement']
                self.assertEqual(len(native),85)
                self.assertEqual({r['movement_id'] for r in native},set(range(1,86)))
                self.assertEqual(review['hub1_inventory_history']['shown_rows'],85)
                damaged=next(r for r in native if r['movement_id']==1)
                if reason=='quantity_unknown':self.assertIsNone(damaged['quantity'])
                else:
                    self.assertEqual(damaged['unit'],'999')
                    self.assertFalse(damaged['unit_resolved'])

    def test_native_movement_reader_accepts_actual_baseline_normalized_scope_and_cursor(self):
        import agent_management as management
        import agent_management_readers as readers
        import hub1_entity30_reader as native
        from test_entity30_reader import SQLiteSession
        raw={'domain':'inventory','source':'inventory',
             'warehouses':['ЮГ','Радуга'],
             'periods':[{'from':'2026-09-01','to':'2026-09-30'}]}
        parsed=management.scope_for_request(raw)
        self.assertEqual(parsed['dataset'],'crm_hardware_materials')
        self.assertEqual(parsed['warehouses'],['raduga','yug'])
        self.assertEqual(parsed['entity30_after_id'],0)
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(1);db.movement(2);db.movement(3)
        session=readers.ReadSession(db.con,budget={'max_rows':2000,'max_queries':40,'per_query_rows':400})
        first=native.read_entity30_movements(session,parsed,page_limit=2,max_pages=1)[0]
        self.assertEqual([x['movement_id'] for x in first['movements']],[1,2])
        self.assertTrue(first['has_more'])
        self.assertEqual(first['next_after_id'],2)
        parsed2=management.scope_for_request({**raw,'entity30_after_id':str(first['next_after_id'])})
        second=native.read_entity30_movements(session,parsed2,page_limit=2,max_pages=1)[0]
        self.assertEqual([x['movement_id'] for x in second['movements']],[3])
        self.assertFalse(second['has_more'])
        for bad in (-1, 1.5, '2x', 2**64, True):
            with self.assertRaises(readers.ReadFailure):
                management.scope_for_request({**raw,'entity30_after_id':bad})

    def test_existing_readsession_with_native_crm_stock(self):
        import agent_management_readers as old
        import hub1_entity30_reader as n
        from test_entity30_reader import SQLiteSession,scope as native_scope
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.movement(1,qty='2',frm='101')
        ses=old.ReadSession(db.con,budget={'max_rows':2000,'max_queries':30,'per_query_rows':400})
        r=n.read_entity30_movements(ses,native_scope())
        self.assertEqual(r[0]['status'],'ok')
        self.assertEqual(r[0]['movements'][0]['warehouse_from'],'ЮГ')
        self.assertEqual(r[0]['movements'][0]['unit'],'шт')
        self.assertFalse(ses.truncated)

    def test_baseline_strategy_uses_crm_movement(self):
        import agent_hub1_strategy as original
        import hub1_inventory_reader as h
        from test_entity30_reader import SQLiteSession,scope as native_scope
        db=SQLiteSession();self.addCleanup(db.con.close);db.movement(1)
        class R:READERS={'inventory.movements_saved':lambda ses,sc:{'records':[]}}
        h.attach(R);sc=native_scope()
        raw=R.READERS['inventory.movements_saved'](db,sc)
        x={'execution':{'request_scope':sc,'scope_hash':'unit-only','steps':[]},
           'evidence':{'records':raw['records'],'metrics':[]}}
        draft=lambda *args: {'code':args[0],'status':'draft'}
        result=original.build(x,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        self.assertIn('Склад — движения CRM:',result['headline'])
        self.assertEqual(result['hub1_native_product_warehouse_signals'][0]['unit'],'шт')
        self.assertFalse(result['priorities'][0]['hub1_proposal']['can_execute'])

    def test_baseline_direct_metrica_goal_signal_remains_non_lead(self):
        import agent_hub1_strategy as original
        from test_interim_goals import scope,signal
        x=scope();x['execution'].update(scope_hash='interim-goals',steps=[])
        x['evidence'].update(metrics=[signal('direct',16),signal('metrica',77)], records=[])
        draft=lambda *args: {'code':args[0],'status':'draft'}
        result=original.build(x,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        self.assertIn('Метрики (счётчик counter-2): 77',result['headline'])
        self.assertIn('Конверсии Директа: 16',result['headline'])
        self.assertNotIn('verified_direct_contacts',result)
        self.assertTrue(all(not v['is_confirmed_contacts'] for v in result['interim_marketing_signals']))

    def test_baseline_direct_metrica_comparison_remains_non_lead(self):
        import agent_hub1_strategy as original
        from test_interim_goals import scope,signal
        x=scope();x['execution'].update(scope_hash='interim-comparison',steps=[])
        earlier={'from':'2026-11-20','to':'2026-11-20'}
        later={'from':'2026-11-22','to':'2026-11-22'}
        x['execution']['request_scope']['periods']=[earlier,later]
        metrics=[]
        for kind,before,after in [('direct',16,8),('metrica',77,80)]:
            for period,value in [(earlier,before),(later,after)]:
                m=signal(kind,value)
                m['period']=period
                m['coverage']['complete']=True
                metrics.append(m)
        x['evidence'].update(metrics=metrics,records=[])
        draft=lambda *args: {'code':args[0],'status':'draft'}
        result=original.build(x,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        self.assertIn('16 → 8 (-8)',result['headline'])
        self.assertIn('77 → 80 (+3)',result['headline'])
        self.assertNotIn('verified_direct_contacts',result)
        self.assertEqual(len(result['interim_marketing_comparisons']),2)
        self.assertTrue(all(not v['is_confirmed_contacts'] and not v['causality_established']
                            for v in result['interim_marketing_comparisons']))
        self.assertFalse(result['external_writes_performed'])

    def test_native_saved_direct_and_metrica_calendar_comparison(self):
        import agent_management_readers as readers
        import agent_hub1_strategy as original
        from test_entity30_reader import SQLiteSession
        from test_interim_goals import scope
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.con.executescript("""
        CREATE TABLE hub_metrics_daily(source_code TEXT, account_external_id TEXT,
            scope_type TEXT, scope_external_id TEXT, metric_date TEXT,
            impressions INTEGER, clicks INTEGER, spend NUMERIC, conversions NUMERIC,
            provenance TEXT, source_updated_at TEXT, updated_at TEXT);
        CREATE TABLE hub_yandex_metrica_counters(account_id INTEGER,counter_id TEXT,name TEXT,site TEXT,selected INTEGER);
        CREATE TABLE hub_yandex_metrica_daily(account_id INTEGER,counter_id TEXT,metric_date TEXT,
            visits INTEGER,users INTEGER,pageviews INTEGER,goal_reaches NUMERIC,bounce_rate NUMERIC);
        INSERT INTO hub_yandex_metrica_counters VALUES(7,'counter-2','Кухни','https://kitchen.felice.ru',1),
            (7,'unselected','Чужой сайт','https://example.invalid',0),(8,'counter-2','Чужой аккаунт','https://example.invalid',1);
        INSERT INTO hub_metrics_daily VALUES
            ('yandex_direct','direct-1','account','direct-1','2026-11-20',100,10,50,16,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','account','direct-1','2026-11-21',100,10,50,0,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','account','direct-1','2026-11-23',100,10,50,3,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','account','direct-1','2026-11-24',100,10,50,5,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','campaign','campaign-1','2026-11-20',100,10,50,999,'fixture',NULL,NULL),
            ('yandex_direct','foreign','account','foreign','2026-11-20',100,10,50,999,'fixture',NULL,NULL);
        INSERT INTO hub_yandex_metrica_daily VALUES
            (7,'counter-2','2026-11-20',10,10,10,40,0),(7,'counter-2','2026-11-21',10,10,10,37,0),
            (7,'counter-2','2026-11-23',10,10,10,40,0),(7,'counter-2','2026-11-24',10,10,10,40,0),
            (7,'unselected','2026-11-20',10,10,10,999,0),(8,'counter-2','2026-11-20',10,10,10,999,0);
        """)
        x=scope();sc=x['execution']['request_scope']
        sc.update(objects=[],counter_ids=['counter-2'],goal_ids=[],
                  periods=[{'from':'2026-11-20','to':'2026-11-21'},
                           {'from':'2026-11-23','to':'2026-11-24'}])
        def build():
            session=readers.ReadSession(db.con,budget={'max_rows':200,'max_queries':30,'per_query_rows':100})
            direct=readers.READERS['direct.metrics_saved'](session,sc)
            metrica=readers.metrica_metrics(session,sc)
            x['execution'].update(scope_hash='native-marketing-calendar',steps=[])
            x['evidence'].update(metrics=direct['metrics']+metrica['metrics'],records=[])
            draft=lambda *args: {'code':args[0],'status':'draft'}
            return original.build(x,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        r=build()
        self.assertIn('16 → 8 (-8)',r['headline'])
        self.assertIn('77 → 80 (+3)',r['headline'])
        self.assertIn('полнота импорта не подтверждена',r['headline'])
        self.assertNotIn('verified_direct_contacts',r)
        self.assertEqual({q['coverage_kind'] for q in r['interim_marketing_comparisons']},{'saved_calendar_only'})
        # Real zero is a known value, SQL NULL is not. Keep Metrica independent.
        db.con.execute("UPDATE hub_metrics_daily SET conversions=NULL WHERE account_external_id='direct-1' AND scope_type='account' AND metric_date='2026-11-21'")
        r=build()
        self.assertEqual([q['kind'] for q in r['interim_marketing_comparisons']],['metrica_goal_reaches'])
        # Duplicate a stored day deliberately in the unconstrained fixture.
        db.con.execute("INSERT INTO hub_yandex_metrica_daily SELECT * FROM hub_yandex_metrica_daily WHERE account_id=7 AND counter_id='counter-2' AND metric_date='2026-11-20'")
        r=build()
        self.assertNotIn('interim_marketing_comparisons',r)
        self.assertFalse(any(q['kind']=='metrica_goal_reaches' and q['period']['from']=='2026-11-20'
                             for q in r['interim_marketing_signals']))


    def test_native_campaign_daily_fallback_without_double_count(self):
        import agent_management_readers as readers
        import agent_hub1_strategy as original
        from test_entity30_reader import SQLiteSession
        from test_interim_goals import scope
        db=SQLiteSession();self.addCleanup(db.con.close)
        db.con.executescript("""
        CREATE TABLE hub_metrics_daily(source_code TEXT, account_external_id TEXT,
            scope_type TEXT, scope_external_id TEXT, metric_date TEXT,
            impressions INTEGER, clicks INTEGER, spend NUMERIC, conversions NUMERIC,
            provenance TEXT, source_updated_at TEXT, updated_at TEXT);
        INSERT INTO hub_metrics_daily VALUES
            ('yandex_direct','direct-1','campaign','1','2026-11-20',100,10,50,1.25,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','campaign','2','2026-11-20',200,20,75,0.75,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','campaign','1','2026-11-21',100,10,50,100,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','account','direct-1','2026-11-21',100,10,50,0,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','campaign','1','2026-11-22',100,10,50,3,'fixture',NULL,NULL),
            ('yandex_direct','direct-1','campaign','2','2026-11-23',100,10,50,1,'fixture',NULL,NULL),
            ('yandex_direct','other','campaign','3','2026-11-20',100,10,50,999,'fixture',NULL,NULL);
        """)
        # More campaigns than a bounded raw SELECT page. The grouped read
        # must nevertheless count all 202 campaigns for this day.
        db.con.executemany("INSERT INTO hub_metrics_daily VALUES ('yandex_direct','direct-1','campaign',?,'2026-11-20',1,1,1,0,'fixture',NULL,NULL)",
                           [(str(i),) for i in range(1000,1200)])
        x=scope();sc=x['execution']['request_scope']
        sc.update(objects=[],periods=[{'from':'2026-11-20','to':'2026-11-21'},
                                      {'from':'2026-11-22','to':'2026-11-23'}])
        def build():
            session=readers.ReadSession(db.con,budget={'max_rows':200,'max_queries':30,'per_query_rows':4})
            result=readers.direct_metrics(session,sc)
            x['execution'].update(scope_hash='campaign-fallback',steps=[])
            x['evidence'].update(metrics=result['metrics'],records=[])
            draft=lambda *args: {'code':args[0],'status':'draft'}
            return result,original.build(x,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        before=db.con.total_changes
        result,review=build()
        self.assertEqual(db.con.total_changes,before)
        conversions=[m for m in result['metrics'] if m['name']=='conversions']
        self.assertEqual([m['value'] for m in conversions],[2,4])
        impressions=[m for m in result['metrics'] if m['name']=='impressions']
        self.assertEqual(impressions[0]['value'],600)
        self.assertEqual(conversions[0]['coverage']['derived_campaign_dates'],['2026-11-20'])
        self.assertFalse(conversions[0]['coverage']['complete'])
        self.assertIn('2 → 4 (+2)',review['headline'])
        self.assertIn('сумма сохранённых кампаний',review['headline'])
        self.assertNotIn('verified_direct_contacts',review)
        db.con.execute("UPDATE hub_metrics_daily SET conversions=NULL WHERE scope_type='account'")
        _,review=build()
        self.assertNotIn('interim_marketing_comparisons',review)
        db.con.execute("UPDATE hub_metrics_daily SET conversions=0 WHERE scope_type='account'")
        db.con.execute("INSERT INTO hub_metrics_daily SELECT * FROM hub_metrics_daily WHERE scope_external_id='2' AND metric_date='2026-11-20'")
        _,review=build()
        self.assertNotIn('interim_marketing_comparisons',review)

    def test_native_entity30_reader_uses_existing_readsession(self):
        from test_entity30_reader import SQLiteSession as NativeDB, scope as native_scope
        import agent_management_readers as old
        import hub1_entity30_reader as native
        db=NativeDB();self.addCleanup(db.con.close)
        db.movement(1,'4','153','12',frm=None,dest='101')
        db.movement(2,'5','150','4',frm='101')
        db.movement(3,'6','', '8',frm='101',dest='102')
        session=old.ReadSession(db.con,budget={'max_rows':2000,'max_queries':30,'per_query_rows':400})
        result=native.read_entity30_movements(session,native_scope())
        self.assertEqual(result[0]['status'],'ok')
        self.assertEqual(result[0]['movement_count'],3)
        self.assertEqual(result[0]['customer_issue_quantity'],'4')
        self.assertFalse(session.truncated)

    def test_native_entity30_events_surface_in_existing_strategy(self):
        import agent_hub1_strategy as original
        import hub1_entity30_reader as native
        from test_entity30_reader import SQLiteSession as NativeDB, scope as native_scope
        db=NativeDB();self.addCleanup(db.con.close)
        db.movement(1,'5','150','3')
        actual_scope=native_scope()
        report=native.read_entity30_movements(db,actual_scope)[0]
        records=[]
        for k,r in enumerate(report['movements']):
            records.append({'kind':'crm_entity30_movement','source':'inventory',
                'account_id':actual_scope.get('account_id'),
                'dataset':actual_scope['dataset'],'object_id':r['product_id'],
                'period':report['period'],
                'provenance':{'kind':'crm_native_movement','table':'app_entity_30'},
                'data':r,'evidence_id':f'crm30-{k}'})
        context={'execution':{'request_scope':actual_scope,'scope_hash':'unit-only',
                'steps':[]},'evidence':{'records':records,'metrics':[]}}
        draft=lambda *args: {'code':args[0], 'status':'draft'}
        built=original.build(context,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        self.assertIn('Склад — движения CRM:',built['headline'])
        self.assertEqual(built['hub1_native_entity30_summary']['by_physical_type']['5'],1)
        self.assertIsNone(built['hub1_native_entity30_summary']['purchase_quantity'])
        self.assertFalse(built['external_writes_performed'])

    def test_native_orders_and_purchases_work_with_published_readsession(self):
        import agent_management_readers as old
        import hub1_entity30_reader as native
        from hub1_stock_context import read_stock_context
        from test_entity30_reader import SQLiteSession as NativeDB, scope as native_scope
        db=NativeDB();self.addCleanup(db.con.close)
        db.movement(1,'5','150','3',frm='101',prod='27')
        db.con.executescript('''
            CREATE TABLE app_entity_37 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
              field_602 TEXT,field_606 TEXT,field_604 INTEGER,field_616 TEXT);
            CREATE TABLE app_entity_52 (id INTEGER PRIMARY KEY,field_1063 TEXT,
              field_1065 INTEGER,field_1066 BIGINT);
            CREATE TABLE app_entity_53 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
              field_1083 TEXT,field_1086 TEXT,field_1087 TEXT,field_1088 TEXT,
              field_1089 TEXT,field_1091 BIGINT);
            INSERT INTO app_entity_37 VALUES (101,55,'27','5',703,'101');
            INSERT INTO app_entity_52 VALUES (55,'101',901,0);
            INSERT INTO app_entity_53 VALUES (201,55,'27','108','12','2','189.50',0);
        ''')
        session=old.ReadSession(db.con,budget={'max_rows':2000,'max_queries':35,'per_query_rows':500})
        selected=native_scope(warehouses=['ЮГ'])
        movement=native.read_entity30_movements(session,selected)
        context=read_stock_context(session,selected,movement)
        self.assertEqual(context['status'],'ok')
        self.assertEqual(context['orders'][0]['order_id'],55)
        self.assertEqual(context['purchases'][0]['purchase_id'],55)
        self.assertEqual(context['purchases'][0]['ordered_quantity'],'12')
        self.assertFalse(session.truncated)

    def test_stock_history_server_endpoint_is_inside_existing_agent_acl(self):
        root=Path(CANDIDATE)/'felice_hub/modules/agent'
        act=(root/'actions/index.php').read_text(encoding='utf-8')
        self.assertEqual(act.count("require __DIR__.'/hub1_stock_page.php';"),1)
        self.assertLess(act.index('hub1_history_page'),act.index('agent_status_fragment'))
        endpoint=(root/'actions/hub1_stock_page.php').read_text(encoding='utf-8')
        self.assertIn("$access->require('layer_agent'",endpoint)
        self.assertIn("$access->can('layer_sales')",endpoint)
        self.assertIn('felice_hub1_history_scope',endpoint)
        self.assertIn('FeliceHub09661QuestionHistory',endpoint)
        ui=(root/'views/index.php').read_text(encoding='utf-8')
        self.assertEqual(ui.count("require __DIR__.'/hub1_stock_navigation.php';"),1)

    def test_project_decisions_are_separate_from_legacy_case_and_after_validation(self):
        root=Path(CANDIDATE)/'felice_hub'
        act=(root/'modules/agent/actions/index.php').read_text(encoding='utf-8')
        view=(root/'modules/agent/views/management_case.php').read_text(encoding='utf-8')
        agent=(Path(CANDIDATE)/'felice_private/hub/app/agent_management.py').read_text(encoding='utf-8')
        self.assertEqual(act.count("require __DIR__.'/hub1_proposal_decision.php';"),1)
        self.assertLess(act.index('hub1_proposal_decision'),act.index('management_decision'))
        self.assertEqual(view.count("require __DIR__.'/hub1_project_cards.php';"),1)
        self.assertEqual(view.count("require __DIR__.'/hub1_stock_history.php';"),1)
        self.assertTrue((root/'classes/hub_v100/proposal_review.php').is_file())
        ui=(root/'modules/agent/views/index.php').read_text(encoding='utf-8')
        self.assertEqual(ui.count("require __DIR__.'/hub1_proposal_actions.php';"),1)
        # Published validator requires a verbatim build_priorities(result).
        # The canonical builder now includes UI data; no later mutation may
        # invalidate the saved result when the host revalidates it.
        original="result['strategy_review'] = agent_management_priorities.build_priorities(result)"
        validate="result['validation_errors'] = validate_execution(result, scope, actor_id)"
        enrich="result['strategy_review'] = _hub1_management_view.attach_review(result['strategy_review'], result)"
        self.assertEqual(agent.count(original),1)
        self.assertEqual(agent.count(enrich),0)
        self.assertLess(agent.index(original),agent.index(validate))
        self.assertIn("result['proposal']['strategy_review'] = deepcopy(result['strategy_review'])",agent)
        endpoint=(root/'modules/agent/actions/hub1_proposal_decision.php').read_text(encoding='utf-8')
        for item in ('FeliceHubManagementV0979','FeliceHub09661QuestionHistory','felice_hub1_case_projects',"$actor['is_admin']",'hash_equals'):
            self.assertIn(item,endpoint)
        self.assertNotIn('management->decide(',endpoint)

    def test_project_progress_and_saved_readback_use_separate_existing_agent_route(self):
        root=Path(CANDIDATE)/'felice_hub'
        act=(root/'modules/agent/actions/index.php').read_text(encoding='utf-8')
        view=(root/'modules/agent/views/hub1_project_cards.php').read_text(encoding='utf-8')
        ui=(root/'modules/agent/views/index.php').read_text(encoding='utf-8')
        self.assertEqual(act.count("require __DIR__.'/hub1_project_progress.php';"),1)
        self.assertEqual(ui.count("require __DIR__.'/hub1_project_progress_actions.php';"),1)
        # D3 user-facing simplification: one approval only; internal progress
        # and execution-intent routes remain guarded but are not user prompts.
        self.assertNotIn("require __DIR__.'/hub1_project_progress.php'",view)
        self.assertIn('Согласовать предложение',view)
        self.assertIn('data-hub1-review-form',view)
        self.assertTrue((root/'classes/hub_v100/project_progress.php').is_file())
        for path in ('modules/agent/views/hub1_project_progress.php',
                     'modules/agent/views/hub1_project_progress_actions.php',
                     'modules/agent/actions/hub1_project_progress.php'):
            self.assertTrue((root/path).is_file(),path)
        endpoint=(root/'modules/agent/actions/hub1_project_progress.php').read_text(encoding='utf-8')
        for word in ('FeliceHub09661QuestionHistory','FeliceHubManagementV0979',
                     'felice_hub1_case_projects',"$actor['is_admin']",'hash_equals'):
            self.assertIn(word,endpoint)
        self.assertNotIn('management->decide(',endpoint)
        lib=(root/'classes/hub_v100/project_progress.php').read_text(encoding='utf-8')
        self.assertIn('hub1_proposal_prepared',lib)
        self.assertIn('hub1_proposal_observed',lib)
        self.assertNotIn('UPDATE app_entity_',lib)
        self.assertNotIn('CREATE TABLE',lib)

    def test_execution_intent_is_separate_authenticated_nonexecuting_route(self):
        root=Path(CANDIDATE)/'felice_hub'
        act=(root/'modules/agent/actions/index.php').read_text(encoding='utf-8')
        ui=(root/'modules/agent/views/index.php').read_text(encoding='utf-8')
        project=(root/'modules/agent/views/hub1_project_progress.php').read_text(encoding='utf-8')
        self.assertEqual(act.count("require __DIR__.'/hub1_execution_request.php';"),1)
        self.assertLess(act.index('hub1_execution_request'),act.index('management_decision'))
        self.assertEqual(ui.count("require __DIR__.'/hub1_execution_intent_actions.php';"),1)
        self.assertEqual(project.count("require __DIR__.'/hub1_execution_intent.php';"),1)
        handler=(root/'modules/agent/actions/hub1_execution_request.php').read_text(encoding='utf-8')
        for name in ('FeliceHub09661QuestionHistory','FeliceHubManagementV0979',
                     'felice_hub1_case_projects',"$actor['is_admin']",'hash_equals',
                     'external_writes_performed'):
            self.assertIn(name,handler)
        lib=(root/'classes/hub_v100/execution_intent.php').read_text(encoding='utf-8')
        self.assertIn('hub1_execution_intent',lib)
        self.assertIn('provider_preflight_required',lib)
        self.assertNotIn('UPDATE app_entity_',lib)
        self.assertNotIn('CREATE TABLE',lib)
        self.assertNotIn('curl_exec',lib)
        self.assertNotIn('file_get_contents(\'https:',lib)
        for name in ('modules/agent/views/hub1_execution_intent.php',
                     'modules/agent/views/hub1_execution_intent_actions.php',
                     'modules/agent/actions/hub1_execution_request.php'):
            self.assertTrue((root/name).is_file(),name)

    def test_direct_provider_preflight_is_format_guard_not_executor(self):
        root=Path(CANDIDATE)/'felice_hub'
        provider=(root/'classes/hub_v100/provider_preflight.php').read_text(encoding='utf-8')
        self.assertIn('Campaigns.get',provider)
        self.assertIn('NegativeKeywords',provider)
        self.assertIn('avito_title_requires_autoload_workflow',provider)
        self.assertNotIn('curl_exec',provider)
        self.assertNotIn('file_get_contents(',provider)
        self.assertNotIn('execution_authorized=true',provider)
        project=(root/'modules/agent/views/hub1_project_cards.php').read_text(encoding='utf-8')
        self.assertIn('Согласовать предложение',project)
        self.assertNotIn("require __DIR__.'/hub1_project_progress.php'",project)

    def test_avito_listing_draft_does_not_consume_customer_reply_intent(self):
        import unified_agent as worker
        listing = 'Авито: подготовь черновик нового объявления на основе объявления ID 80.'
        self.assertTrue(worker._avito_new_listing_draft_requested(listing))
        self.assertFalse(worker._messenger_reply_draft_request(listing))
        repeated = listing + ' Составь проект нового объявления.'
        self.assertTrue(worker._avito_new_listing_draft_requested(repeated))
        self.assertFalse(worker._messenger_reply_draft_request(repeated))
        reply = 'Авито: подготовь черновик ответа клиенту.'
        self.assertFalse(worker._avito_new_listing_draft_requested(reply))
        self.assertTrue(worker._messenger_reply_draft_request(reply))
        combined = listing + ' Подготовь черновик ответа клиенту.'
        self.assertTrue(worker._avito_new_listing_draft_requested(combined))
        self.assertTrue(worker._messenger_reply_draft_request(combined))

    def test_patch_is_in_existing_management_file_without_other_changes(self):
        text=(Path(CANDIDATE)/'felice_private/hub/app/agent_management.py').read_text(encoding='utf-8')
        self.assertEqual(text.count('import hub1_direct_reader as _hub1_direct_reader'),1)
        self.assertEqual(text.count('_hub1_direct_reader.attach(readers)'),1)
        self.assertEqual(text.count('_hub1_inventory_reader.attach(readers)'),1)

if __name__=='__main__':unittest.main()
