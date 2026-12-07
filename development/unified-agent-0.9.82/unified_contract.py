"""FELICE Agent 0.9.82 — isolated cross-domain evidence and approval contract.

DEVELOPMENT PROTOTYPE ONLY. NO HTTP, CRM/database writes or executable actions.
All status checks require trusted server-side source readers in production.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal
from enum import Enum
from hashlib import sha256
import json
from typing import Any, Mapping


class ContractError(ValueError):
    """The evidence or simulated preflight is insufficient."""


class Source(str, Enum):
    AVITO = "avito"
    DIRECT = "direct"
    METRIKA = "metrika"
    SALES = "sales"
    FINANCE = "finance"


class Direction(str, Enum):
    KITCHENS = "kitchens"
    WARDROBES = "wardrobes"
    OTHER_FURNITURE = "other_furniture"
    JOBS = "jobs"
    UNKNOWN = "unclassified"


class EvidenceState(str, Enum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    MISSING = "missing"
    ERROR = "error"


@dataclass(frozen=True)
class Scope:
    source: Source
    tenant_id: str
    account_id: str
    direction: Direction
    object_kind: str
    object_id: str

    def __post_init__(self):
        if not all([self.tenant_id, self.account_id, self.object_kind, self.object_id]):
            raise ContractError("Complete tenant/account/object identity is mandatory")


@dataclass(frozen=True)
class Fact:
    scope: Scope
    metric: str
    definition_version: str
    unit: str
    period_start: str
    period_end: str
    expected_days: int
    confirmed_days: int
    state: EvidenceState
    value: int | None
    evidence_id: str

    def __post_init__(self):
        if not self.metric or not self.definition_version or not self.unit:
            raise ContractError("Metric definition and units required")
        try:
            start, end = date.fromisoformat(self.period_start), date.fromisoformat(self.period_end)
        except (ValueError, TypeError) as exc:
            raise ContractError("Invalid ISO period") from exc
        if start > end or (end - start).days + 1 != self.expected_days:
            raise ContractError("Invalid period or declared coverage")
        if self.expected_days <= 0 or not 0 <= self.confirmed_days <= self.expected_days:
            raise ContractError("Coverage invalid")
        if self.state is not EvidenceState.VERIFIED and self.value is not None:
            raise ContractError("Incomplete fact must not masquerade as a number")
        if self.state is EvidenceState.VERIFIED and (
            self.confirmed_days != self.expected_days or self.value is None
        ):
            raise ContractError("Verified metric requires complete coverage and value")
        if self.value is not None and (not isinstance(self.value, int) or isinstance(self.value, bool)):
            raise ContractError("Non-integer source amount/count")
        if not self.evidence_id:
            raise ContractError("Evidence reference mandatory")


@dataclass(frozen=True)
class Comparison:
    metric: str
    previous: int
    current: int
    change: int
    percentage_change: Decimal | None


def compare(first: Fact, second: Fact) -> Comparison:
    """Compare only complete, same-grain, same-meaning observations."""
    attrs = ("scope", "metric", "definition_version", "unit", "expected_days")
    if any(getattr(first, name) != getattr(second, name) for name in attrs):
        raise ContractError("Scopes, definitions, units and period lengths must match")
    if first.state is not EvidenceState.VERIFIED or second.state is not EvidenceState.VERIFIED:
        raise ContractError("Partial data cannot substantiate comparison")
    if not first.period_end < second.period_start:
        raise ContractError("Periods must be disjoint and chronological")
    change = second.value - first.value
    ratio = (Decimal(change) * 100 / Decimal(first.value)) if first.value else None
    return Comparison(first.metric, first.value, second.value, change, ratio)


@dataclass(frozen=True)
class Attribution:
    """A verified lead/order link, not an inferred matching phone number."""
    tenant_id: str
    lead_id: str
    order_id: str
    source: Source
    source_account_id: str
    link_evidence_id: str
    independently_verified: bool


@dataclass(frozen=True)
class PaidOrder:
    tenant_id: str
    order_id: str
    received_kopeks: int | None
    payment_source: Source
    payment_evidence_id: str
    cost_kopeks: int | None
    cost_evidence_id: str
    dds_reconciled: bool = False
    paid_in_full: bool = False


def confirmed_paid_margin(attribution: Attribution, order: PaidOrder) -> int:
    """No sales result without explicit link + payment/cost provenance."""
    if not attribution.independently_verified or not attribution.link_evidence_id:
        raise ContractError("Attribution not verified")
    if (attribution.tenant_id, attribution.order_id) != (order.tenant_id, order.order_id):
        raise ContractError("Order identity mismatch")
    if order.payment_source is not Source.FINANCE or not order.payment_evidence_id:
        raise ContractError("Payment must be proven by FINANCE/DDS")
    if not order.dds_reconciled or not order.paid_in_full:
        raise ContractError("Paid order must have reconciled full payment")
    if not order.cost_evidence_id or order.cost_kopeks is None:
        raise ContractError("Missing verified cost: margin unknown")
    if order.received_kopeks is None or order.received_kopeks <= 0:
        raise ContractError("No confirmed paid amount")
    return order.received_kopeks - order.cost_kopeks


class Action(str, Enum):
    AVITO_PUBLISH = "avito_publish"
    AVITO_EDIT = "avito_edit"
    AVITO_PAID_PROMOTION = "avito_paid_promotion"
    AVITO_SEND_REPLY = "avito_send_reply"
    DIRECT_EDIT_AD = "direct_edit_ad"
    DIRECT_CHANGE_STRATEGY = "direct_change_strategy"
    DIRECT_CHANGE_BUDGET = "direct_change_budget"
    DIRECT_ADD_NEGATIVES = "direct_add_negative_keywords"
    DIRECT_PAUSE = "direct_pause_campaign"
    CRM_FOLLOWUP = "crm_create_followup_task"
    CRM_DRAFT_QUOTE = "crm_save_draft_quote"
    CRM_LEAD_UPDATE = "crm_update_lead"
    CRM_ORDER_UPDATE = "crm_update_order"


ACTION_SOURCE = {
    Action.AVITO_PUBLISH: Source.AVITO,
    Action.AVITO_EDIT: Source.AVITO,
    Action.AVITO_PAID_PROMOTION: Source.AVITO,
    Action.AVITO_SEND_REPLY: Source.AVITO,
    Action.DIRECT_EDIT_AD: Source.DIRECT,
    Action.DIRECT_CHANGE_STRATEGY: Source.DIRECT,
    Action.DIRECT_CHANGE_BUDGET: Source.DIRECT,
    Action.DIRECT_ADD_NEGATIVES: Source.DIRECT,
    Action.DIRECT_PAUSE: Source.DIRECT,
    Action.CRM_FOLLOWUP: Source.SALES,
    Action.CRM_DRAFT_QUOTE: Source.SALES,
    Action.CRM_LEAD_UPDATE: Source.SALES,
    Action.CRM_ORDER_UPDATE: Source.SALES,
}
FINANCIAL = {Action.AVITO_PAID_PROMOTION, Action.DIRECT_CHANGE_STRATEGY,
             Action.DIRECT_CHANGE_BUDGET}
MANAGER_ALLOWED = {Action.AVITO_SEND_REPLY, Action.CRM_FOLLOWUP, Action.CRM_DRAFT_QUOTE}


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    scope: Scope
    action: Action
    payload: Mapping[str, Any]
    evidence_ids: tuple[str, ...]
    expected_result: str
    completion_criterion: str

    def __post_init__(self):
        if ACTION_SOURCE[self.action] is not self.scope.source:
            raise ContractError("Action source does not match scoped source")
        if not self.proposal_id or not self.expected_result or not self.completion_criterion:
            raise ContractError("Unverifiable proposal")

    def payload_digest(self) -> str:
        value = {
            "proposal_id": self.proposal_id,
            "scope": {f.name: (getattr(self.scope, f.name).value
                              if isinstance(getattr(self.scope, f.name), Enum)
                              else getattr(self.scope, f.name)) for f in fields(self.scope)},
            "action": self.action.value,
            "payload": self.payload,
            "evidence_ids": sorted(self.evidence_ids),
            "expected_result": self.expected_result,
            "completion_criterion": self.completion_criterion,
        }
        try:
            canonical = json.dumps(value, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ContractError("Non-canonical proposal") from exc
        return sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class HumanApproval:
    person_id: str
    role: str
    payload_digest: str
    valid_from: int
    valid_until: int


@dataclass(frozen=True)
class ServerPreflight:
    """Assertions only; production must obtain these from server, not from input."""
    current_scope: Scope
    current_at: int
    account_permission_verified: bool = False
    source_capability_verified: bool = False
    source_revision_unchanged: bool = False
    external_writes_enabled: bool = False
    source_action_enabled: bool = False
    saved_only: bool = True
    no_changes: bool = True
    price_verified: bool = False
    approved_budget_kopeks: int = 0
    account_budget_remaining_kopeks: int = 0
    current_inbound_message_id: str = ""


def validate_only(proposal: Proposal, approval: HumanApproval,
                  preflight: ServerPreflight) -> str:
    """Returns a digest for tests; cannot trigger an external action."""
    if preflight.saved_only or preflight.no_changes:
        raise ContractError("Read-only request forbids writes")
    if not (preflight.external_writes_enabled and preflight.source_action_enabled):
        raise ContractError("Write switch disabled")
    if not all([preflight.account_permission_verified,
                preflight.source_capability_verified,
                preflight.source_revision_unchanged]):
        raise ContractError("Actual account capability/source preflight incomplete")
    if proposal.scope != preflight.current_scope:
        raise ContractError("Cross-source/account/object action blocked")
    if approval.person_id in ("", "agent", "system", "bot"):
        raise ContractError("A human approver required")
    if approval.role not in ({"manager", "admin"} if proposal.action in MANAGER_ALLOWED
                             else {"admin"}):
        raise ContractError("Approver lacks role")
    if not approval.valid_from <= preflight.current_at <= approval.valid_until:
        raise ContractError("Approval not current")
    digest = proposal.payload_digest()
    if approval.payload_digest != digest:
        raise ContractError("Payload changed since human approval")
    if proposal.action in FINANCIAL:
        amount = proposal.payload.get("maximum_spend_kopeks")
        if (not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0):
            raise ContractError("Validated monetary ceiling mandatory")
        if not preflight.price_verified:
            raise ContractError("Price, service or budget not verified")
        if (amount > preflight.approved_budget_kopeks or
            amount > preflight.account_budget_remaining_kopeks):
            raise ContractError("Insufficient budget or expired limit")
    if proposal.action is Action.AVITO_SEND_REPLY:
        original = proposal.payload.get("last_inbound_message_id")
        text = proposal.payload.get("text")
        if not (isinstance(original, str) and original
                and original == preflight.current_inbound_message_id
                and isinstance(text, str) and text.strip()):
            raise ContractError("Chat advanced or empty reply")
    return digest


@dataclass(frozen=True)
class LearningRule:
    source: Source
    tenant_id: str
    account_id: str
    direction: Direction
    rule_id: str
    version: str
    approved: bool
    approval_evidence_id: str


def rule_eligible(rule: LearningRule, scope: Scope) -> bool:
    """No cross-account or cross-domain transfer of unreviewed rules."""
    return bool(rule.approved and rule.approval_evidence_id
                and (rule.source, rule.tenant_id, rule.account_id, rule.direction) ==
                    (scope.source, scope.tenant_id, scope.account_id, scope.direction))
