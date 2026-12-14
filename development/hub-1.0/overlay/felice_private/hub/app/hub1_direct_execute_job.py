"""One explicitly confirmed campaign change, with no automatic write retries.

Existing analysis scopes remain read-only. This separate server-authorized job
rejects ANY active v1 execution scope; it never clears or widens one. The private
transport guard permits only a single fixed Campaigns.update body, bracketed by
bounded reads through the original client. No generic write capability is added.

The provider has no compare-and-set option here. The campaign advisory lock
serializes HUB writers, not concurrent edits in Yandex's UI or another client.
An ambiguous write leaves a durable campaign fence, even after read-only
reconciliation. Only an explicit journaled human review of a fresh bound
receipt may allow a different, subsequently read and separately approved project.
Neither a new approval nor a worker restart rearms the original attempt.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import re

import hub1_direct_live_reader as reader
import hub1_direct_read_job as read_job


JOB_TYPE = 'hub1_direct_execute'
JOB_SCHEMA = 'felice.hub1.direct_execute.job.v1'
REQUEST_SCHEMA = 'felice.hub1.direct_execute.request.v1'
PLAN_SCHEMA = 'felice.hub1.direct_execute.plan.v1'
RESULT_SCHEMA = 'felice.hub1.direct_execute.result.v1'
OUTCOME_SCHEMA = 'felice.hub1.direct_execute.outcome.v1'
ATTEMPT_SCHEMA = 'felice.hub1.direct_execute.attempt.v1'
RECONCILE_TYPE = 'hub1_direct_reconcile'
RECONCILE_JOB_SCHEMA = 'felice.hub1.direct_reconcile.job.v1'
RECONCILE_REQUEST_SCHEMA = 'felice.hub1.direct_reconcile.request.v1'
RECONCILE_RESULT_SCHEMA = 'felice.hub1.direct_reconcile.result.v1'
RECONCILE_OUTCOME_SCHEMA = 'felice.hub1.direct_reconcile.outcome.v1'
MAX_CONSENT_SECONDS = 300
_HASH = re.compile(r'[a-f0-9]{64}')


def canonical_hash(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True,
                     allow_nan=False).replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _equal(a, b):
    return set(reader._terms(a)) == set(reader._terms(b))


def _plan(raw):
    fields = {'schema', 'descriptor', 'read_job_id', 'read_request_audit_id',
              'read_result_audit_id', 'observed_at', 'response_sha256', 'current_terms',
              'target_terms', 'campaign_type', 'operation_sha256'}
    if type(raw) is not dict or set(raw) != fields or raw.get('schema') != PLAN_SCHEMA:
        raise reader._Blocked('execution_plan_invalid')
    d = reader._descriptor(raw['descriptor'])
    if d != raw['descriptor']:
        raise reader._Blocked('execution_plan_invalid')
    for key in ('read_job_id', 'read_request_audit_id', 'read_result_audit_id'):
        if not reader._id(raw.get(key)):
            raise reader._Blocked('execution_plan_invalid')
    for key in ('response_sha256', 'operation_sha256'):
        if type(raw.get(key)) is not str or not _HASH.fullmatch(raw[key]):
            raise reader._Blocked('execution_plan_invalid')
    read_job._time(raw['observed_at'])
    if raw['campaign_type'] not in ('TEXT_CAMPAIGN', 'UNIFIED_CAMPAIGN'):
        raise reader._Blocked('execution_plan_invalid')
    if (not _equal(raw['current_terms'], d['before']['negative_keywords'])
            or raw['target_terms'] != raw['current_terms'] + [d['single_added_phrase']]
            or not _equal(raw['target_terms'], d['after']['negative_keywords'])):
        raise reader._Blocked('execution_plan_invalid')
    expected = canonical_hash({k: v for k, v in raw.items() if k != 'operation_sha256'})
    if expected != raw['operation_sha256']:
        raise reader._Blocked('execution_plan_hash_mismatch')
    return deepcopy(raw), d


def _actor(actor, owner, d=None):
    if (type(actor) is not dict or type(actor.get('user_id')) is not int or actor['user_id'] != owner
            or actor.get('is_admin') is not True or type(actor.get('group_id')) is not int
            or actor['group_id'] != 0 or type(actor.get('permissions')) is not dict
            or any(actor['permissions'].get(k) is not True for k in
                   ('layer_agent', 'agent_manual_request', 'layer_direct', 'marketing_manage_direct'))):
        raise reader._Blocked('execution_actor_unconfirmed')
    if d is not None:
        pair = {'account_id': d['account_id'], 'account_external_id': d['account_external_id']}
        if ('allowed_sources' in actor and (type(actor['allowed_sources']) is not list or reader.SOURCE not in actor['allowed_sources'])
                or 'allowed_accounts' in actor and (type(actor['allowed_accounts']) is not dict
                    or type(actor['allowed_accounts'].get(reader.SOURCE)) is not list
                    or pair not in actor['allowed_accounts'][reader.SOURCE])):
            raise reader._Blocked('execution_actor_outside_scope')


def _consent_time(event):
    start, end = read_job._time(event.get('requested_at')), read_job._time(event.get('expires_at'))
    now = datetime.now(timezone.utc)
    if not 0 < (end - start).total_seconds() <= MAX_CONSENT_SECONDS or start > now:
        raise reader._Blocked('execution_consent_invalid')
    if end <= now:
        raise reader._Blocked('execution_consent_expired')


def _scope(d):
    return 'hub1_execute:' + str(d['case_id']) + ':' + d['proposal_id']


def _campaign(d):
    return 'hub1_campaign:' + str(d['account_id']) + ':' + d['object_id']


def _payload(j):
    if (type(j) is not dict or not reader._id(j.get('id')) or not reader._id(j.get('created_by'))
            or j.get('job_type') != JOB_TYPE):
        raise reader._Blocked('execution_job_invalid')
    p = reader._object(j.get('payload_json'), 262144)
    if (set(p) != {'schema', 'execution_request_audit_id', 'plan'} or p.get('schema') != JOB_SCHEMA
            or not reader._id(p.get('execution_request_audit_id'))):
        raise reader._Blocked('execution_job_invalid')
    plan, d = _plan(p['plan'])
    if d['owner_id'] != j['created_by'] or d['job_id'] == j['id']:
        raise reader._Blocked('execution_job_invalid')
    return p, plan, d


def _claimed(runtime, con, j, kind=JOB_TYPE):
    row = runtime['one'](con,
        'SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs '
        'WHERE id=%s AND created_by=%s AND job_type=%s LIMIT 1', (j['id'], j['created_by'], kind))
    if (not isinstance(row, dict) or row.get('id') != j['id'] or row.get('created_by') != j['created_by']
            or row.get('job_type') != kind or row.get('status') != 'running'
            or row.get('payload_json') != j['payload_json']):
        raise reader._Blocked('execution_job_not_current')


def _latest(runtime, con, action, scope):
    return runtime['one'](con,
        'SELECT id,actor_user_id,status,payload_json,result_json FROM hub_agent_action_log '
        'WHERE action_type=%s AND scope_key=%s ORDER BY id DESC LIMIT 1', (action, scope))


def _consent(runtime, con, j, p, plan, d, *, fresh=True):
    row = _latest(runtime, con, 'hub1_direct_execute_request', _scope(d))
    if (not isinstance(row, dict) or row.get('id') != p['execution_request_audit_id']
            or row.get('actor_user_id') != d['owner_id'] or row.get('status') != 'recorded'):
        raise reader._Blocked('execution_consent_not_current')
    event = reader._object(row.get('payload_json'), 262144)
    if (event.get('schema') != REQUEST_SCHEMA or event.get('execute_job_id') != j['id']
            or event.get('plan') != plan or event.get('explicit_execution_consent') is not True):
        raise reader._Blocked('execution_consent_invalid')
    if fresh:
        _consent_time(event)
    _actor(event.get('actor_context'), d['owner_id'], d)
    return event


def _verified_observation(runtime, con, plan, d):
    """A descriptor/JSON fixture cannot mint execution authority."""
    request = _latest(runtime, con, 'hub1_provider_read_request', read_job._scope(d))
    if (not isinstance(request, dict) or request.get('id') != plan['read_request_audit_id']
            or request.get('actor_user_id') != d['owner_id'] or request.get('status') != 'recorded'):
        raise reader._Blocked('execution_observation_not_current')
    event = reader._object(request.get('payload_json'), 262144)
    if (event.get('schema') != read_job.REQUEST_SCHEMA or event.get('read_job_id') != plan['read_job_id']
            or event.get('descriptor') != d or event.get('explicit_read_consent') is not True):
        raise reader._Blocked('execution_observation_invalid')
    original = runtime['one'](con,
        "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s "
        "AND created_by=%s AND job_type='hub1_direct_read' LIMIT 1", (plan['read_job_id'], d['owner_id']))
    if not isinstance(original, dict) or original.get('status') != 'done':
        raise reader._Blocked('execution_observation_invalid')
    old = reader._object(original.get('payload_json'), 262144)
    if (old.get('schema') != read_job.JOB_SCHEMA or old.get('read_request_audit_id') != plan['read_request_audit_id']
            or old.get('descriptor') != d):
        raise reader._Blocked('execution_observation_invalid')
    row = _latest(runtime, con, 'hub1_provider_read_result', 'hub1_read_result:' + str(plan['read_job_id']))
    if (not isinstance(row, dict) or row.get('id') != plan['read_result_audit_id']
            or row.get('actor_user_id') != d['owner_id'] or row.get('status') != 'recorded'):
        raise reader._Blocked('execution_observation_invalid')
    identity = reader._object(row.get('payload_json'), 262144)
    result = reader._object(row.get('result_json'), 262144)
    if (identity.get('schema') != read_job.RESULT_SCHEMA or identity.get('read_job_id') != plan['read_job_id']
            or identity.get('read_request_audit_id') != plan['read_request_audit_id']
            or identity.get('descriptor_sha256') != reader._digest(d)
            or result.get('schema') != reader.SCHEMA or result.get('status') != 'read'
            or result.get('request_count') != 1 or result.get('external_writes_performed') is not False):
        raise reader._Blocked('execution_observation_invalid')
    evidence = result.get('read_evidence')
    if (type(evidence) is not dict or evidence.get('schema') != 'felice.hub1.provider_read.observation.v1'
            or evidence.get('purpose') != 'observation_only' or evidence.get('source') != reader.SOURCE
            or evidence.get('transport') != 'existing_unified_agent_client'
            or evidence.get('descriptor_sha256') != reader._digest(d)
            or evidence.get('observed_at') != plan['observed_at']
            or evidence.get('response_sha256') != plan['response_sha256']):
        raise reader._Blocked('execution_observation_invalid')
    for key in ('case_id', 'job_id', 'owner_id', 'proposal_id', 'payload_hash', 'approval_audit_id',
                'approval_revision', 'account_id', 'account_external_id', 'object_id'):
        if evidence.get(key) != d[key]:
            raise reader._Blocked('execution_observation_invalid')
    response = reader._response(result.get('provider_response'), d['object_id'])
    row = response['result']['Campaigns'][0]
    terms = [] if row['NegativeKeywords'] is None else row['NegativeKeywords']['Items']
    if (reader._digest(response) != plan['response_sha256'] or terms != plan['current_terms']
            or row['Type'] != plan['campaign_type']):
        raise reader._Blocked('execution_observation_invalid')


def _no_outer_scope(runtime):
    engine = runtime.get('execution_policy')
    if engine is None or not callable(getattr(engine, 'current_policy', None)):
        raise reader._Blocked('existing_policy_unavailable')
    # All existing v1 scopes explicitly prohibit writes, including allow_api_reads.
    # They are never cleared, replaced, or narrowed into a write permission.
    if engine.current_policy() is not None:
        raise reader._Blocked('outer_read_only_policy')


class _ExactTransport:
    """Private fixed-operation guard over the unchanged existing HTTP helper."""
    def __init__(self, runtime, con, plan, descriptor, *, read_only=False):
        _no_outer_scope(runtime)
        self.runtime, self.con, self.plan, self.d = runtime, con, plan, descriptor
        self.reads = self.writes = 0
        self.read_only = read_only
        self.armed = False
        self.bound_login = None
        self.update = {'method': 'update', 'params': {'Campaigns': [{
            'Id': int(descriptor['object_id']), 'NegativeKeywords': {'Items': deepcopy(plan['target_terms'])}}]}}

    def check_connection(self):
        login = reader._connection(self.runtime, self.con, self.d)
        if self.bound_login is not None and login != self.bound_login:
            raise reader._Blocked('account_connection_changed')
        return login

    def _credentials(self):
        _no_outer_scope(self.runtime)
        login = self.check_connection()
        cred = self.runtime['_yandex_cred']('direct', self.d['account_id'])
        if (type(cred) is not dict or type(cred.get('token')) is not str or not cred['token'].strip()
                or len(cred['token']) > 8192 or re.search(r'[\x00-\x1f]', cred['token'])
                or type(cred.get('client_login', '')) is not str or cred.get('client_login', '').strip() != login):
            raise reader._Blocked('credential_binding_mismatch')
        base = self.runtime.get('YANDEX_DIRECT_API')
        if base not in ('https://api.direct.yandex.com/json/v5', 'https://api.direct.yandex.com/json/v501'):
            raise reader._Blocked('existing_direct_endpoint_invalid')
        self.bound_login = login
        return base + '/campaigns', self.runtime['_direct_headers'](cred['token'], login)

    def get(self):
        if self.reads >= (1 if self.read_only else 2):
            raise reader._Blocked('execution_read_budget')
        url, headers = self._credentials()
        body = {'method': 'get', 'params': {'SelectionCriteria': {'Ids': [int(self.d['object_id'])]},
                'FieldNames': ['Id', 'Type', 'NegativeKeywords']}}
        policy = {'schema': 'felice.execution_policy.v1', 'mode': 'allow_api_reads',
            'allowed_sources': [reader.SOURCE], 'allowed_accounts': {reader.SOURCE: [
                {'account_id': self.d['account_id'], 'account_external_id': self.d['account_external_id']}]},
            'max_external_requests': 1, 'external_writes_allowed': False}
        engine = self.runtime['execution_policy']
        with engine.execution_scope(policy) as state, engine.account_scope(reader.SOURCE, self.d['account_id'], self.d['account_external_id']):
            self.reads += 1
            raw = self.runtime['_http_json']('POST', url, headers, body, timeout=15)
            trace = engine.audit_snapshot(state)
            if trace.get('performed') != 1 or trace.get('succeeded') != 1:
                raise reader._Blocked('existing_transport_not_observed')
        self.check_connection()
        return reader._response(raw, self.d['object_id'])

    def update_once(self):
        if self.read_only or not self.armed or self.writes or self.reads != 1:
            raise reader._Blocked('execution_write_not_armed')
        url, headers = self._credentials()
        body = deepcopy(self.update)
        expected = {'method': 'update', 'params': {'Campaigns': [{
            'Id': int(self.d['object_id']), 'NegativeKeywords': {'Items': self.plan['target_terms']}}]}}
        if body != expected or canonical_hash(body) != canonical_hash(expected):
            raise reader._Blocked('execution_write_payload_changed')
        # _http_json outside a v1 analysis scope is also the normal collector path.
        # This caller adds an exact one-use guard instead of weakening that policy.
        _no_outer_scope(self.runtime)
        self.writes = 1
        return self.runtime['_http_json']('POST', url, headers, body, timeout=15)


def _terms_from_response(response):
    row = response['result']['Campaigns'][0]
    return row['Type'], [] if row['NegativeKeywords'] is None else row['NegativeKeywords']['Items']


def _acknowledgement(raw, campaign):
    """Only documented singleton Id success / Errors-without-Id rejection."""
    if type(raw) is not dict or set(raw) != {'result'} or type(raw.get('result')) is not dict:
        return 'unknown', [], []
    rows = raw['result'].get('UpdateResults')
    if type(rows) is not list or len(rows) != 1 or type(rows[0]) is not dict:
        return 'unknown', [], []
    row = rows[0]
    def codes(value):
        if type(value) is not list or not value or len(value) > 100:
            return None
        result = []
        for item in value:
            code = item.get('Code') if type(item) is dict else None
            if type(code) is not int or code < 0:
                return None
            result.append(code)
        return result
    errors = codes(row['Errors']) if 'Errors' in row else []
    warnings = codes(row['Warnings']) if 'Warnings' in row else []
    if errors is None or warnings is None:
        return 'unknown', [], []
    if errors and 'Id' not in row:
        return 'rejected', errors, warnings
    if errors or type(row.get('Id')) not in (int, str) or str(row['Id']) != campaign:
        return 'unknown', [], []
    return 'accepted', [], warnings


def _outcome(j, plan, status='blocked', reason='execution_not_started'):
    return {'schema': OUTCOME_SCHEMA, 'status': status, 'reason': reason, 'execute_job_id': j['id'],
        'operation_sha256': plan['operation_sha256'], 'update_attempted': False, 'update_acknowledged': False,
        'application_verified': False, 'desired_state_observed': None, 'external_writes_performed': False,
        'read_requests': 0, 'write_requests': 0, 'observed_at': None, 'current_terms': None,
        'error_codes': [], 'warning_codes': [], 'reconciliation_required': False, 'business_effect_measured': False}


def _review_allows_new(runtime, con, d, plan, attempt, raw):
    """Validate the existing journal decision, never infer authorship from GET.
    A later project must obtain its own provider observation after the decision."""
    if not plan:
        return False
    owner, original_id = attempt.get('actor_user_id'), raw['execute_job_id']
    original = runtime['one'](con,
        "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' LIMIT 1",
        (original_id, owner))
    if not original:
        return False
    old = reader._object(original.get('payload_json'), 262144)
    prior_plan, prior = _plan(old.get('plan'))
    if (_campaign(prior) != _campaign(d) or prior['account_external_id'] != d['account_external_id']
            or (prior['case_id'], prior['proposal_id']) == (d['case_id'], d['proposal_id'])):
        return False
    grant_row = _latest(runtime, con, 'hub1_direct_execute_request', _scope(prior))
    if (not grant_row or grant_row.get('id') != old.get('execution_request_audit_id')
            or grant_row.get('actor_user_id') != owner or grant_row.get('status') != 'recorded'):
        return False
    grant = reader._object(grant_row.get('payload_json'), 262144)
    if (grant.get('schema') != REQUEST_SCHEMA or grant.get('execute_job_id') != original_id
            or grant.get('plan') != prior_plan or grant.get('explicit_execution_consent') is not True):
        return False
    attempt_id, stamp = _reconcile_attempt(runtime, con, original_id, owner, old, prior_plan, prior, grant)
    review = _latest(runtime, con, 'hub1_direct_unknown_review', 'hub1_review:' + str(original_id))
    if (not review or not reader._id(review.get('id')) or review.get('actor_user_id') != owner
            or review.get('status') != 'recorded'
            or not review['id'] < plan['read_request_audit_id'] < plan['read_result_audit_id']):
        return False
    event = reader._object(review.get('payload_json'), 262144)
    if (event.get('schema') != 'felice.hub1.direct_unknown_review.v1'
            or event.get('decision') != 'allow_new_separate_projects'
            or event.get('application_attribution_confirmed') is not False
            or event.get('external_writes_performed') is not False):
        return False
    _actor(event.get('actor_context'), owner, prior)
    read = _latest(runtime, con, 'hub1_direct_reconcile_request', 'hub1_reconcile:' + str(original_id))
    if not read or read.get('status') != 'recorded' or read.get('actor_user_id') != owner:
        return False
    request = reader._object(read.get('payload_json'), 262144)
    read_id = request.get('reconcile_job_id')
    if (request.get('schema') != RECONCILE_REQUEST_SCHEMA or not reader._id(read_id)
            or request.get('execute_job_id') != original_id
            or request.get('execution_request_audit_id') != old['execution_request_audit_id']
            or request.get('operation_sha256') != prior_plan['operation_sha256']
            or request.get('explicit_read_consent') is not True):
        return False
    receipt = _latest(runtime, con, 'hub1_direct_reconcile_result', 'hub1_reconcile_result:' + str(read_id))
    if not receipt or receipt.get('status') != 'recorded' or receipt.get('actor_user_id') != owner:
        return False
    identity = reader._object(receipt.get('payload_json'), 262144)
    out = reader._object(receipt.get('result_json'), 262144)
    if (identity.get('schema') != RECONCILE_RESULT_SCHEMA or identity.get('reconcile_job_id') != read_id
            or identity.get('reconcile_request_audit_id') != read['id'] or identity.get('execute_job_id') != original_id
            or identity.get('operation_sha256') != prior_plan['operation_sha256']
            or out.get('schema') != RECONCILE_OUTCOME_SCHEMA or out.get('execute_job_id') != original_id
            or out.get('operation_sha256') != prior_plan['operation_sha256']
            or out.get('attempt_audit_id') != attempt_id or out.get('attempt_started_at') != stamp
            or out.get('status') not in ('target_observed', 'state_observed')
            or type(out.get('read_requests')) is not int or out['read_requests'] != 1
            or out.get('application_attribution_confirmed') is not False
            or out.get('external_writes_performed') is not False or out.get('execution_fence_cleared') is not False
            or out.get('observed_campaign_type') not in ('TEXT_CAMPAIGN', 'UNIFIED_CAMPAIGN')):
        return False
    target = out['observed_campaign_type'] == prior_plan['campaign_type'] and _equal(out.get('current_terms'), prior_plan['target_terms'])
    if out.get('desired_state_observed') is not target or (out['status'] == 'target_observed') != target:
        return False
    saved = runtime['one'](con,
        "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_reconcile' LIMIT 1",
        (read_id, owner))
    if not saved or saved.get('status') != 'done':
        return False
    payload = reader._object(saved.get('payload_json'), 262144)
    if (payload.get('schema') != RECONCILE_JOB_SCHEMA or payload.get('reconcile_request_audit_id') != read['id']
            or payload.get('execute_job_id') != original_id or payload.get('reconciliation_result') != out):
        return False
    expected = {'execute_job_id': original_id, 'execution_request_audit_id': old['execution_request_audit_id'],
        'operation_sha256': prior_plan['operation_sha256'], 'attempt_audit_id': attempt_id,
        'reconcile_job_id': read_id, 'reconcile_request_audit_id': read['id'], 'reconcile_result_audit_id': receipt['id'],
        'reconcile_result_sha256': hashlib.sha256(receipt['result_json'].encode('utf-8')).hexdigest()}
    observed, reviewed = read_job._time(out.get('observed_at')), read_job._time(event.get('reviewed_at'))
    return (event.get('basis') == expected and attempt_id < read['id'] < receipt['id'] < review['id']
            and read_job._time(stamp) <= observed <= reviewed <= datetime.now(timezone.utc)
            and (reviewed - observed).total_seconds() <= MAX_CONSENT_SECONDS
            and read_job._time(plan['observed_at']) >= reviewed)


def _campaign_fence(runtime, con, d, plan=None):
    attempt = _latest(runtime, con, 'hub1_direct_write_attempt', _campaign(d))
    if not attempt:
        return
    raw = reader._object(attempt.get('payload_json'), 262144)
    if (attempt.get('status') != 'recorded' or raw.get('schema') != ATTEMPT_SCHEMA
            or not reader._id(raw.get('execute_job_id'))):
        raise reader._Blocked('campaign_execution_unresolved')
    row = _latest(runtime, con, 'hub1_direct_execute_result', 'hub1_execute_result:' + str(raw['execute_job_id']))
    if not row or reader._object(row.get('result_json'), 262144).get('status') == 'unknown':
        if _review_allows_new(runtime, con, d, plan, attempt, raw):
            return
        raise reader._Blocked('campaign_execution_unresolved')
    identity, result = reader._object(row.get('payload_json')), reader._object(row.get('result_json'), 262144)
    if (row.get('status') != 'recorded' or row.get('actor_user_id') != attempt.get('actor_user_id')
            or identity.get('schema') != RESULT_SCHEMA or identity.get('execute_job_id') != raw['execute_job_id']
            or identity.get('execution_request_audit_id') != raw.get('execution_request_audit_id')
            or identity.get('operation_sha256') != raw.get('operation_sha256')
            or result.get('schema') != OUTCOME_SCHEMA or result.get('status') not in ('applied', 'failed')
            or result.get('execute_job_id') != raw['execute_job_id']
            or result.get('operation_sha256') != raw.get('operation_sha256')
            or result.get('update_attempted') is not True
            or type(result.get('write_requests')) is not int or result['write_requests'] != 1
            or result.get('reconciliation_required') is not False):
        raise reader._Blocked('campaign_execution_unresolved')
    if (result['status'] == 'applied' and (result.get('application_verified') is not True
            or result.get('update_acknowledged') is not True or result.get('external_writes_performed') is not True)
            or result['status'] == 'failed' and (result.get('update_acknowledged') is not False
                or result.get('application_verified') is not False
                or result.get('desired_state_observed') is True
                or result.get('external_writes_performed') is not False
                or type(result.get('error_codes')) is not list or not 1 <= len(result['error_codes']) <= 100
                or any(type(code) is not int or code < 0 for code in result['error_codes']))):
        raise reader._Blocked('campaign_execution_unresolved')
    original = runtime['one'](con, "SELECT payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' LIMIT 1",
        (raw['execute_job_id'], attempt.get('actor_user_id')))
    if not original:
        raise reader._Blocked('campaign_execution_unresolved')
    prior = reader._object(original.get('payload_json'), 262144).get('plan', {}).get('descriptor', {})
    if prior.get('case_id') == d['case_id'] and prior.get('proposal_id') == d['proposal_id']:
        raise reader._Blocked('proposal_execution_attempt_exists')


def _proposal_attempt_fence(runtime, con, d):
    """A later successful *other* project cannot rearm this proposal's attempt."""
    rows = runtime['many'](con,
        'SELECT actor_user_id,payload_json FROM hub_agent_action_log '
        'WHERE action_type=%s AND scope_key=%s ORDER BY id DESC LIMIT 101',
        ('hub1_direct_execute_request', _scope(d)))
    # Fail closed rather than silently omit history at the bounded scan limit.
    if not isinstance(rows, list) or not rows or len(rows) > 100:
        raise reader._Blocked('proposal_execution_history_unavailable')
    for row in rows:
        event = reader._object(row.get('payload_json'), 262144)
        if (row.get('actor_user_id') != d['owner_id'] or event.get('schema') != REQUEST_SCHEMA
                or not reader._id(event.get('execute_job_id'))):
            raise reader._Blocked('proposal_execution_history_unavailable')
        original = runtime['one'](con,
            "SELECT payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s "
            "AND job_type='hub1_direct_execute' LIMIT 1", (event['execute_job_id'], d['owner_id']))
        if not original:
            raise reader._Blocked('proposal_execution_history_unavailable')
        old = reader._object(original.get('payload_json'), 262144)
        if 'execution_attempt_started_at' in old:
            raise reader._Blocked('proposal_execution_attempt_exists')


def _attempt(runtime, con, j, p, plan, d):
    con.begin()
    try:
        row = runtime['one'](con, "SELECT id FROM hub_agent_strategy_memory WHERE id=%s AND created_by=%s AND memory_type='management_case' FOR UPDATE", (d['case_id'], d['owner_id']))
        if not row or row.get('id') != d['case_id']:
            raise reader._Blocked('case_unavailable')
        _claimed(runtime, con, j)
        _consent(runtime, con, j, p, plan, d)
        _verified_observation(runtime, con, plan, d)
        reader._current_context(runtime, con, d)
        reader._connection(runtime, con, d)
        _campaign_fence(runtime, con, d, plan)
        _proposal_attempt_fence(runtime, con, d)
        stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        event = {'schema': ATTEMPT_SCHEMA, 'execute_job_id': j['id'],
            'execution_request_audit_id': p['execution_request_audit_id'],
            'operation_sha256': plan['operation_sha256'], 'attempt_started_at': stamp,
            'provider_outcome': 'unknown_until_result', 'external_writes_performed': None}
        changed = runtime['exec1'](con, "INSERT INTO hub_agent_action_log (action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES('hub1_direct_write_attempt','direct',%s,%s,0,'recorded',%s,'{}',%s,'{}',NULL)",
            (_campaign(d), d['owner_id'], 'Начата однократная попытка изменения; результат ещё не подтверждён.', reader._json(event)))
        if changed != 1:
            raise RuntimeError('execution_attempt_not_saved')
        saved = deepcopy(p);saved['execution_attempt_started_at'] = stamp
        raw = reader._json(saved)
        if runtime['exec1'](con, "UPDATE hub_agent_jobs SET payload_json=%s WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' AND status='running'", (raw, j['id'], d['owner_id'])) != 1:
            raise RuntimeError('execution_attempt_job_not_saved')
        con.commit();j['payload_json'] = raw
        return saved
    except Exception:
        con.rollback();raise


def _persist(runtime, con, j, p, result, *, reconcile=False):
    """Retain attempted writes even if the original proposal was later revoked."""
    kind = RECONCILE_TYPE if reconcile else JOB_TYPE
    event = ({'schema': RECONCILE_RESULT_SCHEMA, 'reconcile_job_id': j['id'],
              'reconcile_request_audit_id': p['reconcile_request_audit_id'],
              'execute_job_id': p['execute_job_id'], 'operation_sha256': result['operation_sha256']}
             if reconcile else {'schema': RESULT_SCHEMA, 'execute_job_id': j['id'],
              'execution_request_audit_id': p['execution_request_audit_id'], 'operation_sha256': result['operation_sha256']})
    action = 'hub1_direct_reconcile_result' if reconcile else 'hub1_direct_execute_result'
    scope = ('hub1_reconcile_result:' if reconcile else 'hub1_execute_result:') + str(j['id'])
    message = {'applied': 'Изменение принято Директом и подтверждено повторным чтением.',
        'already_applied': 'Целевая минус-фраза уже присутствует; эта попытка запись не отправляла.',
        'unknown': 'Результат попытки изменения не подтверждён. Повторная запись заблокирована.',
        'failed': 'Директ отклонил изменение. Автоматический повтор не выполняется.',
        'target_observed': 'Целевое состояние сейчас наблюдается; авторство изменения не подтверждено.',
        'state_observed': 'Текущее состояние прочитано; неопределённость прежней попытки сохраняется.'
    }.get(result['status'], 'Проверка завершена. Подробности сохранены в карточке.')
    con.begin()
    try:
        _claimed(runtime, con, j, kind)
        if runtime['exec1'](con, "INSERT INTO hub_agent_action_log (action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES(%s,'direct',%s,%s,0,'recorded',%s,'{}',%s,%s,NULL)",
                (action, scope, j['created_by'], message, reader._json(event), reader._json(result))) != 1:
            raise RuntimeError('execution_result_not_saved')
        saved = deepcopy(p);saved['reconciliation_result' if reconcile else 'execution_result'] = result
        if runtime['exec1'](con, "UPDATE hub_agent_jobs SET status='done',payload_json=%s,result_text=%s,error_text=NULL,finished_at=NOW() WHERE id=%s AND created_by=%s AND job_type=%s AND status='running'",
                (reader._json(saved), message, j['id'], j['created_by'], kind)) != 1:
            raise RuntimeError('execution_completion_not_saved')
        con.commit();return result
    except Exception:
        con.rollback();raise


def _error(runtime, con, j, reason='execution_job_unavailable'):
    if type(j) is dict and reader._id(j.get('id')) and reader._id(j.get('created_by')):
        try:
            runtime['exec1'](con, "UPDATE hub_agent_jobs SET status='error',error_text=%s,finished_at=NOW() WHERE id=%s AND created_by=%s AND job_type=%s AND status='running'",
                ('Проверка результата требуется перед любыми дальнейшими действиями.', j['id'], j['created_by'], j.get('job_type')))
        except Exception:
            pass
    if type(j) is dict and j.get('job_type') == RECONCILE_TYPE:
        return {'schema': RECONCILE_OUTCOME_SCHEMA, 'status': 'unavailable', 'reason': reason,
                'external_writes_performed': False, 'application_attribution_confirmed': False,
                'execution_fence_cleared': False}
    return {'schema': OUTCOME_SCHEMA, 'status': 'unknown', 'reason': reason, 'external_writes_performed': None,
            'reconciliation_required': True, 'business_effect_measured': False}


def process_claimed(runtime, con, job):
    j = deepcopy(job);lock = None;transport = None
    try:
        p, plan, d = _payload(j)
        _claimed(runtime, con, j)
        result = _outcome(j, plan)
        try:
            _no_outer_scope(runtime)
            _consent(runtime, con, j, p, plan, d)
            _verified_observation(runtime, con, plan, d)
            reader._current_context(runtime, con, d)
            read_job._probe_actor(runtime, d['owner_id'])
            lock_name = 'hub1_direct:' + str(d['account_id']) + ':' + d['object_id']
            acquired = runtime['one'](con, 'SELECT GET_LOCK(%s,0) AS acquired', (lock_name,))
            if not isinstance(acquired, dict) or acquired.get('acquired') != 1:
                raise reader._Blocked('campaign_execution_busy')
            lock = lock_name
            _campaign_fence(runtime, con, d, plan)
            _proposal_attempt_fence(runtime, con, d)
            transport = _ExactTransport(runtime, con, plan, d)
            before = transport.get()
            read_job._probe_actor(runtime, d['owner_id'])
            reader._current_context(runtime, con, d)
            reader._connection(runtime, con, d)
            _consent(runtime, con, j, p, plan, d)
            campaign_type, terms = _terms_from_response(before)
            result.update(current_terms=terms, observed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
            if campaign_type != plan['campaign_type']:
                result.update(status='stale', reason='campaign_type_changed')
            elif _equal(terms, plan['target_terms']):
                result.update(status='already_applied', reason='target_already_matches', desired_state_observed=True)
            elif not _equal(terms, plan['current_terms']):
                result.update(status='stale', reason='current_campaign_differs_from_confirmed')
            else:
                read_job._probe_actor(runtime, d['owner_id'])
                _no_outer_scope(runtime)
                p = _attempt(runtime, con, j, p, plan, d)
                transport.armed = True
                try:
                    # The case row lock may have waited since the last probe.
                    # Recheck after its commit, outside any DB transaction.
                    read_job._probe_actor(runtime, d['owner_id'])
                    raw = transport.update_once()
                    ack, errors, warnings = _acknowledgement(raw, d['object_id'])
                except Exception:
                    ack, errors, warnings = 'unknown', [], []
                result.update(update_attempted=transport.writes == 1, write_requests=transport.writes,
                    update_acknowledged=ack == 'accepted', external_writes_performed=True if ack == 'accepted' else False if ack == 'rejected' else None,
                    error_codes=errors, warning_codes=warnings, status='failed' if ack == 'rejected' else 'unknown',
                    reason='provider_rejected' if ack == 'rejected' else 'write_outcome_unconfirmed', reconciliation_required=ack != 'rejected')
                if ack != 'rejected':
                    try:
                        read_job._probe_actor(runtime, d['owner_id'])
                        after = transport.get()
                        read_job._probe_actor(runtime, d['owner_id'])
                        after_type, current = _terms_from_response(after)
                        target = after_type == plan['campaign_type'] and _equal(current, plan['target_terms'])
                        result.update(current_terms=current, observed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'), desired_state_observed=target)
                        if ack == 'accepted' and target:
                            result.update(status='applied', reason='provider_ack_and_readback_match', application_verified=True, reconciliation_required=False)
                    except Exception:
                        result['reason'] = 'readback_unavailable'
        except reader._Blocked as exc:
            result.update(status='blocked', reason=str(exc))
        except Exception:
            result.update(status='blocked', reason='execution_preflight_unavailable')
        if transport:
            result.update(read_requests=transport.reads, write_requests=transport.writes)
        return _persist(runtime, con, j, p, result)
    except Exception:
        return _error(runtime, con, j)
    finally:
        if lock:
            try:runtime['one'](con, 'SELECT RELEASE_LOCK(%s) AS released', (lock,))
            except Exception:pass


def _reconcile_attempt(runtime, con, original_id, owner, old, plan, d, grant):
    """Called under the campaign lock. Only the original uncertain attempt
    can authorize a reconciliation receipt, not a queued job or a known result."""
    original = runtime['one'](con,
        "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' LIMIT 1",
        (original_id, owner))
    if (not original or owner != d['owner_id']
            or reader._object(original.get('payload_json'), 262144) != old
            or old.get('schema') != JOB_SCHEMA or not reader._id(old.get('execution_request_audit_id'))):
        raise reader._Blocked('reconcile_attempt_not_current')
    if original.get('status') not in ('done', 'error'):
        # A crashed worker may leave an expired running reservation. The
        # campaign lock and durable marker still prohibit any new dispatch.
        if (original.get('status') not in ('pending', 'running')
                or read_job._time(grant.get('expires_at')) > datetime.now(timezone.utc)):
            raise reader._Blocked('reconcile_attempt_not_current')
    stamp = old.get('execution_attempt_started_at')
    if type(stamp) is not str:
        raise reader._Blocked('reconcile_attempt_missing')
    started = read_job._time(stamp)
    if started > datetime.now(timezone.utc):
        raise reader._Blocked('reconcile_attempt_invalid')
    attempt = _latest(runtime, con, 'hub1_direct_write_attempt', _campaign(d))
    raw = reader._object(attempt.get('payload_json'), 262144) if attempt else {}
    if (not attempt or not reader._id(attempt.get('id'))
            or attempt.get('status') != 'recorded' or attempt.get('actor_user_id') != owner
            or raw.get('schema') != ATTEMPT_SCHEMA or raw.get('execute_job_id') != original_id
            or raw.get('execution_request_audit_id') != old['execution_request_audit_id']
            or raw.get('operation_sha256') != plan['operation_sha256']
            or raw.get('attempt_started_at') != stamp
            or raw.get('provider_outcome') != 'unknown_until_result'
            or 'external_writes_performed' not in raw or raw['external_writes_performed'] is not None):
        raise reader._Blocked('reconcile_attempt_invalid')
    row = _latest(runtime, con, 'hub1_direct_execute_result', 'hub1_execute_result:' + str(original_id))
    if row:
        identity, out = reader._object(row.get('payload_json')), reader._object(row.get('result_json'), 262144)
        if (row.get('status') != 'recorded' or row.get('actor_user_id') != owner
                or identity.get('schema') != RESULT_SCHEMA or identity.get('execute_job_id') != original_id
                or identity.get('execution_request_audit_id') != old['execution_request_audit_id']
                or identity.get('operation_sha256') != plan['operation_sha256']
                or out.get('schema') != OUTCOME_SCHEMA or out.get('execute_job_id') != original_id
                or out.get('operation_sha256') != plan['operation_sha256']
                or out.get('status') != 'unknown' or out.get('reconciliation_required') is not True
                or out.get('application_verified') is not False
                or type(out.get('update_acknowledged')) is not bool
                or 'external_writes_performed' not in out
                or out['external_writes_performed'] is not (True if out['update_acknowledged'] else None)
                or old.get('execution_result') != out):
            raise reader._Blocked('reconcile_attempt_not_unknown')
    elif 'execution_result' in old:
        # The result and job completion are persisted together. A lost
        # journal with a surviving result is not proof of an unknown outcome.
        raise reader._Blocked('reconcile_attempt_invalid')
    return attempt['id'], stamp


def process_reconcile(runtime, con, job):
    j = deepcopy(job);transport = None;lock = None
    try:
        if (type(j) is not dict or not reader._id(j.get('id')) or not reader._id(j.get('created_by'))
                or j.get('job_type') != RECONCILE_TYPE):
            raise reader._Blocked('reconcile_job_invalid')
        p = reader._object(j.get('payload_json'), 262144)
        if (set(p) != {'schema', 'reconcile_request_audit_id', 'execute_job_id'}
                or p.get('schema') != RECONCILE_JOB_SCHEMA
                or not reader._id(p.get('reconcile_request_audit_id')) or not reader._id(p.get('execute_job_id'))):
            raise reader._Blocked('reconcile_job_invalid')
        _claimed(runtime, con, j, RECONCILE_TYPE)
        original = runtime['one'](con, "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s AND job_type='hub1_direct_execute' LIMIT 1", (p['execute_job_id'], j['created_by']))
        if not original:
            raise reader._Blocked('reconcile_execution_unavailable')
        old = reader._object(original['payload_json'], 262144)
        plan, d = _plan(old.get('plan'))
        grant = runtime['one'](con, "SELECT id,actor_user_id,status,payload_json FROM hub_agent_action_log WHERE id=%s AND action_type='hub1_direct_execute_request' LIMIT 1", (old.get('execution_request_audit_id'),))
        if (not grant or grant.get('actor_user_id') != d['owner_id'] or grant.get('status') != 'recorded'):
            raise reader._Blocked('reconcile_execution_unavailable')
        grant_payload = reader._object(grant.get('payload_json'), 262144)
        if (grant_payload.get('schema') != REQUEST_SCHEMA or grant_payload.get('execute_job_id') != p['execute_job_id']
                or grant_payload.get('plan') != plan or grant_payload.get('explicit_execution_consent') is not True):
            raise reader._Blocked('reconcile_execution_unavailable')
        result = {'schema': RECONCILE_OUTCOME_SCHEMA, 'status': 'blocked', 'reason': 'reconcile_not_started',
            'execute_job_id': p['execute_job_id'], 'operation_sha256': plan['operation_sha256'],
            'read_requests': 0, 'observed_at': None, 'current_terms': None, 'desired_state_observed': None,
            'application_attribution_confirmed': False, 'external_writes_performed': False, 'execution_fence_cleared': False,
            'attempt_audit_id': None, 'attempt_started_at': None, 'observed_campaign_type': None}
        try:
            row = _latest(runtime, con, 'hub1_direct_reconcile_request', 'hub1_reconcile:' + str(p['execute_job_id']))
            if (not row or row.get('id') != p['reconcile_request_audit_id'] or row.get('actor_user_id') != j['created_by']
                    or row.get('status') != 'recorded'):
                raise reader._Blocked('reconcile_consent_not_current')
            event = reader._object(row.get('payload_json'), 262144)
            if (event.get('schema') != RECONCILE_REQUEST_SCHEMA or event.get('reconcile_job_id') != j['id']
                    or event.get('execute_job_id') != p['execute_job_id']
                    or event.get('execution_request_audit_id') != old.get('execution_request_audit_id')
                    or event.get('operation_sha256') != plan['operation_sha256']
                    or event.get('explicit_read_consent') is not True or d['owner_id'] != j['created_by']):
                raise reader._Blocked('reconcile_consent_invalid')
            _consent_time(event);_actor(event.get('actor_context'), d['owner_id'], d)
            _no_outer_scope(runtime)
            read_job._probe_actor(runtime, d['owner_id'])
            lock_name = 'hub1_direct:' + str(d['account_id']) + ':' + d['object_id']
            acquired = runtime['one'](con, 'SELECT GET_LOCK(%s,0) AS acquired', (lock_name,))
            if not acquired or acquired.get('acquired') != 1:
                raise reader._Blocked('campaign_execution_busy')
            lock = lock_name
            attempt_id, stamp = _reconcile_attempt(runtime, con, p['execute_job_id'], j['created_by'],
                                                    old, plan, d, grant_payload)
            result.update(attempt_audit_id=attempt_id, attempt_started_at=stamp)
            # Consume a reconciliation too: process restarts never silently reread.
            saved = dict(p, reconciliation_started_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
            raw = reader._json(saved)
            if runtime['exec1'](con, "UPDATE hub_agent_jobs SET payload_json=%s WHERE id=%s AND created_by=%s AND job_type='hub1_direct_reconcile' AND status='running'", (raw, j['id'], j['created_by'])) != 1:
                raise RuntimeError('reconcile_attempt_not_saved')
            p = saved;j['payload_json'] = raw
            transport = _ExactTransport(runtime, con, plan, d, read_only=True)
            response = transport.get()
            read_job._probe_actor(runtime, d['owner_id'])
            transport.check_connection()
            campaign_type, terms = _terms_from_response(response)
            target = campaign_type == plan['campaign_type'] and _equal(terms, plan['target_terms'])
            result.update(status='target_observed' if target else 'state_observed', reason='current_state_observed',
                current_terms=terms, desired_state_observed=target, observed_campaign_type=campaign_type,
                observed_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        except reader._Blocked as exc:
            result.update(status='blocked', reason=str(exc))
        except Exception:
            result.update(status='unavailable', reason='reconciliation_unavailable')
        if transport:result['read_requests'] = transport.reads
        return _persist(runtime, con, j, p, result, reconcile=True)
    except Exception:
        return _error(runtime, con, j, 'reconcile_job_unavailable')
    finally:
        if lock:
            try:runtime['one'](con, 'SELECT RELEASE_LOCK(%s) AS released', (lock,))
            except Exception:pass


def attach(runtime):
    if type(runtime) is not dict:
        raise ValueError('Existing runtime namespace required')
    for name, handler in (('hub1_process_direct_execute_job', process_claimed),
                          ('hub1_process_direct_reconcile_job', process_reconcile)):
        existing = runtime.get(name)
        if existing is not None:
            if not getattr(existing, '_hub1_direct_execution', False):
                raise ValueError('Existing execution hook must not be overwritten')
            continue
        def run(con, job, handler=handler):
            return handler(runtime, con, job)
        run._hub1_direct_execution = True
        runtime[name] = run
    return runtime['hub1_process_direct_execute_job']
