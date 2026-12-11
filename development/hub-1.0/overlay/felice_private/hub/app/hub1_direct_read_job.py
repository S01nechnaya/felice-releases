"""Explicit one-campaign observation in the existing Agent job queue.

The authenticated PHP action records a separate, short-lived read consent in
the existing action journal. This handler accepts neither a browser-supplied
policy nor an approval as that consent. It never interprets the job as a new
question, retries the request, or changes the original analytical policy.

The CRM permission snapshot is issued by PHP and the current active admin is
rechecked through the existing native CRM CLI runtime. No invented user-role
table, parallel permission store or credentials are passed through this module.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess

import hub1_direct_live_reader as reader


JOB_TYPE = 'hub1_direct_read'
JOB_SCHEMA = 'felice.hub1.provider_read.job.v1'
REQUEST_SCHEMA = 'felice.hub1.provider_read.request.v1'
RESULT_SCHEMA = 'felice.hub1.provider_read.result.v1'
MAX_CONSENT_SECONDS = 900


def _scope(d):
    return 'hub1_read:' + str(d['case_id']) + ':' + d['proposal_id']


def _time(value):
    if type(value) is not str or len(value) > 40:
        raise reader._Blocked('read_consent_invalid')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise reader._Blocked('read_consent_invalid') from None
    if stamp.tzinfo is None or stamp.utcoffset().total_seconds() != 0:
        raise reader._Blocked('read_consent_invalid')
    return stamp


def _payload(j):
    if (type(j) is not dict or not reader._id(j.get('id'))
            or not reader._id(j.get('created_by')) or j.get('job_type') != JOB_TYPE):
        raise reader._Blocked('read_job_invalid')
    p = reader._object(j.get('payload_json'), 262144)
    if (set(p) != {'schema', 'read_request_audit_id', 'descriptor'}
            or p.get('schema') != JOB_SCHEMA or not reader._id(p.get('read_request_audit_id'))):
        raise reader._Blocked('read_job_invalid')
    d = reader._descriptor(p.get('descriptor'))
    if p['descriptor'] != d or d['owner_id'] != j['created_by'] or d['job_id'] == j['id']:
        raise reader._Blocked('read_job_invalid')
    return p, d


def _claimed(runtime, con, j):
    row = runtime['one'](con,
        "SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs "
        "WHERE id=%s AND created_by=%s AND job_type='hub1_direct_read' LIMIT 1",
        (j['id'], j['created_by']))
    if (not isinstance(row, dict) or row.get('id') != j['id']
            or row.get('created_by') != j['created_by'] or row.get('job_type') != JOB_TYPE
            or row.get('status') != 'running' or row.get('payload_json') != j['payload_json']):
        raise reader._Blocked('read_job_not_current')


def _consent(runtime, con, j, p, d):
    """Only a current server-built action-log event can supply the read policy."""
    row = runtime['one'](con,
        "SELECT id,actor_user_id,status,payload_json FROM hub_agent_action_log "
        "WHERE action_type='hub1_provider_read_request' AND scope_key=%s ORDER BY id DESC LIMIT 1",
        (_scope(d),))
    if (not isinstance(row, dict) or row.get('id') != p['read_request_audit_id']
            or row.get('actor_user_id') != d['owner_id'] or row.get('status') != 'recorded'):
        raise reader._Blocked('read_consent_not_current')
    event = reader._object(row.get('payload_json'), 262144)
    if (event.get('schema') != REQUEST_SCHEMA or event.get('read_job_id') != j['id']
            or event.get('descriptor') != d or event.get('explicit_read_consent') is not True):
        raise reader._Blocked('read_consent_invalid')
    started, expires = _time(event.get('requested_at')), _time(event.get('expires_at'))
    now = datetime.now(timezone.utc)
    lifetime = (expires - started).total_seconds()
    if not 0 < lifetime <= MAX_CONSENT_SECONDS or started > now:
        raise reader._Blocked('read_consent_invalid')
    if expires <= now:
        raise reader._Blocked('read_consent_expired')
    actor = event.get('actor_context')
    # Exact authenticated owner/admin snapshot. Explicit narrower source/account
    # constraints are honored even for an administrator.
    if (type(actor) is not dict or type(actor.get('user_id')) is not int or actor['user_id'] != d['owner_id']
            or actor.get('is_admin') is not True or type(actor.get('group_id')) is not int or actor['group_id'] != 0
            or type(actor.get('permissions')) is not dict
            or any(actor['permissions'].get(k) is not True for k in
                   ('layer_agent', 'agent_manual_request', 'layer_direct'))):
        raise reader._Blocked('read_actor_unconfirmed')
    if 'allowed_sources' in actor and (type(actor['allowed_sources']) is not list
            or reader.SOURCE not in actor['allowed_sources']):
        raise reader._Blocked('read_actor_outside_scope')
    pair = {'account_id': d['account_id'], 'account_external_id': d['account_external_id']}
    if 'allowed_accounts' in actor and (type(actor['allowed_accounts']) is not dict
            or type(actor['allowed_accounts'].get(reader.SOURCE)) is not list
            or pair not in actor['allowed_accounts'][reader.SOURCE]):
        raise reader._Blocked('read_actor_outside_scope')
    expected = {'schema': 'felice.execution_policy.v1', 'mode': 'allow_api_reads',
        'allowed_sources': [reader.SOURCE], 'allowed_accounts': {reader.SOURCE: [pair]},
        'max_external_requests': 1, 'external_writes_allowed': False, 'job_id': j['id']}
    if event.get('execution_policy') != expected:
        raise reader._Blocked('read_policy_not_exact')
    return deepcopy(expected)


def _blocked(reason, count=0):
    return {'schema': reader.SCHEMA, 'status': 'blocked', 'reason': reason,
            'provider_response': None, 'read_evidence': None, 'request_count': count,
            'external_writes_performed': False}


def _probe_actor(runtime, user_id):
    """Fixed local CLI, same configured plugin/PHP locations as sales importer."""
    root = runtime.get('ROOT')
    if not isinstance(root, (str, Path)):
        raise reader._Blocked('read_actor_probe_unavailable')
    frontend = Path(os.environ.get('FELICE_HUB_PLUGIN_ROOT') or
                    Path(root).resolve().parent / 'lk.felice.ru/plugins/felice_hub').resolve()
    runner = frontend / 'modules/agent/cli_read_actor.php'
    binary = os.environ.get('FELICE_PHP_CLI') or shutil.which('php')
    if not runner.is_file() or not binary or not Path(binary).is_file():
        raise reader._Blocked('read_actor_probe_unavailable')
    command = [str(binary), '-d', 'display_errors=0', '-d', 'log_errors=0', '-d',
               'html_errors=0', '-d', 'memory_limit=64M', str(runner), '--user-id', str(user_id)]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=10, check=False)
        if not result.stdout or len(result.stdout) > 4096:
            raise ValueError('invalid_output')
        value = json.loads(result.stdout)
        if (result.returncode != 0 or type(value) is not dict
                or value.get('schema') != 'felice.hub1.read_actor.v1'
                or type(value.get('user_id')) is not int or value['user_id'] != user_id
                or value.get('allowed') is not True):
            raise ValueError('actor_not_allowed')
    except Exception:
        raise reader._Blocked('read_actor_not_current') from None


def _start_attempt(runtime, con, j, p, d):
    """Consume this job before IO. A crash/manual reset cannot reuse its consent."""
    con.begin()
    try:
        case = runtime['one'](con,
            "SELECT id FROM hub_agent_strategy_memory WHERE id=%s AND created_by=%s "
            "AND memory_type='management_case' FOR UPDATE", (d['case_id'], d['owner_id']))
        if not isinstance(case, dict) or case.get('id') != d['case_id']:
            raise reader._Blocked('case_unavailable')
        _claimed(runtime, con, j)
        _consent(runtime, con, j, p, d)
        reader._current_context(runtime, con, d)
        attempted = dict(p, read_attempt_started_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        raw = reader._json(attempted)
        changed = runtime['exec1'](con,
            "UPDATE hub_agent_jobs SET payload_json=%s WHERE id=%s AND created_by=%s "
            "AND job_type='hub1_direct_read' AND status='running'",
            (raw, j['id'], d['owner_id']))
        if changed != 1:
            raise RuntimeError('read_attempt_not_saved')
        con.commit()
        j['payload_json'] = raw
        return attempted
    except Exception:
        con.rollback()
        raise


def _persist(runtime, con, j, p, d, result):
    """Commit the observation and job completion together under the case lock.

    No transaction is held across HTTP. A revoked decision/new request between
    the adapter's last read and this lock discards the response and evidence.
    A failed commit leaves no durable success and never requeues the same grant.
    """
    con.begin()
    try:
        case = runtime['one'](con,
            "SELECT id FROM hub_agent_strategy_memory WHERE id=%s AND created_by=%s "
            "AND memory_type='management_case' FOR UPDATE", (d['case_id'], d['owner_id']))
        if not isinstance(case, dict) or case.get('id') != d['case_id']:
            raise reader._Blocked('case_unavailable')
        _claimed(runtime, con, j)
        try:
            _consent(runtime, con, j, p, d)
            reader._current_context(runtime, con, d)
            reader._connection(runtime, con, d)
        except reader._Blocked as exc:
            # Keep only safe fixed codes, never a stale campaign or evidence.
            result = _blocked(str(exc), result['request_count'])
        message = ('Актуальные данные кампании получены. Изменения не выполнялись.'
                   if result['status'] == 'read' else
                   'Проверка актуальных данных не завершена. Изменения не выполнялись.')
        event = {'schema': RESULT_SCHEMA, 'read_job_id': j['id'],
                 'read_request_audit_id': p['read_request_audit_id'],
                 'descriptor_sha256': reader._digest(d)}
        changed = runtime['exec1'](con,
            "INSERT INTO hub_agent_action_log "
            "(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,"
            "evidence_json,payload_json,result_json,executed_at) "
            "VALUES('hub1_provider_read_result','direct',%s,%s,0,'recorded',%s,'{}',%s,%s,NULL)",
            ('hub1_read_result:' + str(j['id']), d['owner_id'], message, reader._json(event), reader._json(result)))
        if changed != 1:
            raise RuntimeError('read_result_not_saved')
        saved = deepcopy(p)
        saved['provider_read_result'] = result
        changed = runtime['exec1'](con,
            "UPDATE hub_agent_jobs SET status='done',payload_json=%s,result_text=%s,error_text=NULL,"
            "finished_at=NOW() WHERE id=%s AND created_by=%s AND job_type='hub1_direct_read' AND status='running'",
            (reader._json(saved), message, j['id'], d['owner_id']))
        if changed != 1:
            raise RuntimeError('read_job_not_saved')
        con.commit()
        return result
    except Exception:
        con.rollback()
        raise


def process_claimed(runtime, con, j):
    """Called exactly after the existing pending→running compare-and-set claim."""
    try:
        if (type(runtime) is not dict or any(not callable(runtime.get(k)) for k in
                ('one', 'exec1', 'hub1_read_direct_campaign'))
                or not callable(getattr(con, 'get_autocommit', None)) or con.get_autocommit() is not True
                or any(not callable(getattr(con, k, None)) for k in ('begin', 'commit', 'rollback'))):
            raise reader._Blocked('existing_queue_unavailable')
        j = deepcopy(j)
        p, d = _payload(j)
        _claimed(runtime, con, j)
        try:
            policy = _consent(runtime, con, j, p, d)
            engine = runtime['execution_policy']
            # A separately consented operation still inherits all active outer
            # restrictions. Check before local actor probe or credential access.
            with engine.execution_scope(policy):
                engine.check_external_read(reader.SOURCE, 'campaigns', account_id=d['account_id'],
                                           account_external_id=d['account_external_id'])
                _probe_actor(runtime, d['owner_id'])
                p = _start_attempt(runtime, con, j, p, d)
                result = runtime['hub1_read_direct_campaign'](con, d, policy)
                if result['status'] == 'read':
                    try:
                        _probe_actor(runtime, d['owner_id'])
                    except reader._Blocked as exc:
                        result = _blocked(str(exc), result['request_count'])
        except reader._Blocked as exc:
            result = _blocked(str(exc))
        except Exception as exc:
            code = getattr(exc, 'code', None)
            if code not in reader._POLICY_ERRORS:
                raise
            result = _blocked(code)
        return _persist(runtime, con, j, p, d, result)
    except Exception:
        # No raw DB/provider/credential errors enter question diagnostics. The
        # consent stays consumed by this claimed job; only a new UI request can
        # create another one. Ambiguous writes are not retried automatically.
        if type(j) is dict and reader._id(j.get('id')) and reader._id(j.get('created_by')):
            try:
                runtime['exec1'](con,
                    "UPDATE hub_agent_jobs SET status='error',error_text=%s,finished_at=NOW() "
                    "WHERE id=%s AND created_by=%s AND job_type='hub1_direct_read' AND status='running'",
                    ('Не удалось сохранить проверку. Обновите карточку перед повтором.', j['id'], j['created_by']))
            except Exception:
                pass  # DB unavailability preserves running; no automatic retry.
        return _blocked('read_job_unavailable')


def attach(runtime):
    if type(runtime) is not dict:
        raise ValueError('Existing runtime namespace required')
    existing = runtime.get('hub1_process_direct_read_job')
    if existing is not None:
        if getattr(existing, '_hub1_direct_read_job', False):
            return existing
        raise ValueError('Existing read job hook must not be overwritten')

    def run(con, job):
        return process_claimed(runtime, con, job)

    run._hub1_direct_read_job = True
    runtime['hub1_process_direct_read_job'] = run
    return run
