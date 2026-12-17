"""Business-focused fixture tests for FELICE HUB 1.0 stage A (no network/DB)."""
import importlib.util
from pathlib import Path
import unittest

MODULE = Path(__file__).resolve().parents[1] / 'core' / 'agent_evidence.py'
spec = importlib.util.spec_from_file_location('agent_evidence', MODULE)
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)


def avito(account, dates, n):
    return [dict(source_code='avito', scope_type='account',
                 account_external_id=account, metric_date=d, contacts=v)
            for d, v in zip(dates, n)]


class EvidenceContractTests(unittest.TestCase):
    def test_avito_verified_13_to_58_separate_account(self):
        previous = e.avito_account_contacts(
            avito('factory', ['2026-11-09', '2026-11-10'], [5, 8]) +
            avito('felicepro', ['2026-11-09', '2026-11-10'], [500, 300]),
            account_id='factory', period_start='2026-11-09', period_end='2026-11-10',
            coverage_days=['2026-11-09', '2026-11-10'])
        current = e.avito_account_contacts(avito('factory', ['2026-11-23', '2026-11-24'], [25, 33]),
            account_id='factory', period_start='2026-11-23', period_end='2026-11-24',
            coverage_days=['2026-11-23', '2026-11-24'])
        self.assertEqual(e.compare_avito_periods(previous, current)['growth_pct'], 346.15)
        self.assertEqual(previous['complete_value'], 13)

    def test_avito_missing_day_not_zero(self):
        r = e.avito_account_contacts(avito('x', ['2026-11-09'], [0]),
            account_id='x', period_start='2026-11-09', period_end='2026-11-10',
            coverage_days=['2026-11-09'])
        self.assertFalse(r['complete'])
        self.assertEqual(r['confirmed_value'], 0)
        self.assertIsNone(r['complete_value'])

    def test_avito_claimed_coverage_without_counter_invalid(self):
        r = e.avito_account_contacts([], account_id='a', period_start='2026-11-09',
                period_end='2026-11-09', coverage_days=['2026-11-09'])
        self.assertIn('day_claimed_covered_without_counter', r['reasons'])

    def test_avito_conflicting_duplicate_invalid(self):
        r = e.avito_account_contacts(avito('a', ['2026-11-09', '2026-11-09'], [2, 3]),
                account_id='a', period_start='2026-11-09', period_end='2026-11-09',
                coverage_days=['2026-11-09'])
        self.assertFalse(r['complete'])

    def test_avito_cross_account_compare_refused(self):
        def one(acc):
            return e.avito_account_contacts(avito(acc, ['2026-11-09'], [1]),
                account_id=acc, period_start='2026-11-09', period_end='2026-11-09',
                coverage_days=['2026-11-09'])
        with self.assertRaises(e.EvidenceError):
            e.compare_avito_periods(one('a'), one('b'))

    def test_direct_deduplicates_delivery_not_person(self):
        event = dict(account_id='y1', provider='form_crm', event_id='request-1',
                     occurred_at='2026-11-20T14:00:00+05:00', kind='form',
                     source='yandex_direct', attribution_verified=True,
                     attribution_evidence_id='yclid-event1')
        events = [event, event.copy(), dict(event, event_id='request-2',
                                            attribution_evidence_id='yclid-event2')]
        r = e.direct_confirmed_contacts(events, account_id='y1',
              period_start='2026-11-20', period_end='2026-11-20',
              coverage_days=['2026-11-20'])
        self.assertEqual(r['complete_value'], 2)

    def test_direct_metrica_goals_and_conversions_not_contacts(self):
        events = [dict(account_id='y1', occurred_at='2026-11-20T12:00:00+05:00',
                       kind='goal_reach', goal_reaches=77),
                  dict(account_id='y1', occurred_at='2026-11-20T12:00:00+05:00',
                       kind='conversion', count=16)]
        r = e.direct_confirmed_contacts(events, account_id='y1',
              period_start='2026-11-20', period_end='2026-11-20', coverage_days=None)
        self.assertIsNone(r['complete_value'])
        self.assertEqual(r['coverage_days'], 0)

    def test_direct_missing_source_does_not_return_zero(self):
        r = e.direct_confirmed_contacts([], account_id='y1',
              period_start='2026-11-20', period_end='2026-11-20',
              coverage_days=[], source_state='missing')
        self.assertEqual(r['status'], 'missing')
        self.assertIsNone(r['confirmed_value'])

    def test_direct_synthetic_provenance_only_partial(self):
        r = e.direct_confirmed_contacts([dict(account_id='y1', provider='p', event_id='1',
              occurred_at='2026-11-20T10:00:00+05:00', kind='form', source='yandex_direct',
              attribution_verified=True)], account_id='y1',
              period_start='2026-11-20', period_end='2026-11-20',
              coverage_days=['2026-11-20'])
        self.assertFalse(r['complete'])
        self.assertIn('direct_attribution_not_verified', r['reasons'])

    def test_direct_naive_datetime_not_assumed_local(self):
        r = e.direct_confirmed_contacts([dict(account_id='y1', provider='p', event_id='1',
              occurred_at='2026-11-20T10:00:00', kind='quiz', source='yandex_direct',
              attribution_verified=True, attribution_evidence_id='proof1')], account_id='y1',
              period_start='2026-11-20', period_end='2026-11-20',
              coverage_days=['2026-11-20'])
        self.assertFalse(r['complete'])

    def test_direct_cost_requires_matching_provenance(self):
        event = dict(account_id='y1', provider='p', event_id='1',
              occurred_at='2026-11-20T10:00:00+05:00', kind='quiz', source='yandex_direct',
              attribution_verified=True, attribution_evidence_id='proof1')
        r = e.direct_confirmed_contacts([event], account_id='y1', period_start='2026-11-20',
                          period_end='2026-11-20', coverage_days=['2026-11-20'])
        self.assertEqual(e.direct_cost_per_contact(r, 100, spend_proven=True,
                spend_account_id='y1', spend_period_start='2026-11-20',
                spend_period_end='2026-11-20')['cost_per_contact'], '100.00')
        self.assertIsNone(e.direct_cost_per_contact(r, 100, spend_proven=True,
                spend_account_id='y2', spend_period_start='2026-11-20',
                spend_period_end='2026-11-20')['cost_per_contact'])

    def test_sales_revenue_transfer_and_receipt_not_demand(self):
        base = dict(sku='SKU1', warehouse_id='South', unit='pcs',
                    movement_date='2026-09-01', is_primary_verified=True)
        rows = [dict(base, movement_type='sales_line', qty=10000, source_id='s1'),
                dict(base, movement_type='transfer_out', qty=12, source_id='t1'),
                dict(base, movement_type='receipt', qty=20, source_id='r1'),
                dict(base, movement_type='issue_to_customer', qty=2, source_id='i1')]
        r = e.quantitative_demand(rows, sku='SKU1', warehouse_id='South', unit='pcs',
               period_start='2026-09-01', period_end='2026-09-01',
               coverage_days=['2026-09-01'])
        self.assertEqual(r['quantity_complete'], '2')
        self.assertEqual(r['record_count'], 1)

    def test_sales_no_primary_source_does_not_claim_demand(self):
        r = e.quantitative_demand([dict(sku='SKU1', warehouse_id='South', unit='pcs',
              movement_date='2026-09-01', is_primary_verified=False,
              movement_type='issue_to_customer', qty=3, source_id='i1')], sku='SKU1',
              warehouse_id='South', unit='pcs', period_start='2026-09-01',
              period_end='2026-09-01', coverage_days=['2026-09-01'])
        self.assertFalse(r['complete'])
        self.assertIn('movement_not_primary_verified', r['reasons'])

    def test_sales_forecast_not_from_partial_history(self):
        r = e.quantitative_demand([], sku='a', warehouse_id='b', unit='pcs',
                 period_start='2026-09-01', period_end='2026-09-30',
                 coverage_days=['2026-09-01'])
        f = e.baseline_demand_forecast(r, stock_available=10, stock_verified=True, stock_unit='pcs')
        self.assertIsNone(f['expected_14d'])
        self.assertIsNone(f['purchase_order'])

    def test_sales_baseline_backtest_on_verified_daily_coverage(self):
        from datetime import date, timedelta
        days = [(date(2026, 9, 1) + timedelta(days=i)).isoformat() for i in range(50)]
        rows = [dict(sku='a', warehouse_id='b', unit='pcs', movement_date=d,
                is_primary_verified=True, movement_type='issue_to_customer', qty=2,
                source_id='sale-' + d) for d in days]
        r = e.quantitative_demand(rows, sku='a', warehouse_id='b', unit='pcs',
                     period_start=days[0], period_end=days[-1], coverage_days=days)
        f = e.baseline_demand_forecast(r, stock_available=40,
                                      stock_verified=True, stock_unit='pcs')
        self.assertEqual(f['expected_14d'], '28.00')
        self.assertEqual(f['expected_30d'], '60.00')
        self.assertEqual(f['backtest']['absolute_error_units'], '0.00')
        self.assertIsNone(f['purchase_order'])

    def test_forecast_missing_stock_not_valid(self):
        from datetime import date, timedelta
        days = [(date(2026, 9, 1) + timedelta(days=i)).isoformat() for i in range(28)]
        r = e.quantitative_demand([], sku='a', warehouse_id='b', unit='pcs',
                   period_start=days[0], period_end=days[-1], coverage_days=days)
        self.assertIsNone(e.baseline_demand_forecast(r, stock_available=None,
            stock_verified=False, stock_unit='pcs')['expected_30d'])

    def test_draft_is_not_executable_and_unique_to_account(self):
        params = dict(domain='avito', object_id='listing_123', action_kind='edit_title',
                      before={'title':'Old'}, after={'title':'New'},
                      evidence_refs=['metric_42'], expected_kpi='more contacts',
                      rationale='verified comparison')
        a = e.make_draft(account_id='factory', **params)
        b = e.make_draft(account_id='felicepro', **params)
        self.assertNotEqual(a['proposal_id'], b['proposal_id'])
        self.assertEqual(a['approval_status'], 'draft')
        self.assertIsNone(a['approval_token'])
        self.assertFalse(a['execution_enabled'])

    def test_draft_needs_real_diff(self):
        with self.assertRaises(e.EvidenceError):
            e.make_draft(domain='direct', account_id='a', object_id='group', action_kind='edit',
                         before={'x':1}, after={'x':1}, evidence_refs=['ref'],
                         expected_kpi='contacts', rationale='reason')

    def test_invalid_calendar_window(self):
        with self.assertRaises(e.EvidenceError):
            e.avito_account_contacts([], account_id='a', period_start='2026-10-10',
                period_end='2026-09-09', coverage_days=[])


if __name__ == '__main__':
    unittest.main()