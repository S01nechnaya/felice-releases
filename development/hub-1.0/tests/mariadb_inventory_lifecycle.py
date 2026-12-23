"""Isolated MariaDB gate for the actual staged inventory host and case storage.

The service exists only inside this CI job. The fixture never connects to
a configured CRM or an advertising API. Unlike SQLite, this exercises
MariaDB's statement-local timeout, collation, bound parameters and transactions.
"""
import base64
import hashlib
import html
import re
import shutil
import subprocess
import tempfile
import json
import os
from pathlib import Path
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pymysql

APP = Path(os.environ['HUB1_CANDIDATE_DIR']) / 'felice_private/hub/app'
sys.path.insert(0, str(APP))
import agent_management as management
import agent_management_host as host
import agent_management_readers as readers
import agent_management_cases as cases
import hub1_entity30_reader as native
import hub1_inventory_resume as resume
import unified_agent as worker


class MariaDBInventoryLifecycle(unittest.TestCase):
    def setUp(self):
        # No production URL, configuration file, credentials or override is read.
        self.con = pymysql.connect(host='127.0.0.1',
            port=int(os.environ['HUB1_TEST_MARIADB_PORT']),
            user='hub1_test', password='hub1_fixture_only',
            database='hub1_test', charset='utf8mb4', autocommit=True,
            cursorclass=pymysql.cursors.DictCursor, connect_timeout=5,
            read_timeout=20, write_timeout=20)
        self.addCleanup(self.con.close)
        self.assertIn('mariadb', self.con.get_server_info().lower())
        self.assertEqual(self.one(self.con, 'SELECT DATABASE() AS db', ())['db'], 'hub1_test')
        # Minimal CRM and existing HUB storage columns used by the real modules.
        # All rows are synthetic and the database is a fresh disposable service.
        ddl = """
        CREATE TABLE app_entity_29 (id INTEGER PRIMARY KEY, field_256 VARCHAR(100));
        CREATE TABLE app_configuration (configuration_name VARCHAR(100), configuration_value VARCHAR(100));
        CREATE TABLE app_global_lists_choices (id INTEGER, lists_id INTEGER, name VARCHAR(100));
        CREATE TABLE app_entity_27 (id INTEGER PRIMARY KEY, field_235 VARCHAR(255),
            field_236 VARCHAR(255), field_246 INTEGER, field_399 VARCHAR(100),
            field_248 VARCHAR(100), field_718 VARCHAR(100), field_965 VARCHAR(100),
            field_233 VARCHAR(100), field_237 VARCHAR(100));
        CREATE TABLE app_entity_30 (id INTEGER PRIMARY KEY, field_264 VARCHAR(100),
            field_265 VARCHAR(100), field_266 VARCHAR(100), field_267 VARCHAR(100),
            field_270 VARCHAR(100), field_271 VARCHAR(100), field_277 BIGINT,
            field_906 VARCHAR(100), field_711 VARCHAR(255))
            DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
        CREATE TABLE app_related_items_30_31 (entity_30_items_id INTEGER, entity_31_items_id INTEGER);
        CREATE TABLE app_related_items_30_36 (entity_30_items_id INTEGER, entity_36_items_id INTEGER);
        CREATE TABLE app_related_items_30_37 (entity_30_items_id INTEGER, entity_37_items_id INTEGER);
        CREATE TABLE hub_accounts (id INTEGER PRIMARY KEY,external_id VARCHAR(160),name VARCHAR(255),
            source_code VARCHAR(40),enabled INTEGER,region VARCHAR(255) DEFAULT '',
            status VARCHAR(32) DEFAULT 'configured',settings_json LONGTEXT);
        CREATE TABLE hub_agent_jobs (id BIGINT PRIMARY KEY, created_by INTEGER,
            job_type VARCHAR(80), status VARCHAR(32), payload_json LONGTEXT,
            result_text LONGTEXT, error_text TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            started_at DATETIME, finished_at DATETIME);
        CREATE TABLE hub_agent_state (state_key VARCHAR(190) PRIMARY KEY, value_json LONGTEXT,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP);
        CREATE TABLE hub_agent_strategy_memory (id BIGINT AUTO_INCREMENT PRIMARY KEY,
            domain VARCHAR(64), scope_key VARCHAR(190), campaign_key VARCHAR(190),
            memory_type VARCHAR(80), title VARCHAR(512), hypothesis TEXT,
            baseline_json LONGTEXT, action_json LONGTEXT, outcome_json LONGTEXT,
            conclusion TEXT, status VARCHAR(32), confidence DECIMAL(8,4),
            source_ref VARCHAR(190), created_by INTEGER, approved_by INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            INDEX owner_case (created_by,memory_type,source_ref));
        CREATE TABLE hub_agent_action_log (id BIGINT AUTO_INCREMENT PRIMARY KEY,
            action_type VARCHAR(80), domain VARCHAR(64), scope_key VARCHAR(190),
            actor_user_id INTEGER, autonomy_level INTEGER, status VARCHAR(32),
            reason_text TEXT, evidence_json LONGTEXT, payload_json LONGTEXT, result_json LONGTEXT,
            executed_at DATETIME);
        """
        for statement in ddl.split(';'):
            if statement.strip():
                self.execute(statement)
        self.execute("INSERT INTO hub_accounts(id,external_id,name,source_code,enabled) VALUES (1,'avito-1','Фабрика мебели','avito',1)")
        self.execute("INSERT INTO app_entity_29 VALUES (101,'ЮГ'),(102,'Радуга')")
        self.execute("INSERT INTO app_configuration VALUES ('CFG_APP_TIMEZONE','Asia/Yekaterinburg')")
        self.execute("INSERT INTO app_global_lists_choices VALUES (108,12,'шт')")
        self.execute("INSERT INTO app_entity_27 VALUES (27,'Петля мебельная','SKU-27',108,'шт','5','18','7','25','26')")
        for i in range(42):
            day = date(2026,9,1) + timedelta(days=i)
            stamp = int(datetime.combine(day, datetime.min.time(), ZoneInfo('Asia/Yekaterinburg')).timestamp()) + 3600
            self.execute("INSERT INTO app_entity_30 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (i+1, '27', '2', '120', '5', '101', None, stamp, '150', 'Sku-A' if i==0 else None))
        # Opening balance is outside the selected history; only its aggregate
        # should enter the report. An actual MariaDB DECIMAL is returned here.
        stamp = int(datetime(2026,8,31,11,tzinfo=ZoneInfo('Asia/Yekaterinburg')).timestamp())
        self.execute("INSERT INTO app_entity_30 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (1000,'27','100.25','120','4',None,'101',stamp,'153',None))
        self.request = {'domain':'inventory','source':'inventory','skill':'inventory','platform':'inventory',
            'warehouses':['ЮГ'],'periods':[{'from':'2026-09-01','to':'2026-10-12'}]}
        self.actor = {'user_id':1,'is_admin':True,'permissions':{}}
        self.scope = management.scope_for_request(self.request)

    def execute(self, sql, args=()):
        with self.con.cursor() as cur:
            return cur.execute(sql, args)

    @staticmethod
    def one(con, sql, args=()):
        with con.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchone()

    def many(self, sql, args=()):
        with self.con.cursor() as cur:
            cur.execute(sql, args)
            return cur.fetchall()

    def job(self, jid):
        return self.one(self.con, 'SELECT * FROM hub_agent_jobs WHERE id=%s', (jid,))

    def start_job(self, jid):
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','running','{}')", (jid,))
        def checkpoint(snapshot):
            payload = json.dumps({'management_run':snapshot}, ensure_ascii=False, default=str)
            # Same ownership/status guard as the existing worker checkpoint.
            self.assertEqual(self.execute("UPDATE hub_agent_jobs SET payload_json=%s WHERE id=%s AND created_by=%s AND status='running'",
                (payload, jid, 1)), 1)
        return checkpoint

    def finish_job(self, jid):
        self.assertEqual(self.execute("UPDATE hub_agent_jobs SET status='done' WHERE id=%s AND created_by=1 AND status='running'", (jid,)), 1)
        return json.loads(self.job(jid)['payload_json'])['management_run']

    def followup(self, cid, jid):
        request = host.resume_owned_case(self.con, {'case_id':cid}, 1, 'Продолжи расчёт', self.actor,
            dict(self.request, user_id=1, actor_context=self.actor, current_job_id=jid, intent='management_insight'))
        self.assertEqual(management.scope_for_request(request), self.scope)
        original = str(request.get('original_task_text') or request.get('original_text') or 'Продолжи расчёт')
        request['task_contract'] = host.agent_contracts.build_contract(original, request)
        request['tool_request_scope'] = host.agent_tool_adapters.request_scope(request)
        return request

    def run_queued_followup(self, jid, cid, owner=1):
        # The queued payload is the ordinary owned-card follow-up, not a
        # synthetic management_run, chosen job ID or submitted inventory scope.
        payload = {'text':'Продолжи расчёт', 'case_id':cid,
                   'actor_context':dict(self.actor, user_id=owner)}
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) "
                     "VALUES (%s,%s,'user_request','pending',%s)",
                     (jid,owner,json.dumps(payload,ensure_ascii=False)))
        # Isolate only the legacy free-text classifier and unrelated service
        # catalog. The real wrapper resolves the owned case, pins the scope,
        # builds the contract, checks permissions, dispatches, validates and
        # persists the actual answer. No external transport or action is allowed.
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            self.assertEqual(worker.process_jobs(self.con),1)
        return self.job(jid)

    def assert_saved_cross_review(self):
        # Actual free-text multi-source route, with no advertising data in the
        # fixture. One source's limitation must not erase the native project.
        # A second native product with positive stock but no selected-period
        # movements yields a distinct catalog inspection, as in the existing
        # SQLite integration. Keep this isolated row out of subsequent tests.
        self.execute("INSERT INTO app_global_lists_choices VALUES (119,12,'компл')")
        self.execute("INSERT INTO app_entity_27 VALUES (28,'Комплект','SKU-28',119,'компл','3','2','0','25','26')")
        jid=20
        text='Сквозной анализ Авито «Фабрика мебели» и склада ЮГ за период 01.09.2026–12.10.2026'
        self.assertEqual(worker._explicit_date_ranges(text),[(date(2026,9,1),date(2026,10,12),'numeric_dates')])
        raw=json.dumps({'text':text,'actor_context':self.actor},ensure_ascii=False)
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",(jid,raw))
        with patch.object(worker,'_interpret_question_impl',side_effect=AssertionError('cross route must not use legacy classifier')), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            self.assertEqual(worker.process_jobs(self.con),1)
        job=self.job(jid)
        self.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        self.assertEqual(payload['answer_sha256'],hashlib.sha256(job['result_text'].encode()).hexdigest())
        self.assertTrue(payload['answer_validation']['publishable'])
        self.assertIn('cross_proposals_evidence_and_scopes',payload['answer_validation']['checks'])
        meta=payload['answer_meta']
        self.assertEqual(meta['handler'],'management_cross_source')
        self.assertFalse(meta.get('management_case_id'))
        self.assertFalse(meta['external_write_performed'])
        review=meta['cross_source_review']
        project=next(p for p in review['proposals'] if (p.get('hub1_proposal') or {}).get('source')=='inventory'
                     and str((p.get('hub1_proposal') or {}).get('object_id'))=='27')
        self.assertEqual(project['hub1_proposal']['forecast']['expected_14d'],'28.00')
        self.assertEqual(project['hub1_proposal']['warehouse'],'ЮГ')
        idle=next(p for p in review['proposals'] if p.get('code')=='hub1_crm27_idle_stock_review')
        self.assertEqual(str(idle['hub1_proposal']['object_id']),'28')
        self.assertEqual(idle['hub1_proposal']['warehouse'],'ЮГ')
        self.assertEqual(project['domain'],idle['domain'])
        self.assertNotEqual(project['priority'],idle['priority'])
        self.assertLessEqual(len(review['proposals']),3)
        self.assertEqual(payload['understanding']['cross_pin']['accounts']['sales']['warehouses'],['yug'])
        # Use the real PHP history, shared question renderer, POST endpoint and
        # MariaDB transaction. Change only DB constants in a disposable copy
        # to connect to the CI service, not to an installed private config.
        temp=tempfile.TemporaryDirectory(prefix='hub1-cross-review-')
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)/'felice_hub'
        shutil.copytree(Path(os.environ['HUB1_CANDIDATE_DIR'])/'felice_hub',root)
        config=Path(temp.name)/'fixture.ini'
        config.write_text('host=127.0.0.1\nport='+os.environ['HUB1_TEST_MARIADB_PORT']+
            '\nuser=hub1_test\ndatabase=hub1_test\npassword_b64='+base64.b64encode(b'hub1_fixture_only').decode()+'\n')
        config.chmod(0o600)
        db=root/'classes/hub_v080/db.php'
        code=db.read_text()
        for old,new in (("public const DB = 'dima_hub';","public const DB = 'hub1_test';"),
                        ("public const CONFIG = '/home/dima/sites/felice_private/config/avito_mariadb.ini';",
                         f"public const CONFIG = '{config}';")):
            self.assertEqual(code.count(old),1)
            code=code.replace(old,new,1)
        db.write_text(code)
        self.php_fixture_root=root
        script=Path(__file__).with_name('php_cross_review_lifecycle.php')
        csrf='fixture-csrf'
        def php(mode,uid=1,admin=True,token=csrf,post=None):
            data={'job_id':jid,'uid':uid,'admin':admin,'csrf':token,'post':post or {}}
            result=subprocess.run(['php',str(script),str(root),mode],input=json.dumps(data,ensure_ascii=False),
                text=True,capture_output=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stderr+result.stdout)
            self.assertNotIn('render fallback',result.stderr)
            return result.stdout
        page=php('render')
        self.assertNotIn('fallback-',page)
        self.assertIn('name="hub1_origin" value="cross_job"',page)
        self.assertIn('Приоритет',page)
        self.assertIn('ЮГ',page)
        self.assertNotIn('name="decision_status"',page)
        self.assertNotIn('name="agent_action" value="hub1_direct_execute_confirm"',page)
        self.assertNotIn('name="hub1_origin" value="cross_job"',php('render',admin=False))
        self.assertEqual(php('render',uid=2),'')
        forms=re.findall(r'<form[^>]*data-hub1-review-form[^>]*>(.*?)</form>',page,re.S)
        self.assertEqual(len(forms),2,page)
        form_values=[{name:html.unescape(value) for name,value in re.findall(
            r'<input[^>]*name="([^"]+)" value="([^"]*)"',form)} for form in forms]
        self.assertEqual(len({f['hub1_proposal_id'] for f in form_values}),2)
        self.assertTrue(all(f['hub1_proposal_id'].startswith('hs1_') for f in form_values))
        values,other=form_values
        self.assertEqual(values['case_id'],str(jid))
        self.assertEqual(values['job_id'],str(jid))
        self.assertEqual(values['hub1_revision'],'0')
        values['hub1_decision']='approved_for_preparation'
        values['hub1_comment']='Проверить срок поставки'
        audit_before=self.one(self.con,"SELECT COUNT(*) AS n FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision'")['n']
        cases_before=self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_strategy_memory')['n']
        jobs_before=self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_jobs')['n']
        bad=dict(values,felice_agent086_csrf='wrong')
        self.assertFalse(json.loads(php('decision',post=bad))['ok'])
        self.assertFalse(json.loads(php('decision',uid=2,post=values))['ok'])
        self.assertFalse(json.loads(php('decision',admin=False,post=values))['ok'])
        self.assertEqual(self.one(self.con,"SELECT COUNT(*) AS n FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision'")['n'],audit_before)
        first=json.loads(php('decision',post=values))
        self.assertTrue(first['ok'],first)
        self.assertEqual(first['revision'],1)
        self.assertFalse(first['external_writes_performed'])
        self.assertIsNone(first['provider_read_check'])
        self.assertIsNone(first['provider_read'])
        self.assertIsNone(first['provider_execution'])
        replay=dict(values,felice_agent086_csrf=first['csrf'])
        same=json.loads(php('decision',token=first['csrf'],post=replay))
        self.assertTrue(same['ok'],same)
        self.assertEqual(same['revision'],1)
        self.assertEqual(self.one(self.con,"SELECT COUNT(*) AS n FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision'")['n'],audit_before+1)
        page2=php('render',token=same['csrf'])
        self.assertIn('name="hub1_revision" value="1"',page2)
        self.assertIn('Предложение согласовано.',page2)
        rejected=dict(replay,hub1_decision='rejected',hub1_revision='1',felice_agent086_csrf=same['csrf'])
        second=json.loads(php('decision',token=same['csrf'],post=rejected))
        self.assertTrue(second['ok'],second)
        self.assertEqual(second['revision'],2)
        self.assertIn('Отклонено',php('render',token=second['csrf']))
        # The other selected project still has its own revision and decision.
        other_post=dict(other,hub1_decision='approved_for_preparation',
                        hub1_comment='Сверить остаток',felice_agent086_csrf=second['csrf'])
        independent=json.loads(php('decision',token=second['csrf'],post=other_post))
        self.assertTrue(independent['ok'],independent)
        self.assertEqual(independent['revision'],1)
        self.assertFalse(independent['external_writes_performed'])
        final_page=php('render',token=independent['csrf'])
        self.assertIn('Отклонено',final_page)
        self.assertIn('Предложение согласовано.',final_page)
        events=self.many("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision' ORDER BY id")
        self.assertEqual(len(events),audit_before+3)
        first_events=[e for e in events if e['scope_key']=='hub1_cross_proposal:'+str(jid)+':'+values['hub1_proposal_id']]
        self.assertEqual(len(first_events),2)
        entry=json.loads(first_events[-1]['payload_json'])
        evidence=json.loads(first_events[-1]['evidence_json'])
        self.assertEqual(entry['origin'],'cross_job')
        self.assertEqual(entry['job_id'],jid)
        self.assertFalse(entry['execution_allowed'])
        self.assertEqual(evidence['cross_origin']['review_sha256'],review['sha256'])
        self.assertEqual(events[-1]['scope_key'],'hub1_cross_proposal:'+str(jid)+':'+other['hub1_proposal_id'])
        self.assertEqual(json.loads(events[-1]['payload_json'])['revision'],1)
        self.assertEqual(self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_strategy_memory')['n'],cases_before)
        self.assertEqual(self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_jobs')['n'],jobs_before)
        self.assertEqual(self.job(jid),job)
        # Reopen the same two saved objects in a real browser. The browser
        # fixture uses the same native PHP endpoint and a fresh PHP session.
        from chromium_cross_review_lifecycle import verify_browser_cards
        verify_browser_cards(root, jid, values['hub1_proposal_id'], other['hub1_proposal_id'])
        browser_events=self.many("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision' ORDER BY id")
        self.assertEqual(len(browser_events),audit_before+5)
        for event,form,revision in zip(browser_events[-2:],(values,other),(3,2)):
            self.assertEqual(event['scope_key'],'hub1_cross_proposal:'+str(jid)+':'+form['hub1_proposal_id'])
            entry=json.loads(event['payload_json'])
            self.assertEqual(entry['revision'],revision)
            self.assertFalse(entry['execution_allowed'])
            self.assertEqual(json.loads(event['evidence_json'])['cross_origin']['review_sha256'],review['sha256'])
        self.assertEqual(self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_strategy_memory')['n'],cases_before)
        self.assertEqual(self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_jobs')['n'],jobs_before)
        self.assertEqual(self.job(jid),job)
        self.execute("DELETE FROM app_entity_27 WHERE id=28")
        self.execute("DELETE FROM app_global_lists_choices WHERE id=119 AND lists_id=12")
        print('Saved cross worker → two independent PHP cards/POST → MariaDB decisions: OK')

    def assert_avito_owned_worker_continuation(self):
        # The existing lifecycle already owns the disposable MariaDB service.
        # These synthetic rows use native DATE, DATETIME and DECIMAL; no live
        # Avito or CRM transport is involved in the new worker path.
        from copy import deepcopy
        import agent_capabilities as capabilities
        import hub1_avito_reader as avito
        self.execute("INSERT INTO hub_accounts(id,external_id,name,source_code,enabled) VALUES (27,'synthetic-selected','Тест Авито','avito',1),(28,'foreign','Другой аккаунт','avito',1)")
        self.execute("CREATE TABLE hub_avito_items (account_id INTEGER,item_id BIGINT,title VARCHAR(255),status VARCHAR(40),url VARCHAR(255),PRIMARY KEY(account_id,item_id)) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci")
        self.execute("CREATE TABLE hub_avito_item_metric_coverage (account_id INTEGER,item_id BIGINT,metric_date DATE,metric_code VARCHAR(40),metric_value DECIMAL(18,2),coverage_status VARCHAR(40),verified_at DATETIME,origin VARCHAR(80),run_id BIGINT,details_json LONGTEXT,PRIMARY KEY(account_id,item_id,metric_date,metric_code)) DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci")
        request={'domain':'avito','source':'avito','skill':'avito','platform':'avito',
                 'account_id':27,'account_external_id':'synthetic-selected','dataset':None,'objects':[],
                 'periods':[{'from':'2026-11-09','to':'2026-11-10'},{'from':'2026-11-23','to':'2026-11-24'}],
                 'timezone':'unconfirmed'}
        actor={'user_id':1,'is_admin':True,'permissions':{'layer_avito':True,'agent_analytics':True},
               'allowed_sources':['avito'],'allowed_accounts':{'avito':[{'account_id':27,'account_external_id':'synthetic-selected'}]}}
        scope=management.scope_for_request(request)
        def seed(aid, external, iid, day, value):
            proof={'schema':'felice.avito_item_metric_proof.v1','account_id':aid,
                   'account_external_id':external,'item_id':str(iid),'day':day,'metric':'contacts',
                   'source':'avito_items_stats_v1','metric_definition':'uniqContacts',
                   'explicit_value':True,'pagination_complete':True,'pages_read':1,
                   'avito_user_id':332,'run_id':41,'requested_item_ids':[str(iid)],
                   'requested_from':'2026-11-09','requested_to':'2026-11-24',
                   'verified_at_utc':'2026-11-25T05:00:00Z'}
            self.execute("INSERT INTO hub_avito_item_metric_coverage VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (aid,iid,day,'contacts',value,'complete','2026-11-25 05:00:00','avito_items_stats_v1',41,json.dumps(proof)))
        for iid in range(1,81):
            self.execute("INSERT INTO hub_avito_items VALUES (27,%s,'Кухня на заказ','active','')",(iid,))
            for day in ('2026-11-09','2026-11-10','2026-11-23','2026-11-24'):
                seed(27,'synthetic-selected',iid,day,4 if iid==80 and day<'2026-11-20' else 1)
        self.execute("INSERT INTO hub_avito_items VALUES (28,999,'Другой аккаунт','active','')")
        seed(28,'foreign',999,'2026-11-09',999)
        totals = {'2026-11-09':13,'2026-11-23':58}
        account_budget_native = False
        calls = []
        def broker(req):
            calls.append(deepcopy(req))
            self.assertTrue(req['saved_only'])
            self.assertFalse(req['allow_api'])
            args = {'source':'avito','scope_kind':'account','periods':deepcopy(req['periods']),
                    'metrics':list(req['requested_metrics']),'account_id':req['account_id'],
                    'account_external_id':req['account_external_id']}
            def provider(query):
                payload = {k:v for k,v in query.items() if k not in ('periods','metrics')}
                payload.update(requested_periods=deepcopy(query['periods']),
                    actual_periods=deepcopy(query['periods']), metrics=[],checks=[],read_only=True,
                    limitations=[],pagination={'status':'complete','pages_read':1},
                    freshness={'status':'known','observed_at':'2026-12-04T06:00:00Z',
                               'saved_at':'2026-12-03T03:00:00Z','timestamp_timezone':'UTC'})
                for period in query['periods']:
                    contacts = totals[period['from']]
                    expected = readers.days(period)
                    native_metrics = {}
                    if account_budget_native:
                        saved = readers.avito_account_metrics_saved(readers.ReadSession(self.con, budget=small),
                            dict(scope, periods=[period]))
                        native_metrics = {m['name']:m for m in saved['metrics'] if m.get('state')=='confirmed'}
                    for name in query['metrics']:
                        if account_budget_native:
                            self.assertIn(name,native_metrics,saved)
                            value = native_metrics[name]['value']
                        else:
                            value = contacts * {'contacts':1,'views':10,'spend':20}.get(name,1)
                        payload['metrics'].append({'name':name,'period':dict(period),'state':'value',
                            'value':value,'reliability':'confirmed','provenance':'hub_metrics_daily',
                            'coverage':{'observed_dates':expected,'missing_dates':[],'metric_complete':True},
                            'pagination':{'status':'complete','pages_read':1},'limitations':[]})
                return payload
            envelope = capabilities.execute('avito.metrics_quality',args,actor,args,
                                            {'avito.metrics_quality':provider})
            self.assertIn(envelope['status'],('ok','partial'),envelope)
            return '999999 — не доказательство', {'tool_results':[envelope],'api_calls':0}
        services={'avito.metrics_quality':broker}
        small={'max_rows':150,'max_queries':80,'per_query_rows':37}
        rows_before=self.many("SELECT * FROM hub_avito_item_metric_coverage ORDER BY account_id,item_id,metric_date")
        first=management.run_management(self.con,request,'Анализ Авито',actor,services,
            context={'budget':small},checkpoint=self.start_job(50))
        self.assertEqual(management.validate_execution(first,scope,1),[],first.get('answer'))
        self.finish_job(50)
        original=self.job(50)['payload_json']
        card=cases.save_analysis(self.con,1,50,first,{'mode':'saved_only'})
        cid=card['id']
        old=cases.load_case(self.con,cid,1)
        def markers(result):
            return {r['data']['label']:r['data'] for r in result['evidence']['records']
                    if r.get('kind')=='avito_saved_page_checkpoint'}
        self.assertTrue(markers(first)['avito_items']['complete'])
        self.assertFalse(markers(first)['avito_item_metrics']['complete'])
        first_count=len(markers(first)['avito_item_metrics']['rows'])
        self.assertGreater(first_count,0)
        real_init=readers.ReadSession.__init__
        def bounded(session,con,budget=None,*args,**kwargs):
            return real_init(session,con,small,*args,**kwargs)
        def queued(jid,cid,owner=1):
            payload={'text':'Продолжи анализ Авито','case_id':cid,'actor_context':dict(actor,user_id=owner)}
            self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,%s,'user_request','pending',%s)",
                (jid,owner,json.dumps(payload,ensure_ascii=False)))
            with patch.object(readers.ReadSession,'__init__',bounded), \
                 patch.object(worker,'_interpret_question_impl',return_value={'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
                 patch.object(host,'_services',return_value=dict(services)), \
                 patch.object(worker,'agent_policy',return_value={'level':0}), \
                 patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
                 patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
                 patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
                self.assertEqual(worker.process_jobs(self.con),1)
            return self.job(jid)
        wrong=queued(51,cid,2)
        self.assertEqual(wrong['status'],'error')
        self.assertFalse(wrong['result_text'])
        self.assertEqual(cases.load_case(self.con,cid,1),old)
        with patch.object(avito,'_prefix_matches',side_effect=readers.ReadFailure('not_run','row_budget_exhausted','isolated recheck failure')):
            failed=queued(52,cid)
        self.assertEqual(failed['status'],'done',failed['error_text'])
        bad=json.loads(failed['payload_json'])
        self.assertTrue(bad['answer_validation']['publishable'])
        self.assertTrue(bad['answer_meta']['avito_resume_checkpoint_preserved'])
        self.assertEqual(cases.load_case(self.con,cid,1),old)
        self.assertFalse(any(m.get('object_id') and m['state']=='confirmed' for m in bad['management_run']['evidence']['metrics']))
        count=first_count
        for jid in range(53,59):
            job=queued(jid,cid)
            self.assertEqual(job['status'],'done',job['error_text'])
            payload=json.loads(job['payload_json'])
            self.assertTrue(payload['answer_validation']['publishable'])
            self.assertEqual(payload['answer_sha256'],hashlib.sha256(job['result_text'].encode()).hexdigest())
            result=payload['management_run']
            self.assertEqual(management.validate_execution(result,scope,1),[])
            meta=payload['answer_meta']
            self.assertTrue(meta['analysis_record_saved'],meta)
            self.assertFalse(meta.get('external_write_performed'))
            current=markers(result)
            detail=current['avito_item_metrics']
            self.assertEqual(detail['resumed_rows'],count)
            self.assertGreater(len(detail['rows']),count)
            count=len(detail['rows'])
            cid=meta['management_case_id']
            if detail['complete']:
                break
        self.assertTrue(detail['complete'],detail.get('resumed_rows'))
        self.assertEqual(count,320)
        self.assertEqual(len([r for r in result['evidence']['records'] if r.get('kind')=='listing']),80)
        contacts=[m for m in result['evidence']['metrics'] if m['name']=='contacts' and m.get('object_id')]
        self.assertEqual(len(contacts),160)
        self.assertTrue(all(m['state']=='confirmed' for m in contacts))
        account=[m for m in result['evidence']['metrics'] if m['name']=='contacts' and not m.get('object_id')]
        self.assertEqual([(m['state'],m['value']) for m in account],[('confirmed',13),('confirmed',58)])
        self.assertIn('13 → 58',job['result_text'])
        review=result['strategy_review']
        project=next(p for p in review['priorities'] if p.get('hub1_proposal'))
        self.assertEqual(project['hub1_proposal']['object_id'],'80')
        # The Python row is not the PHP UI contract. Load the real owned
        # question and its normalized case via the published PHP service.
        script=Path(__file__).with_name('php_cross_review_lifecycle.php')
        def render(owner):
            output=subprocess.run(['php',str(script),str(self.php_fixture_root),'render_native'],
                input=json.dumps({'job_id':jid,'uid':owner,'admin':True,'csrf':'fixture-csrf'},ensure_ascii=False),
                text=True,capture_output=True,check=True)
            self.assertNotIn('render fallback',output.stderr)
            return output.stdout
        page=render(1)
        self.assertIn('Авито · Объект 80',page)
        self.assertIn('name="hub1_proposal_id"',page)
        self.assertIn('name="case_id" value="'+str(cid)+'"',page)
        self.assertIn('data-hub1-review-form',page)
        self.assertNotIn('name="agent_action" value="hub1_direct_execute_confirm"',page)
        # The agreed UI retains legacy controls as collapsed details, not
        # a second mandatory visible approval. Check their actual ancestry.
        from html.parser import HTMLParser
        class ApprovalLayout(HTMLParser):
            def __init__(self):
                super().__init__()
                self.details=[]
                self.legacy_controls=[]
                self.project_controls=[]
            def handle_starttag(self,tag,attrs):
                attrs=dict(attrs)
                if tag=='details':
                    self.details.append('felice-management-legacy' in (attrs.get('class') or '').split() and 'open' not in attrs)
                if attrs.get('name')=='decision_status':
                    self.legacy_controls.append(any(self.details))
                if 'data-hub1-review-form' in attrs:
                    self.project_controls.append(any(self.details))
            def handle_endtag(self,tag):
                if tag=='details' and self.details:
                    self.details.pop()
        layout=ApprovalLayout()
        layout.feed(page)
        self.assertTrue(layout.legacy_controls)
        self.assertTrue(all(layout.legacy_controls))
        self.assertTrue(layout.project_controls)
        self.assertFalse(any(layout.project_controls))
        self.assertEqual(render(2),'')
        self.assertEqual(self.job(50)['payload_json'],original)
        self.assertEqual(self.many("SELECT * FROM hub_avito_item_metric_coverage ORDER BY account_id,item_id,metric_date"),rows_before)
        # Native SQL must detect an actual case-only change despite CI collation.
        self.execute("UPDATE hub_avito_items SET title='КУХНЯ НА ЗАКАЗ' WHERE account_id=27 AND item_id=2")
        self.assertEqual(self.one(self.con,"SELECT COUNT(*) AS n FROM hub_avito_items WHERE account_id=27 AND item_id=2 AND title='Кухня на заказ'")['n'],1)
        session=readers.ReadSession(self.con,budget=small)
        session._hub1_avito_capture={}
        session._hub1_avito_resume={m['selection']:m for m in current.values()}
        catalog=readers.avito_items(session,scope)
        self.assertFalse(catalog['truncated'])
        marker=next(iter(session._hub1_avito_capture.values()))
        self.assertEqual(marker['resumed_rows'],0)
        self.assertEqual(next(row['title'] for row in marker['rows'] if row['item_id']==2),'КУХНЯ НА ЗАКАЗ')
        print('Avito owned worker → repeated MariaDB checkpoint → PHP proposal: OK')
        # A separate account-wide budget project uses native saved account
        # proofs behind the authorized broker boundary, not partial item rows. The synthetic earlier
        # and later periods are deliberately incomparable to item-level loss.
        self.execute("CREATE TABLE hub_avito_metric_coverage (account_id INTEGER,metric_date DATE,metric_code VARCHAR(40),metric_value DECIMAL(18,2),coverage_status VARCHAR(40),origin VARCHAR(80),verified_at DATETIME,run_id BIGINT,last_attempt_status VARCHAR(40),details_json LONGTEXT,PRIMARY KEY(account_id,metric_date,metric_code)) DEFAULT CHARSET=utf8mb4")
        for day, contacts, spend in [('2026-11-09',5,100),('2026-11-10',8,160),
                                      ('2026-11-23',0,500),('2026-11-24',1,660)]:
            for aid in (27,28):
                for metric,value in [('contacts',contacts),('views',contacts*10),('spend',spend)]:
                    origin='avito_spendings_api' if metric=='spend' else 'avito_profile_api'
                    proof={'origin':origin,'metric':metric,'explicit_value':True,'pagination_complete':True,
                           'response_scope':'account_day','run_id':42,'pages_read':1,
                           'requested_from':'2026-11-09','requested_to':'2026-11-24'}
                    self.execute("INSERT INTO hub_avito_metric_coverage VALUES (%s,%s,%s,%s,'complete',%s,'2026-11-25 05:00:00',42,'complete',%s)",
                        (aid,day,metric,value if aid==27 else 99999,origin,json.dumps(proof)))
        self.execute("UPDATE hub_avito_items SET title='Кухни на заказ в Уфе' WHERE account_id=27")
        self.execute("UPDATE hub_avito_item_metric_coverage SET metric_value=1 WHERE account_id=27")
        def budget_rows():
            return [self.many("SELECT * FROM "+table+" ORDER BY "+order) for table,order in (
                ('hub_avito_items','account_id,item_id'),
                ('hub_avito_item_metric_coverage','account_id,item_id,metric_date,metric_code'),
                ('hub_avito_metric_coverage','account_id,metric_date,metric_code'))]
        before_budget=budget_rows()
        account_budget_native=True
        small={'max_rows':2000,'max_queries':80,'per_query_rows':100}
        budget=management.run_management(self.con,request,'Оцени расход и бюджет Авито',actor,services,
            context={'budget':small},checkpoint=self.start_job(59))
        self.assertEqual(budget['validation_errors'],[],budget.get('answer'))
        self.assertEqual(management.validate_execution(budget,scope,1),[])
        self.finish_job(59)
        p=next((p for p in budget['strategy_review']['priorities'] if p.get('hub1_proposal')),None)
        self.assertIsNotNone(p,{'account_metrics':[m for m in budget['evidence']['metrics']
            if m.get('object_id') in (None,'')], 'steps':[(st.get('capability'),st.get('status'),st.get('error_code')) for st in budget['execution']['steps']],
            'answer':budget.get('answer')})
        self.assertEqual(p['code'],'hub1_avito_budget_review')
        descriptor=p['hub1_proposal']
        self.assertEqual(descriptor['object_id'],'account:27')
        self.assertEqual(float(descriptor['before']['observed_spend_rub']),1160)
        self.assertEqual(float(descriptor['after']['comparison_spend_rub']),260)
        self.assertEqual(descriptor['before']['observed_contacts'],1)
        self.assertEqual(descriptor['after']['reference_contacts'],13)
        self.assertIsNone(descriptor['after']['configured_budget_rub'])
        self.assertFalse(descriptor['can_execute'])
        self.assertEqual(len(descriptor['evidence_refs']),4)
        case=cases.save_analysis(self.con,1,59,budget,{'mode':'saved_only'})
        jid=60
        job=queued(jid,case['id'])
        self.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        self.assertTrue(payload['answer_validation']['publishable'])
        self.assertEqual(management.validate_execution(payload['management_run'],scope,1),[])
        replayed=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities'] if p.get('hub1_proposal'))
        self.assertEqual(replayed['proposal_id'],descriptor['proposal_id'])
        self.assertEqual(replayed['after'],descriptor['after'])
        self.assertFalse(replayed['can_execute'])
        self.assertFalse(payload['answer_meta'].get('external_write_performed'))
        page=render(1)
        self.assertIn('Авито · Объект account:27',page)
        self.assertIn('Настроенный бюджет неизвестен',page)
        self.assertIn('Не новый лимит',page)
        self.assertIn('name="hub1_proposal_id" value="'+descriptor['proposal_id']+'"',page)
        self.assertNotIn('data-hub1-execute-confirm',page)
        self.assertEqual(render(2),'')
        self.assertEqual(budget_rows(),before_budget)
        print('Native Avito account budget → saved case → queued continuation → owned PHP card: OK')

        # Separate selected reference with proven growth: no category or new
        # listing ID is available in the existing native catalog. The concept
        # must preserve the reference and remain a manual draft.
        self.execute("UPDATE hub_avito_item_metric_coverage SET metric_value=4 WHERE account_id=27 AND item_id=80 AND metric_date>='2026-11-23'")
        listing_rows=budget_rows()
        selected_request=dict(request,objects=['80'])
        selected_scope=management.scope_for_request(selected_request)
        self.assertEqual(selected_scope['objects'],['80'])
        new_draft=management.run_management(self.con,selected_request,
            'Подготовь черновик нового объявления на основе объявления 80',actor,services,
            context={'budget':small},checkpoint=self.start_job(61))
        self.assertEqual(management.validate_execution(new_draft,selected_scope,1),[],new_draft.get('answer'))
        self.finish_job(61)
        proposal=next((p for p in new_draft['strategy_review']['priorities']
                       if p.get('code')=='hub1_avito_new_listing_draft'),None)
        self.assertIsNotNone(proposal,new_draft.get('answer'))
        descriptor=proposal['hub1_proposal']
        self.assertEqual(descriptor['object_id'],'80')
        self.assertEqual((descriptor['before']['earlier_contacts'],descriptor['before']['later_contacts']),(2,8))
        self.assertEqual(descriptor['after']['draft_title'],'Кухня на заказ — обсудим проект')
        self.assertIsNone(descriptor['after']['new_item_id'])
        self.assertIsNone(descriptor['after']['category_id'])
        self.assertIsNone(descriptor['after']['placement_cost_rub'])
        self.assertFalse(descriptor['can_execute'])
        case=cases.save_analysis(self.con,1,61,new_draft,{'mode':'saved_only'})
        jid=62
        job=queued(jid,case['id'])
        self.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        self.assertTrue(payload['answer_validation']['publishable'])
        self.assertEqual(management.validate_execution(payload['management_run'],selected_scope,1),[])
        saved=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities']
                   if p.get('code')=='hub1_avito_new_listing_draft')
        self.assertEqual(saved,descriptor)
        self.assertFalse(payload['answer_meta'].get('external_write_performed'))
        page=render(1)
        self.assertIn('черновик нового объявления',page)
        self.assertIn('Кухня на заказ — обсудим проект',page)
        self.assertIn('name="hub1_proposal_id" value="'+descriptor['proposal_id']+'"',page)
        self.assertNotIn('data-hub1-execute-confirm',page)
        self.assertEqual(render(2),'')
        self.assertEqual(budget_rows(),listing_rows)
        print('Native Avito new listing concept → saved case → queued continuation → owned PHP card: OK')
        # Ordinary text must preserve the literal reference and account through
        # the real classifier, not just a preconstructed management request.
        # The same selected-account native rows now describe fittings rather
        # than a kitchen; a foreign account still has its own untouched rows.
        self.execute("UPDATE hub_avito_items SET title='Мебельные петли' WHERE account_id=27 AND item_id=80")
        # Exercise the actual native worker in this fixture (its dependencies
        # are installed for the MariaDB stage, not the earlier SQLite suite).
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
        print('Listing/reply route separation including repeated request: OK')
        ordinary_before=budget_rows()
        jid=63
        ordinary_text=('Авито: сравни обращения по объявлению ID 80 за периоды '
                       '09.11.2026–10.11.2026 и 23.11.2026–24.11.2026. '
                       'Подготовь черновик нового объявления на основе объявления ID 80. '
                       'Составь проект нового объявления.')
        ordinary_payload={'text':ordinary_text,'actor_context':actor}
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                     (jid,json.dumps(ordinary_payload,ensure_ascii=False)))
        with patch.object(readers.ReadSession,'__init__',bounded), \
             patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
             patch.object(host,'_services',return_value=dict(services)), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            self.assertEqual(worker.process_jobs(self.con),1)
        ordinary_job=self.job(jid)
        self.assertEqual(ordinary_job['status'],'done',ordinary_job['error_text'])
        ordinary=json.loads(ordinary_job['payload_json'])
        understanding=ordinary['understanding']
        actual_scope=management.scope_for_request(understanding)
        for key in ('domain','account_id','account_external_id','objects','periods'):
            self.assertEqual(actual_scope[key],selected_scope[key],(key,understanding))
        self.assertTrue(ordinary['answer_validation']['publishable'])
        self.assertIn('management_run',ordinary,{'understanding':understanding,'answer_meta':ordinary.get('answer_meta'),'answer':ordinary_job['result_text']})
        self.assertEqual(management.validate_execution(ordinary['management_run'],actual_scope,1),[])
        meta=ordinary['answer_meta']
        self.assertTrue(meta['analysis_record_saved'],meta)
        self.assertFalse(meta.get('external_write_performed'))
        project=next((p['hub1_proposal'] for p in ordinary['management_run']['strategy_review']['priorities']
                      if p.get('code')=='hub1_avito_new_listing_draft'),None)
        self.assertIsNotNone(project,ordinary_job['result_text'])
        self.assertEqual(project['before']['reference_title'],'Мебельные петли')
        self.assertEqual(project['after']['draft_title'],'Мебельные петли — уточните условия')
        self.assertFalse(project['can_execute'])
        ordinary_page=render(1)
        self.assertIn('Мебельные петли — уточните условия',ordinary_page)
        self.assertIn('name="hub1_proposal_id" value="'+project['proposal_id']+'"',ordinary_page)
        self.assertNotIn('data-hub1-execute-confirm',ordinary_page)
        self.assertEqual(render(2),'')
        self.assertEqual(budget_rows(),ordinary_before)
        print('Real Avito listing intent → native fittings draft → saved owned PHP card: OK')

    def test_native_sql_and_actual_case_transactions_preserve_failed_checkpoint(self):
        movements_before = self.many('SELECT * FROM app_entity_30 ORDER BY id')
        session = readers.ReadSession(self.con, budget={'max_rows':2000,'max_queries':45})
        direct = native.read_entity30_movements(session, self.scope)[0]
        self.assertTrue(session.native_timeout)
        self.assertTrue(direct['complete_read'], direct)
        self.assertEqual(direct['movement_count'], 42)
        self.assertTrue(all(r['timeout_enforced'] for r in session.reads))
        self.assertEqual(direct['movements'][0]['source_row']['field_711'], 'Sku-A')

        # Use the actual dispatcher and durable result; only simulate an
        # unavailable product catalog in the first analysis.
        def no_catalog(session,movements,warnings):
            warnings.add('product_lookup_not_available')
        with patch.object(native, '_product_details', side_effect=no_catalog):
            first = management.run_management(self.con,self.request,'Анализ склада',self.actor,{},
                checkpoint=self.start_job(10))
        self.assertEqual(management.validate_execution(first,self.scope,1), [])
        stored = self.finish_job(10)
        self.assertEqual(stored, first)
        saved = cases.save_analysis(self.con,1,10,first,{'mode':'saved_only'})
        cid = saved['id']
        old = cases.load_case(self.con,cid,1)
        self.assertEqual(old['baseline']['analysis_job_id'],10)
        audit_count = self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_action_log')['n']
        with self.assertRaises(cases.CaseAccessError):
            cases.load_case(self.con,cid,2)

        # Run the published worker, not a duplicate implementation of its
        # checkpoint callback. The first retry fails at the reader boundary.
        with patch.object(native,'_prefix_matches',side_effect=RuntimeError('test read interruption')):
            failed_job = self.run_queued_followup(11,cid)
        self.assertEqual(failed_job['status'],'done',failed_job['error_text'])
        bad_payload = json.loads(failed_job['payload_json'])
        self.assertEqual(bad_payload['answer_text'],failed_job['result_text'])
        self.assertEqual(bad_payload['answer_sha256'],hashlib.sha256(failed_job['result_text'].encode()).hexdigest())
        self.assertTrue(bad_payload['answer_validation']['publishable'])
        self.assertEqual(management.scope_for_request(bad_payload['understanding']),self.scope)
        meta = bad_payload['answer_meta']
        bad = bad_payload['management_run']
        self.assertEqual(management.validate_execution(bad,self.scope,1),[])
        self.assertTrue(meta['inventory_resume_checkpoint_preserved'])
        self.assertFalse(meta.get('analysis_record_saved',False))
        self.assertEqual(cases.load_case(self.con,cid,1),old)
        # Only the normal worker's result audit may be appended, never a case update.
        self.assertEqual(self.one(self.con,'SELECT COUNT(*) AS n FROM hub_agent_action_log')['n'],audit_count+1)
        self.assertEqual(self.one(self.con,"SELECT action_type FROM hub_agent_action_log ORDER BY id DESC LIMIT 1")['action_type'],'management_cycle_result')
        self.assertEqual(json.loads(self.job(10)['payload_json'])['management_run'],stored)
        self.assertFalse(any(r.get('kind')=='crm_entity30_movement' for r in bad['evidence']['records']))

        # Second retry actually uses MariaDB prefix SQL and transactional case
        # storage. The existing host may keep or create a card according to its
        # proposal identity rules; either way the new completed job is retained.
        wrong_owner = self.run_queued_followup(12,cid,owner=2)
        self.assertEqual(wrong_owner['status'],'error')
        self.assertFalse(wrong_owner['result_text'])
        self.assertNotIn('management_run',json.loads(wrong_owner['payload_json']))
        self.assertEqual(cases.load_case(self.con,cid,1),old)

        from datetime import timezone
        with patch.object(resume,'_now_utc',return_value=datetime(2026,10,13,9,tzinfo=timezone.utc)):
            completed = self.run_queued_followup(13,cid)
        self.assertEqual(completed['status'],'done',completed['error_text'])
        completed_payload = json.loads(completed['payload_json'])
        self.assertTrue(completed_payload['answer_validation']['publishable'])
        self.assertEqual(completed['result_text'],completed_payload['answer_text'])
        self.assertEqual(completed_payload['answer_sha256'],hashlib.sha256(completed['result_text'].encode()).hexdigest())
        self.assertEqual(management.scope_for_request(completed_payload['understanding']),self.scope)
        meta = completed_payload['answer_meta']
        self.assertFalse(meta.get('external_write_performed'))
        self.assertFalse(meta.get('new_api_requests'))
        good = completed_payload['management_run']
        self.assertEqual(management.validate_execution(good,self.scope,1),[])
        self.assertTrue(meta['analysis_record_saved'])
        self.assertFalse(meta.get('inventory_resume_checkpoint_preserved',False))
        new = cases.load_case(self.con,meta['management_case_id'],1)
        self.assertEqual(new['outcome']['latest_analysis']['analysis_job_id'],13)
        marker = next(r['data'] for r in good['evidence']['records'] if r.get('kind')=='crm_entity30_page')
        self.assertEqual(marker['resumed_verified_rows'],42)
        self.assertEqual(marker['resume_job_id'],10)
        signal = good['strategy_review']['hub1_native_product_warehouse_signals'][0]
        self.assertEqual(signal['forecast']['expected_14d'],'28.00')
        self.assertEqual(signal['forecast']['expected_30d'],'60.00')
        self.assertEqual(signal['abc']['class'],'A')
        self.assertEqual(signal['abc']['cohort_customer_issue_quantity'],'84')
        self.assertEqual(signal['abc']['quantity_share_percent'],'100.00')
        self.assertEqual(signal['stock_coverage_days'],'9.00')
        from decimal import Decimal
        turnover=signal['historical_turnover']
        self.assertEqual(Decimal(turnover['opening_quantity']),Decimal('100.25'))
        self.assertEqual(Decimal(turnover['closing_quantity']),Decimal('16.25'))
        self.assertEqual(turnover['average_daily_closing_quantity'],'57.25')
        self.assertEqual(turnover['turns'],'1.4672')
        self.assertEqual(turnover['opening_source_movement_count'],1)
        self.assertEqual(len([r for r in good['evidence']['records'] if r.get('kind')=='crm_entity30_movement']),42)
        self.assertEqual(self.many('SELECT * FROM app_entity_30 ORDER BY id'),movements_before)

        self.assert_saved_cross_review()
        self.assertEqual(self.many('SELECT * FROM app_entity_30 ORDER BY id'),movements_before)

        # MariaDB's default case-insensitive PAD SPACE collation considers this
        # value equal in a normal comparison. The raw-prefix guard must detect it.
        self.execute("UPDATE app_entity_30 SET field_711=%s WHERE id=1",('sku-a ',))
        self.assertEqual(self.one(self.con,"SELECT COUNT(*) AS n FROM app_entity_30 WHERE id=1 AND field_711=%s",('Sku-A',))['n'],1)
        prior = resume._extract(stored,self.scope,10,1)
        self.assertIsNotNone(prior)
        fresh = native.read_entity30_movements(readers.ReadSession(self.con,
            budget={'max_rows':2000,'max_queries':45}), self.scope,resume=prior['periods'])[0]
        self.assertTrue(fresh['complete_read'],fresh)
        self.assertEqual(fresh['resumed_verified_rows'],0)
        self.assertIn('saved_prefix_changed_restarted',fresh['warnings'])
        self.assertEqual(fresh['movements'][0]['source_row']['field_711'],'sku-a ')

        # Forecast 13 is persisted by the real worker, not inserted as a
        # synthetic forecast JSON. A later analysis sees only subsequently
        # issued goods and retains the original answer unchanged.
        issued = completed_payload['answer_meta']['inventory_forecast_history']['forecast']
        self.assertEqual([r['predicted_quantity'] for r in issued['rows']],['28.00','60.00'])
        self.assertEqual(issued['rows'][0]['forecast_period'],{'from':'2026-10-14','to':'2026-10-27'})
        prior_answer=self.job(13)['payload_json']
        for i in range(30):
            day=date(2026,10,14)+timedelta(days=i)
            stamp=int(datetime.combine(day,datetime.min.time(),ZoneInfo('Asia/Yekaterinburg')).timestamp())+3600
            self.execute("INSERT INTO app_entity_30 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (2000+i,'27','3','120','5','101',None,stamp,'150',None))
        self.execute("INSERT INTO app_entity_30 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (2100,'27','100','120','6','101','102',stamp,'',None))
        later_movements=self.many('SELECT * FROM app_entity_30 ORDER BY id')
        self.request=dict(self.request,periods=[{'from':'2026-10-14','to':'2026-11-12'}])
        self.scope=management.scope_for_request(self.request)
        later=management.run_management(self.con,self.request,'Анализ склада',self.actor,{},
            checkpoint=self.start_job(21))
        self.assertEqual(management.validate_execution(later,self.scope,1),[])
        self.finish_job(21)
        later_case=cases.save_analysis(self.con,1,21,later,{'mode':'saved_only'})
        for jid in range(22,38):
            self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','done','{}')",(jid,))
        # A foreign owner may have a byte-identical forecast, but never
        # contributes to this user's history.
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (38,2,'user_request','done',%s)",(prior_answer,))
        with patch.object(resume,'_now_utc',return_value=datetime(2026,11,15,9,tzinfo=timezone.utc)):
            compared=self.run_queued_followup(39,later_case['id'])
        self.assertEqual(compared['status'],'done',compared['error_text'])
        payload=json.loads(compared['payload_json'])
        self.assertTrue(payload['answer_validation']['publishable'])
        self.assertEqual(payload['answer_text'],compared['result_text'])
        self.assertEqual(payload['answer_sha256'],hashlib.sha256(compared['result_text'].encode()).hexdigest())
        self.assertEqual(management.validate_execution(payload['management_run'],self.scope,1),[])
        h=payload['answer_meta']['inventory_forecast_history']
        self.assertEqual(h['history_status'],'compared',h)
        self.assertEqual(h['comparison']['forecast_job_id'],13)
        self.assertEqual(h['comparison']['actual_job_id'],39)
        self.assertEqual(h['prior_forecasts_checked'],1)
        self.assertEqual([(r['horizon_days'],r['predicted_quantity'],r['actual_quantity'],
                           r['signed_error_actual_minus_forecast']) for r in h['comparison']['rows']],
                         [(14,'28.00','42','14.00'),(30,'60.00','90','30.00')])
        self.assertEqual(h['comparison']['rows'][1]['actual_source_movement_ids'],list(range(2000,2030)))
        self.assertIn('прогноз 28.00, выдано клиентам 42',compared['result_text'])
        self.assertEqual(self.job(13)['payload_json'],prior_answer)
        self.assertEqual(self.many('SELECT * FROM app_entity_30 ORDER BY id'),later_movements)


        # Real row-budget exhaustion in the empty dated journal's independent
        # catalog, not a mocked failure. The same small budget must advance
        # from a validated prefix rather than rereading the entire catalog.
        for i in range(1000,1200):
            self.execute("INSERT INTO app_entity_27 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (i,'Товар '+str(i),'SKU-'+str(i),108,'шт','5','6','0','25','26'))
        self.request=dict(self.request,periods=[{'from':'2026-12-01','to':'2026-12-31'}])
        self.scope=management.scope_for_request(self.request)
        small={'budget':{'max_rows':150,'max_queries':30,'per_query_rows':400}}
        partial=management.run_management(self.con,self.request,'Анализ склада',self.actor,{},
            context=small,checkpoint=self.start_job(40))
        self.assertEqual(management.validate_execution(partial,self.scope,1),[])
        self.finish_job(40)
        marker=next(r['data'] for r in partial['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['movement_complete'],marker)
        self.assertFalse(marker['catalog_complete'],marker)
        self.assertGreater(marker['rows_scanned'],0,marker.get('reason'))
        self.assertLess(marker['rows_scanned'],201)
        first_count=marker['rows_scanned']
        followup=dict(self.request,management_followup=True,current_job_id=41)
        card={'baseline':{'scope':self.scope,'analysis_job_id':40}}
        trusted=resume.load_owned_resume({'one':self.one},self.con,'Продолжи расчёт',followup,
            card,self.actor,self.scope,management.validate_execution)
        self.assertIsNotNone(trusted)
        self.assertTrue(trusted['catalog'])
        self.assertIsNone(resume.load_owned_resume({'one':self.one},self.con,'Продолжи расчёт',followup,
            card,dict(self.actor,user_id=2),self.scope,management.validate_execution))
        final=management.run_management(self.con,followup,'Продолжи расчёт',self.actor,
            {'hub1_inventory_resume':trusted},context=small,checkpoint=self.start_job(41))
        self.assertEqual(management.validate_execution(final,self.scope,1),[])
        self.finish_job(41)
        marker=next(r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_idle_page')
        self.assertTrue(marker['catalog_complete'],marker.get('reason'))
        self.assertEqual(marker['resumed_verified_catalog_rows'],first_count)
        self.assertEqual(marker['catalog_resume_job_id'],40)
        self.assertEqual(marker['rows_scanned'],201)
        facts=[r['data'] for r in final['evidence']['records'] if r.get('kind')=='crm_entity27_stock_without_movement']
        self.assertEqual(len(facts),201)
        self.assertEqual({r['product_id'] for r in facts},{'27',*(str(i) for i in range(1000,1200))})
        self.assertEqual(self.many('SELECT * FROM app_entity_30 ORDER BY id'),later_movements)


        # Separate positive purchasing-context gate against MariaDB with
        # empty dated history, exact warehouse IDs and an unrelated warehouse.
        # All mutations below affect only disposable fixture rows.
        self.execute("DELETE FROM app_entity_27 WHERE id BETWEEN 1000 AND 1199")
        self.execute("UPDATE app_entity_27 SET field_718='2' WHERE id=27")
        self.execute("INSERT INTO app_entity_27 VALUES (28,'Комплект','SKU-28',119,'компл','3','2','0','25','26')")
        self.execute("INSERT INTO app_global_lists_choices VALUES (119,12,'компл')")
        self.execute("INSERT INTO app_entity_29 VALUES (103,'Тестовый склад')")
        ddl="""
        CREATE TABLE app_entity_37 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
            field_602 VARCHAR(100),field_606 VARCHAR(100),field_604 INTEGER,field_616 VARCHAR(100));
        CREATE TABLE app_entity_52 (id INTEGER PRIMARY KEY,field_1063 VARCHAR(100),
            field_1065 INTEGER,field_1066 BIGINT);
        CREATE TABLE app_entity_53 (id INTEGER PRIMARY KEY,parent_item_id INTEGER,
            field_1083 VARCHAR(100),field_1086 VARCHAR(100),field_1087 VARCHAR(100),
            field_1088 VARCHAR(100),field_1089 VARCHAR(100),field_1091 BIGINT);
        """
        for statement in ddl.split(';'):
            if statement.strip():self.execute(statement)
        expected=int(datetime(2026,12,20,11,tzinfo=ZoneInfo('Asia/Yekaterinburg')).timestamp())
        self.execute("INSERT INTO app_entity_52 VALUES (55,'101',162,%s),(56,'102',162,0),(57,'103',162,0)",(expected,))
        self.execute("INSERT INTO app_entity_53 VALUES (201,55,'27','шт','12','2','189.50',%s),"
                     "(202,56,'28','компл','3','0','100',0),(203,57,'27','шт','999','0','100',0)",(expected,))
        documents_before=self.many('SELECT * FROM app_entity_53 ORDER BY id')
        self.request=dict(self.request,warehouses=['ЮГ','Радуга'],periods=[{'from':'2026-11-13','to':'2026-12-10'}])
        self.scope=management.scope_for_request(self.request)
        purchase=management.run_management(self.con,self.request,'Что нужно докупить и почему?',self.actor,{},
            context={'budget':{'max_rows':2000,'max_queries':70,'per_query_rows':400}},
            checkpoint=self.start_job(42))
        self.assertEqual(management.validate_execution(purchase,self.scope,1),[])
        self.finish_job(42)
        review=purchase['strategy_review']
        self.assertEqual(review['hub1_native_entity30_summary']['movement_count_observed'],0)
        rows={(x['product_id'],x['warehouse']):x for x in review['hub1_native_idle_catalog']['rows']}
        first=rows['27','ЮГ']
        self.assertTrue(first['purchase_plan']['quantities_complete'])
        self.assertEqual(first['purchase_plan']['planned_quantities']['confirmed'],'10')
        self.assertEqual(first['purchase_plan']['lines'][0]['expected_date'],'20.12.2026')
        self.assertIsNone(first['purchase_plan']['confirmed_remaining_quantity'])
        self.assertEqual(rows['27','Радуга']['purchase_plan']['planned_quantities']['confirmed'],'0')
        self.assertEqual(rows['28','Радуга']['purchase_plan']['planned_quantities']['confirmed'],'3')
        self.assertEqual(first['purchase_document_ids'],['55'])
        self.assertEqual(first['gap_to_critical_stock'],'3')
        scenario=first['replenishment_scenario']
        self.assertIn('supplier_lead_time_missing',scenario['reasons'])
        self.assertIsNone(scenario['supplier_lead_time_days'])
        self.assertIsNone(scenario['order_date'])
        self.assertIsNone(scenario['purchase_quantity'])
        project=next(p for p in review['priorities'] if p.get('code')=='hub1_crm27_idle_stock_review')
        self.assertIn('№55',project['action'])
        self.assertEqual(project['hub1_proposal']['purchase_document_ids'],['55'])
        self.assertFalse(project['hub1_proposal']['can_execute'])
        candidate=Path(os.environ['HUB1_CANDIDATE_DIR'])
        view=candidate/'felice_hub/modules/agent/views/hub1_stock_history.php'
        code="function felice080_e($x){return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');} $sr=json_decode(stream_get_contents(STDIN),true);require $argv[1];"
        rendered=subprocess.run(['php','-r',code,str(view)],input=json.dumps(review,ensure_ascii=False),
                               text=True,capture_output=True,check=True)
        self.assertIn('№55 / строка №201',rendered.stdout)
        self.assertNotIn('№57 / строка №203',rendered.stdout)
        self.assertNotIn('Warning',rendered.stderr)
        case={'scope':purchase['execution']['request_scope'],'action':{'proposal':{'strategy_review':review}}}
        php=candidate/'felice_hub/classes/hub_v100/proposal_review.php'
        rendered=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        item=next(iter(json.loads(rendered.stdout).values()))
        self.assertIn('52:55',item['evidence_refs'])
        self.assertFalse(item['can_execute'])
        self.assertIsNone(item['after']['purchase_quantity'])
        self.assertEqual(self.many('SELECT * FROM app_entity_53 ORDER BY id'),documents_before)
        self.assertEqual(self.many('SELECT * FROM app_entity_30 ORDER BY id'),later_movements)
        # Isolated positive draft, exact SKU/warehouse and no open positive plan.
        self.execute("DELETE FROM app_entity_53")
        self.execute("DELETE FROM app_entity_30")
        for i in range(42):
            day=date(2026,9,1)+timedelta(days=i)
            stamp=int(datetime.combine(day,datetime.min.time(),ZoneInfo('Asia/Yekaterinburg')).timestamp())+3600
            self.execute("INSERT INTO app_entity_30 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (3000+i,'27','2','120','5','101',None,stamp,'150',None))
        self.execute("UPDATE app_entity_27 SET field_718='18' WHERE id=27")
        req=dict(self.request,warehouses=['ЮГ'],objects=['27'],
            periods=[{'from':'2026-09-01','to':'2026-10-12'}],purchase_lead_time_days=7)
        scoped=management.scope_for_request(req)
        purchase2=management.run_management(self.con,req,'Товар 27, склад ЮГ.\nСрок поставки: 7 дней',
            self.actor,{},context={'budget':{'max_rows':2000,'max_queries':70,'per_query_rows':400}},
            checkpoint=self.start_job(43))
        self.assertEqual(management.validate_execution(purchase2,scoped,1),[])
        self.finish_job(43)
        review2=purchase2['strategy_review']
        scenario2=review2['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
        self.assertEqual(scenario2['purchase_quantity'],'47',scenario2)
        self.assertFalse(scenario2['can_execute'])
        case2={'scope':purchase2['execution']['request_scope'],'action':{'proposal':{'strategy_review':review2}}}
        projected=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case2,ensure_ascii=False),text=True,capture_output=True,check=True)
        project2=next(iter(json.loads(projected.stdout).values()))
        self.assertEqual(project2['after']['purchase_quantity'],'47')
        self.assertEqual(project2['after']['order_date'],scenario2['order_date'])
        self.assertFalse(project2['can_execute'])
        self.assertEqual(list(self.many('SELECT * FROM app_entity_53 ORDER BY id')),[])
        # Ordinary worker, original text wins over the simulated classifier's
        # wrong lead time. Pin the exact product from the explicit user line.
        text='Что нужно докупить по складу ЮГ за период 01.09.2026–12.10.2026?\nСрок поставки товара ID 27, склад ЮГ: 7 дней'
        raw=json.dumps({'text':text,'actor_context':self.actor},ensure_ascii=False)
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (44,1,'user_request','pending',%s)",(raw,))
        interpreted=dict(req,objects=[],purchase_lead_time_days=1,intent='management_insight',
            needs_clarification=False,period_from='2026-09-01',period_to='2026-10-12')
        with patch.object(worker,'_interpret_question_impl',return_value=interpreted), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            self.assertEqual(worker.process_jobs(self.con),1)
        job44=self.job(44)
        self.assertEqual(job44['status'],'done',job44['error_text'])
        payload44=json.loads(job44['payload_json'])
        self.assertTrue(payload44['answer_validation']['publishable'])
        self.assertEqual(management.scope_for_request(payload44['understanding']),scoped)
        result44=payload44['management_run']
        self.assertEqual(management.validate_execution(result44,scoped,1),[])
        meta44=payload44['answer_meta']
        self.assertTrue(meta44['analysis_record_saved'])
        self.assertFalse(meta44['external_write_performed'])
        saved44=cases.load_case(self.con,meta44['management_case_id'],1)
        saved_review=saved44['action']['proposal']['strategy_review']
        self.assertEqual(saved_review['hub1_native_product_warehouse_signals'][0]['purchase_quantity'],'47')
        case44={'scope':saved44['baseline']['scope'],'action':saved44['action']}
        rendered44=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case44,ensure_ascii=False),text=True,capture_output=True,check=True)
        project44=next(iter(json.loads(rendered44.stdout).values()))
        self.assertEqual(project44['after']['purchase_quantity'],'47')
        self.assertEqual(project44['after']['supplier_lead_time_days'],7)
        self.assertFalse(project44['can_execute'])
        self.assertEqual(list(self.many('SELECT * FROM app_entity_53 ORDER BY id')),[])
        print('Native purchase draft → queued user input → saved case → PHP exact proposal: OK')
        # A known lead longer than the fixed horizon survives normal scope
        # normalization, persisted case and PHP, but creates no order draft.
        raw45=json.dumps({'text':text.replace(': 7 дней',': 45 дней'),
                          'actor_context':self.actor},ensure_ascii=False)
        self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (45,1,'user_request','pending',%s)",(raw45,))
        with patch.object(worker,'_interpret_question_impl',return_value=interpreted), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            self.assertEqual(worker.process_jobs(self.con),1)
        job45=self.job(45)
        self.assertEqual(job45['status'],'done',job45['error_text'])
        payload45=json.loads(job45['payload_json'])
        self.assertTrue(payload45['answer_validation']['publishable'])
        scoped45=management.scope_for_request(payload45['understanding'])
        self.assertEqual(scoped45['purchase_lead_time_days'],45)
        self.assertEqual(scoped45['objects'],['27'])
        self.assertEqual(management.validate_execution(payload45['management_run'],scoped45,1),[])
        meta45=payload45['answer_meta']
        self.assertTrue(meta45['analysis_record_saved'])
        self.assertFalse(meta45['external_write_performed'])
        saved45=cases.load_case(self.con,meta45['management_case_id'],1)
        review45=saved45['action']['proposal']['strategy_review']
        blocked45=review45['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
        self.assertEqual(blocked45['supplier_lead_time_days'],45)
        self.assertEqual(blocked45['reasons'],['supplier_lead_time_outside_horizon'])
        self.assertIsNone(blocked45['purchase_quantity'])
        self.assertIsNone(blocked45['order_date'])
        case45={'scope':saved45['baseline']['scope'],'action':saved45['action']}
        rendered45=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(case45,ensure_ascii=False),text=True,capture_output=True,check=True)
        project45=next(iter(json.loads(rendered45.stdout).values()))
        self.assertIsNone(project45['after']['purchase_quantity'])
        self.assertEqual(project45['after']['supplier_lead_time_days'],45)
        self.assertEqual(project45['after']['purchase_block_reasons'],['supplier_lead_time_outside_horizon'])
        self.assertIn('превышает горизонт прогноза 30 дней',project45['rationale'])
        self.assertNotIn('срок новой поставки неизвестен',project45['rationale'].lower())
        self.assertFalse(project45['can_execute'])
        self.assertEqual(list(self.many('SELECT * FROM app_entity_53 ORDER BY id')),[])
        print('Native purchase horizon refusal → queued user input → saved case → PHP reason: OK')
        # The actual legacy intent-first classifier, not a prepared request,
        # must select the native inventory route and preserve the literal SKU,
        # warehouse and dates. Only unrelated services and writes are blocked.
        self.assertTrue(worker._stock_replenishment_request('Что нужно докупить по складу ЮГ и почему?'))
        self.assertFalse(worker._stock_replenishment_request('Как изменились закупочные цены по складу ЮГ?'))
        self.assertFalse(worker._stock_replenishment_request('Реклама: пополнение бюджета Авито и остатки на складе'))
        for jid,with_open in [(46,False),(47,True)]:
            if with_open:
                self.execute("INSERT INTO app_entity_53 VALUES (201,55,'27','шт','12','2','189.50',%s)",(expected,))
            documents_before_real=list(self.many('SELECT * FROM app_entity_53 ORDER BY id'))
            raw_real=json.dumps({'text':text,'actor_context':self.actor},ensure_ascii=False)
            self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",(jid,raw_real))
            with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
                 patch.object(host,'_services',return_value={}), \
                 patch.object(worker,'agent_policy',return_value={'level':0}), \
                 patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
                 patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
                 patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
                self.assertEqual(worker.process_jobs(self.con),1)
            real_job=self.job(jid)
            self.assertEqual(real_job['status'],'done',real_job['error_text'])
            real_payload=json.loads(real_job['payload_json'])
            u=real_payload['understanding']
            self.assertEqual(u['skill'],'inventory',u)
            self.assertEqual(u['intent'],'management_insight',u)
            self.assertFalse(u['needs_clarification'],u)
            real_scope=management.scope_for_request(u)
            for key in ('domain','source','objects','warehouses','periods','purchase_lead_time_days'):
                self.assertEqual(real_scope[key],scoped[key],(key,real_scope))
            self.assertTrue(real_payload['answer_validation']['publishable'])
            self.assertEqual(management.validate_execution(real_payload['management_run'],real_scope,1),[])
            real_meta=real_payload['answer_meta']
            self.assertTrue(real_meta['analysis_record_saved'])
            self.assertFalse(real_meta['external_write_performed'])
            real_saved=cases.load_case(self.con,real_meta['management_case_id'],1)
            real_review=real_saved['action']['proposal']['strategy_review']
            real_scenario=real_review['hub1_native_product_warehouse_signals'][0]['replenishment_scenario']
            real_case={'scope':real_saved['baseline']['scope'],'action':real_saved['action']}
            real_php=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
                input=json.dumps(real_case,ensure_ascii=False),text=True,capture_output=True,check=True)
            real_project=next(iter(json.loads(real_php.stdout).values()))
            self.assertEqual(real_scenario['supplier_lead_time_days'],7)
            self.assertFalse(real_project['can_execute'])
            if with_open:
                self.assertIsNone(real_scenario['purchase_quantity'])
                self.assertIsNone(real_project['after']['purchase_quantity'])
                self.assertIn('open_purchase_plan_needs_reconciliation',real_project['after']['purchase_block_reasons'])
                self.assertIn('необходимо сверить ещё не полученное количество',real_project['rationale'])
            else:
                self.assertEqual(real_scenario['purchase_quantity'],'47')
                self.assertEqual(real_project['after']['purchase_quantity'],'47')
                positive_case_id=real_meta['management_case_id']
            self.assertEqual(list(self.many('SELECT * FROM app_entity_53 ORDER BY id')),documents_before_real)
        self.execute("DELETE FROM app_entity_53 WHERE id=201")
        print('Real intent-first purchase → native worker → saved positive and open-plan refusal → PHP: OK')
        # An owned continuation must preserve the explicit input from the
        # original validated case, not trust a new classifier/payload value.
        original_case=cases.load_case(self.con,positive_case_id,1)
        self.assertEqual(original_case['baseline']['scope'],scoped)
        documents_before_resume=list(self.many('SELECT * FROM app_entity_53 ORDER BY id'))
        def queued_purchase_followup(jid, owner):
            raw=json.dumps({'text':'Продолжи расчёт','case_id':positive_case_id,
                'purchase_lead_time_days':999,'actor_context':dict(self.actor,user_id=owner)},ensure_ascii=False)
            self.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,%s,'user_request','pending',%s)",
                (jid,owner,raw))
            with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
                 patch.object(host,'_services',return_value={}), \
                 patch.object(worker,'agent_policy',return_value={'level':0}), \
                 patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
                 patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
                 patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
                self.assertEqual(worker.process_jobs(self.con),1)
            return self.job(jid)
        wrong=queued_purchase_followup(48,2)
        self.assertEqual(wrong['status'],'error')
        self.assertFalse(wrong['result_text'])
        self.assertEqual(cases.load_case(self.con,positive_case_id,1),original_case)
        again=queued_purchase_followup(49,1)
        self.assertEqual(again['status'],'done',again['error_text'])
        repeated=json.loads(again['payload_json'])
        self.assertTrue(repeated['answer_validation']['publishable'])
        self.assertEqual(management.scope_for_request(repeated['understanding']),scoped)
        self.assertEqual(management.validate_execution(repeated['management_run'],scoped,1),[])
        again_meta=repeated['answer_meta']
        self.assertEqual(again_meta['management_case_id'],positive_case_id)
        self.assertFalse(again_meta['external_write_performed'])
        again_saved=cases.load_case(self.con,positive_case_id,1)
        self.assertEqual(again_saved['baseline']['scope'],scoped)
        again_case={'scope':again_saved['baseline']['scope'],'action':again_saved['action']}
        again_php=subprocess.run(['php','-r','require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',str(php)],
            input=json.dumps(again_case,ensure_ascii=False),text=True,capture_output=True,check=True)
        again_project=next(iter(json.loads(again_php.stdout).values()))
        self.assertEqual(again_project['after']['purchase_quantity'],'47')
        self.assertEqual(again_project['after']['supplier_lead_time_days'],7)
        self.assertFalse(again_project['can_execute'])
        from hub1_inventory_enhance import bind_purchase_input
        restored=dict(scoped,skill='inventory',management_followup=True,
                      case_id=positive_case_id,purchase_lead_time_days=999)
        self.assertEqual(bind_purchase_input(restored,'Продолжи расчёт',con=self.con,owner_id=1)['purchase_lead_time_days'],7)
        for changed in (
            dict(restored,objects=['28']),
            dict(restored,warehouses=['Радуга']),
            dict(restored,periods=[{'from':'2026-09-02','to':'2026-10-12'}]),
            dict(restored,management_followup=False),
        ):
            self.assertNotIn('purchase_lead_time_days',bind_purchase_input(changed,'Продолжи расчёт',con=self.con,owner_id=1))
        self.assertNotIn('purchase_lead_time_days',bind_purchase_input(restored,'Новый расчёт по складу ЮГ',con=self.con,owner_id=1))
        self.assertNotIn('purchase_lead_time_days',bind_purchase_input(restored,'Срок поставки пока неизвестен',con=self.con,owner_id=1))
        self.assertEqual(list(self.many('SELECT * FROM app_entity_53 ORDER BY id')),documents_before_resume)
        print('Owned purchase continuation → original exact lead/scope → validated saved PHP card; foreign and changed scopes denied reuse: OK')
        self.assert_avito_owned_worker_continuation()
        from mariadb_dialogue_lifecycle import verify_dialogue_lifecycle
        verify_dialogue_lifecycle(self)
        from mariadb_yandex_import_lifecycle import verify_yandex_import_lifecycle
        verify_yandex_import_lifecycle(self)
        from mariadb_direct_unknown_lifecycle import verify_direct_unknown_lifecycle
        verify_direct_unknown_lifecycle(self)
        from mariadb_learning_versions import verify_learning_versions
        verify_learning_versions(self)


class LegacyTrainerRegression(unittest.TestCase):
    def test_existing_required_scenarios_on_staged_worker(self):
        # Reuse the published, independent Trainer oracle and its pinned
        # inputs. Do not run unrelated sales/payment fixtures or modify the
        # old registry to fit new output. Each selected case runs in the
        # existing isolated child-process mode (no real DB or network).
        selected = (
            'avito_123', 'avito_quality_phrase', 'quality_answer_123',
            'avito_rank', 'avito_anomaly', 'avito_contacts',
            'avito_second_public', 'messenger_unanswered', 'messenger_dialog',
            'messenger_draft', 'messenger_public_draft', 'synthetic_create',
            'synthetic_public_card', 'inventory_eterno', 'inventory_public_filter',
            'management_public_task', 'compound_prohibitions_preserved',
        )
        runner = APP / 'trainer_foundation.py'
        self.assertTrue(runner.is_file())
        worker_digest = hashlib.sha256((APP / 'unified_agent.py').read_bytes()).hexdigest()
        suite_digest = hashlib.sha256((APP / 'trainer_cases_v1.json').read_bytes()).hexdigest()
        for case_id in selected:
            with self.subTest(case=case_id), tempfile.TemporaryDirectory(prefix='hub1-trainer-') as tmp:
                child = subprocess.run(
                    [sys.executable, '-I', '-B', str(runner), '--execute', 'case:' + case_id],
                    cwd=tmp, env={'PATH': os.defpath, 'LANG': 'C.UTF-8', 'FELICE_TRAINING_MODE': '1'},
                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35)
                self.assertEqual(child.returncode, 0, child.stderr[-3000:])
                report = json.loads(child.stdout)
                self.assertEqual(report['mode'], 'fixture_only')
                self.assertEqual(report['worker_sha256'], worker_digest)
                self.assertEqual(report['suite_sha256'], suite_digest)
                self.assertEqual(report['scope'], 'case:' + case_id)
                self.assertEqual(len(report['cases']), 1)
                row = report['cases'][0]
                self.assertEqual(row['case_id'], case_id)
                actual = row.get('actual') or {}
                print('Legacy Trainer:', case_id, row['evaluation_level'], row['status'],
                      'intent=' + str(actual.get('intent')), 'handler=' + str(actual.get('handler')),
                      flush=True)
                if row['status'] != 'passed':
                    # The existing runner intentionally sanitizes SafetyViolation.
                    # Reproduce in a separate sandbox for a precise stack trace,
                    # never allowing the forbidden operation or changing the oracle.
                    diagnostic = subprocess.run(
                        [sys.executable, '-I', '-B', '-c',
                         "import runpy,sys; m=runpy.run_path(sys.argv[1]); "
                         "s=m['registry'](); a=m['load_agent'](s); "
                         "c=m['select_cases'](s,sys.argv[2])[0]; "
                         "m['execute_case'](a,s,c)",
                         str(runner), 'case:' + case_id],
                        cwd=tmp, env={'PATH': os.defpath, 'LANG': 'C.UTF-8', 'FELICE_TRAINING_MODE': '1'},
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35)
                    print('Staged Trainer failure trace:', case_id, diagnostic.returncode,
                          diagnostic.stderr[-8000:], flush=True)
                    # Compare the same original independent oracle on the exact
                    # unmodified .84, reconstructed by the existing verifier.
                    import importlib.util
                    spec = importlib.util.spec_from_file_location('hub1_legacy_base',
                        Path(__file__).resolve().parents[1] / 'scripts/stage_hub1_overlay.py')
                    base_stage = importlib.util.module_from_spec(spec)
                    spec.loader.exec_module(base_stage)
                    base = Path(tmp) / 'base084'
                    base.mkdir()
                    base_stage._load_base(base)
                    previous = '0.9.81'
                    for key in base_stage.CHAIN:
                        base_stage._apply_release(base, key, previous)
                        previous = key.replace('_', '.')
                    self.assertEqual(previous, '0.9.84')
                    base_runner = base / 'felice_private/hub/app/trainer_foundation.py'
                    baseline = subprocess.run(
                        [sys.executable, '-I', '-B', str(base_runner), '--execute', 'case:' + case_id],
                        cwd=tmp, env={'PATH': os.defpath, 'LANG': 'C.UTF-8', 'FELICE_TRAINING_MODE': '1'},
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=35)
                    self.assertEqual(baseline.returncode, 0, baseline.stderr[-3000:])
                    base_report = json.loads(baseline.stdout)
                    self.assertEqual(base_report['suite_sha256'], suite_digest)
                    base_row = base_report['cases'][0]
                    print('Exact .84 comparison:', case_id, base_row['status'],
                          json.dumps({k: base_row.get(k) for k in ('error_class', 'differences', 'proposal')},
                                     ensure_ascii=False, default=str)[:3500], flush=True)
                # A case-scoped report is intentionally not the full Trainer
                # release gate. Require the actual independent case oracle.
                self.assertEqual(row['status'], 'passed',
                    json.dumps({k: row.get(k) for k in ('error_class', 'differences', 'proposal')},
                               ensure_ascii=False, default=str)[:3500])


if __name__ == '__main__':
    unittest.main()
