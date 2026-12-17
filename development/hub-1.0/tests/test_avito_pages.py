"""C2: bounded multipage reads of the actual .84 saved Avito readers."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sqlite3
import sys
import unittest

CANDIDATE = os.environ.get('HUB1_CANDIDATE_DIR')
if CANDIDATE:
    sys.path.insert(0, str(Path(CANDIDATE) / 'felice_private/hub/app'))


@unittest.skipUnless(CANDIDATE, 'Exact .84 readers are staged in CI')
class AvitoPagesTests(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(':memory:')
        self.con.row_factory = sqlite3.Row
        self.addCleanup(self.con.close)
        self.con.executescript('''
CREATE TABLE hub_avito_items(account_id INTEGER,item_id INTEGER,title TEXT,status TEXT,url TEXT);
CREATE TABLE hub_avito_item_metric_coverage(
 account_id INTEGER,item_id INTEGER,metric_date TEXT,metric_code TEXT,metric_value INTEGER,
 coverage_status TEXT,verified_at TEXT,origin TEXT,run_id INTEGER,details_json TEXT);
CREATE TABLE hub_avito_metric_coverage(
 account_id INTEGER,metric_date TEXT,metric_code TEXT,metric_value INTEGER,coverage_status TEXT,
 origin TEXT,verified_at TEXT,run_id INTEGER,last_attempt_status TEXT,details_json TEXT);
''')
        self.scope = {'domain': 'avito', 'source': 'avito', 'account_id': 27,
            'account_external_id': 'synthetic-selected', 'dataset': None, 'objects': [],
            'periods': [{'from': '2026-11-09', 'to': '2026-11-09'},
                        {'from': '2026-11-23', 'to': '2026-11-23'}],
            'timezone': 'unconfirmed'}

    def session(self, **budget):
        import agent_management_readers as readers
        return readers.ReadSession(self.con, {'max_rows': 4000, 'max_queries': 80,
            'per_query_rows': 37, **budget})

    def add_cell(self, iid, day, metric, value, aid=27, external='synthetic-selected'):
        proof = {'schema': 'felice.avito_item_metric_proof.v1', 'account_id': aid,
            'account_external_id': external, 'item_id': str(iid), 'day': day, 'metric': metric,
            'source': 'avito_items_stats_v1', 'metric_definition': {
            'views': 'uniqViews', 'contacts': 'uniqContacts', 'favorites': 'uniqFavorites'}[metric],
            'explicit_value': True, 'pagination_complete': True, 'pages_read': 1,
            'avito_user_id': 332, 'run_id': 41, 'requested_item_ids': [str(iid)],
            'requested_from': '2026-11-09', 'requested_to': '2026-11-24',
            'verified_at_utc': '2026-11-25T05:00:00Z'}
        self.con.execute('INSERT INTO hub_avito_item_metric_coverage VALUES(?,?,?,?,?,?,?,?,?,?)',
            (aid, iid, day, metric, value, 'complete', '2026-11-24',
             'avito_items_stats_v1', 41, json.dumps(proof)))

    def test_native_catalog_and_item_proofs_beyond_one_page(self):
        import agent_management_readers as readers
        self.con.executemany('INSERT INTO hub_avito_items VALUES(?,?,?,?,?)',
            [(27, i, 'Кухни на заказ', 'active', '') for i in range(1, 251)] +
            [(28, 999, 'Другой аккаунт', 'active', '')])
        for iid in range(1, 151):
            for day in ('2026-11-09', '2026-11-23'):
                for metric, value in (('views', iid * 10), ('contacts', iid), ('favorites', 0)):
                    self.add_cell(iid, day, metric, value)
        self.add_cell(999, '2026-11-09', 'contacts', 999, 28, 'foreign')
        before = self.con.total_changes
        session = self.session(per_query_rows=100)
        catalog = readers.avito_items(session, self.scope)
        self.assertFalse(catalog['truncated'])
        self.assertEqual({int(r['object_id']) for r in catalog['records']}, set(range(1, 251)))
        self.assertEqual(len(catalog['records']), 250)
        detail = readers.avito_item_metrics(session, self.scope)
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 900)
        self.assertEqual(len(detail['metrics']), 900)
        self.assertTrue(all(m['state'] == 'confirmed' for m in detail['metrics']))
        self.assertEqual({int(m['object_id']) for m in detail['metrics']}, set(range(1, 151)))
        self.assertEqual(sum(m['value'] for m in detail['metrics']
            if m['name'] == 'contacts' and m['period']['from'] == '2026-11-23'), sum(range(1, 151)))
        self.assertEqual(self.con.total_changes, before)
        self.assertLessEqual(session.rows_read, session.max_rows)
        self.assertLessEqual(session.queries, session.max_queries)
        self.assertTrue(any(x['label'] == 'avito_item_metrics_boundary' for x in session.reads))

    def test_partial_budget_never_upgrades_item_coverage(self):
        import agent_management_readers as readers
        for i in range(1, 11):
            self.add_cell(i, '2026-11-09', 'contacts', i)
        session = self.session(max_rows=5, per_query_rows=3)
        detail = readers.avito_item_metrics(session, self.scope)
        self.assertTrue(detail['truncated'])
        self.assertGreater(detail['row_count'], 0)
        self.assertTrue(all(m['state'] != 'confirmed' for m in detail['metrics']))
        self.assertLessEqual(session.rows_read, 5)

    def test_split_duplicate_and_exact_page_boundary(self):
        import agent_management_readers as readers
        for i in (1, 2, 3, 4):
            self.add_cell(i, '2026-11-09', 'contacts', i)
        detail = readers.avito_item_metrics(self.session(per_query_rows=2), self.scope)
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 4)
        self.add_cell(2, '2026-11-09', 'contacts', 99)
        detail = readers.avito_item_metrics(self.session(per_query_rows=2), self.scope)
        self.assertTrue(detail['truncated'])
        self.assertTrue(all(m['state'] != 'confirmed' for m in detail['metrics']))

    def test_scope_and_missing_day_retained(self):
        import agent_management_readers as readers
        self.add_cell(7, '2026-11-09', 'contacts', 0)
        self.add_cell(8, '2026-11-23', 'contacts', 8)
        detail = readers.avito_item_metrics(self.session(per_query_rows=1),
            dict(self.scope, objects=['7']))
        self.assertFalse(detail['truncated'])
        self.assertEqual(detail['row_count'], 1)
        self.assertTrue(all(m['object_id'] == '7' for m in detail['metrics']))
        contacts = [m for m in detail['metrics'] if m['name'] == 'contacts']
        self.assertEqual([(m['state'], m['value']) for m in contacts],
                         [('confirmed', 0), ('missing', None)])


    def test_native_catalog_prefix_resume_same_budget_and_revalidate_changes(self):
        import agent_management_readers as readers
        self.con.executemany('INSERT INTO hub_avito_items VALUES(?,?,?,?,?)',
            [(27, i, 'Кухни на заказ', 'active', '') for i in range(1, 121)] +
            [(28, 999, 'Другой аккаунт', 'active', '')])
        first = self.session(max_rows=70, per_query_rows=37)
        first._hub1_avito_capture = {}
        partial = readers.avito_items(first, self.scope)
        self.assertTrue(partial['truncated'])
        self.assertGreater(len(partial['records']), 50)
        self.assertEqual(len(first._hub1_avito_capture), 1)
        checkpoint = json.loads(json.dumps(first._hub1_avito_capture, ensure_ascii=False))
        second = self.session(max_rows=70, per_query_rows=37)
        second._hub1_avito_capture = {}
        second._hub1_avito_resume = checkpoint
        final = readers.avito_items(second, self.scope)
        self.assertFalse(final['truncated'])
        self.assertEqual(len(final['records']), 120)
        self.assertEqual({int(r['object_id']) for r in final['records']}, set(range(1,121)))
        marker = next(iter(second._hub1_avito_capture.values()))
        self.assertEqual(marker['resumed_rows'], len(partial['records']))
        self.assertTrue(marker['complete'])
        self.assertLessEqual(second.rows_read, 70)
        # Complete prefixes are revalidated too. Case-only change must not
        # survive a case-insensitive MariaDB collation.
        self.con.execute("UPDATE hub_avito_items SET title='КУХНИ НА ЗАКАЗ' WHERE account_id=27 AND item_id=2")
        changed = self.session(max_rows=200, per_query_rows=37)
        changed._hub1_avito_capture = {}
        changed._hub1_avito_resume = checkpoint
        fresh = readers.avito_items(changed, self.scope)
        self.assertFalse(fresh['truncated'])
        fresh_marker = next(iter(changed._hub1_avito_capture.values()))
        self.assertEqual(fresh_marker['resumed_rows'], 0)
        self.assertEqual(next(row['title'] for row in fresh_marker['rows'] if row['item_id']==2),
                         'КУХНИ НА ЗАКАЗ')
        # A different account is a different literal query/argument digest.
        foreign = self.session(max_rows=70)
        foreign._hub1_avito_capture = {}
        foreign._hub1_avito_resume = checkpoint
        other = readers.avito_items(foreign, dict(self.scope, account_id=28, account_external_id='foreign'))
        self.assertEqual({int(r['object_id']) for r in other['records']}, {999})
        self.assertEqual(next(iter(foreign._hub1_avito_capture.values()))['resumed_rows'], 0)

    def test_native_item_cells_resume_recompute_proofs_and_missing_coverage(self):
        import agent_management_readers as readers
        for iid in range(1, 31):
            for day in ('2026-11-09','2026-11-23'):
                self.add_cell(iid, day, 'contacts', iid)
        first = self.session(max_rows=35, per_query_rows=20)
        first._hub1_avito_capture = {}
        partial = readers.avito_item_metrics(first, self.scope)
        self.assertTrue(partial['truncated'])
        self.assertTrue(all(m['state'] != 'confirmed' for m in partial['metrics']))
        checkpoint = json.loads(json.dumps(first._hub1_avito_capture))
        self.assertTrue(checkpoint)
        second = self.session(max_rows=35, per_query_rows=20)
        second._hub1_avito_capture = {}
        second._hub1_avito_resume = checkpoint
        final = readers.avito_item_metrics(second, self.scope)
        self.assertFalse(final['truncated'])
        self.assertEqual(final['row_count'], 60)
        contacts = [m for m in final['metrics'] if m['name']=='contacts']
        self.assertEqual(len(contacts), 60)
        self.assertTrue(all(m['state']=='confirmed' for m in contacts))
        self.assertEqual(sum(m['value'] for m in contacts), 2*sum(range(1,31)))
        self.assertLessEqual(second.rows_read, 35)
        self.assertTrue(any(m['resumed_rows']>0 for m in second._hub1_avito_capture.values()))

    def test_prefix_recheck_detects_duplicate_replacing_deleted_row(self):
        import agent_management_readers as readers
        self.con.executemany('INSERT INTO hub_avito_items VALUES(?,?,?,?,?)',
            [(27, i, 'Кухни на заказ', 'active', '') for i in range(1, 21)])
        first = self.session(max_rows=14, per_query_rows=8)
        first._hub1_avito_capture = {}
        self.assertTrue(readers.avito_items(first, self.scope)['truncated'])
        checkpoint = json.loads(json.dumps(first._hub1_avito_capture))
        self.con.execute('DELETE FROM hub_avito_items WHERE account_id=27 AND item_id=2')
        self.con.execute('INSERT INTO hub_avito_items SELECT * FROM hub_avito_items WHERE account_id=27 AND item_id=3')
        second = self.session(max_rows=100, per_query_rows=8)
        second._hub1_avito_capture = {}
        second._hub1_avito_resume = checkpoint
        changed = readers.avito_items(second, self.scope)
        self.assertTrue(changed['truncated'])
        self.assertNotIn(2, {int(r['object_id']) for r in changed['records']})
        self.assertFalse(second._hub1_avito_capture)

    def add_account_cell(self, aid, day, metric, value):
        origin = 'avito_spendings_api' if metric == 'spend' else 'avito_profile_api'
        proof = {'origin': origin, 'metric': metric, 'explicit_value': True,
            'pagination_complete': True, 'response_scope': 'account_day',
            'run_id': 42, 'pages_read': 1, 'requested_from': '2026-11-09',
            'requested_to': '2026-11-24'}
        self.con.execute('INSERT INTO hub_avito_metric_coverage VALUES(?,?,?,?,?,?,?,?,?,?)',
            (aid, day, metric, value, 'complete', origin, '2026-11-25T05:00:00Z',
             42, 'complete', json.dumps(proof)))

    def seed_comparison(self):
        self.con.executescript('''
CREATE TABLE hub_accounts(id INTEGER PRIMARY KEY, source_code TEXT, external_id TEXT, name TEXT, enabled INTEGER);
INSERT INTO hub_accounts VALUES(27,'avito','synthetic-selected','Фабрика мебели',1);
INSERT INTO hub_accounts VALUES(28,'avito','foreign','ФеличеПРО',1);
INSERT INTO hub_avito_items VALUES(27,701,'Кухня на заказ в Уфе','active','');
INSERT INTO hub_avito_items VALUES(28,999,'Кухня другого аккаунта','active','');
''')
        for day, contacts in (('2026-11-09', 5), ('2026-11-10', 8),
                              ('2026-11-23', 25), ('2026-11-24', 33)):
            for metric, value in (('views', contacts * 10), ('contacts', contacts), ('spend', contacts * 20)):
                self.add_account_cell(27, day, metric, value)
                self.add_account_cell(28, day, metric, 1000)
            for metric, value in (('views', 10), ('contacts', 1), ('favorites', 0)):
                self.add_cell(701, day, metric, value)
                self.add_cell(999, day, metric, 1000, 28, 'foreign')
        return dict(self.scope, periods=[{'from':'2026-11-09','to':'2026-11-10'},
                                           {'from':'2026-11-23','to':'2026-11-24'}],
                    no_state_save=True)

    def test_native_digest_dispatch_history_13_to_58_with_partial_detail(self):
        import agent_management as management
        import subprocess
        request = self.seed_comparison()
        actor = management._issue_digest_principal(
            {'enabled': 1, 'capability': 'analytics_reports', 'autonomy_level': 1,
             'require_approval': 0, 'constraints_json': {'management_domains':['avito']}},
            [{'id':27,'source_code':'avito','external_id':'synthetic-selected'}])
        normalized = management.scope_for_request(request)
        before = self.con.total_changes
        result = management.run_management(self.con, request, 'Почему изменилось число обращений Авито?',
            actor, {}, context={'no_state_save': True,
                'budget': {'max_rows': 28, 'max_queries': 80, 'per_query_rows': 3}})
        self.assertEqual(self.con.total_changes, before)
        self.assertEqual(result['validation_errors'], [], result.get('answer'))
        self.assertEqual(management.validate_execution(result, normalized, 'service:management_digest'), [])
        self.assertEqual(result['execution']['principal_kind'], 'service')
        steps = result['execution']['steps']
        self.assertTrue(all(s['status']=='ok' and not s['truncated'] for s in steps
                            if s['capability']=='avito.metrics_quality'), steps)
        detail = next(s for s in steps if s['capability']=='avito.item_metrics_saved')
        self.assertTrue(detail['truncated'], detail)
        contacts = [m for m in result['evidence']['metrics']
                    if m['name']=='contacts' and m.get('object_id') is None]
        self.assertEqual([(m['state'],m['value']) for m in contacts],
                         [('confirmed',13),('confirmed',58)])
        self.assertTrue(all(m['account_id']==27 for m in result['evidence']['metrics']))
        self.assertTrue(all(r['account_id']==27 for r in result['evidence']['records']))
        self.assertTrue(all(m['state']!='confirmed' for m in result['evidence']['metrics']
                            if m.get('object_id')))
        review = result['strategy_review']
        self.assertIn('13 → 58', review['headline'])
        self.assertIn('13 → 58', result['answer'])
        case = {'scope':normalized,'action':{'proposal':{'strategy_review':review}}}
        php = Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        output = subprocess.run(['php','-r',
            'require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',
            str(php)], input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        cards = json.loads(output.stdout)
        self.assertTrue(cards, output.stdout)
        self.assertTrue(all(not p['can_execute'] for p in cards.values()))
        self.assertTrue(any(str(p['object_id'])=='701' for p in cards.values()))


    def test_user_broker_history_13_to_58_with_partial_detail(self):
        from copy import deepcopy
        import agent_management as management
        import agent_capabilities as capabilities
        import agent_management_readers as readers
        request = self.seed_comparison()
        actor = {'user_id':9,'is_admin':False,
                 'permissions':{'layer_avito':True,'agent_analytics':True},
                 'allowed_sources':['avito'],
                 'allowed_accounts':{'avito':[{'account_id':27,'account_external_id':'synthetic-selected'}]}}
        totals = {'2026-11-09':13,'2026-11-23':58}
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
                    for name in query['metrics']:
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
        normalized = management.scope_for_request(request)
        before = self.con.total_changes
        result = management.run_management(self.con,request,'Почему изменилось число обращений Авито?',
            actor,{'avito.metrics_quality':broker},context={'no_state_save':True,
                'budget':{'max_rows':8,'max_queries':80,'per_query_rows':3}})
        self.assertEqual(self.con.total_changes,before)
        self.assertEqual(len(calls),2)
        self.assertTrue(all(c['account_id']==27 for c in calls))
        self.assertEqual(management.validate_execution(result,normalized,9),[])
        self.assertEqual(len(result['evidence']['raw_broker']),2)
        self.assertEqual(result['validation_errors'],[],result.get('answer'))
        detail = next(s for s in result['execution']['steps'] if s['capability']=='avito.item_metrics_saved')
        self.assertTrue(detail['truncated'],detail)
        contacts = [m for m in result['evidence']['metrics']
                    if m['name']=='contacts' and m.get('object_id') is None]
        self.assertEqual([(m['state'],m['value']) for m in contacts],
                         [('confirmed',13),('confirmed',58)])
        self.assertTrue(all(m['account_id']==27 for m in result['evidence']['metrics']))
        self.assertIn('13 → 58',result['answer'])
        self.assertNotIn('999999',result['answer'])
        self.assertTrue(all(m['state']!='confirmed' for m in result['evidence']['metrics'] if m.get('object_id')))

    def test_owned_avito_case_prefix_and_retry_uses_native_dispatch(self):
        from copy import deepcopy
        from unittest.mock import patch
        import agent_management as management
        import agent_capabilities as capabilities
        import agent_management_readers as readers
        import hub1_inventory_resume as resume
        request = self.seed_comparison()
        request.pop('no_state_save')
        actor = {'user_id':9,'is_admin':False,
                 'permissions':{'layer_avito':True,'agent_analytics':True},
                 'allowed_sources':['avito'],
                 'allowed_accounts':{'avito':[{'account_id':27,'account_external_id':'synthetic-selected'}]}}
        totals = {'2026-11-09':13,'2026-11-23':58}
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
                    for name in query['metrics']:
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
        # The account broker is independent of the SQL detail budget.
        # Native listing and item-cell queries must eventually exhaust the
        # actual selection under the same small budget.
        for iid in range(1,81):
            self.con.execute('INSERT INTO hub_avito_items VALUES(?,?,?,?,?)',(27,iid,'Кухня на заказ','active',''))
            for day in ('2026-11-09','2026-11-10','2026-11-23','2026-11-24'):
                self.add_cell(iid,day,'contacts',iid)
        self.con.execute('CREATE TABLE hub_agent_jobs(id INTEGER,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT)')
        scope=management.scope_for_request(request)
        services={'avito.metrics_quality':broker}
        budget={'budget':{'max_rows':150,'max_queries':80,'per_query_rows':37}}
        first=management.run_management(self.con,request,'Анализ Авито',actor,services,context=budget)
        self.assertEqual(management.validate_execution(first,scope,9),[],first.get('answer'))
        def markers(result):
            return [r['data'] for r in result['evidence']['records'] if r.get('kind')=='avito_saved_page_checkpoint']
        def persist(jid,result):
            self.con.execute('INSERT INTO hub_agent_jobs VALUES(?,?,?,?,?)',
                (jid,9,'user_request','done',json.dumps({'management_run':result},ensure_ascii=False)))
        def one(con,sql,args):
            row=con.execute(sql.replace('%s','?'),args).fetchone()
            return dict(row) if row else None
        def owned(jid,result):
            persist(jid,result)
            case={'baseline':{'scope':scope,'analysis_job_id':jid}}
            follow=dict(request,management_followup=True,current_job_id=jid+1)
            trusted=resume.load_owned_resume({'one':one},self.con,'Продолжи анализ Авито',
                follow,case,actor,scope,management.validate_execution)
            self.assertIsNotNone(trusted,[(s['capability'],s['status'],s.get('truncated')) for s in result['execution']['steps']])
            self.assertIsNone(resume.load_owned_resume({'one':one},self.con,'Продолжи анализ Авито',
                follow,case,dict(actor,user_id=10),scope,management.validate_execution))
            return follow,trusted
        self.assertTrue(markers(first),first.get('answer'))
        follow,trusted=owned(10,first)
        with_services=dict(services,hub1_avito_resume=trusted)
        real_query=readers.ReadSession.query
        def interrupted(session,sql,args=(),limit=None,label='saved_read'):
            if label.endswith('_prefix_recheck'):
                raise readers.ReadFailure('not_run','row_budget_exhausted','isolated recheck failure')
            return real_query(session,sql,args,limit=limit,label=label)
        with patch.object(readers.ReadSession,'query',interrupted):
            failed=management.run_management(self.con,follow,'Продолжи анализ Авито',actor,with_services,context=budget)
        self.assertEqual(management.validate_execution(failed,scope,9),[])
        self.assertTrue(resume.preserve_checkpoint_on_failed_resume(trusted,failed))
        self.assertFalse(any(m.get('object_id') and m['state']=='confirmed' for m in failed['evidence']['metrics']))
        result=management.run_management(self.con,follow,'Продолжи анализ Авито',actor,with_services,context=budget)
        self.assertEqual(management.validate_execution(result,scope,9),[])
        self.assertTrue(any(m['resumed_rows']>0 for m in markers(result)))
        self.assertFalse(resume.preserve_checkpoint_on_failed_resume(trusted,result))
        for jid in range(11,17):
            detail=next(s for s in result['execution']['steps'] if s['capability']=='avito.item_metrics_saved')
            if not detail['truncated'] and detail['status'] in ('ok','partial','empty'):
                break
            follow,trusted=owned(jid,result)
            result=management.run_management(self.con,follow,'Продолжи анализ Авито',actor,
                dict(services,hub1_avito_resume=trusted),context=budget)
            self.assertEqual(management.validate_execution(result,scope,9),[],result.get('answer'))
        detail=next(s for s in result['execution']['steps'] if s['capability']=='avito.item_metrics_saved')
        self.assertFalse(detail['truncated'],detail)
        self.assertEqual(len([r for r in result['evidence']['records'] if r.get('kind')=='listing']),81)
        contacts=[m for m in result['evidence']['metrics'] if m['name']=='contacts' and m.get('object_id')]
        self.assertEqual(len(contacts),162)
        self.assertTrue(all(m['state']=='confirmed' for m in contacts))
        account=[m for m in result['evidence']['metrics'] if m['name']=='contacts' and not m.get('object_id')]
        self.assertEqual([(m['state'],m['value']) for m in account],[('confirmed',13),('confirmed',58)])
        self.assertTrue(all(r['account_id']==27 for r in result['evidence']['records']))
        self.assertIn('13 → 58',result['answer'])
        # No-state-save policy cannot create a persisted prefix record.
        transient=management.run_management(self.con,dict(request,no_state_save=True),'Анализ Авито',
            actor,services,context=budget)
        self.assertFalse(markers(transient))

    def test_native_ranked_project_uses_observed_loss_and_php_card(self):
        import agent_management as management
        import subprocess
        request = self.seed_comparison()
        self.con.execute("INSERT INTO hub_avito_items VALUES(27,902,'Кухня на заказ в Уфе недорого','active','')")
        # Both listings lose contacts, so the chosen ID must win a real comparison.
        for day, contacts in [('2026-11-09',3),('2026-11-10',2),('2026-11-23',2),('2026-11-24',2)]:
            self.con.execute("UPDATE hub_avito_item_metric_coverage SET metric_value=? WHERE account_id=27 AND item_id=701 AND metric_date=? AND metric_code='contacts'",(contacts,day))
        for day, contacts in [('2026-11-09',4),('2026-11-10',4),('2026-11-23',0),('2026-11-24',1)]:
            for metric,value in [('views',20),('contacts',contacts),('favorites',0)]:
                self.add_cell(902,day,metric,value)
        actor = management._issue_digest_principal(
            {'enabled':1,'capability':'analytics_reports','autonomy_level':1,
             'require_approval':0,'constraints_json':{'management_domains':['avito']}},
            [{'id':27,'source_code':'avito','external_id':'synthetic-selected'}])
        normalized = management.scope_for_request(request)
        result = management.run_management(self.con,request,'Почему изменилось число обращений Авито?',
            actor,{},context={'no_state_save':True,'budget':{'max_rows':200,'max_queries':80,'per_query_rows':3}})
        self.assertEqual(result['validation_errors'],[],result.get('answer'))
        self.assertEqual(management.validate_execution(result,normalized,'service:management_digest'),[])
        review = result['strategy_review']
        project = next(p for p in review['priorities'] if p.get('hub1_proposal'))
        self.assertEqual(project['hub1_proposal']['object_id'],'902')
        self.assertIn('8 → 1',project['rationale'])
        self.assertIn('проверено: 2',project['rationale'])
        metrics = [m['evidence_id'] for m in result['evidence']['metrics']
                   if m['name']=='contacts' and m.get('object_id')=='902']
        self.assertEqual(len(metrics),2)
        self.assertTrue(set(metrics)<=set(project['hub1_proposal']['evidence_refs']))
        case={'scope':normalized,'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        output=subprocess.run(['php','-r',
            'require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',
            str(php)],input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        cards=json.loads(output.stdout)
        self.assertTrue(any(str(p['object_id'])=='902' and not p['can_execute'] for p in cards.values()))


    def test_native_archived_listing_beats_editorial_and_renders_manual_project(self):
        import agent_management as management
        import subprocess
        request = self.seed_comparison()
        self.con.execute("INSERT INTO hub_avito_items VALUES(27,902,'Кухни на заказ в Уфе','old','')")
        for day, contacts in [('2026-11-09',3),('2026-11-10',2),('2026-11-23',2),('2026-11-24',2)]:
            self.con.execute("UPDATE hub_avito_item_metric_coverage SET metric_value=? WHERE account_id=27 AND item_id=701 AND metric_date=? AND metric_code='contacts'",(contacts,day))
        for day, contacts in [('2026-11-09',4),('2026-11-10',4),('2026-11-23',0),('2026-11-24',0)]:
            for metric,value in [('views',20),('contacts',contacts),('favorites',0)]:
                self.add_cell(902,day,metric,value)
        actor = management._issue_digest_principal(
            {'enabled':1,'capability':'analytics_reports','autonomy_level':1,
             'require_approval':0,'constraints_json':{'management_domains':['avito']}},
            [{'id':27,'source_code':'avito','external_id':'synthetic-selected'}])
        normalized = management.scope_for_request(request)
        before = self.con.total_changes
        result = management.run_management(self.con,request,'Почему изменилось число обращений Авито?',
            actor,{},context={'no_state_save':True,'budget':{'max_rows':200,'max_queries':80,'per_query_rows':3}})
        self.assertEqual(self.con.total_changes,before)
        self.assertEqual(result['validation_errors'],[],result.get('answer'))
        self.assertEqual(management.validate_execution(result,normalized,'service:management_digest'),[])
        review = result['strategy_review']
        project = next(p for p in review['priorities'] if p.get('hub1_proposal'))
        self.assertEqual(project['code'],'hub1_avito_listing_restore_review')
        self.assertEqual(project['hub1_proposal']['object_id'],'902')
        self.assertIn('8 → 0',project['rationale'])
        self.assertIn('13 → 58',result['answer'])
        refs = {m['evidence_id'] for m in result['evidence']['metrics']
                   if m['name']=='contacts' and m.get('object_id')=='902'}
        self.assertEqual(len(refs),2)
        self.assertTrue(refs<=set(project['hub1_proposal']['evidence_refs']))
        case={'scope':normalized,'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        output=subprocess.run(['php','-r',
            'require $argv[1]; $c=json_decode(stream_get_contents(STDIN),true); echo json_encode(felice_hub1_case_projects($c),JSON_THROW_ON_ERROR);',
            str(php)],input=json.dumps(case,ensure_ascii=False),text=True,capture_output=True,check=True)
        cards=json.loads(output.stdout)
        card=next(p for p in cards.values() if str(p['object_id'])=='902')
        self.assertEqual(card['before'],{'status':'old'})
        self.assertEqual(card['after'],{'status':'active'})
        self.assertFalse(card['can_execute'])
        # Render the actual existing project view rather than just its JSON
        # projection. This isolated PHP process has no CRM connection.
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_project_cards.php'
        intent=Path(CANDIDATE)/'felice_hub/classes/hub_v100/execution_intent.php'
        rendered=subprocess.run(['php','-r',
            'function felice080_e($s){return htmlspecialchars((string)$s,ENT_QUOTES,"UTF-8");}'
            'require_once $argv[1];require_once $argv[2];'
            '$mc=json_decode(stream_get_contents(STDIN),true);$mc["id"]=1;$jobId=1;'
            '$projects=felice_hub1_case_projects($mc);'
            'if(FeliceHub1ExecutionIntent::change(reset($projects))!==null)exit(8);'
            'require $argv[3];',
            str(php),str(intent),str(view)],input=json.dumps(case,ensure_ascii=False),
            text=True,capture_output=True,check=True)
        self.assertIn('На момент анализа',rendered.stdout)
        self.assertIn('Неактивно (сохранённый статус: old)',rendered.stdout)
        self.assertIn('Активно — только после проверки и отдельного решения',rendered.stdout)
        self.assertIn('Ручной проект.',rendered.stdout)
        self.assertNotIn('hub1_direct_execute_confirm',rendered.stdout)


    def test_native_promotion_quote_reads_account_charge_and_renders_manual_project(self):
        import agent_management as management
        import subprocess
        request = self.seed_comparison()
        self.con.execute("UPDATE hub_avito_items SET title='Кухни на заказ в Уфе' WHERE account_id=27")
        for day, contacts in [('2026-11-09',4),('2026-11-10',4),('2026-11-23',0),('2026-11-24',1)]:
            self.con.execute("UPDATE hub_avito_item_metric_coverage SET metric_value=? WHERE account_id=27 AND item_id=701 AND metric_date=? AND metric_code='contacts'",(contacts,day))
        self.con.executescript("""
CREATE TABLE hub_avito_spend_detail_daily(account_id INTEGER,metric_date TEXT,category_code TEXT,
 service_slug TEXT,amount NUMERIC,source_run_id INTEGER,verified_at TEXT);
INSERT INTO hub_avito_spend_detail_daily VALUES(27,'2026-11-24','promotion','',200,42,'2026-11-25');
INSERT INTO hub_avito_spend_detail_daily VALUES(27,'2026-11-24','promotion','synthetic-service',125.5,42,'2026-11-25');
INSERT INTO hub_avito_spend_detail_daily VALUES(28,'2026-11-24','promotion','foreign-service',1000,42,'2026-11-25');
""")
        actor = management._issue_digest_principal(
            {'enabled':1,'capability':'analytics_reports','autonomy_level':1,
             'require_approval':0,'constraints_json':{'management_domains':['avito']}},
            [{'id':27,'source_code':'avito','external_id':'synthetic-selected'}])
        normalized = management.scope_for_request(request)
        before = self.con.total_changes
        result = management.run_management(self.con,request,'Почему изменилось число обращений Авито?',
            actor,{},context={'no_state_save':True,'budget':{'max_rows':200,'max_queries':80,'per_query_rows':20}})
        self.assertEqual(self.con.total_changes,before)
        self.assertEqual(result['validation_errors'],[],result.get('answer'))
        self.assertEqual(management.validate_execution(result,normalized,'service:management_digest'),[])
        review = result['strategy_review']
        project = next(p for p in review['priorities'] if p.get('hub1_proposal'))
        self.assertEqual(project['code'],'hub1_avito_promotion_quote_review')
        descriptor = project['hub1_proposal']
        self.assertEqual(descriptor['object_id'],'701')
        self.assertEqual(descriptor['before']['observed_account_charge']['service_slug'],'synthetic-service')
        self.assertEqual(float(descriptor['before']['observed_account_charge']['amount_rub']),125.5)
        self.assertIsNone(descriptor['after']['new_cost_rub'])
        self.assertIsNone(descriptor['after']['max_cost_rub'])
        self.assertIn('8 → 1',project['rationale'])
        self.assertIn('13 → 58',result['answer'])
        charge = next(r for r in result['evidence']['records'] if r.get('kind')=='service_charge'
                      and r['data']['service_slug']=='synthetic-service')
        self.assertIn(charge['evidence_id'],descriptor['evidence_refs'])
        self.assertTrue(all(r['account_id']==27 for r in result['evidence']['records']))
        case={'scope':normalized,'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        intent=Path(CANDIDATE)/'felice_hub/classes/hub_v100/execution_intent.php'
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_project_cards.php'
        rendered=subprocess.run(['php','-r',
            'function felice080_e($s){return htmlspecialchars((string)$s,ENT_QUOTES,"UTF-8");}'
            'require_once $argv[1];require_once $argv[2];'
            '$mc=json_decode(stream_get_contents(STDIN),true);$mc["id"]=1;$jobId=1;'
            '$projects=felice_hub1_case_projects($mc);if(count($projects)!==1)exit(7);'
            'if(FeliceHub1ExecutionIntent::change(reset($projects))!==null)exit(8);require $argv[3];',
            str(php),str(intent),str(view)],input=json.dumps(case,ensure_ascii=False),
            text=True,capture_output=True,check=True)
        self.assertIn('synthetic-service',rendered.stdout)
        self.assertIn('Стоимость нового подключения неизвестна',rendered.stdout)
        self.assertIn('не относится к объявлению',rendered.stdout)
        self.assertNotIn('hub1_direct_execute_confirm',rendered.stdout)


    def test_native_account_budget_review_uses_confirmed_totals_and_php_card(self):
        import agent_management as management
        import subprocess
        request=self.seed_comparison()
        self.con.execute("UPDATE hub_avito_items SET title='Кухни на заказ в Уфе' WHERE account_id=27")
        self.con.execute("UPDATE hub_avito_metric_coverage SET metric_value=0 WHERE account_id=27 AND metric_code='contacts' AND metric_date='2026-11-23'")
        self.con.execute("UPDATE hub_avito_metric_coverage SET metric_value=1 WHERE account_id=27 AND metric_code='contacts' AND metric_date='2026-11-24'")
        actor=management._issue_digest_principal(
            {'enabled':1,'capability':'analytics_reports','autonomy_level':1,
             'require_approval':0,'constraints_json':{'management_domains':['avito']}},
            [{'id':27,'source_code':'avito','external_id':'synthetic-selected'}])
        normalized=management.scope_for_request(request)
        before=self.con.total_changes
        result=management.run_management(self.con,request,'Почему изменился расход Авито?',
            actor,{},context={'no_state_save':True,'budget':{'max_rows':200,'max_queries':80,'per_query_rows':20}})
        self.assertEqual(self.con.total_changes,before)
        self.assertEqual(result['validation_errors'],[],result.get('answer'))
        self.assertEqual(management.validate_execution(result,normalized,'service:management_digest'),[])
        metrics=[m for m in result['evidence']['metrics'] if not m.get('object_id') and m['name'] in ('contacts','spend')]
        review=result['strategy_review']
        project=next((p for p in review['priorities'] if p.get('hub1_proposal')),None)
        self.assertIsNotNone(project,metrics)
        self.assertEqual(project['code'],'hub1_avito_budget_review')
        d=project['hub1_proposal']
        self.assertEqual(d['object_id'],'account:27')
        self.assertEqual(float(d['before']['observed_spend_rub']),1160)
        self.assertEqual(float(d['after']['comparison_spend_rub']),260)
        self.assertEqual(d['before']['observed_contacts'],1)
        self.assertEqual(d['after']['reference_contacts'],13)
        self.assertEqual(set(d['evidence_refs']),{m['evidence_id'] for m in metrics})
        self.assertFalse(d['can_execute'])
        case={'scope':normalized,'action':{'proposal':{'strategy_review':review}}}
        php=Path(CANDIDATE)/'felice_hub/classes/hub_v100/proposal_review.php'
        intent=Path(CANDIDATE)/'felice_hub/classes/hub_v100/execution_intent.php'
        view=Path(CANDIDATE)/'felice_hub/modules/agent/views/hub1_project_cards.php'
        rendered=subprocess.run(['php','-r',
            'function felice080_e($s){return htmlspecialchars((string)$s,ENT_QUOTES,"UTF-8");}'
            'require_once $argv[1];require_once $argv[2];'
            '$mc=json_decode(stream_get_contents(STDIN),true);$mc["id"]=1;$jobId=1;'
            '$projects=felice_hub1_case_projects($mc);if(count($projects)!==1)exit(7);'
            'if(FeliceHub1ExecutionIntent::change(reset($projects))!==null)exit(8);require $argv[3];',
            str(php),str(intent),str(view)],input=json.dumps(case,ensure_ascii=False),
            text=True,capture_output=True,check=True)
        self.assertIn('Настроенный бюджет неизвестен',rendered.stdout)
        self.assertIn('Не новый лимит',rendered.stdout)
        self.assertNotIn('hub1_direct_execute_confirm',rendered.stdout)


if __name__ == '__main__':
    unittest.main()
