"""Real 0.9.81 executor integration with 0.9.82 evidence-only priorities."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

APP = Path(__file__).resolve().parents[1] / 'felice_private' / 'hub' / 'app'
sys.path.insert(0, str(APP))
import agent_management as engine
from test_management_execution import database, setup_avito, actor, request, broker_callback, PERIODS


class PriorityIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.con = database()

    def tearDown(self):
        self.con.close()

    def test_account_growth_does_not_certify_furniture_leads(self):
        setup_avito(self.con)
        who, req = actor(), request('avito', objects=['501', '502'])
        totals = {(PERIODS[0]['from'], 'views'): 459,
                  (PERIODS[0]['from'], 'contacts'): 13,
                  (PERIODS[0]['from'], 'spend'): 4843.56,
                  (PERIODS[1]['from'], 'views'): 842,
                  (PERIODS[1]['from'], 'contacts'): 58,
                  (PERIODS[1]['from'], 'spend'): 10592.96}
        out = engine.run_management(self.con, req, 'Оцени рекламу кухни', who,
            {'avito.metrics_quality': broker_callback(who, totals=totals)})
        self.assertEqual(out['validation_errors'], [])
        review = out['strategy_review']
        self.assertIn('13 → 58', review['headline'])
        self.assertIn('отдельно не подтверждено', review['headline'])
        self.assertIn('Управленческий вывод:', out['answer'])
        self.assertIn('Приоритетные предложения', out['answer'])
        self.assertEqual([x['priority'] for x in review['priorities']], list(range(1, len(review['priorities'])+1)))
        self.assertTrue(all(x['external_writes_enabled'] is False for x in review['priorities']))
        self.assertEqual(out['proposal']['strategy_review'], review)
        self.assertEqual(engine.validate_execution(out, engine.scope_for_request(req), who['user_id']), [])

    def test_unsupported_account_comparison_never_invents_growth(self):
        setup_avito(self.con)
        who, req = actor(), request('avito')
        out = engine.run_management(self.con, req, 'Анализ', who,
            {'avito.metrics_quality': broker_callback(who, confirmed=False)})
        self.assertEqual(out['validation_errors'], [])
        self.assertIn('не подтверждено', out['strategy_review']['headline'])
        self.assertEqual(out['strategy_review']['account_comparisons'], [])

    def test_direct_and_metrica_recommend_draft_not_budget_change(self):
        who, req = actor(), request('yandex_direct')
        self.con.execute('INSERT INTO hub_accounts VALUES(?,?,?,?)',
                         (17, 'yandex_direct', 'account-A', 'Direct'))
        self.con.execute('INSERT INTO hub_yandex_search_query_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (17, '2026-10-01', 'hash', 'c1', 'Kitchens', 'петли для мебели',
             '', 'PHRASE', 100, 8, 120, 0, '2026-10-05'))
        out = engine.run_management(self.con, req, 'Проверь стратегию', who, {})
        self.assertEqual(out['validation_errors'], [])
        self.assertEqual(out['strategy_review']['domain'], 'direct')
        self.assertIn('разные показатели', out['strategy_review']['headline'])
        self.assertTrue(any(x['code'] == 'direct_goal_quality' for x in out['strategy_review']['priorities']))
        self.assertFalse(any(x.get('external_writes_enabled') for x in out['strategy_review']['priorities']))

    def test_sales_cannot_claim_paid_margin_without_dds(self):
        who, req = actor(), request('sales')
        self.con.execute('INSERT INTO hub_sales_lines VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (1, 'order1', '2026-10-01', 'sku-1', 'A', 'Kitchen', 1,
             None, None, 1000, None, '2026-10-05', '2026-10-05'))
        out = engine.run_management(self.con, req, 'Продажи', who, {})
        self.assertEqual(out['validation_errors'], [])
        codes = [x['code'] for x in out['strategy_review']['priorities']]
        self.assertIn('sales_payment_reconciliation', codes)
        self.assertIn('sales_cost_verification', codes)
        self.assertIn('не подтверждают оплаченные', out['strategy_review']['headline'])

    def test_forgery_or_cross_card_change_is_blocked(self):
        setup_avito(self.con)
        who, req = actor(), request('avito')
        original = engine.run_management(self.con, req, 'Проверь', who,
            {'avito.metrics_quality': broker_callback(who)})
        self.assertEqual(original['validation_errors'], [])
        forged = deepcopy(original)
        forged['strategy_review']['priorities'][0]['external_writes_enabled'] = True
        self.assertIn('strategy_review_evidence_mismatch', engine.validate_execution(
            forged, engine.scope_for_request(req), who['user_id']))
        forged = deepcopy(original)
        forged['proposal']['strategy_review']['priorities'][0]['action'] = 'Оплатить без согласования'
        self.assertIn('strategy_card_mismatch', engine.validate_execution(
            forged, engine.scope_for_request(req), who['user_id']))


if __name__ == '__main__':
    unittest.main()
