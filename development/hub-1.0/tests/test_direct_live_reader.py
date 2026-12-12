"""One-campaign adapter against real baseline policy/transport, with fake IO.

No real credentials or network. The original _http_json is extracted by AST and
executes against a fake urlopen, so request accounting is the real policy path.
SQLite exercises the actual SELECTs, ownership and concurrent revocation checks.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request


ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


reader = load('hub1_test_direct_live_reader', ROOT / 'overlay/felice_private/hub/app/hub1_direct_live_reader.py')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def fixture():
    before = {'negative_keywords': ['окна', 'установка']}
    after = {'negative_keywords': ['окна', 'установка', 'петли для мебели']}
    payload = {'schema': 'felice.hub1.project.payload.v1', 'source': 'yandex_direct',
               'account_id': 7, 'account_external_id': 'direct_live_example', 'object_id': '321789',
               'warehouse': '', 'before': before, 'after': after, 'evidence_refs': ['query:1'],
               'expected_kpi': 'confirmed_contacts', 'execution_allowed': False}
    digest = hashlib.sha256(encoded(payload).encode()).hexdigest()
    d = {'schema': 'felice.hub1.provider_read.v1', 'source': 'yandex_direct',
         'operation': 'yandex_direct.add_exact_negative_phrase', 'account_id': 7,
         'account_external_id': 'direct_live_example', 'object_id': '321789',
         'case_id': 10, 'job_id': 20, 'owner_id': 3, 'proposal_id': 'hp1_' + 'a' * 20,
         'payload_hash': digest, 'approval_audit_id': 30, 'approval_revision': 1,
         'before': before, 'after': after, 'single_added_phrase': 'петли для мебели',
         'execution_enabled': False, 'external_writes_performed': False,
         'live_version_required': True, 'provider_preflight_required': True}
    draft = dict(payload, schema='felice.hub.proposal_draft.v1', can_execute=False,
                 proposal_id=d['proposal_id'])
    baseline = {'schema': 'felice.management_case.baseline.v1', 'owner_id': 3, 'analysis_job_id': 20,
                'scope': {'domain': 'direct', 'source': 'yandex_direct', 'account_id': 7,
                          'account_external_id': 'direct_live_example'},
                'read_policy': {'mode': 'saved_only', 'max_external_requests': 0}}
    action = {'schema': 'felice.management_case.action.v1', 'revision': 1,
              'proposal': {'strategy_review': {'schema': 'felice.management.priorities.v1',
                 'priorities': [{'action': 'Уточнить исключение', 'hub1_proposal': draft}]}}}
    event = {'schema': 'felice.hub1.proposal.decision.v1', 'case_id': 10, 'job_id': 20,
             'proposal_id': d['proposal_id'], 'payload_hash': digest, 'revision': 1,
             'status': 'approved_for_preparation', 'execution_allowed': False,
             'external_writes_performed': False}
    return d, baseline, action, event


def policy(mode='allow_api_reads', budget=1, account=7, external='direct_live_example'):
    return {'schema': 'felice.execution_policy.v1', 'mode': mode,
            'allowed_sources': ['yandex_direct'], 'allowed_accounts': {'yandex_direct': [
                {'account_id': account, 'account_external_id': external}]},
            'max_external_requests': budget, 'external_writes_allowed': False, 'job_id': 20}


def response():
    return {'result': {'Campaigns': [{'Id': 321789, 'Type': 'UNIFIED_CAMPAIGN',
            'NegativeKeywords': {'Items': ['установка', 'окна']}}]}}


class Connection:
    def __init__(self):
        self.db = sqlite3.connect(':memory:', isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.autocommit = True

    def get_autocommit(self):
        return self.autocommit


class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        candidate = os.environ.get('HUB1_CANDIDATE_DIR')
        cls.temp = None
        if candidate:
            app = Path(candidate) / 'felice_private/hub/app'
        else:
            # Validate the exact public baseline chain instead of using a policy stub.
            cls.temp = tempfile.TemporaryDirectory(prefix='hub1-direct-reader-tests-')
            staging = load('hub1_live_test_staging', ROOT / 'scripts/stage_hub1_overlay.py')
            target = Path(cls.temp.name) / 'candidate'
            staging.stage(target)
            app = target / 'felice_private/hub/app'
        cls.policy_engine = load('hub1_live_test_policy', app / 'agent_execution_policy.py')
        tree = ast.parse((app / 'unified_agent.py').read_text(encoding='utf-8'))
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                     and node.name in ('_http_json', '_direct_headers')]
        assert len(functions) == 2, 'The published existing transport contract changed'
        cls.transport_code = compile(ast.Module(body=functions, type_ignores=[]), '<baseline-direct-client>', 'exec')
        cls.base_url = next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
                            and any(isinstance(t, ast.Name) and t.id == 'YANDEX_DIRECT_API' for t in node.targets))

    @classmethod
    def tearDownClass(cls):
        if cls.temp:
            cls.temp.cleanup()

    def setUp(self):
        self.d, self.baseline, self.action, self.event = fixture()
        self.con = Connection()
        self.con.db.executescript('''
          CREATE TABLE hub_agent_strategy_memory(id INTEGER,created_by INTEGER,memory_type TEXT,baseline_json TEXT,action_json TEXT);
          CREATE TABLE hub_agent_jobs(id INTEGER,created_by INTEGER,job_type TEXT,status TEXT,payload_json TEXT);
          CREATE TABLE hub_agent_action_log(id INTEGER,actor_user_id INTEGER,status TEXT,payload_json TEXT,action_type TEXT,scope_key TEXT);
          CREATE TABLE hub_accounts(id INTEGER,external_id TEXT,source_code TEXT,enabled INTEGER,status TEXT);
          CREATE TABLE hub_sources(code TEXT,enabled INTEGER,status TEXT);
          CREATE TABLE hub_source_connections(account_id INTEGER,source_code TEXT,connector_type TEXT,credential_ref TEXT,settings_json TEXT,status TEXT);
        ''')
        self.con.db.execute('INSERT INTO hub_agent_strategy_memory VALUES(10,3,?,?,?)',
            ('management_case', encoded(self.baseline), encoded(self.action)))
        self.con.db.execute("INSERT INTO hub_agent_jobs VALUES(20,3,'user_request','done',?)",
            (encoded({'answer_meta': {'management_case_id': 10}}),))
        self.con.db.execute('INSERT INTO hub_agent_action_log VALUES(30,3,?,?,?,?)',
            ('recorded', encoded(self.event), 'hub1_proposal_decision', 'hub1_proposal:10:' + self.d['proposal_id']))
        self.con.db.execute("INSERT INTO hub_accounts VALUES(7,'direct_live_example','yandex_direct',1,'configured')")
        self.con.db.execute("INSERT INTO hub_sources VALUES('yandex_direct',1,'configured')")
        self.con.db.execute("INSERT INTO hub_source_connections VALUES(7,?,?,?,?,'connected')",
            ('yandex_direct', 'yandex_direct_live_api', 'hub_yandex/direct_account_7.json', encoded({'client_login': ''})))
        self.calls = []
        self.selects = []
        self.credentials_read = 0
        self.credentials = {'token': 'FAKE_TEST_TOKEN_ONLY', 'client_login': ''}
        self.reply = response()
        self.during_read = None
        self.network_error = None

        def many(con, sql, args=()):
            self.assertTrue(sql.startswith('SELECT '), sql)
            self.assertNotIn(';', sql)
            self.selects.append((sql, args))
            return [dict(row) for row in con.db.execute(sql.replace('%s', '?'), args).fetchall()]

        def credentials(kind, account):
            self.assertEqual((kind, account), ('direct', 7))
            self.credentials_read += 1
            return deepcopy(self.credentials)

        def fake_urlopen(request, timeout):
            self.calls.append({'url': request.full_url, 'body': json.loads(request.data),
                               'timeout': timeout, 'headers': dict(request.header_items())})
            if self.during_read:
                self.during_read()
            if self.network_error:
                raise self.network_error
            raw = encoded(self.reply).encode()

            class Reply:
                status = 200
                def __enter__(self): return self
                def __exit__(self, *unused): return False
                def read(self): return raw

            return Reply()

        self.runtime = {'one': lambda con, sql, args=(): next(iter(many(con, sql, args)), None),
            'many': many, '_yandex_cred': credentials, 'execution_policy': self.policy_engine,
            'YANDEX_DIRECT_API': self.base_url, 'json': json, 'VERSION': 'test-only',
            'urllib': types.SimpleNamespace(request=types.SimpleNamespace(Request=urllib.request.Request,
                                    urlopen=fake_urlopen), error=urllib.error)}
        exec(self.transport_code, self.runtime)

    def tearDown(self):
        self.con.db.close()

    def read(self, descriptor=None, trusted=None):
        return reader.read_campaign(self.runtime, self.con, self.d if descriptor is None else descriptor,
                                    policy() if trusted is None else trusted)

    def assert_no_authority(self, result):
        for key in ('can_execute', 'ready_for_final_review', 'provider_live_read_verified', 'execution_authorized'):
            self.assertNotIn(key, result)
        self.assertFalse(result['external_writes_performed'])
        self.assertNotIn('FAKE_TEST_TOKEN_ONLY', encoded(result))

    def update_event(self, **changes):
        event = dict(self.event, **changes)
        self.con.db.execute('UPDATE hub_agent_action_log SET payload_json=?', (encoded(event),))

    def test_exact_existing_transport_single_read_and_separate_evidence(self):
        result = self.read()
        self.assertEqual((result['status'], result['request_count']), ('read', 1))
        self.assertEqual(result['provider_response'], self.reply)
        self.assertEqual(result['read_evidence']['purpose'], 'observation_only')
        self.assertEqual(result['read_evidence']['approval_audit_id'], 30)
        self.assertEqual(len(result['read_evidence']['response_sha256']), 64)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0]['body'], {'method': 'get', 'params': {
            'SelectionCriteria': {'Ids': [321789]}, 'FieldNames': ['Id', 'Type', 'NegativeKeywords']}})
        self.assertEqual(self.calls[0]['url'], self.base_url + '/campaigns')
        self.assertEqual(self.calls[0]['timeout'], 15)
        self.assertEqual(len(self.selects), 8)  # case, owned job, approval, connection, before and after.
        self.assert_no_authority(result)
        self.assertIsNone(self.policy_engine.current_policy())

    def test_saved_only_or_zero_budget_stops_before_credentials_and_sql(self):
        for supplied in (policy(mode='saved_only'), policy(budget=0)):
            with self.subTest(supplied=supplied):
                result = self.read(trusted=supplied)
                self.assertIn(result['reason'], ('saved_only', 'external_request_budget'))
                self.assertEqual((result['request_count'], self.credentials_read, self.calls, self.selects), (0, 0, [], []))
                self.assertIsNone(result['read_evidence'])

    def test_nested_policy_cannot_expand_parent_or_its_consumed_budget(self):
        for outer in (policy(mode='saved_only'), policy(budget=0), policy(account=8)):
            with self.subTest(outer=outer), self.policy_engine.execution_scope(outer):
                result = self.read(trusted=policy(budget=10))
                self.assertEqual(result['status'], 'blocked')
                self.assertEqual(result['request_count'], 0)
        with self.policy_engine.execution_scope(policy()) as parent:
            with self.policy_engine.external_read('yandex_direct', 'campaigns', account_id=7,
                                                  account_external_id='direct_live_example'):
                pass  # Simulated earlier request consumed the actual shared policy budget.
            result = self.read()
            self.assertEqual(result['reason'], 'external_request_budget')
            self.assertEqual(self.policy_engine.audit_snapshot(parent)['performed'], 1)
        self.assertEqual(self.calls, [])

    def test_parent_audit_counts_one_transport_and_attach_is_inert(self):
        fn = reader.attach(self.runtime)
        self.assertIs(reader.attach(self.runtime), fn)
        self.assertEqual((self.credentials_read, self.calls), (0, []))
        with self.policy_engine.execution_scope(policy(budget=5)) as parent:
            result = fn(self.con, self.d, policy(budget=5))
            self.assertEqual(result['status'], 'read')
            self.assertEqual(self.policy_engine.audit_snapshot(parent)['performed'], 1)
        with self.assertRaises(ValueError):
            reader.attach({'hub1_read_direct_campaign': lambda: None})

    def test_explicit_read_policy_is_required_independently_of_approval(self):
        for bad in ({}, {'mode': 'allow_api_reads'}, dict(policy(), external_writes_allowed=True)):
            with self.subTest(policy=bad):
                self.assertEqual(self.read(trusted=bad)['reason'], 'explicit_read_policy_required')
        self.assertEqual(self.calls, [])
        self.assertEqual(self.credentials_read, 0)

    def test_descriptor_mutations_and_forged_hash_fail_closed(self):
        for key, value in (('owner_id', True), ('object_id', '321789/other'), ('execution_enabled', True),
                           ('approval_audit_id', None), ('source', 'avito'), ('schema', 'felice.hub1.execution.intent.v1')):
            with self.subTest(key=key):
                d = deepcopy(self.d); d[key] = value
                self.assertEqual(self.read(d)['status'], 'blocked')
        d = deepcopy(self.d); d['object_id'] = '321790'
        self.assertEqual(self.read(d)['reason'], 'stored_project_changed')
        d = deepcopy(self.d); d['payload_hash'] = 'b' * 64
        self.assertEqual(self.read(d)['reason'], 'stored_project_changed')
        self.assertEqual(self.calls, [])

    def test_response_fixture_without_transport_trace_is_not_a_read(self):
        self.runtime['_http_json'] = lambda *args, **kwargs: response()
        result = self.read()
        self.assertEqual(result['reason'], 'existing_transport_not_observed')
        self.assertIsNone(result['read_evidence'])
        self.assertIsNone(result['provider_response'])
        self.assertEqual(result['request_count'], 0)

    def test_current_approval_must_match_actor_revision_hash_and_status(self):
        for change in ({'revision': 2}, {'status': 'rejected'}, {'job_id': 21}, {'payload_hash': 'b' * 64}):
            with self.subTest(change=change):
                self.update_event(**change)
                self.assertEqual(self.read()['reason'], 'approval_not_current')
        self.update_event()
        self.con.db.execute('UPDATE hub_agent_action_log SET actor_user_id=4')
        self.assertEqual(self.read()['reason'], 'approval_not_current')
        self.assertEqual((self.credentials_read, self.calls), (0, []))

    def test_revocation_during_http_discards_response_and_evidence(self):
        self.during_read = lambda: self.update_event(status='rejected', revision=2)
        result = self.read()
        self.assertEqual(result['reason'], 'approval_or_context_changed_during_read')
        self.assertEqual(result['request_count'], 1)
        self.assertIsNone(result['provider_response'])
        self.assertIsNone(result['read_evidence'])

    def test_newer_decision_during_read_supersedes_even_identical_approval(self):
        self.during_read = lambda: self.con.db.execute('UPDATE hub_agent_action_log SET id=31')
        self.assertEqual(self.read()['reason'], 'approval_or_context_changed_during_read')

    def test_changed_draft_during_http_is_not_current(self):
        def change():
            self.action['proposal']['strategy_review']['priorities'][0]['hub1_proposal']['object_id'] = '321790'
            self.con.db.execute('UPDATE hub_agent_strategy_memory SET action_json=?', (encoded(self.action),))
        self.during_read = change
        self.assertEqual(self.read()['reason'], 'approval_or_context_changed_during_read')

    def test_foreign_case_or_unowned_question_blocks_before_http(self):
        self.con.db.execute('UPDATE hub_agent_strategy_memory SET created_by=4')
        self.assertEqual(self.read()['reason'], 'case_unavailable')
        self.con.db.execute('UPDATE hub_agent_strategy_memory SET created_by=3')
        self.con.db.execute('UPDATE hub_agent_jobs SET created_by=4')
        self.assertEqual(self.read()['reason'], 'question_unavailable')
        self.assertEqual(self.calls, [])

    def test_fresh_autocommit_view_required_for_both_checks(self):
        self.con.autocommit = False
        self.assertEqual(self.read()['reason'], 'current_database_view_required')
        self.assertEqual(self.calls, [])
        self.con.autocommit = True
        self.during_read = lambda: setattr(self.con, 'autocommit', False)
        self.assertEqual(self.read()['reason'], 'approval_or_context_changed_during_read')

    def test_exact_connection_and_canonical_credential_reference(self):
        self.con.db.execute("UPDATE hub_source_connections SET credential_ref='hub_yandex/direct_account_8.json'")
        self.assertEqual(self.read()['reason'], 'account_connection_unavailable')
        self.assertEqual(self.credentials_read, 0)
        self.con.db.execute("UPDATE hub_source_connections SET credential_ref='hub_yandex/direct_account_7.json'")
        self.con.db.execute('UPDATE hub_accounts SET enabled=0')
        self.assertEqual(self.read()['reason'], 'account_connection_unavailable')
        self.con.db.execute('UPDATE hub_accounts SET enabled=1')
        self.con.db.execute('INSERT INTO hub_source_connections SELECT * FROM hub_source_connections')
        self.assertEqual(self.read()['reason'], 'account_connection_unavailable')
        self.assertEqual(self.calls, [])

    def test_disabled_source_account_or_connection_blocks_before_credentials(self):
        for table, field, value, reset in (
                ('hub_sources', 'enabled', 0, 1), ('hub_sources', 'status', 'paused', 'configured'),
                ('hub_accounts', 'status', 'archived', 'configured'),
                ('hub_source_connections', 'status', 'disconnected', 'connected')):
            with self.subTest(table=table, field=field):
                self.con.db.execute('UPDATE ' + table + ' SET ' + field + '=?', (value,))
                self.assertEqual(self.read()['reason'], 'account_connection_unavailable')
                self.con.db.execute('UPDATE ' + table + ' SET ' + field + '=?', (reset,))
        self.assertEqual((self.calls, self.credentials_read), ([], 0))

    def test_connection_disabled_during_read_discards_evidence(self):
        self.during_read = lambda: self.con.db.execute("UPDATE hub_source_connections SET status='disabled'")
        result = self.read()
        self.assertEqual((result['reason'], result['request_count']), ('approval_or_context_changed_during_read', 1))
        self.assertIsNone(result['read_evidence'])
        self.assertIsNone(result['provider_response'])

    def test_client_login_binds_credentials_to_settings_not_synthetic_external_id(self):
        self.con.db.execute('UPDATE hub_source_connections SET settings_json=?', (encoded({'client_login': 'agency-client'}),))
        self.assertEqual(self.read()['reason'], 'credential_binding_mismatch')
        self.credentials['client_login'] = 'agency-client'
        result = self.read()
        self.assertEqual(result['status'], 'read')
        self.assertEqual(self.calls[0]['headers']['Client-login'], 'agency-client')
        self.assertNotIn('agency-client', encoded(result))

    def test_provider_errors_wrong_ids_and_ambiguous_responses_are_not_evidence(self):
        bad = [({'error': {'error_string': 'FAKE_TEST_TOKEN_ONLY'}}, 'provider_response_error'),
               ({'result': {'Campaigns': []}}, 'provider_campaign_not_unique'),
               ({'result': {'Campaigns': response()['result']['Campaigns'] * 2}}, 'provider_campaign_not_unique')]
        wrong = response(); wrong['result']['Campaigns'][0]['Id'] = 1
        bad.append((wrong, 'provider_campaign_id_mismatch'))
        missing = response(); del missing['result']['Campaigns'][0]['NegativeKeywords']
        bad.append((missing, 'negative_keywords_field_missing'))
        limited = response(); limited['result']['LimitedBy'] = 1
        bad.append((limited, 'provider_campaign_not_unique'))
        dupe = response(); dupe['result']['Campaigns'][0]['NegativeKeywords']['Items'] = ['ОКНА', 'окна']
        bad.append((dupe, 'negative_keywords_invalid'))
        for payload, reason in bad:
            with self.subTest(reason=reason):
                self.reply = payload
                result = self.read()
                self.assertEqual(result['reason'], reason)
                self.assertEqual(result['request_count'], 1)
                self.assertIsNone(result['provider_response'])
                self.assertIsNone(result['read_evidence'])
                self.assert_no_authority(result)

    def test_empty_negatives_are_preserved_and_provider_extra_fields_removed(self):
        row = self.reply['result']['Campaigns'][0]
        row['NegativeKeywords'] = None
        row['Unexpected'] = 'FAKE_TEST_TOKEN_ONLY'
        self.reply['extra'] = 'FAKE_TEST_TOKEN_ONLY'
        result = self.read()
        self.assertEqual(result['status'], 'read')
        self.assertIsNone(result['provider_response']['result']['Campaigns'][0]['NegativeKeywords'])
        self.assert_no_authority(result)

    def test_long_valid_cyrillic_phrase_and_unicode_spacing_duplicates(self):
        phrase = ' '.join(['я' * 35] * 7)
        self.assertGreater(len(phrase.encode()), 200)
        self.reply['result']['Campaigns'][0]['NegativeKeywords']['Items'] = [phrase]
        self.assertEqual(self.read()['status'], 'read')
        self.reply['result']['Campaigns'][0]['NegativeKeywords']['Items'] = ['КУХНИ  УФА', 'кухни уфа']
        self.assertEqual(self.read()['reason'], 'negative_keywords_invalid')

    @unittest.skipUnless(shutil.which('php'), 'Cross-language contract runs in GitHub CI with PHP')
    def test_descriptor_generated_by_real_php_one_button_gate(self):
        case = {'id': 10, 'can_manage': True, 'scope': self.baseline['scope'],
                'baseline': self.baseline, 'action': self.action}
        input_value = {'case': case, 'proposal_id': self.d['proposal_id'], 'job_id': 20,
                       'approval': {'status': 'approved_for_preparation', 'actor_user_id': 3,
                                    'audit_id': 30, 'revision': 1}}
        php = ("require $argv[1]; $v=json_decode(stream_get_contents(STDIN),true,64,JSON_THROW_ON_ERROR); "
               "$p=felice_hub1_case_projects($v['case'])[$v['proposal_id']]; "
               "echo json_encode(FeliceHub1ProviderPreflight::approvedProjectRequest("
               "$v['case'],$p,$v['approval'],$v['job_id']),JSON_THROW_ON_ERROR);")
        file = ROOT / 'overlay/felice_hub/classes/hub_v100/provider_preflight.php'
        completed = subprocess.run(['php', '-n', '-r', php, str(file)], input=encoded(input_value),
                                   text=True, capture_output=True, timeout=15, check=True)
        result = json.loads(completed.stdout)
        self.assertEqual(result['state'], 'read_request_prepared')
        self.assertEqual(result['read_descriptor'], self.d)
        self.assertEqual(self.read(result['read_descriptor'])['status'], 'read')

    def test_transport_failure_is_counted_once_and_never_leaks_raw_error(self):
        self.network_error = RuntimeError('FAKE_TEST_TOKEN_ONLY external private error')
        result = self.read()
        self.assertEqual((result['status'], result['reason'], result['request_count']), ('unavailable', 'provider_unavailable', 1))
        self.assert_no_authority(result)
        self.assertIsNone(result['read_evidence'])


if __name__ == '__main__':
    unittest.main()
