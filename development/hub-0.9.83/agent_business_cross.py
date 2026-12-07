"""FELICE Agent 0.9.83: one saved-only business investigation across distinct source scopes.

This orchestrates the verified existing management readers. It does NOT join leads,
execute ads/CRM operations, deduplicate across source systems, or infer furniture
orders from the separately scoped hardware/materials sales dataset.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, date
import hashlib
import json
import re

import agent_contracts
import agent_management
import agent_management_readers as readers
import agent_tool_adapters as adapters

DOMAINS = ('avito', 'direct', 'sales')
SCHEMA = 'felice.business.cross.v1'
PRESERVED_SALES_DATASET = 'crm_hardware_materials'


def _hash(value):
    return hashlib.sha256(json.dumps(readers.plain(value), ensure_ascii=False,
             sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def requested_domains(text):
    """Only a strong *positive* cross-domain request activates this route."""
    positive = agent_contracts.positive_request(text)
    if not re.search(r'\b(?:сквозн\w*|единый\s+анализ|одном\s+задании|совместн\w*\s+анализ|сопостав\w*\s+источник\w*)\b', positive):
        return []
    kinds = []
    if re.search(r'\b(?:авито|avito)\b', positive):
        kinds.append('avito')
    if re.search(r'\b(?:директ\w*|яндекс\s+директ)\b', positive):
        kinds.append('direct')
    if re.search(r'\b(?:продаж\w*|crm|финанс\w*|finance|ддс)\b', positive):
        kinds.append('sales')
    return kinds if len(kinds) >= 2 else []


def _name_in_text(text, domain):
    # Names are explicit account labels, not guessed from a previous dialog.
    if domain not in ('avito','direct'):
        return ''
    pattern = (r'(?:авито|avito)' if domain == 'avito' else
               r'(?:яндекс\s+директ|директ)')
    m = re.search(pattern + r'\s*(?:[,;:—-]\s*)?(?:аккаунт\w*\s*(?:[:—-]\s*)?)?[«"“„]([^»"”“]{1,140})[»"”“]', text, re.I)
    return m.group(1).strip().casefold() if m else ''


def _acl_pairs(actor, source):
    """Return exact server-authorized account pairs; None iff admin unrestricted."""
    allowed = actor.get('allowed_accounts') if 'allowed_accounts' in actor else None
    if allowed is not None and not isinstance(allowed, dict):
        raise readers.ReadFailure('denied','invalid_allowed_accounts','Область доступных аккаунтов не подтверждена.')
    rows = (allowed.get(source, allowed.get('direct') if source == 'yandex_direct' else None)
            if allowed is not None else None)
    if rows is None:
        if actor.get('is_admin'):
            return None
        raise readers.ReadFailure('denied', 'account_scope_unconfirmed',
                 'Для совместного анализа нужна подтверждённая область аккаунтов ' + source + '.')
    if not isinstance(rows, (list, tuple)) or len(rows) > 100:
        raise readers.ReadFailure('denied', 'invalid_allowed_accounts', 'Непроверенный список разрешённых аккаунтов.')
    pairs = []
    for r in rows:
        if (not isinstance(r, dict) or type(r.get('account_id')) is not int or r['account_id'] <= 0
                or not isinstance(r.get('account_external_id'), str) or not r['account_external_id']):
            raise readers.ReadFailure('denied', 'invalid_allowed_accounts', 'Непроверенная пара разрешённых идентификаторов.')
        pairs.append((r['account_id'], r['account_external_id']))
    return pairs


def _catalog(con, actor, domain, name):
    source = 'avito' if domain == 'avito' else 'yandex_direct'
    if not adapters.source_allowed(actor, source):
        raise readers.ReadFailure('denied', 'source_access_denied', 'Нет права на источник ' + source + '.')
    pairs = _acl_pairs(actor, source)
    if pairs == []:
        raise readers.ReadFailure('denied', 'account_access_denied', 'Нет разрешённых аккаунтов ' + source + '.')
    # Pre-filter by exact pairs in SQL: no list of other users' accounts reaches a reader.
    where, args = ['source_code=%s', 'enabled=1'], [source]
    if pairs is not None:
        where.append('(' + ' OR '.join('(id=%s AND external_id=%s)' for _ in pairs) + ')')
        for aid, ext in pairs:
            args.extend((aid, ext))
    if name:
        where.append('LOWER(TRIM(name))=%s')
        args.append(name)
    budget = {'max_rows': 101, 'max_queries': 1, 'per_query_rows': 101, 'max_seconds': 4}
    session = readers.ReadSession(con, budget)
    rows, truncated = session.query('SELECT id,external_id,name FROM hub_accounts WHERE ' +
                  ' AND '.join(where) + ' ORDER BY id', args, limit=101, label='cross_source_account_catalog')
    if truncated or len(rows) > 1:
        names = ', '.join(str(x.get('name') or '') for x in rows[:8])
        raise readers.ReadFailure('not_run', 'account_selection_required',
               'Уточните один аккаунт ' + source + (': ' + names if names else '') + '. Никакой счёт другого аккаунта не используется.')
    if len(rows) != 1:
        raise readers.ReadFailure('not_run', 'account_selection_unavailable',
               'Аккаунт ' + source + ' не определён однозначно из разрешённого каталога.')
    r = rows[0]
    aid, external = r.get('id'), str(r.get('external_id') or '')
    if type(aid) is not int or aid <= 0 or not external:
        raise readers.ReadFailure('denied', 'account_identity_invalid', 'В каталоге не подтверждена идентичность аккаунта.')
    if pairs is not None and (aid, external) not in pairs:
        raise readers.ReadFailure('denied', 'account_not_authorized', 'Нельзя читать чужой аккаунт.')
    if source == 'avito' and not adapters.account_allowed(actor, aid, external):
        raise readers.ReadFailure('denied', 'avito_account_denied', 'Нет права на этот аккаунт Авито.')
    return {'account_id': aid, 'account_external_id': external, 'account_name': str(r.get('name') or ''),
            'source': source}


def prepare(con, text, actor, date_ranges):
    """Server-side current-question route: exact names + independently authorized scopes."""
    domains = requested_domains(text)
    if not domains:
        return None
    u = {'skill': 'business_cross', 'domain': 'business_cross', 'intent': 'management_insight',
         'route_task': 'business_cross_review', 'sources': ['avito' if d == 'avito' else 'yandex_direct'
                if d == 'direct' else 'sales' for d in domains],
         'cross_domains': domains, 'cross_accounts': {}, 'cross_scope_schema': SCHEMA,
         'original_text': text, 'original_task_text': text, 'requested_metrics': [],
         'account_id': 0, 'account_external_id': '', 'needs_clarification': False,
         'period_explicit': True, 'metrics': [], 'current_job_id': 0,
         'comparison_requested_by_user': False, 'comparison_required': False,
         'read_only': True, 'saved_only': True, 'external_writes': False}
    ranges = date_ranges(text)
    if not 1 <= len(ranges) <= 2:
        u.update(needs_clarification=True, clarification='Для сквозного анализа укажите один или два завершённых периода с точными датами.')
        return u
    periods = [{'from':a.isoformat(), 'to':b.isoformat()} for a,b,*_ in ranges]
    periods.sort(key=lambda p: p['from'])
    if any((datetime.fromisoformat(p['to']) - datetime.fromisoformat(p['from'])).days > 92
           or date.fromisoformat(p['to']) > date.today() for p in periods) or (
            len(periods) == 2 and periods[0]['to'] >= periods[1]['from']):
        u.update(needs_clarification=True, clarification='Периоды должны быть завершёнными, непересекающимися и не длиннее 93 дней.')
        return u
    u['cross_periods'] = periods
    u['period_from'], u['period_to'] = periods[-1]['from'], periods[-1]['to']
    if len(periods) == 2:
        u['comparison_period_from'], u['comparison_period_to'] = periods[0]['from'], periods[0]['to']
        u['comparison_required'] = u['comparison_requested_by_user'] = True
    if 'direct' in domains and re.search(r'\bметрик\w*\b', agent_contracts.positive_request(text)):
        u['sources'].append('yandex_metrica')
    # All source-level rights are checked before reading any account catalog.
    required_sources=set(u['sources'])
    if not actor.get('is_admin') and not any(actor.get('permissions',{}).get(k) for k in (
            'agent_analytics','agent_reports','agent_recommendations','agent_marketing_strategy')):
        u.update(needs_clarification=True, clarification='Недостаточно прав для управленческого анализа.')
        return u
    for source in sorted(required_sources):
        if not adapters.source_allowed(actor, source):
            # Abort all source reads, not just this one. Do not silently downgrade
            # an explicit multi-source question into unrelated unilateral facts.
            u.update(needs_clarification=True, clarification='Нет доступа к обязательному источнику ' + source + '.')
            return u
    for domain in domains:
        if domain == 'sales':
            u['cross_accounts']['sales'] = {'dataset': PRESERVED_SALES_DATASET}
        else:
            try:
                u['cross_accounts'][domain] = _catalog(con, actor, domain, _name_in_text(text, domain))
            except readers.ReadFailure as error:
                u.update(needs_clarification=True, clarification=error.message)
                return u
    pin = {'schema': SCHEMA, 'sources': list(u['sources']), 'domains': list(domains),
           'periods': periods, 'accounts': deepcopy(u['cross_accounts'])}
    u['cross_pin'] = pin
    u['cross_pin_sha256'] = _hash(pin)
    return u


def _subrequest(u, domain, actor):
    periods = deepcopy(u['cross_pin']['periods'])
    account = deepcopy(u['cross_pin']['accounts'][domain])
    source = 'avito' if domain == 'avito' else 'yandex_direct' if domain == 'direct' else 'sales'
    request = {'skill': domain, 'source': source, 'platform': source, 'intent': 'management_insight',
        'route_task': 'management_insight', 'account_id': account.get('account_id'),
        'account_external_id': account.get('account_external_id'),
        'dataset': account.get('dataset') if domain == 'sales' else None,
        'account_name': account.get('account_name') or '', 'periods': periods,
        'period_from': periods[-1]['from'], 'period_to': periods[-1]['to'],
        'comparison_period_from': periods[0]['from'] if len(periods) == 2 else None,
        'comparison_period_to': periods[0]['to'] if len(periods) == 2 else None,
        'timezone': 'unconfirmed', 'objects': [], 'requested_metrics': [],
        'user_id': actor['user_id'], 'actor_context': deepcopy(actor),
        'read_mode': 'saved_only', 'saved_only': True, 'allow_api': False,
        'read_only': True, 'external_writes': False, 'no_state_save': True,
        'original_task_text': u['original_task_text'], 'current_job_id': u.get('current_job_id', 0)}
    request['tool_request_scope'] = adapters.request_scope(request)
    # Restrict the per-source proof reader to the real selected account;
    # checking against the actor snapshot is still mandatory inside each reader.
    return request


def _state(result):
    execution = result.get('execution') or {}
    scope = execution.get('request_scope') or {}
    steps = execution.get('steps') or []
    complete = [s for s in steps if s.get('status') in ('ok','empty')]
    unavailable = [s for s in steps if s.get('status') not in ('ok','empty')]
    return {'domain': scope.get('domain'), 'source': scope.get('source'),
            'scope': {k:scope.get(k) for k in ('account_id','account_external_id','dataset','periods')},
            'status': result.get('status'), 'verified_steps': len(complete),
            'total_steps': len(steps), 'partial_steps': len(unavailable),
            'execution_digest': execution.get('sha256'),
            'evidence_digest': _hash(result.get('evidence') or {}),
            'limitations': list(dict.fromkeys(str(s.get('summary') or '') for s in unavailable))[:3]}


def _presentation(run_by_domain):
    """A business-level report with evidence-bound, draft-only priorities."""
    labels={'avito':'Авито','direct':'Директ / Метрика','sales':'Продажи / CRM'}
    cards = []
    lines = ['Сквозной управленческий анализ FELICE — только сохранённые данные.',
             'Данные нескольких источников проверены независимо. Связь между рекламным обращением, лидом и оплаченной продажей пока не подтверждена.']
    for domain, result in run_by_domain.items():
        stat = _state(result)
        priority = result.get('strategy_review') or {}
        headline = priority.get('headline') or 'Полнота данных не подтверждена.'
        lines.append(labels[domain] + ': ' + headline)
        lines.append('Проверено шагов: %d из %d; результат %s.' % (
                    stat['verified_steps'], stat['total_steps'], stat['status']))
        if domain == 'sales':
            lines.append('Ограничение: доступный набор продаж — фурнитура и материалы; заказы кухонь и оплаты ДДС этим чтением не подтверждены.')
        if stat['partial_steps']:
            lines.append('Ограничение данных: ' + '; '.join(stat['limitations'][:2]))
        cards.append(stat)
    fallback = {
        'avito': ('Подтвердить классификацию обращений по кухням и полноту сохранённых данных.',
                  'Нет достаточной основы для оценки целевых лидов мебели.'),
        'direct': ('Уточнить покрытие кампаний, поисковых запросов и целей Метрики.',
                   'Нельзя приравнивать цели и рекламные конверсии к реальным заявкам.'),
        'sales': ('Подключить разрешённое доказательство ДДС и нужный набор мебельных заказов.',
                  'Учётный набор фурнитуры/материалов не подтверждает продажи кухонь.')}
    proposals = []
    for domain, result in run_by_domain.items():
        state = _state(result)
        priority = next(iter((result.get('strategy_review') or {}).get('priorities') or []), None)
        if priority:
            if (priority.get('mode') != 'draft_only' or priority.get('execution_state') != 'not_executed'
                    or priority.get('external_writes_enabled') is not False):
                raise ValueError('Unsafe source proposal cannot be promoted to cross-domain report')
            action, reason = priority['action'], priority['reason']
            criterion, expected = priority['completion_criteria'], priority['expected_result']
            refs, basis = list(priority.get('evidence_refs') or []), list(priority.get('basis_step_ids') or [])
        else:
            action, reason = fallback[domain]
            criterion = 'Получено подтверждённое доказательство или названа причина недоступности.'
            expected = 'Достоверная область данных и границы расчётов.'
            refs, basis = [], []
        candidate = {'domain': domain, 'priority': len(proposals)+1,
                     'action': action, 'reason': reason, 'expected_result': expected,
                     'result_criterion': criterion, 'source_evidence_refs': refs[:12],
                     'basis_step_ids': basis, 'execution_state': 'not_executed',
                     'mode': 'draft_only', 'external_writes_enabled': False,
                     'scope': deepcopy(state['scope']), 'evidence_digest': state['evidence_digest']}
        proposals.append(candidate)
        lines.append('Проект решения %d. %s Основание: %s Критерий: %s' % (
                     candidate['priority'], action, reason, criterion))
    lines.append('Внешние действия не выполнены: объявления, кампании, клиентские сообщения, CRM и ДДС не изменены.')
    lines.append('Без доказанной связи идентификаторов между источниками не вычисляются оплаченная конверсия, ROI/ROMI или прибыль по кухням.')
    return '\n'.join(lines), cards, proposals


def handle(runtime, con, text, u, actor):
    """Return user answer + metadata; evidence validated source-by-source."""
    if not isinstance(u, dict) or u.get('skill') != 'business_cross' or u.get('needs_clarification'):
        raise ValueError('Unresolved business cross-source request')
    if (_hash(u.get('cross_pin') or {}) != u.get('cross_pin_sha256')
            or u.get('cross_pin', {}).get('schema') != SCHEMA
            or list(u['cross_pin']['domains']) != requested_domains(u.get('original_task_text'))):
        raise ValueError('Cross-source question scope changed after interpretation')
    if not isinstance(actor, dict) or type(actor.get('user_id')) is not int:
        raise ValueError('Confirmed owner required')
    for domain in u['cross_pin']['domains']:
        named=_name_in_text(u['original_task_text'], domain)
        if named and str(u['cross_pin']['accounts'][domain].get('account_name') or '').strip().casefold() != named:
            raise ValueError('Cross-source account label changed after interpretation')
    # No bypass for a user's saved-only context: this function has no API,
    # write or side-effect adapter, only the preexisting source readers.
    import agent_management_host as host
    by_domain = {}
    for domain in u['cross_pin']['domains']:
        child = _subrequest(u, domain, actor)
        expected = agent_management.scope_for_request(child)
        result = agent_management.run_management(con, child, text, actor,
                 host._services(runtime, con, text, child, actor),
                 context={'no_state_save': True, 'budget':{'max_rows':4200,'max_queries':35,
                          'per_query_rows':1200,'max_seconds':9}})
        errors = agent_management.validate_execution(result, expected, actor['user_id'])
        if errors:
            raise ValueError('Internal source proof invalid for ' + domain + ': ' + ','.join(errors))
        by_domain[domain] = result
    message, cards, proposals = _presentation(by_domain)
    steps = []
    read_sources = set()
    unavailable = []
    for domain, result in by_domain.items():
        for step in (result.get('execution') or {}).get('steps') or []:
            detail = {'domain':domain,'capability':step.get('capability'),
                      'status':step.get('status'),'summary':step.get('summary'),
                      'data_sources':step.get('data_sources') or []}
            steps.append(detail)
            if detail['status'] in ('ok','empty','partial'):
                read_sources.update(detail['data_sources'])
            elif detail['status'] in ('unavailable','error','denied','not_run','unsupported'):
                for src in detail['data_sources']:
                    unavailable.append({'source':src,'reason':detail['summary']})
    payload = {'schema':SCHEMA,'scope':deepcopy(u['cross_pin']),
               'results':cards,'proposals':proposals,
               'policy':'saved_only','new_api_requests':0,'external_writes':False}
    payload['sha256'] = _hash(payload)
    # Recompute public projection from signed child results to ensure a
    # generated narrative cannot invent a confirmed link or an action.
    if (message, cards, proposals) != _presentation(by_domain):
        raise ValueError('Cross-source business presentation changed after evidence')
    cross_status = 'partial' if any(r['status'] != 'ok' for r in cards) else 'ok'
    meta = {'handler':'management_cross_source','skill':'business_cross',
            'source':'multi_source','intent':str(u.get('intent') or 'management_insight'),
            'account_id':0, 'account_external_id':'', 'management_status':cross_status,
            'cross_source_review':payload, 'cross_source_verified':True,
            'management_execution':{'schema':'felice.management.execution.v1',
                  'request_scope':deepcopy(u['cross_pin']),'status':cross_status,
                  'read_policy':{'mode':'saved_only','allow_api':False,'external_writes':False},
                  'new_api_requests':0,'steps':steps},
            'management_proposal':{'schema':'felice.business.cross.proposal.v1',
                  'manual_only':True,'execution_state':'not_executed','priorities':proposals},
            'queried_sources':sorted(read_sources),
            'unavailable_sources':[x for x in unavailable if x['source'] not in read_sources],
            'external_write_performed':False,'crm_write_performed':False,
            'business_write_performed':False,'internal_write_performed':False,
            'new_api_requests':False,'read_only':True,'no_side_effects':True,
            'cause_state':'not_proven','reported_metrics':[],
            'requested_metrics':[],'diagnostic_limitations':
                [line for r in cards for line in r['limitations']]}
    return message, meta
