"""PROTOTYPE ONLY — no Avito API transport. Not deployed in FELICE HUB.

Production must add server-side ACL, transactional durable idempotency and platform
capability checks. This file is a checked design contract, not an operator.
"""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
from typing import Any, Mapping

class ActionKind(str, Enum):
    CREATE_LISTING = 'create_listing'
    EDIT_LISTING = 'edit_listing'
    START_PROMOTION = 'start_promotion'
    CHANGE_PROMOTION = 'change_promotion'
    STOP_PROMOTION = 'stop_promotion'
    SEND_CLIENT_MESSAGE = 'send_client_message'

class AuthorizationError(ValueError):
    """External action must not run."""

@dataclass(frozen=True)
class Scope:
    account_internal_id: int
    account_external_id: int
    listing_id: str = ''
    chat_id: str = ''

    def __post_init__(self):
        if self.account_internal_id <= 0 or self.account_external_id <= 0:
            raise AuthorizationError('Both account identities are required')

@dataclass(frozen=True)
class Proposal:
    action_id: str
    kind: ActionKind
    scope: Scope
    payload: Mapping[str, Any]
    evidence_ids: tuple[str, ...]

    def digest(self) -> str:
        value = {'action_id': self.action_id, 'kind': self.kind.value,
                 'scope': vars(self.scope), 'payload': self.payload,
                 'evidence_ids': sorted(self.evidence_ids)}
        return hashlib.sha256(json.dumps(value, ensure_ascii=False,
            sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()

@dataclass(frozen=True)
class Approval:
    actor: str
    role: str
    digest: str
    approved_at: int
    expires_at: int

@dataclass(frozen=True)
class Preflight:
    scope: Scope
    now: int
    permitted_account_ids: frozenset[tuple[int, int]]
    writes_enabled: bool = False
    api_available: bool = False
    base_revision_current: bool = False
    quote_verified: bool = False
    account_budget_remaining_kopeks: int = 0
    spend_ceiling_kopeks: int = 0
    latest_inbound_message_id: str = ''
    saved_only: bool = True

PAID = {ActionKind.START_PROMOTION, ActionKind.CHANGE_PROMOTION}
MESSAGES = {ActionKind.SEND_CLIENT_MESSAGE}
REQUIRES_LISTING = {ActionKind.CREATE_LISTING, ActionKind.EDIT_LISTING,
    ActionKind.START_PROMOTION, ActionKind.CHANGE_PROMOTION, ActionKind.STOP_PROMOTION}

def authorize(proposal: Proposal, approval: Approval, preflight: Preflight) -> str:
    """Validate a one-action claim. NO actual sending, publishing or spending."""
    if preflight.saved_only or not preflight.writes_enabled:
        raise AuthorizationError('External changes disabled')
    if not preflight.api_available:
        raise AuthorizationError('Avito capability not verified')
    if proposal.scope != preflight.scope or (
        proposal.scope.account_internal_id, proposal.scope.account_external_id
    ) not in preflight.permitted_account_ids:
        raise AuthorizationError('Account/object mismatch')
    if not approval.actor or approval.actor.lower() in {'agent', 'bot', 'system'}:
        raise AuthorizationError('Human approver required')
    if approval.digest != proposal.digest():
        raise AuthorizationError('Proposal changed after approval')
    if not approval.approved_at <= preflight.now <= approval.expires_at:
        raise AuthorizationError('Approval expired or not yet valid')
    if not preflight.base_revision_current:
        raise AuthorizationError('Source revision changed')
    if proposal.kind in REQUIRES_LISTING and not proposal.scope.listing_id:
        raise AuthorizationError('Listing identity required')
    if proposal.kind in MESSAGES:
        if approval.role not in {'manager', 'admin'}:
            raise AuthorizationError('Message requires an account manager')
        if not proposal.scope.chat_id or not isinstance(proposal.payload.get('text'), str):
            raise AuthorizationError('Chat and text required')
        if not proposal.payload.get('text', '').strip():
            raise AuthorizationError('Empty message')
        if not proposal.payload.get('last_inbound_message_id') or (
            proposal.payload['last_inbound_message_id'] != preflight.latest_inbound_message_id
        ):
            raise AuthorizationError('Conversation changed: draft stale')
    elif approval.role != 'admin':
        raise AuthorizationError('Admin approval required for listings and promotions')
    if proposal.kind in PAID:
        if not preflight.quote_verified:
            raise AuthorizationError('Promotion price not verified')
        quote = proposal.payload.get('quoted_charge_kopeks')
        ceiling = proposal.payload.get('max_charge_kopeks')
        if not isinstance(quote, int) or isinstance(quote, bool) or quote <= 0:
            raise AuthorizationError('Quote must be positive integer kopeks')
        if not isinstance(ceiling, int) or isinstance(ceiling, bool) or ceiling <= 0:
            raise AuthorizationError('Spend limit required')
        if not (quote <= ceiling <= preflight.spend_ceiling_kopeks):
            raise AuthorizationError('Promotion exceeds approved ceiling')
        if quote > preflight.account_budget_remaining_kopeks:
            raise AuthorizationError('Insufficient account budget')
        if not proposal.payload.get('service_id') or not proposal.payload.get('period_end'):
            raise AuthorizationError('Exact promotion service and period required')
    return proposal.digest()

class LocalClaimDemo:
    """In-memory only; production requires unique DB constraint + transaction."""
    def __init__(self):
        self._claimed: set[str] = set()

    def claim(self, digest: str) -> None:
        if digest in self._claimed:
            raise AuthorizationError('Already claimed; never retry payment/send blindly')
        self._claimed.add(digest)
