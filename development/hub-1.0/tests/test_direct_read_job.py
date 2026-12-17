"""Explicit queue dispatch with real policy/HTTP reader and isolated database.

Transport and the fixed CRM CLI process are replaced at their IO boundaries;
the actual published worker process_jobs, SQL, policy, reader and journal
completion execute. No test contacts CRM, advertising APIs or real credentials.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import types
import unittest
from unittest import mock

import test_direct_live_reader as live


ROOT = Path(__file__).resolve().parents[1]
reader = live.load('hub1_direct_live_reader', ROOT / 'overlay/felice_private/hub/app/hub1_direct_live_reader.py')
jobs = live.load('hub1_test_direct_read_job', ROOT / 'overlay/felice_private/hub/app/hub1_direct_read_job.py')


class QueueTests(unittest.TestCase):
    tearDownClass = classmethod(live.AdapterTests.tearDownClass.__func__)

    @classmethod
    def setUpClass(cls):
        live.AdapterTests.setUpClass.__func__(cls)
        candidate = Path(os.environ['HUB1_CANDIDATE_DIR']) if os.environ.get('HUB1_CANDIDATE_DIR') else Path(cls.temp.name) / 'candidate'
        tree = ast.parse((candidate / 'felice_private/hub/app/unified_agent.py').read_text(encoding='utf-8'))
        dispatch = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'process_jobs']
        assert len(dispatch) == 1, 'Published queue dispatcher missing'
        cls.dispatch_code = compile(ast.Module(body=dispatch, type_ignores=[]), '<actual-staged-process-jobs>', 'exec')

    def setUp(self):
        live.AdapterTests.setUp(self)
        self.addCleanup(self.con.db.close)
        self.con.db.create_function('NOW', 0, lambda: '2026-12-11 12:00:00')
        self.con.db.executescript('''
          ALTER TABLE hub_agent_jobs ADD COLUMN result_text TEXT;
          ALTER TABLE hub_agent_jobs ADD COLUMN error_text TEXT;
          ALTER TABLE hub_agent_jobs ADD COLUMN started_at TEXT;
          ALTER TABLE hub_agent_jobs ADD COLUMN finished_at TEXT;
          ALTER TABLE hub_agent_action_log RENAME TO old_log;
          CREATE TABLE hub_agent_action_log(id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id INTEGER,status TEXT,payload_json TEXT,action_type TEXT,scope_key TEXT,
            domain TEXT,autonomy_level INTEGER,reason_text TEXT,evidence_json TEXT,
            result_json TEXT,executed_at TEXT);
          INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key)
            SELECT id,actor_user_id,status,payload_json,action_type,scope_key FROM old_log;
          DROP TABLE old_log;
        ''')
        self.con.begin = lambda: self.con.db.execute('BEGIN')
        self.con.commit = lambda: self.con.db.commit()
        self.con.rollback = lambda: self.con.db.rollback()
        now = datetime.now(timezone.utc)
        self.p = {'schema': jobs.JOB_SCHEMA, 'read_request_audit_id': 40, 'descriptor': deepcopy(self.d)}
        self.j = {'id': 21, 'created_by': 3, 'job_type': jobs.JOB_TYPE, 'payload_json': live.encoded(self.p)}
        self.grant = {'schema': jobs.REQUEST_SCHEMA, 'read_job_id': 21, 'descriptor': deepcopy(self.d),
            'execution_policy': dict(live.policy(), job_id=21), 'explicit_read_consent': True,
            'requested_at': now.isoformat(timespec='seconds'),
            'expires_at': (now + timedelta(seconds=900)).isoformat(timespec='seconds'),
            'actor_context': {'user_id': 3, 'is_admin': True, 'group_id': 0,
                'permissions': {'layer_agent': True, 'agent_manual_request': True, 'layer_direct': True}}}
        self.con.db.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(21,3,?,'running',?)",
                            (jobs.JOB_TYPE, self.j['payload_json']))
        self.con.db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) "
                            "VALUES(40,3,'recorded',?,'hub1_provider_read_request',?)",
                            (live.encoded(self.grant), jobs._scope(self.d)))
        self.writes = []
        self.locks = 0
        self.before_publication = None
        self.fail_job_save = False

        def many(con, sql, args=()):
            self.selects.append((sql, args))
            self.assertTrue(sql.startswith('SELECT '), sql)
            if 'FOR UPDATE' in sql:
                self.locks += 1
                if self.locks == 2 and self.before_publication:
                    self.before_publication()
            return [dict(row) for row in con.db.execute(sql.replace('%s', '?').replace(' FOR UPDATE', ''), args).fetchall()]

        def execute(con, sql, args=()):
            self.writes.append((sql, args))
            self.assertTrue(sql.startswith(('UPDATE hub_agent_jobs ', 'INSERT INTO hub_agent_action_log ')), sql)
            if self.fail_job_save and "SET status='done'" in sql:
                raise RuntimeError('FAKE_TEST_TOKEN_ONLY must not escape')
            return con.db.execute(sql.replace('%s', '?'), args).rowcount

        self.runtime.update(one=lambda con, sql, args=(): next(iter(many(con, sql, args)), None),
                            many=many, exec1=execute)
        reader.attach(self.runtime)
        jobs.attach(self.runtime)
        self.paths = tempfile.TemporaryDirectory(prefix='hub1-read-job-probe-')
        self.addCleanup(self.paths.cleanup)
        base = Path(self.paths.name)
        plugin = base / 'plugin'
        runner = plugin / 'modules/agent/cli_read_actor.php'
        runner.parent.mkdir(parents=True)
        runner.write_text('<?php // never executed by these tests', encoding='utf-8')
        binary = base / 'php'
        binary.write_text('test-only', encoding='utf-8')
        self.runtime['ROOT'] = base / 'felice_private'
        self.env = mock.patch.dict(os.environ, {'FELICE_HUB_PLUGIN_ROOT': str(plugin), 'FELICE_PHP_CLI': str(binary)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.probes = []
        self.actor_allowed = True

        def cli(command, **kwargs):
            self.probes.append((command, kwargs))
            allowed = self.actor_allowed
            return types.SimpleNamespace(returncode=0 if allowed else 2, stdout=live.encoded({
                'schema': 'felice.hub1.read_actor.v1', 'user_id': 3, 'allowed': allowed,
                'reason': 'current_admin_confirmed' if allowed else 'actor_not_active_admin'}).encode())

        self.cli = mock.patch.object(jobs.subprocess, 'run', side_effect=cli)
        self.cli.start()
        self.addCleanup(self.cli.stop)

    def grant_update(self, **changes):
        self.grant.update(changes)
        self.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=40', (live.encoded(self.grant),))

    def process(self):
        return self.runtime['hub1_process_direct_read_job'](self.con, self.j)

    def state(self):
        return dict(self.con.db.execute('SELECT * FROM hub_agent_jobs WHERE id=21').fetchone())

    def observations(self):
        return [dict(row) for row in self.con.db.execute("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_provider_read_result'")]

    def test_explicit_one_request_is_stored_atomically_as_observation(self):
        result = self.process()
        self.assertEqual((result['status'], result['request_count']), ('read', 1))
        self.assertEqual((len(self.calls), len(self.probes), self.locks), (1, 2, 2))
        saved = self.state()
        self.assertEqual(saved['status'], 'done')
        self.assertEqual(json.loads(saved['payload_json'])['provider_read_result'], result)
        self.assertEqual(list(json.loads(saved['payload_json'])['descriptor']), list(self.p['descriptor']))
        self.assertIn('read_attempt_started_at', json.loads(saved['payload_json']))
        events = self.observations()
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]['status'], events[0]['executed_at']), ('recorded', None))
        self.assertEqual(events[0]['scope_key'], 'hub1_read_result:21')
        self.assertEqual(json.loads(events[0]['result_json']), result)
        self.assertEqual(json.loads(events[0]['payload_json']), {'schema': jobs.RESULT_SCHEMA,
            'read_job_id': 21, 'read_request_audit_id': 40, 'descriptor_sha256': reader._digest(reader._descriptor(self.d))})
        for command, options in self.probes:
            self.assertEqual(command[-2:], ['--user-id', '3'])
            self.assertTrue(command[-3].endswith('/modules/agent/cli_read_actor.php'))
            self.assertFalse(options.get('shell', False))
            self.assertEqual(options['timeout'], 10)
        self.assertNotIn('FAKE_TEST_TOKEN_ONLY', saved['payload_json'])
        self.assertNotIn('can_execute', result)
        self.assertIsNone(self.policy_engine.current_policy())

    def test_approval_is_not_a_read_consent(self):
        self.con.db.execute('DELETE FROM hub_agent_action_log WHERE id=40')
        result = self.process()
        self.assertEqual(result['reason'], 'read_consent_not_current')
        self.assertEqual((self.calls, self.probes, self.credentials_read), ([], [], 0))

    def test_stale_foreign_missing_and_expired_consent_block_before_cli(self):
        for changes in ({'explicit_read_consent': False}, {'read_job_id': 22},
                        {'expires_at': (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec='seconds')},
                        {'expires_at': (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(timespec='seconds')},
                        {'requested_at': (datetime.now(timezone.utc) + timedelta(seconds=1)).isoformat(timespec='seconds')}):
            with self.subTest(changes=changes):
                original = deepcopy(self.grant)
                self.grant_update(**changes)
                with self.assertRaises(reader._Blocked):
                    jobs._consent(self.runtime, self.con, self.j, self.p, self.d)
                self.grant = original
                self.grant_update()
        self.grant_update(expires_at=(datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec='seconds'))
        self.assertEqual(self.process()['status'], 'blocked')
        self.assertEqual((self.calls, self.probes, self.credentials_read), ([], [], 0))

    def test_consent_actor_and_policy_cannot_be_widened(self):
        mutations = [dict(live.policy(), job_id=21, max_external_requests=2),
                     dict(live.policy(), job_id=20), dict(live.policy(account=8), job_id=21),
                     dict(live.policy(), job_id=21, external_writes_allowed=True)]
        for policy in mutations:
            with self.subTest(policy=policy):
                self.grant_update(execution_policy=policy)
                with self.assertRaisesRegex(reader._Blocked, 'read_policy_not_exact'):
                    jobs._consent(self.runtime, self.con, self.j, self.p, self.d)
        self.grant_update(execution_policy=dict(live.policy(), job_id=21))
        actor = deepcopy(self.grant['actor_context'])
        for field, value in (('user_id', 4), ('is_admin', False), ('group_id', 1), ('allowed_sources', []),
                             ('allowed_accounts', {'yandex_direct': []})):
            self.grant_update(actor_context=dict(actor, **{field: value}))
            with self.assertRaises(reader._Blocked):
                jobs._consent(self.runtime, self.con, self.j, self.p, self.d)
        self.assertEqual((self.calls, self.probes), ([], []))

    def test_nested_saved_only_zero_budget_and_other_account_precede_cli(self):
        for outer in (live.policy(mode='saved_only'), live.policy(budget=0), live.policy(account=8)):
            with self.subTest(outer=outer):
                # Call the same real pre-IO boundary as dispatcher; each policy
                # case is independent of terminal job persistence.
                with self.policy_engine.execution_scope(outer), self.assertRaises(self.policy_engine.ExecutionPolicyError):
                    with self.policy_engine.execution_scope(self.grant['execution_policy']):
                        self.policy_engine.check_external_read('yandex_direct', 'campaigns', account_id=7,
                                                               account_external_id='direct_live_example')
        with self.policy_engine.execution_scope(live.policy(mode='saved_only')):
            result = self.process()
        self.assertEqual(result['reason'], 'saved_only')
        self.assertEqual((self.calls, self.probes, self.credentials_read), ([], [], 0))

    def test_current_crm_admin_required_before_transport(self):
        self.actor_allowed = False
        result = self.process()
        self.assertEqual(result['reason'], 'read_actor_not_current')
        self.assertEqual((len(self.probes), len(self.calls), self.credentials_read), (1, 0, 0))

    def test_current_crm_admin_revocation_discards_http_result(self):
        self.during_read = lambda: setattr(self, 'actor_allowed', False)
        result = self.process()
        self.assertEqual((result['reason'], result['request_count']), ('read_actor_not_current', 1))
        self.assertIsNone(result['provider_response'])
        self.assertIsNone(result['read_evidence'])

    def test_bad_cli_output_timeout_and_missing_runner_are_not_authority(self):
        for returned in (b'FAKE_TEST_TOKEN_ONLY', b'{}', b'x' * 4097,
                         live.encoded({'schema': 'felice.hub1.read_actor.v1', 'user_id': 4, 'allowed': True}).encode()):
            with self.subTest(returned=returned[:40]), mock.patch.object(jobs.subprocess, 'run', return_value=types.SimpleNamespace(returncode=0, stdout=returned)):
                with self.assertRaisesRegex(reader._Blocked, 'read_actor_not_current'):
                    jobs._probe_actor(self.runtime, 3)
        with mock.patch.object(jobs.subprocess, 'run', side_effect=subprocess.TimeoutExpired(['test'], 10)):
            with self.assertRaises(reader._Blocked):
                jobs._probe_actor(self.runtime, 3)
        with mock.patch.dict(os.environ, {'FELICE_HUB_PLUGIN_ROOT': str(Path(self.paths.name) / 'missing')}):
            with self.assertRaisesRegex(reader._Blocked, 'read_actor_probe_unavailable'):
                jobs._probe_actor(self.runtime, 3)
        self.assertEqual(self.calls, [])

    def test_decision_revoked_between_reader_and_publication_discards_evidence(self):
        def revoke():
            event = dict(self.event, status='rejected', revision=2)
            self.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=30', (live.encoded(event),))
        self.before_publication = revoke
        result = self.process()
        self.assertEqual(result['reason'], 'approval_not_current')
        self.assertIsNone(result['read_evidence'])
        self.assertIsNone(json.loads(self.observations()[0]['result_json'])['provider_response'])

    def test_source_disabled_at_publication_discards_successful_read(self):
        self.before_publication = lambda: self.con.db.execute('UPDATE hub_sources SET enabled=0')
        result = self.process()
        self.assertEqual((result['reason'], result['request_count']), ('account_connection_unavailable', 1))
        self.assertIsNone(result['read_evidence'])
        self.assertIsNone(result['provider_response'])

    def test_new_request_during_transport_discards_prior_result(self):
        def replace():
            self.con.db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) "
                                "VALUES(41,3,'recorded',?,'hub1_provider_read_request',?)",
                                (live.encoded(dict(self.grant, read_job_id=22)), jobs._scope(self.d)))
        self.during_read = replace
        result = self.process()
        self.assertEqual((result['reason'], result['request_count']), ('read_consent_not_current', 1))
        self.assertIsNone(result['provider_response'])

    def test_late_old_result_has_separate_scope_from_new_completed_request(self):
        def finish_newer():
            self.con.db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) "
                                "VALUES(41,3,'recorded',?,'hub1_provider_read_request',?)",
                                (live.encoded(dict(self.grant, read_job_id=22)), jobs._scope(self.d)))
            self.con.db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key,result_json) "
                                "VALUES(42,3,'recorded',?,'hub1_provider_read_result','hub1_read_result:22',?)",
                                (live.encoded({'schema': jobs.RESULT_SCHEMA, 'read_job_id': 22,
                                    'read_request_audit_id': 41, 'descriptor_sha256': reader._digest(self.d)}),
                                 live.encoded({'fixture': 'newer completed observation'})))
        self.during_read = finish_newer
        self.assertEqual(self.process()['reason'], 'read_consent_not_current')
        rows = self.observations()
        self.assertEqual([row['scope_key'] for row in rows], ['hub1_read_result:22', 'hub1_read_result:21'])
        current = self.runtime['one'](self.con,
            "SELECT id,result_json FROM hub_agent_action_log WHERE action_type='hub1_provider_read_result' "
            "AND scope_key=%s ORDER BY id DESC LIMIT 1", ('hub1_read_result:22',))
        self.assertEqual(current['id'], 42)
        self.assertEqual(json.loads(current['result_json']), {'fixture': 'newer completed observation'})

    def test_commit_path_rolls_back_observation_when_job_update_fails(self):
        self.fail_job_save = True
        result = self.process()
        self.assertEqual(result['reason'], 'read_job_unavailable')
        self.assertEqual(self.observations(), [])
        self.assertEqual(self.state()['status'], 'error')
        self.assertIn('read_attempt_started_at', json.loads(self.state()['payload_json']))
        self.assertNotIn('FAKE_TEST_TOKEN_ONLY', self.state()['error_text'])

    def test_consumed_job_manual_reset_cannot_repeat_transport(self):
        self.process()
        current = self.state()
        self.con.db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=21")
        self.j['payload_json'] = current['payload_json']
        self.assertEqual(self.process()['reason'], 'read_job_unavailable')
        self.assertEqual((len(self.calls), len(self.probes), len(self.observations())), (1, 2, 1))

    def test_crash_after_attempt_marker_does_not_make_retryable_queue_item(self):
        self.runtime['hub1_read_direct_campaign'] = lambda *args: (_ for _ in ()).throw(RuntimeError('simulated stop'))
        self.process()
        attempted = self.state()
        self.assertEqual(attempted['status'], 'error')
        self.assertIn('read_attempt_started_at', json.loads(attempted['payload_json']))
        self.con.db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=21")
        self.j['payload_json'] = attempted['payload_json']
        self.assertEqual(self.process()['reason'], 'read_job_unavailable')
        self.assertEqual((len(self.calls), len(self.probes)), (0, 1))

    def test_adapter_error_is_observation_failure_not_advertising_execution(self):
        self.reply = {'error': {'error_code': 54, 'error_string': 'FAKE_TEST_TOKEN_ONLY'}}
        result = self.process()
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['reason'], 'provider_response_error')
        self.assertEqual(self.observations()[0]['executed_at'], None)
        self.assertNotIn('FAKE_TEST_TOKEN_ONLY', self.state()['payload_json'])

    def test_registered_hook_is_inert_and_cannot_replace_other_handler(self):
        hook = self.runtime['hub1_process_direct_read_job']
        self.assertIs(jobs.attach(self.runtime), hook)
        with self.assertRaises(ValueError):
            jobs.attach({'hub1_process_direct_read_job': lambda *args: None})
        self.assertEqual((self.calls, self.probes, self.writes), ([], [], []))

    def test_actual_worker_claims_read_job_without_question_interpretation(self):
        self.con.db.execute("UPDATE hub_agent_jobs SET status='pending' WHERE id=21")
        self.runtime.update(time=time, i=lambda value: int(value or 0))
        forbidden = mock.Mock(side_effect=AssertionError('Read job must not be interpreted as a question'))
        self.runtime['interpret_question'] = forbidden
        self.runtime['_diag_safe_text'] = lambda *args: 'unexpected_dispatch_failure'
        self.runtime['_diag_error_code'] = lambda *args: 'unexpected_dispatch_failure'
        self.runtime['set_state'] = forbidden
        exec(self.dispatch_code, self.runtime)
        self.assertEqual(self.runtime['process_jobs'](self.con), 1)
        self.assertEqual(self.state()['status'], 'done')
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.runtime['process_jobs'](self.con), 0)
        self.assertEqual(len(self.calls), 1)
        forbidden.assert_not_called()


if __name__ == '__main__':
    unittest.main()
