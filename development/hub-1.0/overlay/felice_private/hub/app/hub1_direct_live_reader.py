"""One current Direct campaign read through the existing Hub Python client.

This module installs no dispatcher, queue, schedule, credentials or HTTP client.
``attach(globals())`` only exposes an internal callable. Its caller must resolve
the descriptor and a SEPARATELY authorized read policy on the server. Approving
a proposal is not permission to change a saved-only policy. An enclosing policy
is always enforced by the existing agent_execution_policy implementation.

The result is an observation, never an execution grant. No caller-supplied JSON
response is accepted as evidence. Ownership/approval and the exact stored draft
are checked before and after the single existing-client request. Nothing is
written to the database or the provider. A future route must store the separate
read_evidence through its existing journal and must check freshness again.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re


SCHEMA = 'felice.hub1.direct_live_read.v1'
DESCRIPTOR_SCHEMA = 'felice.hub1.provider_read.v1'
SOURCE = 'yandex_direct'
CONNECTOR = 'yandex_direct_live_api'
_DISABLED = frozenset(('disabled', 'paused', 'disconnected', 'archive', 'archived', 'off', 'removed'))
_POLICY_ERRORS = frozenset((
    'invalid_execution_policy', 'saved_only', 'source_outside_scope',
    'account_outside_scope', 'account_identity_missing', 'operation_not_allowed',
    'external_request_budget', 'external_write_forbidden',
))


class _Blocked(ValueError):
    pass


def _json(value):
    # Same Unicode/line-separator convention as felice_hub1_proposal_json().
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')


def _digest(value):
    return hashlib.sha256(_json(value).encode('utf-8')).hexdigest()


def _object(raw, limit=1048576):
    if not isinstance(raw, str) or len(raw.encode('utf-8')) > limit:
        raise _Blocked('stored_context_invalid')
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise _Blocked('stored_context_invalid') from None
    if not isinstance(value, dict):
        raise _Blocked('stored_context_invalid')
    return value


def _id(value):
    return type(value) is int and 0 < value <= 9223372036854775807


def _terms(value):
    if type(value) is not list or len(value) > 400:
        raise _Blocked('negative_keywords_invalid')
    out = {}
    characters = 0
    for term in value:
        if (type(term) is not str or not term.strip() or len(term.encode('utf-8')) > 2048
                or re.search(r'[\x00-\x1f<>]', term)):
            raise _Blocked('negative_keywords_invalid')
        parts = term.strip().split()
        if len(parts) > 7 or any(len(word) > 35 for word in parts):
            raise _Blocked('negative_keywords_invalid')
        # Match the PHP format gate: aggregate excludes spaces and operators.
        characters += len(re.sub(r'[\s\-!+\[\]"()|]', '', term))
        key = ' '.join(parts).lower()
        if key in out:
            raise _Blocked('negative_keywords_invalid')
        out[key] = term.strip()
    if characters > 20000:
        raise _Blocked('negative_keywords_invalid')
    return out


def _descriptor(raw):
    if (type(raw) is not dict or raw.get('schema') != DESCRIPTOR_SCHEMA
            or raw.get('source') != SOURCE
            or raw.get('operation') != 'yandex_direct.add_exact_negative_phrase'
            or raw.get('execution_enabled') is not False
            or raw.get('external_writes_performed') is not False
            or raw.get('live_version_required') is not True
            or raw.get('provider_preflight_required') is not True):
        raise _Blocked('descriptor_invalid')
    for key in ('account_id', 'case_id', 'job_id', 'owner_id', 'approval_audit_id', 'approval_revision'):
        if not _id(raw.get(key)):
            raise _Blocked('descriptor_invalid')
    external = raw.get('account_external_id')
    if (type(external) is not str or not 0 < len(external) <= 190
            or any(ord(char) < 33 for char in external) or external.lower() in ('all', 'any', '*')):
        raise _Blocked('descriptor_invalid')
    for key, pattern in (('object_id', r'[1-9][0-9]{0,17}'),
                         ('proposal_id', r'hp1_[a-f0-9]{20}'),
                         ('payload_hash', r'[a-f0-9]{64}')):
        if type(raw.get(key)) is not str or not re.fullmatch(pattern, raw[key]):
            raise _Blocked('descriptor_invalid')
    for key in ('before', 'after'):
        if type(raw.get(key)) is not dict or set(raw[key]) != {'negative_keywords'}:
            raise _Blocked('descriptor_invalid')
    old = _terms(raw['before']['negative_keywords'])
    new = _terms(raw['after']['negative_keywords'])
    extra = set(new) - set(old)
    if (len(new) != len(old) + 1 or not set(old) <= set(new) or len(extra) != 1
            or raw.get('single_added_phrase') != new[next(iter(extra))]):
        raise _Blocked('not_one_added_phrase')
    keys = ('schema', 'source', 'operation', 'account_id', 'account_external_id',
            'object_id', 'case_id', 'job_id', 'owner_id', 'proposal_id', 'payload_hash',
            'approval_audit_id', 'approval_revision', 'before', 'after',
            'single_added_phrase', 'execution_enabled', 'external_writes_performed',
            'live_version_required', 'provider_preflight_required')
    return deepcopy({key: raw[key] for key in keys})


def _current_context(runtime, con, d):
    """Use current autocommit SELECTs, not an earlier transaction snapshot."""
    if not callable(getattr(con, 'get_autocommit', None)) or con.get_autocommit() is not True:
        raise _Blocked('current_database_view_required')
    one = runtime['one']
    case = one(con, "SELECT id,created_by,memory_type,baseline_json,action_json FROM hub_agent_strategy_memory "
                    "WHERE id=%s AND created_by=%s AND memory_type='management_case' LIMIT 1",
               (d['case_id'], d['owner_id']))
    if (not isinstance(case, dict) or case.get('id') != d['case_id']
            or case.get('created_by') != d['owner_id'] or case.get('memory_type') != 'management_case'):
        raise _Blocked('case_unavailable')
    baseline = _object(case.get('baseline_json'))
    action = _object(case.get('action_json'))
    scope = baseline.get('scope')
    if (baseline.get('schema') != 'felice.management_case.baseline.v1'
            or baseline.get('owner_id') != d['owner_id']
            or action.get('schema') != 'felice.management_case.action.v1'
            or not isinstance(scope, dict) or scope.get('domain') != 'direct'
            or scope.get('source') != SOURCE or scope.get('account_id') != d['account_id']
            or scope.get('account_external_id') != d['account_external_id']):
        raise _Blocked('case_scope_changed')
    job = one(con, "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs "
                   "WHERE id=%s AND created_by=%s AND job_type='user_request' LIMIT 1",
              (d['job_id'], d['owner_id']))
    if (not isinstance(job, dict) or job.get('id') != d['job_id']
            or job.get('created_by') != d['owner_id'] or job.get('job_type') != 'user_request'
            or job.get('status') != 'done'):
        raise _Blocked('question_unavailable')
    payload = _object(job.get('payload_json'), 16777216)
    meta = payload.get('answer_meta')
    if not isinstance(meta, dict) or not meta:
        validation = payload.get('answer_validation')
        meta = validation.get('answer_meta') if isinstance(validation, dict) else None
    if (baseline.get('analysis_job_id') != d['job_id']
            and (not isinstance(meta, dict) or meta.get('management_case_id') != d['case_id'])):
        raise _Blocked('question_case_mismatch')
    proposal = action.get('proposal')
    review = proposal.get('strategy_review') if isinstance(proposal, dict) else None
    if not isinstance(review, dict) or review.get('schema') != 'felice.management.priorities.v1':
        raise _Blocked('stored_project_changed')
    priorities = review.get('priorities')
    if type(priorities) is not list:
        raise _Blocked('stored_project_changed')
    drafts = [p['hub1_proposal'] for p in priorities[:3] if isinstance(p, dict)
              and isinstance(p.get('hub1_proposal'), dict)
              and p['hub1_proposal'].get('proposal_id') == d['proposal_id']]
    if len(drafts) != 1:
        raise _Blocked('stored_project_changed')
    draft = drafts[0]
    if (draft.get('schema') != 'felice.hub.proposal_draft.v1' or draft.get('can_execute') is not False
            or any(draft.get(key) != d[key] for key in ('source', 'account_id', 'account_external_id', 'object_id', 'before', 'after'))):
        raise _Blocked('stored_project_changed')
    refs = draft.get('evidence_refs')
    if type(refs) is not list or not any(type(ref) is str for ref in refs):
        raise _Blocked('stored_project_changed')
    refs = list(dict.fromkeys([ref for ref in refs if type(ref) is str][:50]))
    exact = {'schema': 'felice.hub1.project.payload.v1', 'source': SOURCE,
             'account_id': scope['account_id'], 'account_external_id': scope['account_external_id'],
             'object_id': draft['object_id'], 'warehouse': '', 'before': draft['before'],
             'after': draft['after'], 'evidence_refs': refs,
             'expected_kpi': draft.get('expected_kpi', ''), 'execution_allowed': False}
    if _digest(exact) != d['payload_hash']:
        raise _Blocked('stored_project_changed')
    decision = one(con, "SELECT id,actor_user_id,status,payload_json FROM hub_agent_action_log "
                       "WHERE action_type='hub1_proposal_decision' AND scope_key=%s ORDER BY id DESC LIMIT 1",
                   ('hub1_proposal:' + str(d['case_id']) + ':' + d['proposal_id'],))
    if (not isinstance(decision, dict) or decision.get('id') != d['approval_audit_id']
            or decision.get('actor_user_id') != d['owner_id'] or decision.get('status') != 'recorded'):
        raise _Blocked('approval_not_current')
    event = _object(decision.get('payload_json'), 65000)
    if (event.get('schema') != 'felice.hub1.proposal.decision.v1'
            or event.get('status') != 'approved_for_preparation'
            or event.get('revision') != d['approval_revision']
            or event.get('execution_allowed') is not False or event.get('external_writes_performed') is not False
            or any(event.get(key) != d[key] for key in ('case_id', 'job_id', 'proposal_id', 'payload_hash'))):
        raise _Blocked('approval_not_current')


def _connection(runtime, con, d):
    rows = runtime['many'](con,
        "SELECT a.id AS account_id,a.external_id AS account_external_id,a.source_code,a.enabled,"
        "a.status AS account_status,s.enabled AS source_enabled,s.status AS source_status,"
        "c.source_code AS connection_source,c.status AS connection_status,c.connector_type,c.credential_ref,c.settings_json "
        "FROM hub_accounts a JOIN hub_source_connections c ON c.account_id=a.id AND c.source_code=a.source_code "
        "JOIN hub_sources s ON s.code=a.source_code "
        "WHERE a.id=%s AND a.external_id=%s AND a.source_code='yandex_direct' "
        "AND c.connector_type='yandex_direct_live_api' LIMIT 2", (d['account_id'], d['account_external_id']))
    if not isinstance(rows, (tuple, list)) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise _Blocked('account_connection_unavailable')
    row = rows[0]
    if (row.get('account_id') != d['account_id'] or row.get('account_external_id') != d['account_external_id']
            or row.get('source_code') != SOURCE or row.get('connection_source') != SOURCE
            or row.get('enabled') not in (True, 1, '1') or row.get('connector_type') != CONNECTOR
            or row.get('source_enabled') not in (True, 1, '1')
            or any(type(row.get(key)) is not str or row[key].strip().lower() in _DISABLED
                   for key in ('account_status', 'source_status', 'connection_status'))
            or row.get('credential_ref') != 'hub_yandex/direct_account_' + str(d['account_id']) + '.json'):
        raise _Blocked('account_connection_unavailable')
    settings = _object(row.get('settings_json'), 65536)
    login = settings.get('client_login')
    if type(login) is not str or len(login) > 255 or any(ord(char) < 32 for char in login):
        raise _Blocked('client_login_unconfirmed')
    return login.strip()


def _response(raw, campaign_id):
    if (type(raw) is not dict or 'error' in raw or 'error_detail' in raw
            or type(raw.get('result')) is not dict):
        raise _Blocked('provider_response_error')
    result = raw['result']
    rows = result.get('Campaigns')
    if type(rows) is not list or len(rows) != 1 or 'LimitedBy' in result or type(rows[0]) is not dict:
        raise _Blocked('provider_campaign_not_unique')
    row = rows[0]
    if type(row.get('Id')) not in (int, str) or str(row['Id']) != campaign_id:
        raise _Blocked('provider_campaign_id_mismatch')
    if row.get('Type') not in ('TEXT_CAMPAIGN', 'UNIFIED_CAMPAIGN'):
        raise _Blocked('campaign_type_not_supported')
    if 'NegativeKeywords' not in row:
        raise _Blocked('negative_keywords_field_missing')
    field = row['NegativeKeywords']
    if field is None:
        items = []
    elif type(field) is dict and 'Items' in field:
        items = field['Items']
    else:
        raise _Blocked('negative_keywords_invalid')
    _terms(items)
    # Return only requested fields, with a bound on count/string sizes. Tokens,
    # arbitrary extra fields and provider error strings are never forwarded.
    return {'result': {'Campaigns': [{'Id': int(campaign_id), 'Type': row['Type'],
              'NegativeKeywords': None if field is None else {'Items': list(items)}}]}}


def read_campaign(runtime, con, descriptor, trusted_policy):
    """Internal server entry point. It cannot authorize itself from a proposal."""
    out = {'schema': SCHEMA, 'status': 'blocked', 'reason': 'descriptor_invalid',
           'provider_response': None, 'read_evidence': None, 'request_count': 0,
           'external_writes_performed': False}
    state = None
    policy = None
    phase = 'context'
    try:
        d = _descriptor(descriptor)
        if type(runtime) is not dict or any(not callable(runtime.get(name)) for name in
                ('one', 'many', '_yandex_cred', '_direct_headers', '_http_json')):
            raise _Blocked('existing_client_unavailable')
        policy = runtime.get('execution_policy')
        methods = ('normalize_policy', 'execution_scope', 'account_scope',
                   'check_external_read', 'audit_snapshot')
        if policy is None or any(not callable(getattr(policy, name, None)) for name in methods):
            raise _Blocked('existing_policy_unavailable')
        if (type(trusted_policy) is not dict or trusted_policy.get('schema') != 'felice.execution_policy.v1'
                or trusted_policy.get('external_writes_allowed') is not False
                or type(trusted_policy.get('max_external_requests')) is not int):
            raise _Blocked('explicit_read_policy_required')
        narrowed = policy.normalize_policy(trusted_policy)
        narrowed['max_external_requests'] = min(1, narrowed['max_external_requests'])
        # Preserve the mode and allowed pairs. A nested saved-only/zero-budget
        # scope cannot be widened, even by a broader separately passed policy.
        with policy.execution_scope(narrowed) as state:
            policy.check_external_read(SOURCE, 'campaigns', account_id=d['account_id'],
                                       account_external_id=d['account_external_id'])
            _current_context(runtime, con, d)
            login = _connection(runtime, con, d)
            with policy.account_scope(SOURCE, d['account_id'], d['account_external_id']):
                policy.check_external_read(SOURCE, 'campaigns', account_id=d['account_id'],
                                           account_external_id=d['account_external_id'])
                credentials = runtime['_yandex_cred']('direct', d['account_id'])
                if (type(credentials) is not dict or type(credentials.get('token')) is not str
                        or not credentials['token'].strip() or len(credentials['token']) > 8192
                        or re.search(r'[\x00-\x1f]', credentials['token'])
                        or type(credentials.get('client_login', '')) is not str
                        or credentials.get('client_login', '').strip() != login):
                    raise _Blocked('credential_binding_mismatch')
                base = runtime.get('YANDEX_DIRECT_API')
                if base not in ('https://api.direct.yandex.com/json/v5', 'https://api.direct.yandex.com/json/v501'):
                    raise _Blocked('existing_direct_endpoint_invalid')
                body = {'method': 'get', 'params': {'SelectionCriteria': {'Ids': [int(d['object_id'])]},
                        'FieldNames': ['Id', 'Type', 'NegativeKeywords']}}
                phase = 'transport'
                raw = runtime['_http_json']('POST', base + '/campaigns',
                      runtime['_direct_headers'](credentials['token'], login), body, timeout=15)
                credentials = None
                trace = policy.audit_snapshot(state)
                if trace.get('performed') != 1 or trace.get('succeeded') != 1 or trace.get('failed') != 0:
                    raise _Blocked('existing_transport_not_observed')
                response = _response(raw, d['object_id'])
                phase = 'recheck'
                _current_context(runtime, con, d)
                if _connection(runtime, con, d) != login:
                    raise _Blocked('account_connection_changed')
                evidence = {key: d[key] for key in ('case_id', 'job_id', 'owner_id', 'proposal_id',
                            'payload_hash', 'approval_audit_id', 'approval_revision',
                            'account_id', 'account_external_id', 'object_id')}
                evidence.update(schema='felice.hub1.provider_read.observation.v1',
                    purpose='observation_only', source=SOURCE, transport='existing_unified_agent_client',
                    observed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    descriptor_sha256=_digest(d), response_sha256=_digest(response))
                out.update(status='read', reason='current_campaign_read', provider_response=response,
                           read_evidence=evidence)
    except _Blocked as exc:
        out['reason'] = 'approval_or_context_changed_during_read' if phase == 'recheck' else str(exc)
    except Exception as exc:
        code = getattr(exc, 'code', None)
        if type(code) is str and code in _POLICY_ERRORS:
            out['reason'] = code
        else:
            out.update(status='unavailable', reason='provider_unavailable' if phase == 'transport' else 'source_unavailable')
    finally:
        if state is not None and policy is not None:
            trace = policy.audit_snapshot(state)
            out['request_count'] = max(0, min(1, int(trace.get('performed', 0))))
    return out


def attach(runtime):
    """Expose a callable after existing client definitions; do not dispatch it."""
    if type(runtime) is not dict:
        raise ValueError('Existing runtime namespace required')
    existing = runtime.get('hub1_read_direct_campaign')
    if existing is not None:
        if getattr(existing, '_hub1_direct_live_reader', False):
            return existing
        raise ValueError('Existing Direct read hook must not be overwritten')

    def read_one(con, descriptor, trusted_policy):
        return read_campaign(runtime, con, descriptor, trusted_policy)

    read_one._hub1_direct_live_reader = True
    runtime['hub1_read_direct_campaign'] = read_one
    return read_one
