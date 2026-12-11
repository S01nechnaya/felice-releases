"""FELICE HUB 1.0: show Direct contact evidence in management summaries.

No new capability/permissions, no queries, no external writes; only trusted
metrics from the already authorized management reader are eligible.
"""
from __future__ import annotations


def enhance(built: dict, result: dict) -> dict:
    scope = (result.get('execution') or {}).get('request_scope') or {}
    if scope.get('domain') != 'direct' or scope.get('source') != 'yandex_direct':
        return built
    ext, account = scope.get('account_external_id'), scope.get('account_id')
    if not ext or not isinstance(account, int):
        return built
    eligible: dict[tuple[str, str], set[int]] = {}
    for metric in (result.get('evidence') or {}).get('metrics', []):
        if not isinstance(metric, dict) or metric.get('definition_id') != 'direct.confirmed_contacts.v1':
            continue
        if (metric.get('account_external_id') != ext or metric.get('account_id') != account or
                metric.get('source') != 'yandex_direct' or metric.get('state') != 'verified'):
            continue
        coverage = metric.get('coverage') or {}
        if (coverage.get('complete') is not True or coverage.get('truncated') is True or
                not isinstance(metric.get('value'), int) or isinstance(metric['value'], bool) or metric['value'] < 0):
            continue
        period = metric.get('period') or {}
        start, end = period.get('from'), period.get('to')
        if isinstance(start,str) and isinstance(end,str) and start <= end:
            eligible.setdefault((start,end),set()).add(metric['value'])
    if not eligible or any(len(v)!=1 for v in eligible.values()):
        return built  # Conflicting proof MUST NOT override the conservative baseline.
    requested = scope.get('periods') or []
    wanted = [(p.get('from'),p.get('to')) for p in requested if isinstance(p,dict)]
    if not wanted or any(p not in eligible for p in wanted):
        return built
    counts=[next(iter(eligible[p])) for p in wanted]
    if len(wanted)==1:
        text = f'Директ: подтверждённые обращения выбранного рекламного аккаунта за {wanted[0][0]}—{wanted[0][1]}: {counts[0]}.'
    elif len(wanted)==2:
        text = f'Директ: подтверждённые обращения выбранного аккаунта {counts[0]} → {counts[1]} за выбранные периоды.'
    else:
        return built
    changed = dict(built)
    changed['headline'] = text + ' Основание: проверенные события формы, квиза и атрибутированных звонков с полным покрытием.'
    changed['verified_direct_contacts'] = [{'period':{'from':p[0],'to':p[1]},'count':v}
                                          for p,v in zip(wanted,counts)]
    changed['read_only'] = True
    changed['external_writes_performed'] = False
    return changed


# An object-specific proposal is independent of whether the Direct contact
# source has full coverage. Its status remains draft/not executable.
from hub1_proposals import enhance_proposals as _enhance_object_proposals
from hub1_interim_goals import append_interim_goals as _append_interim_goals
from hub1_inventory_enhance import enhance_inventory as _enhance_inventory
from hub1_approved_experience import enhance as _enhance_approved_experience
from hub1_management_view import attach_review as _attach_management_view
_hub1_verified_contacts_enhance = enhance

def enhance(built: dict, result: dict, draft=None) -> dict:
    summary = _hub1_verified_contacts_enhance(built, result)
    summary = _append_interim_goals(summary, result)
    summary = _enhance_inventory(summary, result, draft=draft)
    summary = _enhance_object_proposals(summary, result, draft=draft)
    summary = _enhance_approved_experience(summary, result)
    # The same projection is rebuilt by validate_priorities(). Adding UI fields
    # only after validation made an otherwise unchanged result fail revalidation.
    return _attach_management_view(summary, result)
