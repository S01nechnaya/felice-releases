"""Prototype: account-scoped, manager-reviewed dialogue training examples.

No chat API, language-model generation, training of model weights or automatic
rule activation. Do not copy raw user chats into shared strategy memories.
"""
from dataclasses import dataclass
import re
from typing import Iterable

_EMAIL = re.compile(r'(?<![\\w.+-])[\\w.+-]+@[\\w.-]+\\.[A-Za-z]{2,}(?!\\w)')
_PHONE = re.compile(r'(?<!\\w)(?:\\+?\\d[\\s\\-()]*){10,15}(?!\\w)')
_RULE_TAGS = frozenset({
    'ask_dimensions', 'clarify_product', 'avoid_unverified_price',
    'avoid_unverified_deadline', 'explain_measurement', 'tone_shorter',
    'tone_friendlier', 'handoff_complaint', 'system_message_guard',
})

def scrub_training_text(text: str) -> str:
    """Best-effort redaction; production requires stronger PII controls."""
    return _PHONE.sub('[телефон]', _EMAIL.sub('[email]', text)).strip()[:1000]

@dataclass(frozen=True)
class Feedback:
    account_internal_id: int
    account_external_id: int
    chat_id: str
    listing_id: str
    inbound_message_id: str
    reason_tag: str
    manager_marked_for_training: bool
    manager_reviewed: bool
    safe_edited_reply: str
    outcome_verified: bool = False

    def __post_init__(self):
        if self.account_internal_id <= 0 or self.account_external_id <= 0:
            raise ValueError('Account IDs required')
        if self.reason_tag not in _RULE_TAGS:
            raise ValueError('Feedback reason must be allowlisted')
        if not self.chat_id or not self.listing_id or not self.inbound_message_id:
            raise ValueError('Dialog and listing scope required')

@dataclass(frozen=True)
class RuleCandidate:
    account_internal_id: int
    account_external_id: int
    reason_tag: str
    example_count: int
    distinct_chats: int
    examples: tuple[str, ...]
    state: str = 'awaiting_admin_approval'

def propose_rule(feedback: Iterable[Feedback], account_internal_id: int,
                 account_external_id: int, reason_tag: str,
                 min_chats: int = 3) -> RuleCandidate | None:
    """Propose, never activate, a rule supported by manager-selected examples."""
    if min_chats < 3 or reason_tag not in _RULE_TAGS:
        raise ValueError('Rule evidence policy invalid')
    seen_chats: set[str] = set()
    excerpts: list[str] = []
    for f in feedback:
        if (f.account_internal_id, f.account_external_id) != (
                account_internal_id, account_external_id):
            continue
        if f.reason_tag != reason_tag or not f.manager_marked_for_training or not f.manager_reviewed:
            continue
        if f.chat_id in seen_chats:
            continue
        sanitized = scrub_training_text(f.safe_edited_reply)
        if not sanitized:
            continue
        seen_chats.add(f.chat_id)
        excerpts.append(sanitized)
    if len(seen_chats) < min_chats:
        return None
    return RuleCandidate(account_internal_id, account_external_id, reason_tag,
                         len(excerpts), len(seen_chats), tuple(excerpts[:5]))
