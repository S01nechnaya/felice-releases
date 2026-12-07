"""Regression gates for cross-source, sales and campaign contracts.

No external business action is performed by these tests.
"""
from dataclasses import replace
from decimal import Decimal
import unittest

from unified_contract import (
    Action, Attribution, ContractError, Direction, EvidenceState, Fact,
    HumanApproval, LearningRule, PaidOrder, Proposal, Scope, ServerPreflight,
    Source, compare, confirmed_paid_margin, rule_eligible, validate_only,
)


class EvidenceContractTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope(Source.AVITO, "felice", "factory", Direction.KITCHENS,
                           "account", "factory")

    def fact(self, **kw):
        base = dict(scope=self.scope, metric="contacts", definition_version="v1",
                    unit="count", period_start="2026-11-09",
                    period_end="2026-11-22", expected_days=14, confirmed_days=14,
                    state=EvidenceState.VERIFIED, value=13,
                    evidence_id="avito-13d")
        base.update(kw)
        return Fact(**base)

    def test_correct_complete_comparison(self):
        previous = self.fact()
        latest = self.fact(period_start="2026-11-23", period_end="2026-12-06",
                           value=58, evidence_id="avito-58d")
        comparison = compare(previous, latest)
        self.assertEqual(comparison.change, 45)
        self.assertEqual(comparison.percentage_change.quantize(Decimal("0.1")), Decimal("346.2"))

    def test_wrong_reported_period_length_rejected(self):
        with self.assertRaises(ContractError):
            self.fact(expected_days=15, confirmed_days=15)

    def test_missing_is_not_zero(self):
        with self.assertRaises(ContractError):
            self.fact(state=EvidenceState.MISSING, confirmed_days=0, value=0)
        got = self.fact(state=EvidenceState.MISSING, confirmed_days=0, value=None)
        with self.assertRaises(ContractError):
            compare(got, self.fact(period_start="2026-11-23",
                                   period_end="2026-12-06"))

    def test_verified_zero_keeps_undefined_percentage(self):
        old = self.fact(value=0)
        new = self.fact(value=1, period_start="2026-11-23",
                        period_end="2026-12-06")
        self.assertEqual(compare(old, new).change, 1)
        self.assertIsNone(compare(old, new).percentage_change)

    def test_same_label_from_other_source_not_comparable(self):
        old = self.fact()
        other_scope = replace(self.scope, source=Source.DIRECT)
        new = self.fact(scope=other_scope, value=58,
                        period_start="2026-11-23", period_end="2026-12-06")
        with self.assertRaises(ContractError):
            compare(old, new)

    def test_account_totals_not_direction_totals(self):
        old = self.fact()
        kitchen_scope = replace(self.scope, object_kind="business_direction",
                                object_id="kitchens")
        other = self.fact(scope=kitchen_scope, value=5,
                          period_start="2026-11-23", period_end="2026-12-06")
        with self.assertRaises(ContractError):
            compare(old, other)

    def test_metrika_goal_not_verified_crm_lead(self):
        metri_scope = Scope(Source.METRIKA, "felice", "counter1", Direction.KITCHENS,
                            "goal", "goal123")
        old = self.fact(scope=metri_scope, metric="goal_reaches", value=12)
        crm_scope = Scope(Source.SALES, "felice", "crm", Direction.KITCHENS,
                          "lead", "lead45")
        latest = self.fact(scope=crm_scope, metric="qualified_leads", value=9,
                           period_start="2026-11-23", period_end="2026-12-06")
        with self.assertRaises(ContractError):
            compare(old, latest)

    def test_sales_payment_and_cost_require_proofs(self):
        attribution = Attribution("felice", "lead42", "order88", Source.AVITO,
                                  "factory", "link-proof", True)
        paid = PaidOrder("felice", "order88", 100000, Source.FINANCE,
                         "dds-txn", 65000, "cost-proof", True, True)
        self.assertEqual(confirmed_paid_margin(attribution, paid), 35000)
        with self.assertRaises(ContractError):
            confirmed_paid_margin(replace(attribution, independently_verified=False), paid)
        with self.assertRaises(ContractError):
            confirmed_paid_margin(attribution, replace(paid, paid_in_full=False))
        with self.assertRaises(ContractError):
            confirmed_paid_margin(attribution, replace(paid, cost_kopeks=None))
        with self.assertRaises(ContractError):
            confirmed_paid_margin(attribution, replace(paid, payment_source=Source.SALES))
        with self.assertRaises(ContractError):
            confirmed_paid_margin(attribution, replace(paid, order_id="order99"))


class ApprovalContractTests(unittest.TestCase):
    def setUp(self):
        self.scope = Scope(Source.DIRECT, "felice", "direct-customer",
                           Direction.KITCHENS, "campaign", "campaign7")
        self.proposal = Proposal("fix_strategy", self.scope,
                                 Action.DIRECT_CHANGE_STRATEGY,
                                 {"strategy": "conversions",
                                  "maximum_spend_kopeks": 25000},
                                 ("saved-direct-report",),
                                 "Qualified kitchen leads", "Verify campaign state")
        self.approval = HumanApproval("admin1", "admin",
                                      self.proposal.payload_digest(), 100, 200)
        self.preflight = ServerPreflight(
            current_scope=self.scope, current_at=150,
            account_permission_verified=True,
            source_capability_verified=True,
            source_revision_unchanged=True, external_writes_enabled=True,
            source_action_enabled=True, saved_only=False, no_changes=False,
            price_verified=True, approved_budget_kopeks=30000,
            account_budget_remaining_kopeks=50000)

    def test_validated_direct_budget_still_no_transport(self):
        self.assertEqual(validate_only(self.proposal, self.approval, self.preflight),
                         self.proposal.payload_digest())

    def test_read_only_rejects_approved_direct_change(self):
        with self.assertRaises(ContractError):
            validate_only(self.proposal, self.approval,
                          replace(self.preflight, saved_only=True))
        with self.assertRaises(ContractError):
            validate_only(self.proposal, self.approval,
                          replace(self.preflight, no_changes=True))

    def test_no_permission_no_actual_capability(self):
        for name in ("account_permission_verified", "source_capability_verified",
                     "source_revision_unchanged", "source_action_enabled",
                     "external_writes_enabled"):
            with self.subTest(field=name), self.assertRaises(ContractError):
                validate_only(self.proposal, self.approval,
                              replace(self.preflight, **{name: False}))

    def test_cross_domain_action_not_allowed(self):
        with self.assertRaises(ContractError):
            Proposal("x", self.scope, Action.AVITO_PAID_PROMOTION, {},
                     ("proof",), "new contacts", "verify")
        with self.assertRaises(ContractError):
            validate_only(self.proposal, self.approval,
                          replace(self.preflight,
                                  current_scope=replace(self.scope, source=Source.AVITO)))
        with self.assertRaises(ContractError):
            validate_only(self.proposal, self.approval,
                          replace(self.preflight,
                                  current_scope=replace(self.scope, account_id="another")))

    def test_exact_payload_and_valid_approval(self):
        changed = replace(self.proposal, payload={"strategy":"clicks",
                                                  "maximum_spend_kopeks":25000})
        with self.assertRaises(ContractError):
            validate_only(changed, self.approval, self.preflight)
        with self.assertRaises(ContractError):
            validate_only(self.proposal, replace(self.approval, valid_until=140),
                          self.preflight)
        with self.assertRaises(ContractError):
            validate_only(self.proposal, replace(self.approval, person_id="agent"),
                          self.preflight)

    def test_direct_cost_limit_blocks(self):
        for opts in ({"approved_budget_kopeks":24000},
                     {"account_budget_remaining_kopeks":24000},
                     {"price_verified":False}):
            with self.assertRaises(ContractError):
                validate_only(self.proposal, self.approval,
                              replace(self.preflight, **opts))

    def test_manager_cannot_change_campaign(self):
        with self.assertRaises(ContractError):
            validate_only(self.proposal, replace(self.approval, role="manager"),
                          self.preflight)

    def test_sales_manager_may_propose_followup_not_confirm_lead(self):
        sales_scope = Scope(Source.SALES, "felice", "crm",
                            Direction.KITCHENS, "lead", "lead22")
        task = Proposal("followup", sales_scope, Action.CRM_FOLLOWUP,
                        {"next_call":"call customer"}, ("lead-proof",),
                        "Manager contacts lead", "Task saved")
        grant = HumanApproval("manager1", "manager", task.payload_digest(), 100, 200)
        preflight = replace(self.preflight, current_scope=sales_scope,
                            price_verified=False)
        self.assertEqual(validate_only(task, grant, preflight), task.payload_digest())
        update = replace(task, action=Action.CRM_LEAD_UPDATE)
        with self.assertRaises(ContractError):
            validate_only(update, replace(grant, payload_digest=update.payload_digest()),
                          preflight)

    def test_avito_reply_invalidated_by_new_inbound(self):
        scope = Scope(Source.AVITO, "felice", "factory",
                      Direction.KITCHENS, "chat", "chat3")
        p = Proposal("reply3", scope, Action.AVITO_SEND_REPLY,
                     {"text":"Подскажите размеры", "last_inbound_message_id":"m5"},
                     ("chat-proof",), "Clarify size", "Sent once")
        grant = HumanApproval("manager1", "manager", p.payload_digest(), 100, 200)
        pref = replace(self.preflight, current_scope=scope,
                       current_inbound_message_id="m5", price_verified=False)
        self.assertEqual(validate_only(p, grant, pref), p.payload_digest())
        with self.assertRaises(ContractError):
            validate_only(p, grant,
                          replace(pref, current_inbound_message_id="m6"))


class LearningScopeTests(unittest.TestCase):
    def test_no_leakage_across_sources_accounts_or_directions(self):
        rule = LearningRule(Source.AVITO, "felice", "factory",
                            Direction.KITCHENS, "r1", "1", True, "approval123")
        scope = Scope(Source.AVITO, "felice", "factory", Direction.KITCHENS,
                      "chat", "chat1")
        self.assertTrue(rule_eligible(rule, scope))
        for changed in (
            replace(scope, source=Source.DIRECT),
            replace(scope, account_id="felicepro"),
            replace(scope, direction=Direction.WARDROBES),
            replace(scope, tenant_id="othercompany")
        ):
            self.assertFalse(rule_eligible(rule, changed))
        self.assertFalse(rule_eligible(replace(rule, approved=False), scope))
        self.assertFalse(rule_eligible(replace(rule, approval_evidence_id=""), scope))


if __name__ == "__main__":
    unittest.main()
