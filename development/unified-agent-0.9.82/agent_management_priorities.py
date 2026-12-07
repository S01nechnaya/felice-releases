"""FELICE Agent 0.9.82: deterministic read-only managerial priorities.

Run only after saved-data readers complete and source evidence has been checked.
It creates no external writes, CRM tasks, messages or advertising actions.
"""
from __future__ import annotations
from datetime import date

SCHEMA = 'felice.management.priorities.v1'


def _complete(m):
    return (m.get('state') == 'confirmed'
            and isinstance(m.get('coverage'), dict) and m['coverage'].get('complete') is True
            and type(m.get('value')) in (int, float)
            and not m.get('object_id') and bool(m.get('evidence_id')))


def _pair(result, name):
    scope = result['execution']['request_scope']
    periods = scope['periods']
    if len(periods) != 2:
        return None
    try:
        if ((date.fromisoformat(periods[0]['to']) - date.fromisoformat(periods[0]['from'])).days !=
            (date.fromisoformat(periods[1]['to']) - date.fromisoformat(periods[1]['from'])).days):
            return None
    except (ValueError, KeyError):
        return None
    pair = []
    for period in periods:
        values = [m for m in result['evidence']['metrics']
                  if _complete(m) and m.get('name') == name and m.get('period') == period
                  and m.get('source') == scope['source']
                  and m.get('account_id') == scope.get('account_id')
                  and str(m.get('account_external_id') or '') == str(scope.get('account_external_id') or '')]
        if len(values) != 1:
            return None
        pair.append(values[0])
    x, y = pair
    if (x.get('unit'), x.get('definition_id'), x.get('definition_version')) != (
            y.get('unit'), y.get('definition_id'), y.get('definition_version')):
        return None
    return {'name': name, 'before': x['value'], 'after': y['value'],
            'delta': y['value'] - x['value'], 'unit': x.get('unit'),
            'evidence_refs': [x['evidence_id'], y['evidence_id']]}


def _steps(result, capabilities):
    return [s['id'] for s in result['execution']['steps']
            if s.get('capability') in capabilities and s.get('finished_at')]


def _refs(result, kinds):
    return [r['evidence_id'] for r in result['evidence']['records']
            if r.get('kind') in kinds and r.get('evidence_id')][:10]


def _draft(code, action, reason, expected, criterion, refs, steps):
    return {'code': code, 'action': action, 'reason': reason,
            'expected_result': expected, 'completion_criteria': criterion,
            'evidence_refs': list(dict.fromkeys(refs))[:12],
            'basis_step_ids': list(dict.fromkeys(steps)),
            'mode': 'draft_only', 'execution_state': 'not_executed',
            'external_writes_enabled': False,
            'requires_confirmation_for_external_actions': True}


def build_priorities(result):
    scope = result['execution']['request_scope']
    domain = scope['domain']
    evidence = result['evidence']
    items, stats, limitations = [], [], []
    if domain == 'avito':
        comparisons = {name: _pair(result, name) for name in ('views', 'contacts', 'spend')}
        complete = all(comparisons.values())
        if complete:
            v, c, cost = (comparisons[n] for n in ('views', 'contacts', 'spend'))
            stats = [v, c, cost]
            change = ('выросли' if c['delta'] > 0 else
                      'снизились' if c['delta'] < 0 else 'не изменились')
            headline = ('Авито: обращения всего аккаунта %s (%s → %s), просмотры %s → %s, расходы %s → %s ₽. '
                        'Качество обращений по бизнес-направлению отдельно не подтверждено.' %
                        (change, c['before'], c['after'], v['before'], v['after'],
                         cost['before'], cost['after']))
        else:
            headline = 'Авито: полная сопоставимая пара показателей всего аккаунта отсутствует; изменение не подтверждено.'
        limitations.append('Общие обращения аккаунта не являются подтверждёнными целевыми лидами по мебели.')
        refs = [ref for p in stats for ref in p['evidence_refs']] + _refs(result, {'listing'})
        steps = _steps(result, {'avito.metrics_quality', 'avito.items_saved', 'avito.item_metrics_saved'})
        items.append(_draft('avito_target_leads',
            'Проверить структуру обращений по выбранному мебельному направлению, отдельно от вакансий и других категорий.',
            'Агрегаты всего аккаунта не показывают качество отдельных обращений.',
            'Доказательная разбивка обращений по направлению и источнику.',
            'Для каждого целевого обращения указан подтверждённый источник и класс обращения; пропуски не нули.',
            refs, steps))
        if complete and comparisons['contacts']['delta'] > 0:
            items.append(_draft('avito_no_automatic_spend',
                'Не увеличивать платное продвижение на основании одного роста обращений аккаунта; сначала проверить целевую стоимость.',
                'Число обращений выросло, но качество по направлению неизвестно.',
                'Проект решения с ценой, лимитом и метрикой целевого результата.',
                'Проверены целевые обращения, актуальная стоимость услуги и сумма согласования.',
                refs, steps))
        elif complete and comparisons['contacts']['delta'] < 0:
            items.append(_draft('avito_decline_investigation',
                'Проверить объявления и датированные изменения, не объявляя наблюдение статусом события.',
                'Обращения аккаунта снизились.',
                'Карта подтверждённых изменений или перечень ограничений источника.',
                'Для каждого вывода указан объект и собственная дата события либо отсутствие доказательства.',
                refs, _steps(result, {'avito.status_history_saved'})))
        if any(s.get('status') in ('partial', 'unavailable', 'error')
               for s in result['execution']['steps'] if s.get('capability') in (
                   'avito.item_metrics_saved', 'avito.collection_diagnostics_saved')):
            items.append(_draft('avito_item_data_quality',
                'Уточнить пропуски статистики объявлений и остановленные участки загрузки; не изменять объявления автоматически.',
                'Данные отдельных объявлений доступны с ограничениями.',
                'Даты, объявления и поля, для которых получено подтверждение либо ограничение.',
                'Каждому пробелу сопоставлена сохранённая попытка или документированная невозможность проверки.',
                _refs(result, {'saved_data_diagnostic'}),
                _steps(result, {'avito.item_metrics_saved', 'avito.collection_diagnostics_saved'})))
    elif domain == 'direct':
        headline = 'Директ/Метрика: рекламные конверсии, достижения целей сайта и подтверждённые CRM-лиды — разные показатели.'
        limitations.append('По сохранённым расходам и целям нельзя автоматически вычислить продажи или ROMI.')
        queries = _refs(result, {'search_query'})
        if queries:
            items.append(_draft('direct_query_relevance',
                'Подготовить ручной аудит поисковых запросов и проект минус-фраз без изменения действующих кампаний.',
                'Чтение сохранило запросы, но не подтвердило их бизнес-результат.',
                'Список запросов с кампанией, датой, расходом и основанием релевантности.',
                'Каждый исключаемый запрос одобрен менеджером; контекст рекламы и продукт проверены.',
                queries, _steps(result, {'direct.queries_saved'})))
        items.append(_draft('direct_goal_quality',
            'Сверить цели Метрики и конверсии Директа с реальными целевыми обращениями до изменения стратегии и бюджета.',
            'Цель рекламы и состоявшаяся продажа не тождественны.',
            'Документированная связь событий с проверяемыми обращениями или явно обозначенный пробел.',
            'Идентификаторы цели/кампании/лида согласованы; неизвестная атрибуция не выдумана.',
            queries[:4] + _refs(result, {'site_binding'}),
            _steps(result, {'direct.metrics_saved', 'metrica.binding_saved', 'metrica.metrics_saved'})))
    elif domain == 'sales':
        headline = 'Продажи: учётный оборот и неполная себестоимость не подтверждают оплаченные заказы и итоговую маржу.'
        limitations.append('Без реального ДДС и подтверждённой стоимости нельзя оценивать оплаченный ROMI.')
        items.append(_draft('sales_payment_reconciliation',
            'Сверить заказы с платежами ДДС и возвратами; неоплаченные заказы показывать отдельно.',
            'Сохранённые строки продаж не доказывают оплату.',
            'Проверенный реестр оплаченных, частично оплаченных и неоплаченных заказов.',
            'Оплата подтверждена источником ДДС; возвраты учтены, неизвестные не записаны как оплаченные.',
            _refs(result, {'accounting_sale_line', 'payment_source_availability'}),
            _steps(result, {'sales.payment_availability', 'sales.lines_saved'})))
        gaps = [r for r in evidence['records']
                if r.get('kind') == 'accounting_sale_line'
                and (r.get('data') or {}).get('cost_quality') == 'unconfirmed_cost']
        if gaps:
            items.append(_draft('sales_cost_verification',
                'Проверить себестоимость проблемных товарных строк до расчёта маржи.',
                'Есть строки с неподтверждённой себестоимостью.',
                'Подтверждённая стоимость либо зафиксированная причина недоступности.',
                'Указано основание себестоимости каждого товара; неустановленные затраты исключены из суммы прибыли.',
                [r['evidence_id'] for r in gaps[:8]],
                _steps(result, {'sales.lines_saved'})))
    else:
        headline = 'Результаты сохранённых проверок ограничены выбранным направлением и доступными основаниями.'
    for priority, item in enumerate(items[:3], 1):
        item['priority'] = priority
    return {'schema': SCHEMA, 'domain': domain, 'scope_hash': result['execution']['scope_hash'],
            'headline': headline, 'account_comparisons': stats[:3], 'limitations': limitations[:3],
            'priorities': items[:3], 'read_only': True,
            'external_writes_performed': False, 'causal_effect_established': False}


def validate_priorities(result):
    review = result.get('strategy_review')
    if not isinstance(review, dict) or review != build_priorities(result):
        return ['strategy_review_evidence_mismatch']
    known = {e.get('evidence_id') for kind in ('metrics', 'events', 'records')
             for e in result.get('evidence', {}).get(kind, []) if isinstance(e, dict)}
    step_ids = {s.get('id') for s in result.get('execution', {}).get('steps', [])}
    for item in review['priorities']:
        if (item.get('mode') != 'draft_only' or item.get('external_writes_enabled') is not False
                or item.get('execution_state') != 'not_executed'
                or set(item.get('evidence_refs', [])) - known
                or set(item.get('basis_step_ids', [])) - step_ids):
            return ['strategy_unsafe_or_unbacked']
    return []
