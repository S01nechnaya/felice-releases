"""Real queue/client/SQL execution contract, with transport and CRM boundary fakes."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import time
import unittest
from unittest import mock

import test_direct_read_job as queued


ROOT = Path(__file__).resolve().parents[1]
# Production imports use these names; reuse the real reader already used by the
# read-job test harness rather than replace any security/transport behavior.
read_job = queued.live.load('hub1_direct_read_job', ROOT / 'overlay/felice_private/hub/app/hub1_direct_read_job.py')
execute = queued.live.load('hub1_test_direct_execute', ROOT / 'overlay/felice_private/hub/app/hub1_direct_execute_job.py')


def encoded(value):
    return queued.live.encoded(value)


class ExecuteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harness_type = type('ExecuteHarness', (queued.QueueTests,), {})
        cls.harness_type.setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def setUp(self):
        self.fx = self.harness_type('runTest');self.fx.setUp();self.addCleanup(self.fx.doCleanups)
        fx = self.fx;db = fx.con.db
        observation = fx.process()
        self.assertEqual(observation['status'], 'read')
        saved = fx.observations()[0]
        row = observation['provider_response']['result']['Campaigns'][0]
        current = row['NegativeKeywords']['Items']
        self.plan = {'schema': execute.PLAN_SCHEMA, 'descriptor': deepcopy(fx.d),
            'read_job_id': 21, 'read_request_audit_id': 40, 'read_result_audit_id': saved['id'],
            'observed_at': observation['read_evidence']['observed_at'],
            'response_sha256': observation['read_evidence']['response_sha256'],
            'current_terms': current, 'target_terms': current + [fx.d['single_added_phrase']],
            'campaign_type': row['Type']}
        self.plan['operation_sha256'] = execute.canonical_hash(self.plan)
        self.p = {'schema': execute.JOB_SCHEMA, 'execution_request_audit_id': 50, 'plan': deepcopy(self.plan)}
        self.j = {'id': 22, 'created_by': 3, 'job_type': execute.JOB_TYPE, 'payload_json': encoded(self.p)}
        now = datetime.now(timezone.utc)
        actor = deepcopy(fx.grant['actor_context']);actor['permissions']['marketing_manage_direct'] = True
        self.grant = {'schema': execute.REQUEST_SCHEMA, 'execute_job_id': 22, 'plan': deepcopy(self.plan),
            'actor_context': actor, 'explicit_execution_consent': True,
            'requested_at': now.isoformat(timespec='seconds'),
            'expires_at': (now + timedelta(seconds=300)).isoformat(timespec='seconds')}
        db.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(22,3,?,'running',?)", (execute.JOB_TYPE, self.j['payload_json']))
        db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) VALUES(50,3,'recorded',?,'hub1_direct_execute_request',?)", (encoded(self.grant), execute._scope(fx.d)))
        fx.calls.clear();fx.probes.clear();fx.credentials_read = 0;fx.locks = 0
        self.lock_available = True;self.releases = 0;self.http_count = 0
        self.campaign = deepcopy(self.plan['current_terms'])
        self.ack = {'result': {'UpdateResults': [{'Id': int(fx.d['object_id'])}]}}
        self.fail_update = False;self.apply_on_timeout = False;self.fail_readback = False
        self.on_read = None;self.on_update = None
        db.create_function('GET_LOCK', 2, lambda *args: int(self.lock_available))
        def unlock(*args):self.releases += 1;return 1
        db.create_function('RELEASE_LOCK', 1, unlock)
        def urlopen(request, timeout):
            body = json.loads(request.data);self.http_count += 1
            fx.calls.append({'url': request.full_url, 'body': deepcopy(body), 'timeout': timeout})
            self.assertFalse(db.in_transaction, 'Never hold a DB transaction across HTTP')
            if body['method'] == 'update':
                if self.on_update:self.on_update()
                if self.fail_update:
                    if self.apply_on_timeout:self.campaign = list(body['params']['Campaigns'][0]['NegativeKeywords']['Items'])
                    raise TimeoutError('TEST_SECRET_TOKEN never publish')
                row = self.ack.get('result', {}).get('UpdateResults', [{}])[0]
                if row.get('Id') == int(fx.d['object_id']) and not row.get('Errors'):
                    self.campaign = list(body['params']['Campaigns'][0]['NegativeKeywords']['Items'])
                raw = encoded(self.ack).encode()
            else:
                if self.on_read:self.on_read()
                if self.fail_readback and self.http_count > 1:
                    raise TimeoutError('TEST_SECRET_TOKEN readback error')
                raw = encoded({'result': {'Campaigns': [{'Id': int(fx.d['object_id']),
                    'Type': self.plan['campaign_type'], 'NegativeKeywords': {'Items': list(self.campaign)}}]}}).encode()
            class Reply:
                status = 200
                def __enter__(self):return self
                def __exit__(self, *unused):return False
                def read(self):return raw
            return Reply()
        fx.runtime['urllib'].request.urlopen = urlopen
        execute.attach(fx.runtime)

    def process(self):
        return self.fx.runtime['hub1_process_direct_execute_job'](self.fx.con, self.j)

    def state(self):
        return dict(self.fx.con.db.execute('SELECT * FROM hub_agent_jobs WHERE id=22').fetchone())

    def write_count(self):
        return sum(call['body']['method'] == 'update' for call in self.fx.calls)

    def update_grant(self, **fields):
        self.grant.update(fields)
        self.fx.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=50', (encoded(self.grant),))

    def test_exact_fresh_get_update_readback_is_verified(self):
        result = self.process()
        self.assertEqual(result['status'], 'applied', result)
        self.assertTrue(result['update_attempted']);self.assertTrue(result['update_acknowledged'])
        self.assertTrue(result['application_verified']);self.assertTrue(result['external_writes_performed'])
        self.assertEqual((result['read_requests'], result['write_requests'], self.releases), (2, 1, 1))
        self.assertEqual(result['current_terms'], self.plan['target_terms'])
        self.assertEqual([x['body']['method'] for x in self.fx.calls], ['get', 'update', 'get'])
        sent = self.fx.calls[1]['body']
        self.assertEqual(sent, {'method': 'update', 'params': {'Campaigns': [{'Id': int(self.fx.d['object_id']),
            'NegativeKeywords': {'Items': self.plan['target_terms']}}]}})
        saved = self.state();self.assertEqual(saved['status'], 'done')
        p = json.loads(saved['payload_json']);self.assertEqual(p['execution_result'], result)
        self.assertIn('execution_attempt_started_at', p)
        self.assertEqual(list(p['plan']), list(self.plan))
        self.assertNotIn('TEST_SECRET', saved['payload_json'])
        attempts = list(self.fx.con.db.execute("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_direct_write_attempt'"))
        self.assertEqual(len(attempts), 1)
        self.assertEqual(attempts[0]['scope_key'], execute._campaign(self.fx.d))
        self.assertFalse(result['business_effect_measured'])

    def test_existing_target_never_writes_or_claims_our_application(self):
        self.campaign = list(self.plan['target_terms']);result = self.process()
        self.assertEqual(result['status'], 'already_applied')
        self.assertEqual(self.write_count(), 0)
        self.assertFalse(result['application_verified']);self.assertFalse(result['external_writes_performed'])

    def test_changed_fresh_before_blocks_update(self):
        self.campaign.append('новое исключение');result = self.process()
        self.assertEqual((result['status'], result['reason']), ('stale', 'current_campaign_differs_from_confirmed'))
        self.assertEqual(self.write_count(), 0)

    def test_missing_final_consent_is_not_granted_by_proposal_or_read(self):
        self.fx.con.db.execute('DELETE FROM hub_agent_action_log WHERE id=50')
        result = self.process()
        self.assertEqual(result['reason'], 'execution_consent_not_current')
        self.assertEqual((self.fx.calls, self.fx.probes), ([], []))

    def test_expired_consent_and_narrow_actor_block_before_network(self):
        now = datetime.now(timezone.utc)
        self.update_grant(requested_at=(now-timedelta(seconds=301)).isoformat(timespec='seconds'),
            expires_at=(now-timedelta(seconds=1)).isoformat(timespec='seconds'))
        result = self.process();self.assertEqual(result['reason'], 'execution_consent_expired')
        self.assertEqual(self.fx.calls, [])

    def test_any_active_analysis_scope_blocks_exact_executor(self):
        for policy in (queued.live.policy(), queued.live.policy(mode='saved_only'), queued.live.policy(account=8)):
            with self.subTest(policy=policy), self.fx.policy_engine.execution_scope(policy):
                with self.assertRaisesRegex(execute.reader._Blocked, 'outer_read_only_policy'):
                    execute._ExactTransport(self.fx.runtime, self.fx.con, self.plan, self.fx.d)
        with self.fx.policy_engine.execution_scope(queued.live.policy()):
            result = self.process()
        self.assertEqual(result['reason'], 'outer_read_only_policy')
        self.assertEqual((self.fx.calls, self.fx.probes), ([], []))

    def test_explicit_actor_scope_and_manage_permission_are_required(self):
        actor = deepcopy(self.grant['actor_context']);actor['allowed_sources'] = []
        self.update_grant(actor_context=actor)
        result = self.process();self.assertEqual(result['reason'], 'execution_actor_outside_scope')
        self.assertEqual((self.fx.calls, self.fx.probes), ([], []))
        actor['permissions']['marketing_manage_direct'] = False
        with self.assertRaisesRegex(execute.reader._Blocked, 'execution_actor_unconfirmed'):
            execute._actor(actor, 3, self.fx.d)

    def test_current_actor_revocation_after_preget_blocks_write(self):
        self.on_read = lambda: setattr(self.fx, 'actor_allowed', False)
        result = self.process();self.assertEqual(result['reason'], 'read_actor_not_current')
        self.assertEqual(self.write_count(), 0)

    def test_approval_revocation_during_preget_blocks_write(self):
        def revoke():
            event = deepcopy(self.fx.event);event['status'] = 'rejected';event['revision'] = 2
            self.fx.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=30', (encoded(event),))
        self.on_read = revoke;result = self.process()
        self.assertEqual(result['reason'], 'approval_not_current');self.assertEqual(self.write_count(), 0)

    def test_new_read_request_during_preget_blocks_old_receipt(self):
        def change():self.fx.con.db.execute('UPDATE hub_agent_action_log SET id=45 WHERE id=40')
        self.on_read = change;result = self.process()
        self.assertEqual(result['reason'], 'execution_observation_not_current');self.assertEqual(self.write_count(), 0)

    def test_disabled_source_after_preget_blocks_update(self):
        self.on_read = lambda: self.fx.con.db.execute('UPDATE hub_sources SET enabled=0')
        result = self.process();self.assertEqual(result['reason'], 'account_connection_unavailable')
        self.assertEqual(self.write_count(), 0)

    def test_client_login_change_during_preget_cannot_switch_update_identity(self):
        def rebind():
            self.fx.con.db.execute('UPDATE hub_source_connections SET settings_json=?',
                (encoded({'client_login': 'different-client'}),))
            self.fx.runtime['_yandex_cred'] = lambda *args: {'token': 'TEST_SECRET', 'client_login': 'different-client'}
        self.on_read = rebind
        result = self.process()
        self.assertEqual(result['reason'], 'account_connection_changed', result)
        self.assertEqual(self.write_count(), 0)

    def test_campaign_lock_denial_has_no_transport(self):
        self.lock_available = False;result = self.process()
        self.assertEqual(result['reason'], 'campaign_execution_busy');self.assertEqual(self.fx.calls, [])

    def test_timeout_remains_unknown_even_if_readback_observes_target(self):
        self.fail_update = True;self.apply_on_timeout = True;result = self.process()
        self.assertEqual(result['status'], 'unknown');self.assertTrue(result['desired_state_observed'])
        self.assertIsNone(result['external_writes_performed']);self.assertFalse(result['application_verified'])
        self.assertEqual(self.write_count(), 1)
        with self.assertRaisesRegex(execute.reader._Blocked, 'campaign_execution_unresolved'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_timeout_before_state_does_not_prove_not_applied(self):
        self.fail_update = True;result = self.process()
        self.assertEqual(result['status'], 'unknown');self.assertFalse(result['desired_state_observed'])
        self.assertIsNone(result['external_writes_performed']);self.assertTrue(result['reconciliation_required'])

    def test_readback_failure_retains_positive_ack_and_ambiguous_application(self):
        self.fail_readback = True;result = self.process()
        self.assertEqual(result['status'], 'unknown');self.assertTrue(result['update_acknowledged'])
        self.assertTrue(result['external_writes_performed']);self.assertFalse(result['application_verified'])
        self.assertEqual(self.write_count(), 1)

    def test_source_disabled_by_update_blocks_readback_without_erasing_attempt(self):
        self.on_update = lambda: self.fx.con.db.execute('UPDATE hub_sources SET enabled=0')
        result = self.process();self.assertEqual(result['status'], 'unknown')
        self.assertTrue(result['update_attempted']);self.assertTrue(result['external_writes_performed'])
        self.assertEqual(self.write_count(), 1)

    def test_approval_revoked_during_update_cannot_erase_historical_result(self):
        def revoke():
            event = dict(self.fx.event, status='rejected', revision=2)
            self.fx.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=30', (encoded(event),))
        self.on_update = revoke
        result = self.process()
        self.assertEqual(result['status'], 'applied', result)
        self.assertTrue(result['external_writes_performed'])
        self.assertEqual(json.loads(self.state()['payload_json'])['execution_result'], result)

    def test_actor_revoked_during_readback_keeps_ack_and_unknown_verification(self):
        def revoke_on_readback():
            if self.http_count > 1:self.fx.actor_allowed = False
        self.on_read = revoke_on_readback
        result = self.process()
        self.assertEqual(result['status'], 'unknown', result)
        self.assertTrue(result['external_writes_performed'])
        self.assertFalse(result['application_verified'])
        self.assertEqual(self.write_count(), 1)

    def test_failure_after_durable_attempt_before_dispatch_retains_unknown_fence(self):
        original_commit = self.fx.con.commit
        def committed():
            original_commit()
            self.fx.runtime['YANDEX_DIRECT_API'] = 'https://invalid.example'
        self.fx.con.commit = committed
        result = self.process()
        self.assertEqual(result['status'], 'unknown', result)
        self.assertIsNone(result['external_writes_performed'])
        self.assertEqual(self.write_count(), 0)
        self.assertIn('execution_attempt_started_at', json.loads(self.state()['payload_json']))
        with self.assertRaisesRegex(execute.reader._Blocked, 'campaign_execution_unresolved'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_actor_revoked_while_attempt_lock_waited_blocks_dispatch_after_commit(self):
        original_commit = self.fx.con.commit
        def committed():
            original_commit()
            self.fx.actor_allowed = False
        self.fx.con.commit = committed
        result = self.process()
        self.assertEqual(result['status'], 'unknown', result)
        self.assertIsNone(result['external_writes_performed'])
        self.assertFalse(result['update_attempted'])
        self.assertEqual((result['read_requests'], result['write_requests'], self.write_count()), (1, 0, 0))
        self.assertIn('execution_attempt_started_at', json.loads(self.state()['payload_json']))
        with self.assertRaisesRegex(execute.reader._Blocked, 'campaign_execution_unresolved'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_strict_provider_rejection_is_failed_without_retry(self):
        self.ack = {'result': {'UpdateResults': [{'Errors': [{'Code': 4001, 'Message': 'TEST_SECRET'}]}]}}
        result = self.process();self.assertEqual(result['status'], 'failed')
        self.assertFalse(result['external_writes_performed']);self.assertEqual(result['error_codes'], [4001])
        self.assertEqual((result['read_requests'], self.write_count()), (1, 1))
        self.assertNotIn('TEST_SECRET', json.dumps(result))
        with self.assertRaisesRegex(execute.reader._Blocked, 'proposal_execution_attempt_exists'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_contradictory_ack_and_wrong_id_never_claim_success(self):
        for raw in ({'result': {'UpdateResults': [{'Id': int(self.fx.d['object_id']), 'Errors': [{'Code': 1}]}]}},
                    {'result': {'UpdateResults': [{'Id': 99}]}}, {'error': {'error_code': 54}},
                    {'result': {'UpdateResults': []}}, {'result': {'UpdateResults': [{'Id': 1}, {'Id': 2}]}}):
            self.assertEqual(execute._acknowledgement(raw, self.fx.d['object_id'])[0], 'unknown')

    def test_warning_codes_do_not_replace_required_readback(self):
        self.ack['result']['UpdateResults'][0]['Warnings'] = [{'Code': 91, 'Message': 'TEST_SECRET'}]
        result = self.process();self.assertEqual(result['status'], 'applied');self.assertEqual(result['warning_codes'], [91])
        self.assertEqual(result['read_requests'], 2)

    def test_persistence_failure_leaves_fence_and_durable_attempt(self):
        self.fx.fail_job_save = True;result = self.process()
        self.assertEqual(result['status'], 'unknown');self.assertEqual(self.write_count(), 1)
        saved = self.state();self.assertEqual(saved['status'], 'error')
        self.assertIn('execution_attempt_started_at', json.loads(saved['payload_json']))
        with self.assertRaisesRegex(execute.reader._Blocked, 'campaign_execution_unresolved'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_reset_completed_job_never_repeats_write(self):
        self.process();saved = self.state();self.j['payload_json'] = saved['payload_json']
        self.fx.con.db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=22")
        self.process();self.assertEqual(self.write_count(), 1)

    def test_prior_proposal_attempt_remains_consumed_after_later_other_project(self):
        self.assertEqual(self.process()['status'], 'applied')
        # A campaign-level "last attempt" can later refer to another project.
        # The original proposal still has its own durable consumed job history.
        self.fx.con.db.execute("DELETE FROM hub_agent_action_log WHERE action_type='hub1_direct_write_attempt'")
        with self.assertRaisesRegex(execute.reader._Blocked, 'proposal_execution_attempt_exists'):
            execute._proposal_attempt_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_exact_transport_cannot_be_used_as_generic_writer(self):
        transport = execute._ExactTransport(self.fx.runtime, self.fx.con, self.plan, self.fx.d)
        with self.assertRaisesRegex(execute.reader._Blocked, 'execution_write_not_armed'):
            transport.update_once()
        transport.armed = True;transport.reads = 1;transport.update['params']['Campaigns'][0]['DailyBudget'] = {'Amount': 100}
        with self.assertRaisesRegex(execute.reader._Blocked, 'execution_write_payload_changed'):
            transport.update_once()
        self.assertEqual(self.write_count(), 0)

    def _reconcile(self, *, dispatch=False):
        now = datetime.now(timezone.utc)
        payload = {'schema': execute.RECONCILE_JOB_SCHEMA, 'reconcile_request_audit_id': 70, 'execute_job_id': 22}
        job = {'id': 23, 'created_by': 3, 'job_type': execute.RECONCILE_TYPE, 'payload_json': encoded(payload)}
        grant = {'schema': execute.RECONCILE_REQUEST_SCHEMA, 'reconcile_job_id': 23, 'execute_job_id': 22,
            'execution_request_audit_id': 50, 'operation_sha256': self.plan['operation_sha256'],
            'actor_context': self.grant['actor_context'], 'explicit_read_consent': True,
            'requested_at': now.isoformat(timespec='seconds'), 'expires_at': (now+timedelta(seconds=300)).isoformat(timespec='seconds')}
        db = self.fx.con.db
        db.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(23,3,?,'running',?)", (execute.RECONCILE_TYPE, job['payload_json']))
        db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) VALUES(70,3,'recorded',?,'hub1_direct_reconcile_request','hub1_reconcile:22')", (encoded(grant),))
        if dispatch:
            db.execute("UPDATE hub_agent_jobs SET status='pending' WHERE id=23")
            self.assertEqual(self.fx.runtime['process_jobs'](self.fx.con), 1)
            row = db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=23').fetchone()
            return json.loads(row['payload_json'])['reconciliation_result']
        return self.fx.runtime['hub1_process_direct_reconcile_job'](self.fx.con, job)

    def test_reconciliation_observes_target_but_never_clears_unknown_fence(self):
        self.fail_update = True;self.apply_on_timeout = True;self.process()
        result = self._reconcile();self.assertEqual(result['status'], 'target_observed', result)
        self.assertFalse(result['application_attribution_confirmed']);self.assertFalse(result['execution_fence_cleared'])
        self.assertFalse(result['external_writes_performed']);self.assertEqual(self.write_count(), 1)
        with self.assertRaisesRegex(execute.reader._Blocked, 'campaign_execution_unresolved'):
            execute._campaign_fence(self.fx.runtime, self.fx.con, self.fx.d)

    def test_reconciliation_requires_the_original_durable_attempt(self):
        # Even an explicitly granted read-only follow-up is not an unknown
        # review receipt if its source job never began the write attempt.
        self.fx.calls.clear()
        result = self._reconcile()
        self.assertEqual(result['status'], 'blocked', result)
        self.assertEqual(self.fx.calls, [])
        self.assertIsNone(result['attempt_audit_id'])

    def test_reconciliation_rejects_mismatched_attempt_marker(self):
        self.fail_update = True;self.process()
        db = self.fx.con.db
        row = db.execute("SELECT id,payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_write_attempt'").fetchone()
        payload = json.loads(row['payload_json'])
        payload['operation_sha256'] = '0' * 64
        db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=?', (encoded(payload), row['id']))
        calls = len(self.fx.calls)
        result = self._reconcile()
        self.assertEqual(result['reason'], 'reconcile_attempt_invalid', result)
        self.assertEqual(len(self.fx.calls), calls)

    def test_reconciliation_rejects_a_proven_application(self):
        self.assertEqual(self.process()['status'], 'applied')
        calls = len(self.fx.calls)
        result = self._reconcile()
        self.assertEqual(result['reason'], 'reconcile_attempt_not_unknown', result)
        self.assertEqual(len(self.fx.calls), calls)

    def test_reconciliation_preserves_crash_attempt_without_result(self):
        self.fail_update = True;self.process()
        db = self.fx.con.db
        payload = json.loads(self.state()['payload_json'])
        del payload['execution_result']
        db.execute("UPDATE hub_agent_jobs SET status='error',payload_json=? WHERE id=22", (encoded(payload),))
        db.execute("DELETE FROM hub_agent_action_log WHERE action_type='hub1_direct_execute_result'")
        result = self._reconcile()
        self.assertEqual(result['status'], 'state_observed', result)
        self.assertEqual(result['attempt_started_at'], payload['execution_attempt_started_at'])
        self.assertEqual(result['observed_campaign_type'], self.plan['campaign_type'])
        self.assertFalse(result['application_attribution_confirmed'])
        self.assertFalse(result['execution_fence_cleared'])
        self.assertEqual(self.write_count(), 1)

    def test_reconciliation_after_revocation_checks_scope_but_not_old_approval(self):
        self.fail_update = True;self.process()
        event = deepcopy(self.fx.event);event['status'] = 'rejected'
        self.fx.con.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=30', (encoded(event),))
        result = self._reconcile();self.assertEqual(result['status'], 'state_observed', result)
        self.assertEqual(self.write_count(), 1)

    def test_reconciliation_honors_narrower_actor_scope(self):
        self.fail_update = True;self.process()
        self.grant['actor_context']['allowed_accounts'] = {execute.reader.SOURCE: []}
        result = self._reconcile();self.assertEqual(result['reason'], 'execution_actor_outside_scope')
        self.assertEqual(self.write_count(), 1)

    def test_actual_worker_dispatches_execution_and_reconciliation_without_question(self):
        self.fx.con.db.execute("UPDATE hub_agent_jobs SET status='pending' WHERE id=22")
        runtime = self.fx.runtime
        runtime.update(time=time, i=lambda value: int(value or 0))
        forbidden = mock.Mock(side_effect=AssertionError('Execution jobs must not be interpreted as questions'))
        runtime['interpret_question'] = forbidden
        runtime['_diag_safe_text'] = lambda *args: 'unexpected_dispatch_failure'
        runtime['_diag_error_code'] = lambda *args: 'unexpected_dispatch_failure'
        runtime['set_state'] = forbidden
        exec(self.fx.dispatch_code, runtime)
        self.fail_update = True;self.apply_on_timeout = True
        self.assertEqual(runtime['process_jobs'](self.fx.con), 1)
        self.assertEqual(json.loads(self.state()['payload_json'])['execution_result']['status'], 'unknown')
        self.assertEqual(self._reconcile(dispatch=True)['status'], 'target_observed')
        self.assertEqual(runtime['process_jobs'](self.fx.con), 0)
        self.assertEqual(self.write_count(), 1)
        forbidden.assert_not_called()


if __name__ == '__main__':
    unittest.main()
