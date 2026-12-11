"""Owner-bound analytical continuation via the existing completed HUB job."""
from __future__ import annotations

import json
import re
from copy import deepcopy

from hub1_entity30_reader import RAW_FIELDS

_CONTINUE = re.compile(r'^\s*(?:продолж(?:и|ить|айте|им)(?:\s+(?:полный\s+)?(?:анализ|расч[её]т|чтение)(?:\s+склада)?)?|дочитай(?:те)?\s+движения)[\s.!?]*$',re.I)


def load_owned_resume(runtime, con, text, request, case, actor, scope, validate_execution):
    """Read only a completed same-owner and same-scope analysis.

    Client fields cannot choose the previous job ID or provide its result.
    Missing/legacy checkpoints fall back to a normal fresh read.
    """
    if (not case or request.get('management_operation')=='recheck'
            or not request.get('management_followup') or not _CONTINUE.fullmatch(str(text or ''))
            or scope.get('domain')!='inventory' or scope.get('entity30_after_id')):
        return None
    baseline=case.get('baseline') or {}
    if baseline.get('scope')!=scope:
        return None
    job_id=baseline.get('analysis_job_id')
    current=request.get('current_job_id')
    owner=actor.get('user_id')
    if (type(job_id) is not int or type(current) is not int or type(owner) is not int
            or not 0<job_id<current or owner<=0):
        return None
    lookup=runtime.get('one')
    if not callable(lookup):
        return None
    try:
        row=lookup(con,"SELECT payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s "
                       "AND job_type='user_request' AND status='done' LIMIT 1",(job_id,owner))
        if not row:
            return None
        payload=json.loads(row['payload_json'])
        prior=payload.get('management_run')
        if (not isinstance(prior,dict) or prior.get('status') not in ('ok','partial')
                or prior.get('validation_errors')!=[]
                or (prior.get('execution') or {}).get('read_policy',{}).get('internal_checkpoint_allowed') is not True
                or validate_execution(prior,scope,owner)):
            return None
        return _extract(prior,scope,job_id,owner)
    except (ValueError,TypeError,KeyError,AttributeError,RuntimeError):
        return None


def _extract(prior,scope,job_id,owner):
    execution=prior['execution']
    step_ids={s['id'] for s in execution['steps'] if s.get('capability')=='inventory.movements_saved'
              and s.get('status') in ('ok','partial','empty')}
    if len(step_ids)!=1:
        return None
    records=[r for r in prior['evidence']['records'] if r.get('step_id') in step_ids
             and r.get('source')=='inventory' and r.get('account_id')==scope.get('account_id')
             and r.get('dataset')==scope.get('dataset')
             and (r.get('provenance') or {}).get('table')=='app_entity_30']
    result={}
    needs_retry=False
    for period in scope['periods']:
        selected=[r for r in records if r.get('period')==period]
        pages=[r['data'] for r in selected if r.get('kind')=='crm_entity30_page']
        rows=[r['data'] for r in selected if r.get('kind')=='crm_entity30_movement']
        if len(pages)!=1:
            continue
        page=pages[0]; paging=page.get('paging') or {}
        if (not isinstance(page.get('warehouse_names'),dict) or not page.get('timezone')
                or paging.get('after_id')!=0 or not rows
                or any(not isinstance(m.get('source_row'),dict) or set(m['source_row'])!=set(RAW_FIELDS) for m in rows)):
            continue
        ids=[m.get('movement_id') for m in rows]
        if (any(type(i) is not int or i<=0 for i in ids) or ids!=sorted(set(ids))
                or paging.get('last_id')!=ids[-1]
                or any(m['source_row']['id']!=m['movement_id'] for m in rows)):
            continue
        incomplete=page.get('status')=='partial' and page.get('has_more') is True and page.get('complete_read') is False and page.get('next_after_id')==ids[-1]
        complete=page.get('status')=='ok' and page.get('has_more') is False and page.get('complete_read') is True
        if not (incomplete or complete):
            continue
        # All movement rows may fit while the remaining session budget is
        # insufficient for product/unit enrichment. Rechecking this complete
        # prefix is cheaper than fetching every movement again.
        missing_enrichment = any(m.get('unit_resolved') is not True for m in rows)
        # A complete movement series may also have exhausted the shared read
        # budget before the independent opening-balance aggregate. Recheck
        # the prefix and read that aggregate again rather than trusting a
        # stale pre-period total. Invalid source data is not a retry signal.
        opening=page.get('opening_balances')
        missing_opening=isinstance(opening,list) and any(
            isinstance(f,dict) and f.get('reason') in ('opening_read_incomplete','opening_read_unavailable')
            for f in opening)
        needs_retry=needs_retry or incomplete or (complete and (missing_enrichment or missing_opening))
        result[(period['from'],period['to'])]={'marker':deepcopy(page),'movements':deepcopy(rows),'job_id':job_id}
    return {'scope':deepcopy(scope),'owner':owner,'periods':result} if needs_retry and result else None


def attach_to_session(session,scope,actor_id,services):
    """Bind the host-supplied result only after current scope authorization."""
    prior=services.get('hub1_inventory_resume')
    if (isinstance(prior,dict) and prior.get('owner')==actor_id and prior.get('scope')==scope
            and scope.get('domain')=='inventory' and not scope.get('entity30_after_id')):
        session._hub1_inventory_resume=prior['periods']


def preserve_checkpoint_on_failed_resume(prior, result):
    """Do not overwrite a usable owned checkpoint with an unsuccessful retry.

    The current answer still reports current evidence, never the old unverified
    rows. All previously saved periods must have a usable new movement marker
    before the normal case persistence path may refresh the checkpoint.
    A fully read empty period is valid (the underlying rows may have changed).
    """
    if not prior:
        return False
    records = (result.get('evidence') or {}).get('records') or []
    for bounds in prior['periods']:
        period = {'from': bounds[0], 'to': bounds[1]}
        matching = [r for r in records if r.get('kind') == 'crm_entity30_page'
                    and r.get('period') == period
                    and r.get('source') == 'inventory'
                    and (r.get('provenance') or {}).get('table') == 'app_entity_30']
        if len(matching) != 1:
            return True
        marker = matching[0].get('data') or {}
        if marker.get('status') == 'ok' and marker.get('complete_read') is True:
            continue
        if marker.get('status') != 'partial' or marker.get('has_more') is not True:
            return True
        paging = marker.get('paging') or {}
        if (paging.get('after_id') != 0 or type(paging.get('last_id')) is not int
                or paging['last_id'] <= 0 or paging.get('next_after_id') != paging['last_id']):
            return True
        if not any(r.get('kind') == 'crm_entity30_movement' and r.get('period') == period
                   and r.get('source') == 'inventory'
                   and (r.get('data') or {}).get('movement_id') == paging['last_id']
                   for r in records):
            return True
    return False
