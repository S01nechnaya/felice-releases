"""Real PHP final consent → Python queue/client → PHP projection, with fake IO."""
import json
from datetime import datetime, timedelta
import os
from pathlib import Path
import shutil
import subprocess
import unittest

import test_direct_execute_job as executed


_run = subprocess.run  # The worker's current-actor CLI is replaced at its boundary.


class DirectExecuteLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.php = shutil.which('php')
        if not cls.php:
            raise unittest.SkipTest('PHP CLI unavailable; CI runs the full execution contract')
        cls.harness_type = type('ExecutionLifecycleHarness', (executed.ExecuteTests,), {})
        cls.harness_type.setUpClass()
        queued_harness = cls.harness_type.harness_type
        cls.candidate = os.environ.get('HUB1_CANDIDATE_DIR') or str(Path(queued_harness.temp.name) / 'candidate')

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def php_fixture(self, mode, value=None):
        path = Path(__file__).with_name('test_hub1_php_direct_execution.php')
        result = _run([self.php, '-n', str(path), mode],
            input='' if value is None else json.dumps(value, ensure_ascii=False),
            capture_output=True, text=True, timeout=15,
            env=dict(os.environ, HUB1_CANDIDATE_DIR=self.candidate))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def load_tables(self, data):
        db = self.h.fx.con.db
        self.case = data['case']
        for table in ('hub_agent_strategy_memory', 'hub_agent_jobs', 'hub_agent_action_log'):
            db.execute('DELETE FROM ' + table)
        row = data['case']
        db.execute('INSERT INTO hub_agent_strategy_memory VALUES(?,?,?,?,?)',
            tuple(row[k] for k in ('id', 'created_by', 'memory_type', 'baseline_json', 'action_json')))
        for row in data['jobs']:
            db.execute('INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(?,?,?,?,?)',
                tuple(row[k] for k in ('id', 'created_by', 'job_type', 'status', 'payload_json')))
        for row in data['logs']:
            db.execute('INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key,result_json) VALUES(?,?,?,?,?,?,?)',
                tuple(row.get(k) for k in ('id', 'actor_user_id', 'status', 'payload_json', 'action_type', 'scope_key', 'result_json')))

    def snapshot(self):
        db = self.h.fx.con.db
        return {'case': dict(self.case, **dict(db.execute('SELECT * FROM hub_agent_strategy_memory').fetchone())),
            'jobs': [dict(row) for row in db.execute('SELECT * FROM hub_agent_jobs ORDER BY id')],
            'logs': [dict(row) for row in db.execute('SELECT * FROM hub_agent_action_log ORDER BY id')]}

    def setUp(self):
        data = self.php_fixture('--export-fixture')
        self.h = self.harness_type('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.load_tables(data)
        db = self.h.fx.con.db
        db.execute("UPDATE hub_accounts SET external_id='direct7' WHERE id=7")
        db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=79 AND status='pending'")
        self.h.j = dict(db.execute('SELECT * FROM hub_agent_jobs WHERE id=79').fetchone())
        self.h.p = json.loads(self.h.j['payload_json'])
        self.h.plan = self.h.p['plan'];self.h.fx.d = self.h.plan['descriptor']
        self.h.campaign = list(self.h.plan['current_terms'])
        self.h.ack = {'result': {'UpdateResults': [{'Id': int(self.h.fx.d['object_id'])}]}}

    def test_real_final_consent_and_ack_readback_project_as_applied(self):
        result = self.h.process()
        self.assertEqual(result['status'], 'applied', result)
        self.assertTrue(result['application_verified'])
        self.assertEqual(self.h.write_count(), 1)
        data = self.snapshot();state = self.php_fixture('--project-fixture', data)
        self.assertEqual(state['state'], 'applied', state)
        self.assertTrue(state['external_writes_performed'])
        self.assertFalse(state['can_confirm'])
        self.assertEqual(self.php_fixture('--project-fixture', data), state)
        self.assertEqual(len(self.h.fx.calls), 3)

    def test_unknown_real_reconciliation_observes_without_unlocking_or_repeating(self):
        self.h.fail_update = True;self.h.apply_on_timeout = True
        result = self.h.process()
        self.assertEqual(result['status'], 'unknown', result)
        self.assertIsNone(result['external_writes_performed'])
        state = self.php_fixture('--project-fixture', self.snapshot())
        self.assertEqual(state['state'], 'unknown', state)
        self.assertTrue(state['can_reconcile']);self.assertFalse(state['can_confirm'])
        data = self.php_fixture('--enqueue-reconcile', self.snapshot())
        self.load_tables(data)
        db = self.h.fx.con.db
        row = dict(db.execute("SELECT * FROM hub_agent_jobs WHERE job_type='hub1_direct_reconcile'").fetchone())
        db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=? AND status='pending'", (row['id'],))
        result = self.h.fx.runtime['hub1_process_direct_reconcile_job'](self.h.fx.con, row)
        self.assertEqual(result['status'], 'target_observed', result)
        attempt = db.execute("SELECT id,payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_write_attempt'").fetchone()
        self.assertEqual(result['attempt_audit_id'], attempt['id'])
        self.assertEqual(result['attempt_started_at'], json.loads(attempt['payload_json'])['attempt_started_at'])
        self.assertEqual(result['observed_campaign_type'], self.h.plan['campaign_type'])
        state = self.php_fixture('--project-fixture', self.snapshot())
        self.assertEqual(state['state'], 'unknown', state)
        self.assertEqual(state['reconciliation']['state'], 'target_observed')
        self.assertIsNone(state['external_writes_performed'])
        self.assertFalse(state['can_confirm']);self.assertFalse(result['application_attribution_confirmed'])
        self.assertFalse(result['execution_fence_cleared'])
        self.assertEqual((self.h.write_count(), len(self.h.fx.calls)), (1, 4))
        self.assertTrue(state['unknown_review']['can_review'])
        data = self.php_fixture('--review-unknown', self.snapshot())
        self.load_tables(data)
        state = self.php_fixture('--project-fixture', self.snapshot())
        self.assertEqual(state['state'], 'unknown')
        self.assertEqual(state['unknown_review']['state'], 'reviewed')
        self.assertFalse(state['can_confirm'])
        self.assertFalse(state['can_reconcile'])
        self.assertIsNone(state['external_writes_performed'])
        review = db.execute("SELECT id,payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_unknown_review'").fetchone()
        self.assertFalse(json.loads(review['payload_json'])['application_attribution_confirmed'])
        again = self.php_fixture('--review-unknown', self.snapshot())
        self.assertEqual(again['logs'], self.snapshot()['logs'])
        # The old project is never rearmed. A later separate project needs a
        # new provider read after the review; an older queued plan is blocked.
        e = executed.execute
        prior = dict(self.h.fx.d)
        new = dict(prior, case_id=89, proposal_id='hp1_aaaaaaaaaaaaaaaaaaaa')
        reviewed = json.loads(review['payload_json'])['reviewed_at']
        fresh = dict(self.h.plan, read_request_audit_id=review['id']+1,
                     read_result_audit_id=review['id']+2, observed_at=reviewed)
        earlier = (datetime.fromisoformat(reviewed.replace('Z', '+00:00')) - timedelta(seconds=1)).isoformat()
        with self.assertRaisesRegex(e.reader._Blocked, 'campaign_execution_unresolved'):
            e._campaign_fence(self.h.fx.runtime, self.h.fx.con, prior, fresh)
        with self.assertRaisesRegex(e.reader._Blocked, 'campaign_execution_unresolved'):
            e._campaign_fence(self.h.fx.runtime, self.h.fx.con, new, self.h.plan)
        with self.assertRaisesRegex(e.reader._Blocked, 'campaign_execution_unresolved'):
            e._campaign_fence(self.h.fx.runtime, self.h.fx.con, new,
                              dict(fresh, read_request_audit_id=review['id']))
        with self.assertRaisesRegex(e.reader._Blocked, 'campaign_execution_unresolved'):
            e._campaign_fence(self.h.fx.runtime, self.h.fx.con, new,
                              dict(fresh, observed_at=earlier))
        e._campaign_fence(self.h.fx.runtime, self.h.fx.con, new, fresh)
        with self.assertRaisesRegex(e.reader._Blocked, 'campaign_execution_unresolved'):
            e._campaign_fence(self.h.fx.runtime, self.h.fx.con, dict(new, account_external_id='wrong'), fresh)
        self.assertEqual((self.h.write_count(), len(self.h.fx.calls)), (1, 4))


if __name__ == '__main__':
    unittest.main()
