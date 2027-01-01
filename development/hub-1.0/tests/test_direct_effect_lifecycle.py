"""PHP request → real saved assessment → PHP review → scoped Python recall."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from zoneinfo import ZoneInfo

import test_direct_effect_job as evaluated

_run = subprocess.run


class DirectEffectLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.php = shutil.which('php')
        if not cls.php:
            raise unittest.SkipTest('PHP CLI unavailable; CI runs the full effect/experience lifecycle')
        cls.harness_type = type('EffectLifecycleHarness', (evaluated.EffectTests,), {})
        cls.harness_type.setUpClass()
        base = cls.harness_type
        while hasattr(base, 'harness_type'):
            base = base.harness_type
        cls.candidate = Path(os.environ.get('HUB1_CANDIDATE_DIR') or str(Path(base.temp.name) / 'candidate'))
        sys.path.insert(0, str(cls.candidate / 'felice_private/hub/app'))
        import agent_management_readers
        cls.readers = agent_management_readers
        cls.memory = evaluated.executed.queued.live.load('hub1_effect_lifecycle_memory',
            evaluated.ROOT / 'overlay/felice_private/hub/app/hub1_approved_experience.py')

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def php_fixture(self, mode, value=None):
        path = Path(__file__).with_name('test_hub1_php_direct_effect.php')
        result = _run([self.php, '-n', str(path), mode], input='' if value is None else json.dumps(value, ensure_ascii=False),
            capture_output=True, text=True, timeout=15, env=dict(os.environ, HUB1_CANDIDATE_DIR=str(self.candidate)))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def load_tables(self, data):
        self.case = data['case'];db = self.h.db
        for table in ('hub_agent_strategy_memory', 'hub_agent_jobs', 'hub_agent_action_log'):
            db.execute('DELETE FROM ' + table)
        row = data['case']
        db.execute('INSERT INTO hub_agent_strategy_memory VALUES(?,?,?,?,?)',
            tuple(row[k] for k in ('id', 'created_by', 'memory_type', 'baseline_json', 'action_json')))
        for row in data['jobs']:
            db.execute('INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(?,?,?,?,?)',
                tuple(row[k] for k in ('id', 'created_by', 'job_type', 'status', 'payload_json')))
        for row in data['logs']:
            db.execute('INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key,result_json,domain,executed_at) VALUES(?,?,?,?,?,?,?,?,?)',
                tuple(row.get(k) for k in ('id', 'actor_user_id', 'status', 'payload_json', 'action_type', 'scope_key', 'result_json')) +
                (row.get('domain', 'direct'), row.get('executed_at')))

    def snapshot(self):
        db = self.h.db
        return {'case': dict(self.case, **dict(db.execute('SELECT * FROM hub_agent_strategy_memory').fetchone())),
            'jobs': [dict(row) for row in db.execute('SELECT * FROM hub_agent_jobs ORDER BY id')],
            'logs': [dict(row) for row in db.execute('SELECT * FROM hub_agent_action_log ORDER BY id')]}

    def setUp(self):
        data = self.php_fixture('--export-fixture')
        self.h = self.harness_type('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.load_tables(data);db = self.h.db
        execute_job = dict(db.execute("SELECT * FROM hub_agent_jobs WHERE job_type='hub1_direct_execute'").fetchone())
        payload = json.loads(execute_job['payload_json']);d = payload['plan']['descriptor'];self.d = d
        db.execute('UPDATE hub_accounts SET external_id=? WHERE id=?', (d['account_external_id'], d['account_id']))
        self.job = dict(db.execute("SELECT * FROM hub_agent_jobs WHERE job_type='hub1_direct_effect'").fetchone())
        db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=? AND status='pending'", (self.job['id'],))
        periods, _ = evaluated.effect._windows(payload['execution_attempt_started_at'], payload['execution_result']['observed_at'], ZoneInfo('Asia/Yekaterinburg'))
        db.execute('DELETE FROM hub_metrics_daily')
        for side in ('before', 'after'):
            for day in evaluated.effect._dates(periods[side]):
                db.execute('INSERT INTO hub_metrics_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (day, 'yandex_direct', 'campaign', d['object_id'], d['account_external_id'], d['object_id'],
                        100, 10, '12.30', '1.0000', 'RUB', 'yandex_direct_live_api_v0922', '2026-12-10 10:00:00', '2026-12-10 10:00:00'))
        self.h.fx.calls.clear();self.h.fx.credentials_read = 0

    def recall(self, scope, owner=3):
        session = self.readers.ReadSession(self.h.db, budget={'max_rows': 500, 'max_queries': 10, 'per_query_rows': 200})
        return self.memory.read(session, scope, owner)

    def test_php_grant_python_assessment_php_approval_and_revocation_control_recall(self):
        result = self.h.fx.runtime['hub1_process_direct_effect_job'](self.h.fx.con, self.job)
        self.assertEqual(result['status'], 'unverified', result)
        self.assertTrue(result['memory_eligible'])
        self.assertEqual((self.h.fx.calls, self.h.fx.credentials_read), ([], 0))
        view = self.php_fixture('--project-fixture', self.snapshot())
        self.assertEqual(view['state'], 'unverified', view)
        self.assertEqual(view['assessment']['assessment_sha256'], result['assessment_sha256'])
        self.assertTrue(view['experience']['can_approve'])
        scope = {'schema': 'felice.management.scope.v1', 'domain': 'direct', 'source': 'yandex_direct',
            'scope_kind': 'account', 'account_id': self.d['account_id'], 'account_external_id': self.d['account_external_id'],
            'objects': [self.d['object_id']], 'periods': [result['periods']['after']], 'timezone': 'Asia/Yekaterinburg'}
        self.assertEqual(self.recall(scope)['records'], [])
        approved = self.php_fixture('--approve-experience', self.snapshot());self.load_tables(approved)
        view = self.php_fixture('--project-fixture', self.snapshot())
        self.assertEqual(view['experience']['status'], 'approved')
        recalled = self.recall(scope)
        self.assertEqual(recalled['status'], 'ok', recalled)
        self.assertEqual(len(recalled['records']), 1, recalled)
        memory = recalled['records'][0]['data']
        self.assertEqual(memory['experience_hash'], view['experience']['approved_hash'])
        self.assertEqual(memory['experience']['assessment'], result)
        self.assertFalse(memory['experience']['behavioral_rule'])
        self.assertFalse(memory['experience']['automatic_application_allowed'])
        self.assertFalse(memory['experience']['causal_effect_established'])
        self.assertEqual(self.recall(scope, 4)['records'], [])
        revoked = self.php_fixture('--revoke-experience', self.snapshot());self.load_tables(revoked)
        self.assertEqual(self.recall(scope)['records'], [])
        self.assertEqual(self.php_fixture('--project-fixture', self.snapshot())['experience']['status'], 'revoked')


if __name__ == '__main__':
    unittest.main()
