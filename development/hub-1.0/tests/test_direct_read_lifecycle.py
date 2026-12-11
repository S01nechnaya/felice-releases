"""Actual PHP enqueue → Python claimed reader → PHP saved comparison contract."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

import test_direct_read_job as queued


_run = subprocess.run  # The handler's CLI boundary is patched by its fixture.


class DirectReadLifecycle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.php = shutil.which('php')
        if not cls.php:
            raise unittest.SkipTest('PHP CLI unavailable; CI runs the full contract')
        cls.harness_type = type('LifecycleHarness', (queued.QueueTests,), {})
        cls.harness_type.setUpClass()
        cls.candidate = os.environ.get('HUB1_CANDIDATE_DIR') or str(Path(cls.harness_type.temp.name) / 'candidate')

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def php_fixture(self, mode, value=None):
        path = Path(__file__).with_name('test_hub1_php_provider_read.php')
        result = _run([self.php, '-n', str(path), mode],
                      input='' if value is None else json.dumps(value, ensure_ascii=False),
                      capture_output=True, text=True, timeout=15,
                      env=dict(os.environ, HUB1_CANDIDATE_DIR=self.candidate))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_explicit_queue_and_saved_comparison_use_the_same_real_contract(self):
        data = self.php_fixture('--export-fixture')
        fx = self.harness_type('runTest')
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        db = fx.con.db
        for table in ('hub_agent_strategy_memory', 'hub_agent_jobs', 'hub_agent_action_log'):
            db.execute('DELETE FROM ' + table)
        row = data['case']
        db.execute('INSERT INTO hub_agent_strategy_memory VALUES(?,?,?,?,?)',
                   tuple(row[k] for k in ('id', 'created_by', 'memory_type', 'baseline_json', 'action_json')))
        for row in data['jobs']:
            db.execute('INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(?,?,?,?,?)',
                       tuple(row[k] for k in ('id', 'created_by', 'job_type', 'status', 'payload_json')))
        for row in data['logs']:
            db.execute('INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) VALUES(?,?,?,?,?,?)',
                       tuple(row[k] for k in ('id', 'actor_user_id', 'status', 'payload_json', 'action_type', 'scope_key')))
        db.execute("UPDATE hub_accounts SET external_id='direct7' WHERE id=7")
        fx.reply = {'result': {'Campaigns': [{'Id': 123, 'Type': 'UNIFIED_CAMPAIGN',
                    'NegativeKeywords': {'Items': ['бесплатно']}}]}}
        db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=78 AND status='pending'")
        job = dict(db.execute('SELECT * FROM hub_agent_jobs WHERE id=78').fetchone())
        result = fx.runtime['hub1_process_direct_read_job'](fx.con, job)
        self.assertEqual((result['status'], result['request_count']), ('read', 1), result)
        self.assertEqual(len(fx.calls), 1)
        data['jobs'] = [dict(row) for row in db.execute('SELECT * FROM hub_agent_jobs ORDER BY id')]
        data['logs'] = [dict(row) for row in db.execute('SELECT * FROM hub_agent_action_log ORDER BY id')]
        state = self.php_fixture('--project-fixture', data)
        self.assertEqual(state['state'], 'read', state)
        self.assertEqual(state['current_terms'], ['бесплатно'])
        self.assertEqual(state['proposed_terms'], ['бесплатно', 'петли отдельно'])
        self.assertFalse(state['can_execute'])
        self.assertFalse(state['external_writes_performed'])
        self.assertEqual((state['read_job_id'], state['last_request_audit_id']), (78, 21))
        # A saved status lookup cannot produce another external request.
        self.assertEqual(self.php_fixture('--project-fixture', data), state)
        self.assertEqual(len(fx.calls), 1)


if __name__ == '__main__':
    unittest.main()
