"""Apply the C4/B6 changes to the exact published cross-source management route.

Only the original orchestrator and its publication guard are patched.
The existing source permission 'sales' remains the ACL boundary; the
child management scope and evidence explicitly identify native inventory.
"""
from pathlib import Path


def _replace(text, old, new):
    if text.count(old) != 1:
        raise RuntimeError('Published cross-source integration anchor changed: ' + old[:100])
    return text.replace(old, new, 1)


def patch_cross_review(app: Path):
    path = app / 'agent_business_cross.py'
    source = path.read_text(encoding='utf-8')
    source = _replace(source, 'from datetime import datetime, date\n',
        'from datetime import datetime, date\nfrom decimal import Decimal, InvalidOperation\n')
    source = _replace(source, 'def _name_in_text(text, domain):',
        '''def requested_warehouses(text):
    """Pin explicit warehouse names; a general warehouse review covers both."""
    positive = agent_contracts.positive_request(text)
    found = []
    if re.search(r'\\b(?:юг(?:а|е|ом|у)?|yug)\\b', positive, re.I):
        found.append('yug')
    if re.search(r'\\b(?:радуг(?:а|е|и|у|ой)|raduga)\\b', positive, re.I):
        found.append('raduga')
    return sorted(found or ['yug', 'raduga'])


def _name_in_text(text, domain):''')
    source = _replace(source, "u['cross_accounts']['sales'] = {'dataset': PRESERVED_SALES_DATASET}",
        "u['cross_accounts']['sales'] = {'dataset': PRESERVED_SALES_DATASET,\n"
        "                                                  'warehouses': requested_warehouses(text)}")
    source = _replace(source, "    request['tool_request_scope'] = adapters.request_scope(request)",
        """    if domain == 'sales':
        if account.get('warehouses') != requested_warehouses(u['original_task_text']):
            raise ValueError('Cross-source warehouse scope changed')
        request.update(skill='inventory', domain='inventory', source='inventory',
                       platform='inventory', warehouses=deepcopy(account['warehouses']))
    request['tool_request_scope'] = adapters.request_scope(request)""")
    source = _replace(source,
        "    return {'domain': scope.get('domain'), 'source': scope.get('source'),\n"
        "            'scope': {k:scope.get(k) for k in ('account_id','account_external_id','dataset','periods')},",
        """    native = scope.get('domain') == 'inventory'
    child_scope = {k: scope.get(k) for k in ('account_id','account_external_id','dataset','periods')}
    if native:
        child_scope.update(warehouses=deepcopy(scope.get('warehouses')), stock_kind=scope.get('stock_kind'))
    return {'domain': 'sales' if native else scope.get('domain'), 'source': scope.get('source'),
            'scope': child_scope,""")
    source = _replace(source,
        "            lines.append('Товарный набор HUB: фурнитура и материалы. Полнота складских движений, актуальных остатков и прогноз закупок этим чтением не доказана.')",
        """            warehouse_labels = {'yug':'ЮГ','raduga':'Радуга'}
            warehouses = ', '.join(warehouse_labels.get(w, w) for w in stat['scope'].get('warehouses') or [])
            lines.append('Товарный набор HUB: фурнитура и материалы; нативные движения CRM; склады: ' + warehouses + '.')
            coverage = priority.get('hub1_native_entity30_summary') or {}
            if coverage.get('complete_selected_period') is not True:
                lines.append('Полнота нативного складского периода не подтверждена; прогноз неполного ряда не рассчитывается.')""")
    start = source.index('    fallback = {')
    end = source.index("    lines.append('Внешние действия не выполнены", start)
    if source[start:end].count("priority = next(iter(") != 1:
        raise RuntimeError('Published cross-source priority block changed')
    source = source[:start] + '''    lines.append('Приоритеты по наблюдаемым фактам и доказательствам; денежный эффект не оценён, если он неизвестен.')
    ranked = []
    for domain, result in run_by_domain.items():
        state = _state(result)
        for position, priority in enumerate((result.get('strategy_review') or {}).get('priorities') or []):
            if (priority.get('mode') != 'draft_only' or priority.get('execution_state') != 'not_executed'
                    or priority.get('external_writes_enabled') is not False):
                raise ValueError('Unsafe source proposal cannot be promoted to cross-domain report')
            ranking = _rank_candidate(result, priority)
            if ranking is None:
                continue
            score, basis = ranking
            candidate = {'domain': domain, 'ranking_status': 'evidence_priority_v1',
                         'ranking_basis': basis, 'code': priority.get('code'),
                         'action': priority['action'], 'reason': priority['reason'],
                         'expected_result': priority['expected_result'],
                         'result_criterion': priority['completion_criteria'],
                         'source_evidence_refs': list(priority.get('evidence_refs') or [])[:12],
                         'basis_step_ids': list(priority.get('basis_step_ids') or []),
                         'execution_state': 'not_executed', 'mode': 'draft_only',
                         'external_writes_enabled': False,
                         'scope': deepcopy(state['scope']), 'evidence_digest': state['evidence_digest']}
            if isinstance(priority.get('hub1_proposal'), dict):
                candidate['hub1_proposal'] = deepcopy(priority['hub1_proposal'])
            ranked.append((score, domain, position, candidate))
    # Monetary exposure is comparable only within one Direct account (the
    # cross pin contains one account per source), never against stock units.
    ranked.sort(key=lambda item: (tuple(-v for v in item[0][:-1]), item[1],
                                  -item[0][-1], item[2]))
    proposals = []
    for _, _, _, candidate in ranked[:3]:
        candidate['priority'] = len(proposals) + 1
        proposals.append(candidate)
        lines.append('Проект решения %d. %s Основание: %s Критерий: %s' % (
                     candidate['priority'], candidate['action'], candidate['reason'], candidate['result_criterion']))
        basis = candidate['ranking_basis']
        lines.append('Риск: ' + basis['risk_note'] + ' Затраты: ' + basis['cost_note'])
        if basis['observed_query_spend_max'] is not None:
            lines.append('Наблюдаемый расход по строке запроса (максимум, валюта источника): '
                         + basis['observed_query_spend_max'] + '. Это не прогноз экономии.')
    if not proposals:
        lines.append('Нет предметных предложений с доступными доказательствами. Ограничения источников приведены выше.')
''' + source[end:]
    source = _replace(source, 'def _presentation(run_by_domain):',
        '''def _positive_number(value):
    try:
        if isinstance(value, bool):
            return None
        number = Decimal(str(value))
        return number if number.is_finite() and number > 0 else None
    except (InvalidOperation, ValueError, TypeError):
        return None


def _project_risk_and_cost(project):
    """Classify the proposed diff, not imagined implementation costs.

    The output describes preparation only; all future writes need a separate
    review. No field change in the budget is not the same as zero cost.
    """
    before, after = project.get('before'), project.get('after')
    if project.get('source') == 'inventory':
        if project.get('catalog_idle_evidence'):
            return (3, 1, 'catalog_diagnostic_only',
                    'Только сверка текущего остатка и истории; закупка не предлагается.',
                    'Расход на внешнее действие не предлагается.')
        if project.get('purchase_document_ids'):
            return (3, 1, 'verify_existing_purchase',
                    'Сначала сверить существующую закупку, не создавать новую.',
                    'Стоимость и остаток обязательства не установлены.')
        return (0, 0, 'purchase_commitment_unknown',
                'Количество, срок и условия закупки требуют проверки.',
                'Цена и объём новой закупки неизвестны.')
    if isinstance(before, dict) and isinstance(after, dict):
        # The new Direct manual projects describe an inspection or comparison,
        # not a ready configuration diff. Recognize only their exact shapes;
        # an arbitrary extra field (e.g. a budget write) is not low risk.
        manual_shapes = (
            {'comparison_spend_rub','reference_period','comparison_days','configured_budget_rub','manual_review_only'},
            {'strategy_type_to_review','manual_review_only'},
            {'presence_region_id_to_review','presence_region_name_to_review','configured_targeting_region_ids','manual_review_only'},
            {'counter_id','goal_id','test_goal_trigger','manual_review_only','configured_trigger'},
            {'adgroup_id','draft_title','draft_text','manual_review_only','new_variant_not_existing_ad'},
        )
        if (project.get('source') == 'yandex_direct'
                and after.get('manual_review_only') is True
                and set(after) in manual_shapes
                and all(after.get(key) is None for key in
                        ('configured_budget_rub','configured_targeting_region_ids','configured_trigger'))
                and ('new_variant_not_existing_ad' not in after or after['new_variant_not_existing_ad'] is True)
                and project.get('can_execute') is False):
            return (3, 1, 'manual_comparison_only',
                    'Ручная проверка или сравнение сохранённых фактов; изменение настроек не разрешено.',
                    'Расход на внешнее действие не предлагается; будущие затраты неизвестны.')
        if (project.get('source') == 'avito'
                and str(project.get('object_id') or '').startswith('account:')
                and set(after) == {'reference_period','comparison_spend_rub','reference_contacts',
                                   'comparison_days','configured_budget_rub','manual_review_only'}
                and after.get('manual_review_only') is True
                and after.get('configured_budget_rub') is None
                and project.get('can_execute') is False):
            return (3, 1, 'manual_comparison_only',
                    'Ручное сравнение расхода аккаунта; изменение бюджета не разрешено.',
                    'Расход на внешнее действие не предлагается; будущие затраты неизвестны.')
        if (project.get('source') == 'avito'
                and set(after) == {'reference_item_id','new_item_id','category_id','draft_title',
                                   'draft_text','price_rub','placement_cost_rub','max_cost_rub',
                                   'manual_review_only','new_listing_not_existing_item'}
                and after.get('manual_review_only') is True
                and after.get('new_listing_not_existing_item') is True
                and str(project.get('object_id') or '') == after.get('reference_item_id')
                and before.get('reference_item_id') == after.get('reference_item_id')
                and isinstance(after.get('draft_title'), str) and bool(after['draft_title'].strip())
                and isinstance(after.get('draft_text'), str) and bool(after['draft_text'].strip())
                and all(after.get(key) is None for key in
                        ('new_item_id','category_id','price_rub','placement_cost_rub','max_cost_rub'))
                and project.get('can_execute') is False):
            return (3, 1, 'manual_new_listing_concept',
                    'Только подготовка текста; проверить допустимость отдельного объявления и отсутствие дубля.',
                    'Размещение не предлагается к исполнению; стоимость неизвестна.')
        if (project.get('source') == 'avito' and set(before) == set(after) == {'title'}
                and isinstance(before['title'], str) and isinstance(after['title'], str)
                and before['title'] != after['title']):
            return (2, 1, 'limited_title_change',
                    'Изменение только заголовка; влияние на обращения не доказано.',
                    'Изменение бюджета не предлагается; стоимость применения неизвестна.')
        if (project.get('source') == 'yandex_direct'
                and set(before) == set(after) == {'negative_keywords'}
                and isinstance(before['negative_keywords'], list)
                and isinstance(after['negative_keywords'], list)
                and all(isinstance(s, str) for s in before['negative_keywords'] + after['negative_keywords'])
                and len(after['negative_keywords']) == len(before['negative_keywords']) + 1
                and after['negative_keywords'][:-1] == before['negative_keywords']
                and after['negative_keywords'][-1] not in before['negative_keywords']):
            return (1, 1, 'targeted_exclusion',
                    'Одна минус-фраза; возможна потеря релевантных запросов.',
                    'Изменение бюджета не предлагается; эффект и стоимость применения неизвестны.')
    if not project:
        return (3, 1, 'diagnostic_only',
                'Только дополнительная проверка факта.',
                'Расход на внешнее действие не предлагается.')
    return (0, 0, 'unassessed_change',
            'Условия и последствия изменения не оценены.',
            'Предлагаемые затраты неизвестны.')


def _rank_candidate(result, priority):
    """Ordinal significance, evidence, operational risk and known cost context.

    Quantity, currency and contacts are never summed; observed query spend
    is only a same-account tiebreaker, not a forecast of savings.
    """
    refs = list(dict.fromkeys(priority.get('evidence_refs') or []))
    evidence = result.get('evidence') or {}
    known = {e.get('evidence_id'): e for family in ('metrics','events','records')
             for e in evidence.get(family, []) if isinstance(e, dict) and e.get('evidence_id')}
    if not refs or any(ref not in known for ref in refs):
        return None
    records = [known[ref] for ref in refs]
    families = {r.get('kind') or r.get('definition_id') or r.get('name') or 'record' for r in records}
    object_project = priority.get('hub1_proposal') or {}
    complete_metric = any(r.get('state') in ('confirmed','verified')
        and (r.get('coverage') or {}).get('complete') is True
        and (r.get('coverage') or {}).get('truncated') is not True
        and type(r.get('value')) in (int,float) for r in records)
    spend = [_positive_number((r.get('data') or {}).get('spend')) for r in records
             if r.get('kind') == 'search_query' and object_project.get('source') == 'yandex_direct'
             and str((r.get('data') or {}).get('campaign_external_id') or r.get('object_id') or '')
                 == str(object_project.get('object_id') or '')]
    spend = [s for s in spend if s is not None]
    gap = _positive_number(object_project.get('gap_to_critical_stock'))
    if object_project.get('source') == 'inventory' and gap is not None and any(
            r.get('kind') == 'crm_entity30_movement' for r in records):
        severity, fact = 3, 'observed_stock_below_critical'
    elif object_project.get('source') == 'yandex_direct' and spend:
        severity, fact = 3, 'observed_search_query_spend'
    elif complete_metric:
        severity, fact = 2, 'complete_metric_evidence'
    elif object_project.get('object_id'):
        severity, fact = 1, 'specific_object_evidence'
    else:
        severity, fact = 0, 'scoped_diagnostic_evidence'
    risk, cost_context, risk_class, risk_note, cost_note = _project_risk_and_cost(object_project)
    basis = {'fact': fact, 'ordinal_significance': severity,
             'complete_metric_evidence': complete_metric,
             'evidence_families': sorted(str(f) for f in families),
             'economic_effect': None, 'proposed_cost': None,
             'observed_query_spend_max': str(max(spend)) if spend else None,
             'pending_checks': list(object_project.get('pending_checks') or []),
             'execution_risk': 'requires_separate_review',
             'risk_class': risk_class, 'risk_note': risk_note,
             'cost_context': 'bounded_diff_or_verification' if cost_context else 'unknown',
             'cost_note': cost_note}
    return (severity, int(complete_metric), len(families), risk, cost_context,
            max(spend) if spend else Decimal(0)), basis


def _presentation(run_by_domain):''')
    # The outer 'sales' source is the existing authorization boundary; the actual
    # native source stays explicit in each child card and execution step.
    source = _replace(source, "                read_sources.update(detail['data_sources'])",
        "                read_sources.update('sales' if src == 'inventory' and domain == 'sales' else src\n"
        "                                    for src in detail['data_sources'])")
    source = _replace(source, "                    unavailable.append({'source':src,'reason':detail['summary']})",
        "                    unavailable.append({'source':'sales' if src == 'inventory' and domain == 'sales' else src,\n"
        "                                        'reason':detail['summary']})")
    path.write_text(source, encoding='utf-8')

    guard_path = app / 'agent_cross_guard.py'
    guard = guard_path.read_text(encoding='utf-8')
    guard = _replace(guard,
        "            if item.get('dataset')!=cross.PRESERVED_SALES_DATASET:",
        "            if item.get('warehouses')!=cross.requested_warehouses(original):\n"
        "                raise ValueError('Cross-source warehouse scope changed')\n"
        "            if item.get('dataset')!=cross.PRESERVED_SALES_DATASET:")
    guard = _replace(guard,
        "            if scoped.get('dataset')!=expected.get('dataset'):\n                raise ValueError('Cross-source dataset differs')",
        "            if (scoped.get('dataset')!=expected.get('dataset') or card.get('source')!='inventory'\n"
        "                    or scoped.get('warehouses')!=expected.get('warehouses')):\n"
        "                raise ValueError('Cross-source native inventory scope differs')")
    guard = _replace(guard, "    for project in proposals:\n",
        "    for index, project in enumerate(proposals, 1):\n")
    guard = _replace(guard,
        "                or project.get('scope')!=card['scope']):",
        "                or project.get('scope')!=card['scope'] or project.get('priority')!=index\n"
        "                or project.get('ranking_status')!='evidence_priority_v1'\n"
        "                or not project.get('source_evidence_refs')):")
    guard = _replace(guard,
        "            raise ValueError('Cross-source project modified evidence or execution rights')",
        """            raise ValueError('Cross-source project modified evidence or execution rights')
        descriptor = project.get('hub1_proposal')
        if descriptor is not None:
            expected_source = {'sales':'inventory','avito':'avito','direct':'yandex_direct'}[project['domain']]
            if (not isinstance(descriptor, dict) or descriptor.get('source')!=expected_source
                    or not descriptor.get('object_id') or descriptor.get('can_execute') is not False
                    or descriptor.get('approval_status')!='not_requested'
                    or descriptor.get('execution_status')!='not_started'):
                raise ValueError('Cross-source object project changed')
            if expected_source == 'inventory':
                aliases = {'юг':'yug','радуга':'raduga','yug':'yug','raduga':'raduga'}
                if aliases.get(str(descriptor.get('warehouse') or '').casefold()) not in card['scope']['warehouses']:
                    raise ValueError('Cross-source object warehouse changed')
            elif (descriptor.get('account_id')!=card['scope']['account_id']
                    or descriptor.get('account_external_id')!=card['scope']['account_external_id']):
                raise ValueError('Cross-source object account changed')""")
    guard_path.write_text(guard, encoding='utf-8')
