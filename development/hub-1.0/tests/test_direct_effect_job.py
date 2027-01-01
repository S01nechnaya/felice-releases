"""Saved-only effect assessment on actual SQL/journal and current actor gate."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import time
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

import test_direct_execute_job as executed

ROOT = Path(__file__).resolve().parents[1]
execute = executed.queued.live.load('hub1_direct_execute_job', ROOT / 'overlay/felice_private/hub/app/hub1_direct_execute_job.py')
effect = executed.queued.live.load('hub1_direct_effect_job', ROOT / 'overlay/felice_private/hub/app/hub1_direct_effect_job.py')


def encoded(value):
    return executed.encoded(value)


class EffectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.harness_type = type('EffectExecutionHarness', (executed.ExecuteTests,), {})
        cls.harness_type.setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.harness_type.tearDownClass()

    def setUp(self):
        self.h = self.harness_type('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        result = self.h.process();self.assertEqual(result['status'], 'applied', result)
        self.fx = self.h.fx;self.db = self.fx.con.db
        self.db.executescript('''
            ALTER TABLE hub_accounts ADD COLUMN settings_json TEXT;
            CREATE TABLE hub_metrics_daily(metric_date TEXT,source_code TEXT,scope_type TEXT,scope_external_id TEXT,
              account_external_id TEXT,campaign_external_id TEXT,impressions,clicks,spend,conversions,currency TEXT,
              provenance TEXT,source_updated_at TEXT,updated_at TEXT);
        ''')
        self.db.execute('UPDATE hub_accounts SET settings_json=? WHERE id=7', (encoded({'timezone': 'Asia/Yekaterinburg'}),))
        self.now = datetime.now(timezone.utc)
        self.anchor = (self.now - timedelta(days=20)).replace(hour=10, minute=0, second=0, microsecond=0)
        self.retime(self.anchor, self.anchor + timedelta(seconds=5))
        row = dict(self.db.execute("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_direct_execute_result'").fetchone())
        self.result_id = row['id']
        self.payload = {'schema': effect.JOB_SCHEMA, 'effect_request_audit_id': 70, 'execute_job_id': 22}
        self.job = {'id': 23, 'created_by': 3, 'job_type': effect.JOB_TYPE, 'payload_json': encoded(self.payload)}
        self.grant = {'schema': effect.REQUEST_SCHEMA, 'effect_job_id': 23, 'execute_job_id': 22,
            'execution_request_audit_id': 50, 'execution_result_audit_id': self.result_id,
            'operation_sha256': self.h.plan['operation_sha256'], 'actor_context': deepcopy(self.h.grant['actor_context']),
            'explicit_saved_read_consent': True, 'requested_at': self.now.isoformat(timespec='seconds'),
            'expires_at': (self.now + timedelta(seconds=900)).isoformat(timespec='seconds'), 'window_days': 7}
        self.db.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(23,3,?,'running',?)", (effect.JOB_TYPE, self.job['payload_json']))
        self.db.execute("INSERT INTO hub_agent_action_log(id,actor_user_id,status,payload_json,action_type,scope_key) VALUES(70,3,'recorded',?,'hub1_direct_effect_request','hub1_effect:22')", (encoded(self.grant),))
        effect.attach(self.fx.runtime)
        self.fx.calls.clear();self.fx.probes.clear();self.fx.selects.clear();self.fx.credentials_read = 0
        self.fill()

    def retime(self, attempt, observed):
        row = self.db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=22').fetchone()
        payload = json.loads(row['payload_json']);payload['execution_attempt_started_at'] = attempt.isoformat(timespec='seconds')
        payload['execution_result']['observed_at'] = observed.isoformat(timespec='seconds')
        self.db.execute('UPDATE hub_agent_jobs SET payload_json=? WHERE id=22', (encoded(payload),))
        self.db.execute("UPDATE hub_agent_action_log SET result_json=? WHERE action_type='hub1_direct_execute_result'", (encoded(payload['execution_result']),))
        row = self.db.execute("SELECT payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_execute_request'").fetchone()
        grant = json.loads(row['payload_json']);grant['requested_at'] = (attempt - timedelta(seconds=30)).isoformat(timespec='seconds')
        grant['expires_at'] = (attempt + timedelta(seconds=270)).isoformat(timespec='seconds')
        self.db.execute("UPDATE hub_agent_action_log SET payload_json=? WHERE action_type='hub1_direct_execute_request'", (encoded(grant),))

    def fill(self):
        self.db.execute('DELETE FROM hub_metrics_daily')
        periods, _ = effect._windows(self.anchor.isoformat(), (self.anchor + timedelta(seconds=5)).isoformat(), ZoneInfo('Asia/Yekaterinburg'))
        self.periods = periods
        for side in ('before', 'after'):
            factor = 1 if side == 'before' else 2
            for day in effect._dates(periods[side]):
                self.db.execute('INSERT INTO hub_metrics_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (day, 'yandex_direct', 'campaign', self.fx.d['object_id'], self.fx.d['account_external_id'],
                        self.fx.d['object_id'], 100 * factor, 10 * factor, '25.50', '1.5000', 'RUB',
                        'yandex_direct_live_api_v0922', '2026-12-10 10:00:00', '2026-12-10 10:01:00'))

    def process(self):
        return self.fx.runtime['hub1_process_direct_effect_job'](self.fx.con, self.job)

    def saved(self):
        return list(self.db.execute("SELECT * FROM hub_agent_action_log WHERE action_type='hub1_direct_effect_result'"))

    def update_grant(self, **fields):
        self.grant.update(fields)
        self.db.execute('UPDATE hub_agent_action_log SET payload_json=? WHERE id=70', (encoded(self.grant),))

    def test_equal_closed_windows_stay_unverified_with_no_delta_or_network(self):
        result = self.process()
        self.assertEqual(result['status'], 'unverified', result)
        self.assertEqual(result['periods'], self.periods)
        self.assertEqual(result['metrics'][0]['before']['value'], 700)
        self.assertEqual(result['metrics'][0]['after']['value'], 1400)
        self.assertEqual(result['metrics'][2]['before']['value'], '178.50')
        self.assertEqual(result['metrics'][3]['after']['value'], '10.5000')
        self.assertTrue(result['quality']['day_rows_complete']);self.assertTrue(result['memory_eligible'])
        self.assertFalse(result['quality']['metric_coverage_confirmed']);self.assertFalse(result['business_effect_measured'])
        self.assertFalse(result['causal_effect_established']);self.assertIsNone(result['confirmed_contacts'])
        self.assertTrue(all(x['delta'] is None for x in result['metrics']))
        self.assertEqual((self.fx.calls, self.fx.credentials_read), ([], 0))
        self.assertEqual(effect.validate_assessment(result), result)
        self.assertEqual(len(self.saved()), 1)
        self.assertIn('account_external_id=%s', next(sql for sql, args in self.fx.selects if 'FROM hub_metrics_daily' in sql))

    def test_missing_day_is_partial_not_zero_and_cross_account_rows_excluded(self):
        day = self.periods['after']['from']
        self.db.execute('DELETE FROM hub_metrics_daily WHERE metric_date=?', (day,))
        self.db.execute('INSERT INTO hub_metrics_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (day, 'yandex_direct', 'campaign', self.fx.d['object_id'], 'another_account', self.fx.d['object_id'],
                999999, 999999, '999.00', '999', 'RUB', 'other', None, None))
        result = self.process();self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['metrics'][0]['after'], {'value': 1200, 'expected_days': 7, 'observed_days': 6, 'missing_dates': [day]})
        self.assertTrue(result['memory_eligible'])

    def test_no_rows_keep_unknown_and_disable_memory(self):
        self.db.execute('DELETE FROM hub_metrics_daily');result = self.process()
        self.assertEqual(result['status'], 'partial');self.assertFalse(result['memory_eligible'])
        self.assertTrue(all(x[side]['value'] is None for x in result['metrics'] for side in ('before', 'after')))

    def test_duplicate_invalid_numbers_and_currency_are_not_summed(self):
        day = self.periods['before']['from']
        self.db.execute('INSERT INTO hub_metrics_daily SELECT * FROM hub_metrics_daily WHERE metric_date=?', (day,))
        other = self.periods['after']['from']
        self.db.execute("UPDATE hub_metrics_daily SET spend='NaN',conversions=NULL,clicks=-10 WHERE metric_date=?", (other,))
        result = self.process();self.assertEqual(result['status'], 'partial')
        self.assertEqual(result['quality']['duplicate_dates'], [day])
        self.assertEqual(result['metrics'][0]['before']['value'], 600)
        self.assertEqual(result['metrics'][2]['after']['value'], '153.00')
        self.assertEqual(result['metrics'][3]['after']['observed_days'], 6)
        self.assertEqual(result['metrics'][1]['after']['observed_days'], 6)

    def test_unknown_timezone_never_uses_user_or_server_timezone(self):
        for settings in ({}, {'timezone': 'Unreal/Timezone'}):
            with self.subTest(settings=settings):
                self.db.execute('UPDATE hub_accounts SET settings_json=? WHERE id=7', (encoded(settings),))
                row = self.fx.runtime['one'](self.fx.con, 'SELECT * FROM hub_accounts WHERE id=7')
                self.assertIsNone(effect._account(self.fx.runtime, self.fx.con, self.fx.d))
        result = self.process();self.assertEqual((result['status'], result['reason']), ('unavailable', 'source_timezone_unconfirmed'))
        self.assertIsNone(result['periods']);self.assertFalse(result['memory_eligible'])
        self.assertFalse(any('FROM hub_metrics_daily' in sql for sql, args in self.fx.selects))

    def test_waits_until_all_after_days_closed(self):
        self.retime(self.now - timedelta(days=1, seconds=5), self.now - timedelta(days=1))
        result = self.process();self.assertEqual(result['status'], 'waiting_window')
        self.assertFalse(result['memory_eligible'])
        self.assertFalse(any('FROM hub_metrics_daily' in sql for sql, args in self.fx.selects))

    def test_midnight_and_dst_exclude_entire_possible_execution_interval(self):
        periods, ready = effect._windows('2026-10-24T21:59:55+00:00', '2026-10-24T22:00:05+00:00', ZoneInfo('Europe/Berlin'))
        self.assertEqual((periods['excluded_from'], periods['excluded_to']), ('2026-10-24', '2026-10-25'))
        self.assertEqual(periods['before'], {'from': '2026-10-17', 'to': '2026-10-23'})
        self.assertEqual(periods['after'], {'from': '2026-10-26', 'to': '2026-11-01'})
        self.assertEqual(ready, '2026-11-02T00:00:00+01:00')

    def test_revoked_proposal_does_not_erase_verified_execution_assessment(self):
        self.db.execute("DELETE FROM hub_agent_action_log WHERE action_type='hub1_proposal_decision'")
        self.assertEqual(self.process()['status'], 'unverified')

    def test_unverified_execution_never_qualifies_for_assessment(self):
        row = self.db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=22').fetchone()
        payload = json.loads(row['payload_json']);payload['execution_result']['status'] = 'unknown'
        self.db.execute('UPDATE hub_agent_jobs SET payload_json=? WHERE id=22', (encoded(payload),))
        self.db.execute("UPDATE hub_agent_action_log SET result_json=? WHERE action_type='hub1_direct_execute_result'", (encoded(payload['execution_result']),))
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])
        self.assertFalse(any('FROM hub_metrics_daily' in sql for sql, args in self.fx.selects))

    def test_applied_flag_without_matching_readback_does_not_qualify(self):
        row = self.db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=22').fetchone()
        payload = json.loads(row['payload_json']);payload['execution_result']['current_terms'] = ['чужое состояние']
        self.db.execute('UPDATE hub_agent_jobs SET payload_json=? WHERE id=22', (encoded(payload),))
        self.db.execute("UPDATE hub_agent_action_log SET result_json=? WHERE action_type='hub1_direct_execute_result'", (encoded(payload['execution_result']),))
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_attempt_cannot_precede_recorded_final_grant(self):
        row = self.db.execute("SELECT payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_execute_request'").fetchone()
        grant = json.loads(row['payload_json']);grant['requested_at'] = self.now.isoformat(timespec='seconds')
        self.db.execute("UPDATE hub_agent_action_log SET payload_json=? WHERE action_type='hub1_direct_execute_request'", (encoded(grant),))
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_expired_or_narrow_consent_blocks_before_observation(self):
        self.update_grant(requested_at=(self.now - timedelta(seconds=901)).isoformat(), expires_at=(self.now - timedelta(seconds=1)).isoformat())
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_narrow_actor_and_disabled_account_block_saved_read(self):
        actor = deepcopy(self.grant['actor_context']);actor['allowed_accounts'] = {'yandex_direct': []}
        self.update_grant(actor_context=actor)
        self.assertEqual(self.process()['status'], 'blocked')
        self.assertFalse(any('FROM hub_metrics_daily' in sql for sql, args in self.fx.selects))

    def test_missing_metric_table_is_unavailable_without_claiming_zero(self):
        self.db.execute('DROP TABLE hub_metrics_daily');result = self.process()
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'saved_metrics_unavailable'))
        self.assertFalse(result['memory_eligible'])
        self.assertIsNone(result['metrics'][0]['before']['value'])

    def test_row_budget_is_explicit_and_never_promoted_to_complete(self):
        day = self.periods['before']['from']
        for _ in range(60):
            self.db.execute('INSERT INTO hub_metrics_daily SELECT * FROM hub_metrics_daily WHERE metric_date=? LIMIT 1', (day,))
        result = self.process();self.assertEqual(result['status'], 'partial')
        self.assertTrue(result['quality']['truncated']);self.assertEqual(result['quality']['rows_read'], 65)
        self.assertFalse(result['quality']['day_rows_complete']);self.assertFalse(result['quality']['metric_coverage_confirmed'])

    def test_actual_worker_dispatches_effect_without_interpreting_question(self):
        self.db.execute("UPDATE hub_agent_jobs SET status='pending' WHERE id=23")
        runtime = self.fx.runtime;runtime.update(time=time, i=lambda value: int(value or 0))
        forbidden = mock.Mock(side_effect=AssertionError('Assessment job must not be interpreted as a question'))
        runtime['interpret_question'] = forbidden;runtime['set_state'] = forbidden
        runtime['_diag_safe_text'] = lambda *args: 'unexpected_dispatch_failure'
        runtime['_diag_error_code'] = lambda *args: 'unexpected_dispatch_failure'
        exec(self.fx.dispatch_code, runtime)
        self.assertEqual(runtime['process_jobs'](self.fx.con), 1)
        row = self.db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=23').fetchone()
        self.assertEqual(json.loads(row['payload_json'])['effect_result']['status'], 'unverified')
        self.assertEqual(runtime['process_jobs'](self.fx.con), 0)
        forbidden.assert_not_called();self.assertEqual(self.fx.calls, [])

    def test_actor_revocation_after_read_blocks_publication(self):
        original_many = self.fx.runtime['many']
        def many(con, sql, args=()):
            rows = original_many(con, sql, args)
            if 'FROM hub_metrics_daily' in sql:self.fx.actor_allowed = False
            return rows
        self.fx.runtime['many'] = many
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_case_lock_wait_does_not_preserve_actor_permission(self):
        self.fx.locks = 1
        self.fx.before_publication = lambda: setattr(self.fx, 'actor_allowed', False)
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_timezone_rebind_during_observation_blocks_publication(self):
        original_many = self.fx.runtime['many']
        def many(con, sql, args=()):
            rows = original_many(con, sql, args)
            if 'FROM hub_metrics_daily' in sql:self.db.execute('UPDATE hub_accounts SET settings_json=? WHERE id=7', (encoded({'timezone': 'Europe/Moscow'}),))
            return rows
        self.fx.runtime['many'] = many
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])

    def test_consumed_job_never_silently_reads_again(self):
        self.assertEqual(self.process()['status'], 'unverified')
        consumed = dict(self.db.execute('SELECT * FROM hub_agent_jobs WHERE id=23').fetchone())
        self.db.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=23")
        count = len([sql for sql, args in self.fx.selects if 'FROM hub_metrics_daily' in sql])
        result = self.fx.runtime['hub1_process_direct_effect_job'](self.fx.con, consumed)
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(len(self.saved()), 1)
        self.assertEqual(len([sql for sql, args in self.fx.selects if 'FROM hub_metrics_daily' in sql]), count)

    def test_result_and_job_completion_are_atomic(self):
        self.fx.fail_job_save = True
        self.assertEqual(self.process()['status'], 'blocked');self.assertEqual(self.saved(), [])
        payload = json.loads(self.db.execute('SELECT payload_json FROM hub_agent_jobs WHERE id=23').fetchone()[0])
        self.assertIn('effect_started_at', payload);self.assertNotIn('effect_result', payload)

    def test_assessment_hash_and_claims_are_strict_for_memory(self):
        result = self.process()
        for mutate in (lambda x: x.update(causal_effect_established=True),
                       lambda x: x['metrics'][0].update(delta=700),
                       lambda x: x.update(memory_eligible=False),
                       lambda x: x['quality'].update(import_completeness_proven=True),
                       lambda x: x['metrics'][2]['before'].update(value=178.5),
                       lambda x: x['periods']['after'].update(to=x['periods']['before']['to'])):
            changed = deepcopy(result);mutate(changed)
            changed['assessment_sha256'] = effect.canonical_hash({k: v for k, v in changed.items() if k != 'assessment_sha256'})
            with self.assertRaises(effect.reader._Blocked):effect.validate_assessment(changed)


if __name__ == '__main__':
    unittest.main()
