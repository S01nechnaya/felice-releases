import unittest
from dataclasses import replace
from approval_contract import (ActionKind, AuthorizationError, Approval,
                               LocalClaimDemo, Preflight, Proposal, Scope, authorize)
from business_direction import Listing, DailyMetric, classify, pages, direction_totals

class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope(1, 123, listing_id='8261701234', chat_id='chat77')
        self.proposal = Proposal('operation1', ActionKind.SEND_CLIENT_MESSAGE, self.scope,
            {'text': 'Подскажите размеры кухни', 'last_inbound_message_id': 'in5'}, ('e1',))
        self.grant = Approval('manager14', 'manager', self.proposal.digest(), 100, 200)
        self.ctx = Preflight(self.scope, 150, frozenset({(1, 123)}), True, True, True,
                             latest_inbound_message_id='in5', saved_only=False)

    def test_controlled_message(self):
        self.assertEqual(authorize(self.proposal, self.grant, self.ctx), self.proposal.digest())

    def test_default_deny(self):
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, self.grant, replace(self.ctx, saved_only=True))
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, self.grant, replace(self.ctx, writes_enabled=False))

    def test_conversation_changed(self):
        with self.assertRaisesRegex(AuthorizationError, 'stale'):
            authorize(self.proposal, self.grant, replace(self.ctx, latest_inbound_message_id='in6'))

    def test_accounts_not_interchangeable(self):
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, self.grant, replace(self.ctx,
                scope=replace(self.scope, account_external_id=999)))

    def test_payload_change_revokes_approval(self):
        revised = replace(self.proposal, payload={'text':'Другое предложение',
                                                 'last_inbound_message_id':'in5'})
        with self.assertRaisesRegex(AuthorizationError, 'changed'):
            authorize(revised, self.grant, self.ctx)

    def test_approval_expires(self):
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, self.grant, replace(self.ctx, now=201))

    def test_agent_cannot_self_approve(self):
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, replace(self.grant, actor='agent'), self.ctx)

    def test_no_unknown_api_capability(self):
        with self.assertRaises(AuthorizationError):
            authorize(self.proposal, self.grant, replace(self.ctx, api_available=False))

    def test_promotion_quote_and_budget(self):
        p = Proposal('promo1', ActionKind.START_PROMOTION, self.scope,
            {'service_id':'serviceX', 'period_end':'2026-12-20',
             'quoted_charge_kopeks':1500, 'max_charge_kopeks':1600}, ('e2',))
        approval = Approval('admin', 'admin', p.digest(), 100, 200)
        ctx = replace(self.ctx, quote_verified=True,
                      account_budget_remaining_kopeks=2000, spend_ceiling_kopeks=1600)
        self.assertEqual(authorize(p, approval, ctx), p.digest())
        with self.assertRaises(AuthorizationError):
            authorize(p, approval, replace(ctx, quote_verified=False))
        with self.assertRaises(AuthorizationError):
            authorize(p, approval, replace(ctx, spend_ceiling_kopeks=1000))
        with self.assertRaises(AuthorizationError):
            authorize(p, approval, replace(ctx, account_budget_remaining_kopeks=500))
        with self.assertRaises(AuthorizationError):
            authorize(p, replace(approval, role='manager'), ctx)

    def test_double_execution_claim(self):
        registry = LocalClaimDemo()
        registry.claim(self.proposal.digest())
        with self.assertRaisesRegex(AuthorizationError, 'Already claimed'):
            registry.claim(self.proposal.digest())

class DirectionTests(unittest.TestCase):
    def test_title_only_not_confirmed(self):
        x = classify(Listing('1', 'Кухни на заказ'))
        self.assertEqual(x.direction, 'kitchens')
        self.assertFalse(x.confirmed)
        self.assertEqual(classify(Listing('2', 'Кромщик на мебельную фабрику')).direction, 'jobs')

    def test_unclassified_not_assumed_kitchens(self):
        listings = [Listing(str(i), 'Стол') for i in range(1, 828)] + [Listing('828', 'Кромщик')]
        got = direction_totals(listings, [], 'kitchens', {'2026-12-06'})
        self.assertEqual(len(got['unclassified_listing_ids']), 827)
        self.assertIsNone(got['total'])
        self.assertFalse(got['full_ranking_allowed'])

    def test_pagination_many_objects(self):
        listings = [Listing(str(i), 'Кухни') for i in range(828)]
        chunks = list(pages(listings, 50))
        self.assertEqual(len(chunks), 17)
        self.assertEqual(sum(map(len, chunks)), 828)

    def test_confirmed_zero_not_missing(self):
        items = [Listing('x', 'Кухни', confirmed_direction='kitchens')]
        m = [DailyMetric('x', '2026-12-06', n, v, True)
             for n, v in [('views',0),('contacts',0),('spend_kopeks',0)]]
        got = direction_totals(items, m, 'kitchens', {'2026-12-06'}, inventory_complete=True)
        self.assertTrue(got['full_ranking_allowed'])
        self.assertEqual(got['total']['views'], 0)

    def test_inventory_must_be_confirmed(self):
        items = [Listing('x', 'Кухни', confirmed_direction='kitchens')]
        m = [DailyMetric('x', '2026-12-06', n, 0, True)
             for n in ('views','contacts','spend_kopeks')]
        self.assertFalse(direction_totals(items, m, 'kitchens', {'2026-12-06'})['full_ranking_allowed'])

    def test_missing_field_never_full_ranking(self):
        items = [Listing('x', 'Кухни', 'kitchens')]
        m = [DailyMetric('x', '2026-12-06', 'views', 2, True)]
        self.assertFalse(direction_totals(items, m, 'kitchens', {'2026-12-06'},
                                          inventory_complete=True)['full_ranking_allowed'])

    def test_duplicates_cannot_certify_metric(self):
        items = [Listing('x', 'Кухни', 'kitchens')]
        m = [DailyMetric('x', '2026-12-06', n, 2, True)
             for n in ('views','contacts','spend_kopeks')]
        self.assertFalse(direction_totals(items, m+m[:1], 'kitchens', {'2026-12-06'},
                                          inventory_complete=True)['full_ranking_allowed'])

if __name__ == '__main__':
    unittest.main()
