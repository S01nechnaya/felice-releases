"""Approved observations use real assessment/execution journals and SQL reads."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import unittest

import test_direct_effect_job as evaluated

ROOT = Path(__file__).resolve().parents[1]
memory = evaluated.executed.queued.live.load('hub1_approved_experience', ROOT / 'overlay/felice_private/hub/app/hub1_approved_experience.py')


class ApprovedExperienceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prior_path = list(sys.path)
        cls.addClassCleanup(lambda: sys.path.__setitem__(slice(None), prior_path))
        cls.harness_type = type('MemoryEffectHarness', (evaluated.EffectTests,), {})
        cls.harness_type.setUpClass()
        base = cls.harness_type
        while hasattr(base, 'harness_type'):
            base = base.harness_type
        cls.candidate = Path(os.environ['HUB1_CANDIDATE_DIR']) if os.environ.get('HUB1_CANDIDATE_DIR') else Path(base.temp.name) / 'candidate'
        sys.path.insert(0, str(cls.candidate / 'felice_private/hub/app'))
        import agent_management_readers
        cls.readers = agent_management_readers
        # Loading the actual staged management entrypoint attaches production
        # wrappers to the shared READERS registry. Keep this integration test
        # isolated so later baseline tests can exercise their own first attach.
        registry = cls.readers.READERS
        original_readers = dict(registry)
        def restore_registry():
            registry.clear();registry.update(original_readers)
            cls.readers.READERS = registry
        cls.addClassCleanup(restore_registry)
        module_name = 'hub1_memory_test_management'
        previous_module = sys.modules.get(module_name)
        def restore_module():
            if previous_module is None:
                sys.modules.pop(module_name, None)
            else:
                sys.modules[module_name] = previous_module
        cls.addClassCleanup(restore_module)
        cls.management = evaluated.executed.queued.live.load('hub1_memory_test_management', cls.candidate / 'felice_private/hub/app/agent_management.py')

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def setUp(self):
        self.h = self.harness_type('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.db = self.h.db;self.fx = self.h.fx
        self.assessment = self.h.process()
        self.assertTrue(self.assessment['memory_eligible'], self.assessment)
        self.db.execute("UPDATE hub_agent_action_log SET domain='direct' WHERE action_type LIKE 'hub1_direct_%'")
        self.db.execute("UPDATE hub_agent_action_log SET result_json='{}' WHERE result_json IS NULL")
        self.db.execute('ALTER TABLE hub_accounts ADD COLUMN name TEXT')
        self.db.execute("UPDATE hub_accounts SET name='Test Direct account'")
        self.scope = {'schema': 'felice.management.scope.v1', 'domain': 'direct', 'source': 'yandex_direct',
            'scope_kind': 'account', 'account_id': self.fx.d['account_id'], 'account_external_id': self.fx.d['account_external_id'],
            'objects': [self.fx.d['object_id']], 'periods': [self.assessment['periods']['after']], 'timezone': 'Asia/Yekaterinburg'}
        self.experience = {'schema': memory.EXPERIENCE_SCHEMA, 'kind': 'approved_observation',
            'scope': {k: self.fx.d[k] for k in ('owner_id', 'account_id', 'account_external_id', 'object_id')},
            'execution': {'execute_job_id': 22, 'execution_result_audit_id': self.h.result_id,
                'operation_sha256': self.h.h.plan['operation_sha256'], 'added_phrase': self.fx.d['single_added_phrase']},
            'assessment': deepcopy(self.assessment),
            'summary': 'После добавления минус-фразы сохранены наблюдения двух периодов. Полнота импорта не доказана.',
            'causal_effect_established': False, 'automatic_application_allowed': False, 'behavioral_rule': False}
        self.decision = {'schema': memory.DECISION_SCHEMA, 'revision': 1, 'decision': 'approved',
            **{k: self.fx.d[k] for k in ('owner_id', 'account_id', 'account_external_id', 'object_id', 'case_id', 'job_id', 'proposal_id', 'payload_hash')},
            'execute_job_id': 22, 'execution_request_audit_id': 50, 'execution_result_audit_id': self.h.result_id,
            'operation_sha256': self.h.h.plan['operation_sha256'], 'assessment_job_id': 23,
            'assessment_result_audit_id': dict(self.h.saved()[0])['id'], 'assessment_sha256': self.assessment['assessment_sha256'],
            'reviewed_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'experience_hash': memory.canonical_hash(self.experience), 'experience': deepcopy(self.experience)}
        self.scope_key = f"hub1_experience:7:22"
        self.decision_id = self.add_decision()

    def add_decision(self, decision=None, **row_fields):
        data = decision if decision is not None else self.decision
        row = dict(actor_user_id=3, status='recorded', action_type='hub1_direct_experience_decision',
            domain='direct', scope_key=self.scope_key, executed_at=None, result_json='{}', payload_json=evaluated.encoded(data))
        row.update(row_fields)
        return self.db.execute('INSERT INTO hub_agent_action_log (' + ','.join(row) + ') VALUES (' + ','.join('?' for _ in row) + ')', tuple(row.values())).lastrowid

    def read(self, scope=None, owner=3, **budget):
        self.session = self.readers.ReadSession(self.db, budget={'max_rows': 500, 'max_queries': 10, 'per_query_rows': 200, **budget})
        return memory.read(self.session, deepcopy(scope or self.scope), owner)

    def managed_result(self, read):
        step = {'id': 'step_memory', 'capability': memory.CAPABILITY, 'status': read['status'],
            'scope': deepcopy(self.scope), 'evidence_refs': []}
        evidence = {'metrics': [], 'events': [], 'records': [], 'raw_broker': [], 'limitations': []}
        step['evidence_refs'] = self.management._append_evidence(evidence, read, step)
        return {'execution': {'actor_id': 3, 'request_scope': deepcopy(self.scope), 'steps': [step]}, 'evidence': evidence}

    def test_scoped_real_journals_and_shared_query_budget(self):
        result = self.read()
        self.assertEqual(result['status'], 'ok', result)
        self.assertEqual(len(result['records']), 1)
        self.assertEqual(result['records'][0]['source_id'], self.decision_id)
        self.assertEqual(self.session.queries, 2)
        self.assertEqual(result['records'][0]['data']['experience']['assessment'], self.assessment)
        self.assertEqual(self.fx.calls, [])

    def test_latest_revoked_rejected_or_corrupt_never_revives_old_approval(self):
        for value in ('revoked', 'rejected', 'garbage'):
            with self.subTest(value=value):
                self.db.execute('DELETE FROM hub_agent_action_log WHERE id>?', (self.decision_id,))
                data = deepcopy(self.decision);data.update(decision=value, revision=2)
                self.add_decision(data)
                self.assertEqual(self.read()['records'], [])

    def test_owner_account_external_and_campaign_boundaries(self):
        self.assertEqual(self.read(owner=4)['records'], [])
        for fields in ({'account_id': 8}, {'account_external_id': 'another-account'}, {'objects': ['999']}):
            with self.subTest(fields=fields):
                self.assertEqual(self.read({**self.scope, **fields})['records'], [])
        self.assertEqual(len(self.read({**self.scope, 'objects': []})['records']), 1)

    def test_service_principal_has_no_personal_memory_reads(self):
        for owner in (None, 'service:management_digest', True, 0):
            result = self.read(owner=owner)
            self.assertEqual(result['records'], []);self.assertEqual(self.session.queries, 0)

    def test_mutated_hash_or_causal_claim_not_used_even_when_rehashed(self):
        for mutate in ('hash', 'claim', 'rule', 'scope'):
            with self.subTest(mutate=mutate):
                self.db.execute('DELETE FROM hub_agent_action_log WHERE id>?', (self.decision_id,))
                data = deepcopy(self.decision);data['revision'] = 2
                if mutate == 'hash':data['experience']['summary'] += ' changed'
                else:
                    key = {'claim': 'causal_effect_established', 'rule': 'behavioral_rule'}.get(mutate)
                    if key:data['experience'][key] = True
                    else:data['experience']['scope']['account_id'] = 8
                    data['experience_hash'] = memory.canonical_hash(data['experience'])
                self.add_decision(data)
                self.assertEqual(self.read()['records'], [])

    def test_missing_or_newer_unknown_execution_proof_fences_memory(self):
        self.db.execute('DELETE FROM hub_agent_action_log WHERE id=?', (self.h.result_id,))
        self.assertEqual(self.read()['records'], [])

    def test_later_result_cannot_leave_older_applied_proof_active(self):
        row = dict(self.db.execute('SELECT * FROM hub_agent_action_log WHERE id=?', (self.h.result_id,)).fetchone())
        row.pop('id');outcome = json.loads(row['result_json']);outcome.update(status='unknown', application_verified=False)
        row['result_json'] = evaluated.encoded(outcome)
        self.db.execute('INSERT INTO hub_agent_action_log (' + ','.join(row) + ') VALUES (' + ','.join('?' for _ in row) + ')', tuple(row.values()))
        self.assertEqual(self.read()['records'], [])

    def test_new_assessment_does_not_replace_explicitly_approved_snapshot(self):
        row = dict(self.h.saved()[0]);row.pop('id')
        row['scope_key'] = 'hub1_effect_result:24';row['result_json'] = '{}'
        self.db.execute('INSERT INTO hub_agent_action_log (' + ','.join(row) + ') VALUES (' + ','.join('?' for _ in row) + ')', tuple(row.values()))
        result = self.read()
        self.assertEqual(len(result['records']), 1)
        self.assertEqual(result['records'][0]['data']['experience']['assessment']['effect_job_id'], 23)

    def test_assessment_or_grant_binding_mismatch_drops_observation(self):
        for audit in (self.decision['assessment_result_audit_id'], self.decision['execution_request_audit_id']):
            with self.subTest(audit=audit):
                old = self.db.execute('SELECT payload_json FROM hub_agent_action_log WHERE id=?', (audit,)).fetchone()[0]
                self.db.execute("UPDATE hub_agent_action_log SET payload_json='{}' WHERE id=?", (audit,))
                self.assertEqual(self.read()['records'], [])
                self.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=?', (old, audit))

    def test_revoke_between_decision_and_proof_query_is_honored(self):
        class DuringRead(self.readers.ReadSession):
            def query(inner, sql, args=(), limit=None, label='saved_read'):
                result = super().query(sql, args, limit=limit, label=label)
                if label == 'direct_approved_experience_decisions':
                    revoked = deepcopy(self.decision);revoked.update(decision='revoked', revision=2)
                    self.add_decision(revoked)
                return result
        session = DuringRead(self.db)
        result = memory.read(session, deepcopy(self.scope), 3)
        self.assertEqual(result['records'], []);self.assertEqual(session.queries, 2)

    def test_execution_anchor_must_match_exact_applied_result(self):
        row = self.db.execute('SELECT result_json FROM hub_agent_action_log WHERE id=?', (self.h.result_id,)).fetchone()
        result = json.loads(row[0]);result['observed_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
        self.db.execute('UPDATE hub_agent_action_log SET result_json=? WHERE id=?', (evaluated.encoded(result), self.h.result_id))
        self.assertEqual(self.read()['records'], [])

    def test_quoted_data_enrichment_does_not_change_metrics_plan_or_priorities(self):
        result = self.managed_result(self.read());before = deepcopy(result)
        original = {'headline': 'Current analysis', 'priorities': [{'code': 'current-proposal'}], 'read_only': True}
        changed = memory.enhance(original, result)
        self.assertEqual({k: changed[k] for k in original}, original)
        self.assertEqual(result, before)
        self.assertEqual(len(changed['approved_experience']), 1)
        lines = memory.render_lines(result)
        self.assertEqual(len(lines), 1)
        self.assertIn('Эффект изменения и причинная связь не установлены', lines[0])
        self.assertIn(self.fx.d['object_id'], lines[0])
        result['evidence']['records'][0]['data']['experience']['summary'] = 'Changed observation'
        self.assertEqual(memory.render_lines(result), [])

    def test_actual_management_plan_reads_and_renders_owned_observation(self):
        actor = deepcopy(self.h.h.grant['actor_context'])
        request = {'skill': 'direct', 'platform': 'yandex_direct', 'account_id': 7,
            'account_external_id': self.scope['account_external_id'], 'objects': self.scope['objects'],
            'periods': self.scope['periods'], 'timezone': 'Asia/Yekaterinburg', 'user_id': 999}
        result = self.management.run_management(self.db, request, 'Управленческий анализ', actor, {})
        step = next(s for s in result['execution']['steps'] if s['capability'] == memory.CAPABILITY)
        self.assertEqual(step['status'], 'ok', step)
        self.assertEqual(step['query_count'], 2)
        self.assertIn('Утверждённое наблюдение по кампании', result['answer'])
        self.assertEqual(result['execution']['actor_id'], 3)
        self.assertEqual(result['execution']['new_api_requests'], 0)
        self.assertIn('approved_experience', result['strategy_review'])
        self.assertEqual(result['validation_errors'], [])


if __name__ == '__main__':
    unittest.main()
