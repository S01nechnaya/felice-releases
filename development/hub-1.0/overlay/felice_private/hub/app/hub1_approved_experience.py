"""Owner-scoped approved observations, never behavioral rules or authority.

The saved management reader supplies its verified actor separately from scope.
Only immutable, explicitly reviewed observations backed by applied execution
and an exact assessment enter the answer. No writer, network or model calls.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import hashlib
import json
import re

CAPABILITY = 'direct.approved_experience_saved'
DECISION_SCHEMA = 'felice.hub1.direct_experience.decision.v1'
EXPERIENCE_SCHEMA = 'felice.hub1.direct_experience.v1'
SOURCE = 'yandex_direct'
MAX_EVENTS = 101
MAX_EXPERIENCES = 5
_HASH = re.compile(r'[a-f0-9]{64}')
_PROPOSAL = re.compile(r'hp1_[a-f0-9]{20}')
_POSITIVE = re.compile(r'[1-9][0-9]{0,18}')
_DECISION_IDS = ('owner_id', 'account_id', 'case_id', 'job_id', 'execute_job_id',
                 'execution_request_audit_id', 'execution_result_audit_id',
                 'assessment_job_id', 'assessment_result_audit_id', 'revision')
_DECISION_HASHES = ('payload_hash', 'operation_sha256', 'assessment_sha256', 'experience_hash')


def canonical_hash(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.replace('\u2028', '\\u2028').replace('\u2029', '\\u2029').encode()).hexdigest()


def _object(raw):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > 262144:
        raise ValueError('experience_record_invalid')
    value = json.loads(raw)
    if type(value) is not dict:
        raise ValueError('experience_record_invalid')
    return value


def _id(value):
    return type(value) is int and 0 < value <= 9223372036854775807


def _stamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('experience_time_invalid')
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError('experience_time_invalid')
    return value


def _scope(scope, owner):
    return (_id(owner) and type(scope) is dict and scope.get('domain') == 'direct'
            and scope.get('source') == SOURCE and _id(scope.get('account_id'))
            and isinstance(scope.get('account_external_id'), str)
            and 0 < len(scope['account_external_id']) <= 190
            and isinstance(scope.get('objects'), list)
            and all(isinstance(v, str) and _POSITIVE.fullmatch(v) for v in scope['objects']))


def _decision(row, scope, owner):
    """Validate the approved snapshot; audit proofs are checked separately."""
    from hub1_direct_effect_job import validate_assessment
    payload = _object(row.get('payload_json'))
    if (row.get('action_type') != 'hub1_direct_experience_decision' or row.get('domain') != 'direct'
            or row.get('status') != 'recorded' or row.get('actor_user_id') != owner
            or row.get('executed_at') is not None or not _id(row.get('id'))
            or payload.get('schema') != DECISION_SCHEMA or payload.get('decision') != 'approved'
            or any(not _id(payload.get(k)) for k in _DECISION_IDS)
            or any(not isinstance(payload.get(k), str) or not _HASH.fullmatch(payload[k]) for k in _DECISION_HASHES)
            or not isinstance(payload.get('proposal_id'), str) or not _PROPOSAL.fullmatch(payload['proposal_id'])
            or payload.get('owner_id') != owner or payload.get('account_id') != scope['account_id']
            or payload.get('account_external_id') != scope['account_external_id']
            or not isinstance(payload.get('object_id'), str) or not _POSITIVE.fullmatch(payload['object_id'])
            or scope['objects'] and payload['object_id'] not in scope['objects']
            or row.get('scope_key') != f"hub1_experience:{scope['account_id']}:{payload['execute_job_id']}"):
        raise ValueError('experience_decision_invalid')
    reviewed_at = datetime.fromisoformat(_stamp(payload.get('reviewed_at')).replace('Z', '+00:00'))
    snapshot = payload.get('experience')
    if (type(snapshot) is not dict or set(snapshot) != {'schema', 'kind', 'scope', 'execution', 'assessment', 'summary',
                'causal_effect_established', 'automatic_application_allowed', 'behavioral_rule'}
            or snapshot.get('schema') != EXPERIENCE_SCHEMA or snapshot.get('kind') != 'approved_observation'
            or any(snapshot.get(k) is not False for k in ('causal_effect_established', 'automatic_application_allowed', 'behavioral_rule'))
            or not isinstance(snapshot.get('summary'), str) or not 1 <= len(snapshot['summary']) <= 3000
            or canonical_hash(snapshot) != payload['experience_hash']):
        raise ValueError('experience_snapshot_invalid')
    expected_scope = {k: payload[k] for k in ('owner_id', 'account_id', 'account_external_id', 'object_id')}
    if snapshot.get('scope') != expected_scope:
        raise ValueError('experience_scope_invalid')
    action = snapshot.get('execution')
    if (type(action) is not dict or set(action) != {'execute_job_id', 'execution_result_audit_id', 'operation_sha256', 'added_phrase'}
            or any(action.get(k) != payload[k] for k in ('execute_job_id', 'execution_result_audit_id', 'operation_sha256'))
            or not isinstance(action.get('added_phrase'), str) or not 1 <= len(action['added_phrase']) <= 2048):
        raise ValueError('experience_execution_invalid')
    assessment = validate_assessment(snapshot.get('assessment'))
    keys = ('owner_id', 'job_id', 'case_id', 'proposal_id', 'payload_hash', 'execute_job_id',
            'execution_request_audit_id', 'execution_result_audit_id', 'operation_sha256',
            'account_id', 'account_external_id', 'object_id', 'assessment_sha256')
    if (any(assessment.get(k) != payload[k] for k in keys)
            or assessment.get('effect_job_id') != payload['assessment_job_id']
            or assessment.get('source') != SOURCE or assessment.get('status') not in ('unverified', 'partial')
            or assessment.get('memory_eligible') is not True
            or reviewed_at < datetime.fromisoformat(assessment['evaluated_at'].replace('Z', '+00:00'))):
        raise ValueError('experience_assessment_invalid')
    return payload


def _proof(row, owner, action, scope):
    if (not row or row.get('domain') != 'direct' or row.get('actor_user_id') != owner
            or row.get('action_type') != action or row.get('scope_key') != scope
            or row.get('status') != 'recorded' or row.get('executed_at') is not None):
        raise ValueError('experience_proof_unavailable')
    return _object(row.get('payload_json')), _object(row.get('result_json'))


def _proofs(payload, rows):
    from hub1_direct_execute_job import _plan
    owner, execute_id = payload['owner_id'], payload['execute_job_id']
    grant, _ = _proof(rows.get(payload['execution_request_audit_id']), owner,
        'hub1_direct_execute_request', f"hub1_execute:{payload['case_id']}:{payload['proposal_id']}")
    plan, descriptor = _plan(grant.get('plan'))
    if (grant.get('schema') != 'felice.hub1.direct_execute.request.v1'
            or grant.get('explicit_execution_consent') is not True or grant.get('execute_job_id') != execute_id
            or plan['operation_sha256'] != payload['operation_sha256']
            or any(descriptor.get(k) != payload[k] for k in ('owner_id', 'job_id', 'case_id', 'proposal_id',
                'payload_hash', 'account_id', 'account_external_id', 'object_id'))
            or descriptor.get('single_added_phrase') != payload['experience']['execution']['added_phrase']):
        raise ValueError('experience_grant_invalid')
    identity, outcome = _proof(rows.get(payload['execution_result_audit_id']), owner,
        'hub1_direct_execute_result', f'hub1_execute_result:{execute_id}')
    if (identity.get('schema') != 'felice.hub1.direct_execute.result.v1'
            or identity.get('execute_job_id') != execute_id
            or identity.get('execution_request_audit_id') != payload['execution_request_audit_id']
            or identity.get('operation_sha256') != payload['operation_sha256']
            or outcome.get('schema') != 'felice.hub1.direct_execute.outcome.v1'
            or outcome.get('status') != 'applied' or outcome.get('execute_job_id') != execute_id
            or outcome.get('operation_sha256') != payload['operation_sha256']
            or any(outcome.get(k) is not True for k in ('update_attempted', 'update_acknowledged', 'application_verified',
                'desired_state_observed', 'external_writes_performed'))
            or outcome.get('reconciliation_required') is not False or outcome.get('business_effect_measured') is not False
            or outcome.get('read_requests') != 2 or outcome.get('write_requests') != 1 or outcome.get('error_codes') != []):
        raise ValueError('experience_application_unverified')
    identity, assessment = _proof(rows.get(payload['assessment_result_audit_id']), owner,
        'hub1_direct_effect_result', f"hub1_effect_result:{payload['assessment_job_id']}")
    if (identity.get('schema') != 'felice.hub1.direct_effect.result.v1'
            or identity.get('effect_job_id') != payload['assessment_job_id'] or not _id(identity.get('effect_request_audit_id'))
            or any(identity.get(k) != payload[k] for k in ('execute_job_id', 'execution_result_audit_id', 'operation_sha256'))
            or assessment != payload['experience']['assessment']):
        raise ValueError('experience_assessment_proof_invalid')
    actual_observed = datetime.fromisoformat(_stamp(outcome.get('observed_at')).replace('Z', '+00:00'))
    assessment_observed = datetime.fromisoformat(_stamp(assessment.get('execution_observed_at')).replace('Z', '+00:00'))
    if actual_observed != assessment_observed:
        raise ValueError('experience_execution_anchor_changed')


def read(session, scope, verified_owner_id):
    """One decision query + one bounded proof batch in the existing SQL budget."""
    import agent_management_readers as readers
    if not _id(verified_owner_id):
        return readers.result(status='empty', summary='Персональная память не используется фоновым исполнителем.')
    if not _scope(scope, verified_owner_id):
        raise readers.ReadFailure('denied', 'experience_scope_invalid', 'Область утверждённого опыта не подтверждена.')
    columns = 'id,action_type,domain,scope_key,actor_user_id,status,payload_json,result_json,executed_at'
    rows, truncated = session.query('SELECT ' + columns + ' FROM hub_agent_action_log WHERE domain=%s AND actor_user_id=%s '
        'AND action_type=%s AND scope_key LIKE %s ORDER BY id DESC',
        ('direct', verified_owner_id, 'hub1_direct_experience_decision', f"hub1_experience:{scope['account_id']}:%"),
        limit=MAX_EVENTS, label='direct_approved_experience_decisions')
    latest = {}; candidates = []; rejected = 0
    for row in rows:
        key = row.get('scope_key')
        if not isinstance(key, str) or key in latest:
            continue
        latest[key] = row  # A newer revoked/rejected/malformed row never revives older approval.
        try:
            raw = _object(row.get('payload_json'))
            if raw.get('decision') in ('rejected', 'revoked'):
                continue
            payload = _decision(row, scope, verified_owner_id)
            candidates.append((row, payload))
        except Exception:
            rejected += 1
        if len(candidates) >= MAX_EXPERIENCES:
            break
    records = []
    if candidates:
        ids = sorted({row['id'] for row, _ in candidates} | {p[k] for _, p in candidates
            for k in ('execution_request_audit_id', 'execution_result_audit_id', 'assessment_result_audit_id')})
        marks = ','.join('%s' for _ in ids)
        # Latest result/consent for a scope must still be the referenced immutable
        # event. A subsequent corrupt or unknown result fences the old proof too.
        sql = ('SELECT ' + ','.join('l.' + c for c in columns.split(',')) +
            ' FROM hub_agent_action_log l WHERE l.domain=%s AND l.actor_user_id=%s AND l.id IN (' + marks + ') '
            'AND NOT EXISTS (SELECT 1 FROM hub_agent_action_log newer WHERE newer.action_type=l.action_type '
            'AND newer.scope_key=l.scope_key AND newer.id>l.id) ORDER BY l.id DESC')
        proof_rows, proof_truncated = session.query(sql, ('direct', verified_owner_id, *ids),
            limit=len(ids) + 1, label='direct_approved_experience_proofs')
        truncated = truncated or proof_truncated
        proofs = {r['id']: r for r in proof_rows}
        for row, payload in candidates:
            try:
                if proofs.get(row['id']) != row:
                    raise ValueError('experience_decision_changed_during_read')
                _proofs(payload, proofs)
            except Exception:
                rejected += 1
                continue
            records.append({'kind': 'approved_experience', 'source': SOURCE, 'account_id': scope['account_id'],
                'account_external_id': scope['account_external_id'], 'object_id': payload['object_id'], 'period': None,
                'source_table': 'hub_agent_action_log', 'source_id': row['id'],
                'data': {'decision_audit_id': row['id'], 'revision': payload['revision'], 'reviewed_at': payload['reviewed_at'],
                    'experience_hash': payload['experience_hash'], 'experience': deepcopy(payload['experience'])}})
    limitations = ['Часть записей опыта не прошла проверку связей и не используется.'] if rejected else []
    status = 'partial' if limitations or truncated else 'ok' if records else 'empty'
    return readers.result(rows, records=records, status=status, limitations=limitations, truncated=truncated,
        summary=f'Утверждённых наблюдений выбранного аккаунта: {len(records)}. Они не являются правилами действий или доказательством эффекта.')


def _eligible_records(result):
    execution = result.get('execution') or {}; scope = execution.get('request_scope') or {}; owner = execution.get('actor_id')
    if not _scope(scope, owner):
        return []
    records = []; seen = set()
    for item in (result.get('evidence') or {}).get('records') or []:
        if not isinstance(item, dict) or item.get('kind') != 'approved_experience':
            continue
        if (item.get('source') != SOURCE or any(item.get(k) != scope[k] for k in ('account_id', 'account_external_id'))
                or scope['objects'] and item.get('object_id') not in scope['objects']):
            continue
        unsigned = {k: v for k, v in item.items() if k != 'evidence_id'}
        try:
            digest = hashlib.sha256(json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
        except (ValueError, TypeError):
            continue
        step = next((s for s in execution.get('steps') or [] if s.get('id') == item.get('step_id')), {})
        if (item.get('evidence_id') != 'mgmt:' + digest or step.get('capability') != CAPABILITY
                or step.get('status') not in ('ok', 'partial') or step.get('scope') != scope
                or item['evidence_id'] not in step.get('evidence_refs', [])):
            continue
        data = item.get('data') or {}; snapshot = data.get('experience')
        if (type(snapshot) is not dict or snapshot.get('schema') != EXPERIENCE_SCHEMA
                or snapshot.get('scope') != {k: owner if k == 'owner_id' else item.get(k) for k in ('owner_id', 'account_id', 'account_external_id', 'object_id')}
                or snapshot.get('kind') != 'approved_observation' or canonical_hash(snapshot) != data.get('experience_hash')
                or any(snapshot.get(k) is not False for k in ('causal_effect_established', 'automatic_application_allowed', 'behavioral_rule'))):
            continue
        try:
            from hub1_direct_effect_job import validate_assessment
            assessment = validate_assessment(snapshot.get('assessment'))
            if (assessment['memory_eligible'] is not True or assessment['owner_id'] != owner
                    or any(assessment[k] != item[k] for k in ('account_id', 'account_external_id', 'object_id'))
                    or not isinstance(snapshot.get('summary'), str) or not 1 <= len(snapshot['summary']) <= 3000):
                continue
        except Exception:
            continue
        execute_id = (snapshot.get('execution') or {}).get('execute_job_id')
        if not _id(execute_id) or execute_id in seen:
            continue
        seen.add(execute_id); records.append(item)
        if len(records) >= MAX_EXPERIENCES:
            break
    return records


def enhance(built, result):
    records = _eligible_records(result)
    if not records:
        return built
    enriched = deepcopy(built)
    enriched['approved_experience'] = [{'evidence_id': item['evidence_id'], **deepcopy(item['data'])} for item in records]
    return enriched


def render_lines(result):
    lines = []
    for item in _eligible_records(result)[:3]:
        snapshot = item['data']['experience']
        summary = ' '.join(str(snapshot.get('summary') or '').split())[:3000]
        lines.append('Утверждённое наблюдение по кампании ' + item['object_id'] + ': ' + summary +
            ' Эффект изменения и причинная связь не установлены; запись не задаёт правило действий.')
    return lines
