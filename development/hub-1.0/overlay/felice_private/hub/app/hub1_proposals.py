"""FELICE HUB 1.0: evidence-bound and strictly NON-executable proposals.

Uses only read-only management evidence already authorized by the caller.
A proposal is not an approval, executor request, campaign modification, or
prediction of results. Historical/current snapshots must not be used to claim
when a listing or campaign changed.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from urllib.parse import urlparse
from typing import Any, Mapping

SCHEMA = 'felice.hub.proposal_draft.v1'
TRUSTED_PROVENANCE = {
    'listing': 'hub_avito_items',
    'service_charge': 'hub_avito_spend_detail_daily',
    'search_query': 'hub_yandex_search_query_daily',
    'site_binding': 'hub_yandex_metrica_counters',
    'campaign_settings_snapshot': 'hub_yandex_campaign_settings',
    'campaign_snapshot': 'hub_campaigns',
    'campaign_observation': 'hub_yandex_campaign_observations',
}
UNWANTED_FITTINGS = re.compile(r'(?iu)(?:^|\W)(?:петл\w*|фурнитур\w*|доводчик\w*|направляющ\w*|ручк\w*\s+для\s+мебели)(?:\W|$)')
KITCHEN_CAMPAIGN = re.compile(r'кухн', re.I)
AVITO_REWRITE = re.compile(r'^(\s*)кухня\s+на\s+заказ(?=\W|$)', re.I)


def _decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        val = Decimal(str(value))
        return val if val.is_finite() and val >= 0 else None
    except (ValueError, InvalidOperation):
        return None


def _scope(result: Mapping[str, Any]) -> dict:
    s = (result.get('execution') or {}).get('request_scope') or {}
    return s if isinstance(s, dict) else {}


def _safe_text(value: Any, limit: int = 170) -> str:
    if not isinstance(value, str):
        return ''
    return ' '.join(value.strip().split())[:limit]


def _eligible_record(record: Any, scope: Mapping[str, Any], kind: str) -> bool:
    if not isinstance(record, dict) or record.get('kind') != kind:
        return False
    if record.get('source') != ('avito' if scope.get('domain') == 'avito' else 'yandex_direct'):
        # Binding records from Metrica are the sole permitted exception.
        if kind != 'site_binding' or record.get('source') != 'yandex_metrica':
            return False
    if (record.get('account_id') != scope.get('account_id') or
            str(record.get('account_external_id')) != str(scope.get('account_external_id')) or
            not scope.get('account_external_id')):
        return False
    proof = record.get('provenance') or {}
    if not isinstance(proof, dict) or proof.get('kind') != 'saved_table' or proof.get('table') != TRUSTED_PROVENANCE[kind]:
        return False
    if not isinstance(record.get('data'), dict):
        return False
    # An unlinked record must never generate a project or a clickable action.
    return isinstance(record.get('evidence_id'), str) and bool(record['evidence_id'].strip())


def _evidence(result: Mapping[str, Any], scope: Mapping[str, Any], kind: str) -> list[dict]:
    records = (result.get('evidence') or {}).get('records') or []
    return [r for r in records if _eligible_record(r, scope, kind)] if isinstance(records, list) else []


def _selected_site(records: list[dict], scope: Mapping[str, Any]) -> dict | None:
    bindings = _evidence({'evidence': {'records': records}}, scope, 'site_binding')
    # Account may have multiple counters; avoid claiming an unambiguous kitchen campaign.
    if len(bindings) != 1:
        return None
    r = bindings[0]
    data = r['data']
    if data.get('selected') not in (True, 1, '1'):
        return None
    selected = {str(c) for c in (scope.get('counter_ids') or [])}
    counter = data.get('counter_id')
    if counter is None or isinstance(counter, bool) or (selected and str(counter) not in selected):
        return None
    domain = data.get('site')
    if not isinstance(domain, str) or not domain.strip() or len(domain) > 180:
        return None
    try:
        parsed = urlparse(domain.strip() if '://' in domain else 'https://' + domain.strip())
        if (parsed.scheme not in ('http', 'https') or parsed.username or parsed.password
                or parsed.hostname != 'kitchen.felice.ru'):
            return None
    except ValueError:
        return None
    return r


def _on_requested_days(record: dict, scope: Mapping[str, Any]) -> bool:
    try:
        d = date.fromisoformat(str(record['data']['metric_date'])[:10])
        periods = scope['periods']
        return isinstance(periods, list) and 1 <= len(periods) <= 2 and any(
            isinstance(p, dict) and date.fromisoformat(p['from']) <= d <= date.fromisoformat(p['to'])
            for p in periods
        )
    except (TypeError, KeyError, ValueError):
        return False


def _parse_negatives(raw: Any) -> list[str] | None:
    if raw is None:
        return None
    try:
        val = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return None
    if isinstance(val, dict):
        val = val.get('negative_keywords')
    if not isinstance(val, list) or len(val) > 400:
        return None
    if any(not isinstance(s, str) or not s.strip() or len(s) > 200 for s in val):
        return None
    return list(val)


def _draft_id(source: str, account_external_id: str, object_id: str, before: dict, after: dict) -> str:
    raw = json.dumps([SCHEMA, source, account_external_id, object_id, before, after],
                     ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return 'hp1_' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:20]


def _proposal(scope: dict, *, code: str, object_id: str, title: str, rationale: str,
              before: dict, after: dict, evidence: list[str], expected_kpi: str,
              pending_checks: list[str], draft=None) -> dict | None:
    source = 'avito' if scope['domain'] == 'avito' else 'yandex_direct'
    ext = scope['account_external_id']
    object_id = str(object_id).strip()
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,120}', object_id) or not isinstance(evidence, list) or not evidence or not before or not after or before == after:
        return None
    descriptor = dict(
        schema=SCHEMA, source=source, account_id=scope['account_id'],
        account_external_id=ext, object_id=object_id, before=before, after=after,
        evidence_refs=sorted(set(evidence)), expected_kpi=expected_kpi,
        outcome_prediction='hypothesis_to_measure_not_guaranteed',
        pending_checks=pending_checks, approval_status='not_requested',
        execution_status='not_started', can_execute=False,
        requires_separate_admin_approval=True, read_only=True,
        external_writes_performed=False,
        proposal_id=_draft_id(source, str(ext), object_id, before, after),
    )
    if draft is not None:
        base = draft(code, title, rationale,
                     'Проект сравнения исходного и предлагаемого варианта с последующей оценкой обращений.',
                     'Точное подтверждение объекта, текущего состояния, прав и отдельное согласование до любых действий.',
                     descriptor['evidence_refs'], [])
        if not isinstance(base, dict):
            return None
    else:
        base = {'code': code, 'title': title, 'rationale': rationale, 'status': 'draft'}
    base = dict(base)
    # Explicit namespaces prevent using legacy case confirmations as execution permission.
    base['hub1_proposal'] = descriptor
    base['code'] = code
    base['status'] = 'draft'
    base['action'] = title
    base['rationale'] = rationale
    base['approval_status'] = 'not_requested'
    base['execution_status'] = 'not_started'
    base['can_execute'] = False
    return base


def _avito_contact_comparison(result: dict, scope: dict, object_id: str) -> tuple | None:
    """Compare only complete, separately evidenced, equal non-overlapping windows."""
    periods = scope.get('periods') or []
    if len(periods) != 2 or not all(isinstance(p, dict) for p in periods):
        return None
    try:
        ordered = sorted(periods, key=lambda p: p['from'])
        starts = [date.fromisoformat(p['from']) for p in ordered]
        ends = [date.fromisoformat(p['to']) for p in ordered]
    except (ValueError, KeyError, TypeError):
        return None
    duration = (ends[0] - starts[0]).days + 1
    if duration <= 0 or duration != (ends[1] - starts[1]).days + 1 or ends[0] >= starts[1]:
        return None
    values, refs = [], []
    for period in ordered:
        candidates = [m for m in (result.get('evidence') or {}).get('metrics', [])
                      if isinstance(m, dict) and m.get('name') == 'contacts'
                      and m.get('object_id') == object_id and m.get('period') == period
                      and m.get('source') == 'avito' and m.get('account_id') == scope['account_id']
                      and m.get('account_external_id') == scope['account_external_id']]
        if len(candidates) != 1:
            return None
        m = candidates[0]
        coverage, provenance = m.get('coverage') or {}, m.get('provenance') or {}
        value = _decimal(m.get('value'))
        if (m.get('state') != 'confirmed' or m.get('definition_id') != 'avito.item.contacts'
                or m.get('unit') != 'count' or m.get('is_partial_sum') is not False
                or coverage.get('complete') is not True
                or coverage.get('expected_days') != duration or coverage.get('observed_days') != duration
                or provenance.get('kind') != 'saved_item_metric_proof'
                or provenance.get('table') != 'hub_avito_item_metric_coverage'
                or (m.get('source_proof') or {}).get('kind') != 'avito_item_cells'
                or value is None or value != value.to_integral_value()
                or not isinstance(m.get('evidence_id'), str) or not m['evidence_id'].strip()):
            return None
        values.append(int(value))
        refs.append(m['evidence_id'])
    if len(set(refs)) != 2:
        return None
    return values[0], values[1], refs


def _avito_observed_promotion(result: dict, scope: dict) -> tuple | None:
    """One observed account-level charge in the later comparison window.

    Never sum category and service views, infer item attribution, infer dates of
    activation, or use a historical debit as a quote for a new service.
    """
    periods = scope.get('periods') or []
    if len(periods) != 2 or not all(isinstance(p, dict) for p in periods):
        return None
    try:
        late = max(periods, key=lambda p: p['from'])
        start, end = date.fromisoformat(late['from']), date.fromisoformat(late['to'])
    except (ValueError, KeyError, TypeError):
        return None
    groups = {}
    for record in _evidence(result, scope, 'service_charge'):
        data = record['data']
        if data.get('category_code') != 'promotion' or record.get('object_id') not in (None, ''):
            continue
        day = data.get('metric_date')
        slug = data.get('service_slug') or ''
        if not isinstance(day, str) or not isinstance(slug, str):
            continue
        try:
            when = date.fromisoformat(day)
        except ValueError:
            continue
        if not start <= when <= end or day != when.isoformat():
            continue
        if slug and not re.fullmatch(r'[A-Za-z0-9._:-]{1,100}', slug):
            continue
        if record.get('period') != {'from': day, 'to': day}:
            continue
        groups.setdefault((day, slug), []).append(record)
    eligible = []
    for (day, slug), rows in groups.items():
        if len(rows) != 1:
            continue
        record = rows[0]
        data = record['data']
        amount = _decimal(data.get('amount'))
        if (amount is None or amount <= 0 or data.get('account_day_proof_matched') is not True
                or data.get('item_attribution_verified') is not False
                or data.get('temporal_kind') != 'charge_date'
                or data.get('breakdown') != ('service' if slug else 'category')):
            continue
        eligible.append((day, slug, amount, record))
    if not eligible:
        return None
    # Prefer a named service over the category total; select one observed row,
    # not a purported complete period total or an optimal service.
    return max(eligible, key=lambda row: (bool(row[1]), row[0], row[2], row[1]))


def _avito_account_total_proven(metric: dict, field: str, period: dict, duration: int) -> bool:
    """Accept the two existing account evidence contracts, not derived or item totals.

    The native saved reader carries a table provenance object and explicit
    is_partial_sum flag. The authorized metrics_quality broker normalizes its
    own completeness proof and retains a string provenance, reliability and
    observed dates instead. Do not interpret a missing native flag as complete
    for arbitrary records.
    """
    cov, proof = metric.get('coverage'), metric.get('provenance')
    if (not isinstance(cov, dict) or metric.get('state') != 'confirmed'
            or cov.get('complete') is not True
            or cov.get('expected_days') != duration or cov.get('observed_days') != duration):
        return False
    if isinstance(proof, dict):
        return (metric.get('is_partial_sum') is False
                and proof.get('table') in ('hub_avito_metric_coverage', 'hub_metrics_daily'))
    definition = {'contacts': 'avito.profile.contacts', 'spend': 'avito.account.spendings'}[field]
    pagination = metric.get('pagination')
    if (proof != 'hub_metrics_daily' or metric.get('definition_id') != definition
            or metric.get('reliability') != 'confirmed'
            or ('is_partial_sum' in metric and metric['is_partial_sum'] is not False)
            or cov.get('metric_complete') is not True or cov.get('day_coverage_complete') is not True
            or cov.get('missing_dates') != []
            or not isinstance(pagination, dict) or pagination.get('status') != 'complete'):
        return False
    observed = cov.get('observed_dates')
    if not isinstance(observed, list) or len(observed) != duration:
        return False
    try:
        dates = {date.fromisoformat(day) for day in observed}
        first, last = date.fromisoformat(period['from']), date.fromisoformat(period['to'])
    except (ValueError, KeyError, TypeError):
        return False
    return len(dates) == duration and min(dates) == first and max(dates) == last


def _avito_budget_candidate(result: dict, scope: dict, draft=None) -> dict | None:
    """Compare confirmed account totals, not configured limits or item costs."""
    if scope.get('objects'):
        return None
    periods = scope.get('periods') or []
    if len(periods) != 2 or not all(isinstance(p, dict) for p in periods):
        return None
    try:
        ordered = sorted(periods, key=lambda p: p['from'])
        starts = [date.fromisoformat(p['from']) for p in ordered]
        ends = [date.fromisoformat(p['to']) for p in ordered]
    except (ValueError, KeyError, TypeError):
        return None
    duration = (ends[0] - starts[0]).days + 1
    if duration <= 0 or duration != (ends[1] - starts[1]).days + 1 or ends[0] >= starts[1]:
        return None
    metrics = (result.get('evidence') or {}).get('metrics') or []
    values, refs = {}, []
    for field in ('contacts', 'spend'):
        pair = []
        for period in ordered:
            matches = [m for m in metrics if isinstance(m, dict)
                       and m.get('name') == field and m.get('object_id') in (None, '')
                       and m.get('period') == period and m.get('source') == 'avito'
                       and m.get('account_id') == scope['account_id']
                       and m.get('account_external_id') == scope['account_external_id']]
            if len(matches) != 1:
                return None
            m = matches[0]
            value = _decimal(m.get('value'))
            if (not _avito_account_total_proven(m, field, period, duration)
                    or str(m.get('unit')).lower() != ('count' if field == 'contacts' else 'rub')
                    or value is None or (field == 'contacts' and value != value.to_integral_value())
                    or not isinstance(m.get('evidence_id'), str) or not m['evidence_id'].strip()):
                return None
            pair.append(value)
            refs.append(m['evidence_id'])
        values[field] = pair
    if len(set(refs)) != 4:
        return None
    prior_spend, recent_spend = values['spend']
    prior_contacts, recent_contacts = values['contacts']
    if not (0 < prior_spend < recent_spend and prior_contacts > recent_contacts):
        return None
    return _proposal(scope, code='hub1_avito_budget_review',
        object_id='account:' + str(scope['account_id']),
        title='Авито: проверить расход бюджета выбранного аккаунта',
        rationale=(f'За равные непересекающиеся периоды расход вырос: {format(prior_spend, "f")} → '
                   f'{format(recent_spend, "f")} ₽, обращения снизились: {int(prior_contacts)} → '
                   f'{int(recent_contacts)}. Это наблюдение по аккаунту, не причинная связь, '
                   'не доказанная переплата и не расходы конкретного объявления. '
                   'Настроенный бюджет неизвестен. Предыдущий расход — сценарий сравнения, '
                   'не новый лимит и не обещание экономии.'),
        before={'period': ordered[1], 'observed_spend_rub': format(recent_spend, 'f'),
                'observed_contacts': int(recent_contacts), 'configured_budget_rub': None},
        after={'reference_period': ordered[0], 'comparison_spend_rub': format(prior_spend, 'f'),
               'reference_contacts': int(prior_contacts), 'comparison_days': duration,
               'configured_budget_rub': None, 'manual_review_only': True},
        evidence=refs, expected_kpi='account_contacts',
        pending_checks=['Сверить актуальный бюджет, тариф и обязательные платежи выбранного аккаунта',
                        'Разобрать расходы на размещение и продвижение без двойного подсчёта услуг',
                        'Отдельно согласовать точный лимит и срок; сравнить обращения за равные периоды, не менять бюджет автоматически'],
        draft=draft)


def _avito_new_listing_candidate(result: dict, scope: dict, draft=None) -> dict | None:
    """A manual new copy concept based on one explicitly selected reference.

    A reference listing is not the ID of the new listing. The saved catalog
    does not establish a category ID, new price, placement availability or
    whether a second listing is allowed. No publication payload is produced.
    """
    selected = scope.get('objects') or []
    if len(selected) != 1:
        return None
    oid = str(selected[0])
    if not re.fullmatch(r'[1-9][0-9]{0,19}', oid):
        return None
    rows = [r for r in _evidence(result, scope, 'listing')
            if str(r.get('object_id') or '') == oid
            or str(r['data'].get('item_id') or '') == oid]
    if len(rows) != 1:
        return None
    record = rows[0]
    data = record['data']
    if (str(record.get('object_id') or '') != oid
            or str(data.get('item_id') or '') != oid
            or str(data.get('status') or '').strip().lower() != 'active'
            or data.get('segment') == 'vacancy'):
        return None
    title = data.get('title')
    # Recognize only the product or service actually named in the reference.
    # No account name implies a product; no price, material, location,
    # installation, delivery or stock claim is copied or invented.
    if not isinstance(title, str):
        return None
    offers = (
        (r'кухн(?:я|и) на заказ(?: в Уфе)?', 'кухни на заказ',
         'Кухня на заказ — обсудим проект',
         'Расскажите о размерах кухни и пожеланиях к проекту. Уточните условия изготовления.'),
        (r'шкаф(?:ы)?(?:-купе)? на заказ(?: в Уфе)?', 'шкафов на заказ',
         'Шкаф на заказ — обсудим проект',
         'Расскажите о размерах шкафа и пожеланиях к наполнению. Уточните условия изготовления.'),
        (r'мебель на заказ(?: в Уфе)?', 'мебели на заказ',
         'Мебель на заказ — обсудим проект',
         'Расскажите, какая мебель вам нужна, её размеры и пожелания к проекту. Уточните условия изготовления.'),
        (r'мебельн(?:ая фурнитура|ые петли|ые ручки|ые направляющие)', None, None, None),
        (r'(?:петли|ручки|направляющие) (?:для мебели|мебельные)', None, None, None),
    )
    offer = next((o for o in offers if re.fullmatch(o[0], title.strip(), re.I)), None)
    if not offer:
        return None
    _, offer_label, draft_title, draft_text = offer
    if offer_label is None:
        # The exact safe noun phrase is retained, not a guessed service.
        product = title.strip().lower()
        offer_label = product
        draft_title = product[0].upper() + product[1:] + ' — уточните условия'
        draft_text = ('Уточните, какая фурнитура вам нужна, её параметры и количество. '
                      'Уточните актуальное наличие и условия покупки.')

    comparison = _avito_contact_comparison(result, scope, oid)
    if not comparison or not (0 <= comparison[0] < comparison[1]):
        return None
    earlier, later, refs = comparison
    if len(set([record['evidence_id']] + refs)) != 3:
        return None
    if any((m.get('coverage') or {}).get('truncated') is True
           for m in (result.get('evidence') or {}).get('metrics', [])
           if isinstance(m, dict) and m.get('evidence_id') in refs):
        return None
    ordered = sorted(scope['periods'], key=lambda p:p['from'])
    return _proposal(scope, code='hub1_avito_new_listing_draft', object_id=oid,
        title=f'Авито, на основе объявления {oid}: черновик нового объявления',
        rationale=(f'У выбранного активного объявления {oid} подтверждены обращения '
                   f'{earlier} → {later} за сопоставимые периоды. '
                   f'Это основание подготовить отдельный вариант предложения ({offer_label}), '
                   'но не доказательство эффекта текста и не полный рейтинг аккаунта. '
                   'ID нового объявления, категория, стоимость, условия размещения и допустимость '
                   'отдельного объявления неизвестны. Исходное объявление не изменяется.'),
        before={'reference_item_id':oid,'reference_title':title,'reference_status':data['status'],
                'earlier_period':ordered[0],'later_period':ordered[1],
                'earlier_contacts':earlier,'later_contacts':later,'new_item_id':None},
        after={'reference_item_id':oid,'new_item_id':None,'category_id':None,
               'draft_title':draft_title,
               'draft_text':draft_text,
               'price_rub':None,'placement_cost_rub':None,'max_cost_rub':None,
               'manual_review_only':True,'new_listing_not_existing_item':True},
        evidence=[record['evidence_id']] + refs, expected_kpi='account_contacts',
        pending_checks=['Сверить актуальность исходного предложения и допустимость отдельного объявления; не создавать дубль.',
                        'Определить реальную категорию, регион, фотографии, цену и стоимость размещения в выбранном аккаунте.',
                        'Отдельно согласовать точный текст, условия и лимит; не публиковать автоматически. Сравнить обращения аккаунта за равные периоды.'],
        draft=draft)


def _avito_candidate(result: dict, scope: dict, draft=None) -> dict | None:
    records = _evidence(result, scope, 'listing')
    choices = []
    promotion = _avito_observed_promotion(result, scope)
    selected = {str(x) for x in (scope.get('objects') or [])}
    # A duplicate listing snapshot is not a unique before-state. Keep IDs
    # exact, even if one of the duplicates is not an eligible candidate.
    counts: dict[str, int] = {}
    for r in records:
        oid = str(r['data'].get('item_id') or r.get('object_id') or '')
        counts[oid] = counts.get(oid, 0) + 1
    for r in records:
        d = r['data']
        object_id = str(d.get('item_id') or r.get('object_id') or '')
        if (not object_id or counts[object_id] != 1
                or str(r.get('object_id') or '') != object_id
                or (selected and object_id not in selected)):
            continue
        old = _safe_text(d.get('title'), 128)
        if not old or len(old) < 14 or d.get('segment') == 'vacancy':
            continue
        status = str(d.get('status') or '').strip().lower()
        comparison = _avito_contact_comparison(result, scope, object_id)
        # An archived/expired snapshot and a confirmed loss to zero justify a
        # conditional manual restoration project, not a claim about when or
        # why the listing stopped. Blocked/removed listings are not candidates.
        if status in {'old', 'archived'}:
            if comparison and comparison[0] > 0 and comparison[1] == 0:
                choices.append((object_id, r, 'restore', None, comparison))
            continue
        if status in {'removed', 'blocked', 'deleted', 'closed', 'rejected'}:
            continue
        new = AVITO_REWRITE.sub(lambda m: m.group(1) + 'Кухни на заказ', old, count=1)
        if new != old and len(new) <= 100:
            choices.append((object_id, r, 'title', new, comparison))
        elif (status == 'active' and promotion and comparison and comparison[0] > comparison[1]):
            choices.append((object_id, r, 'promotion', None, comparison))

    observed = [c for c in choices if c[4] and c[4][0] > c[4][1]]
    metric_refs = []
    context = ''
    if observed:
        # Rank the manual alternatives by measured contact loss. For equal
        # loss prefer availability, then the no-paid-service copy edit.
        object_id, record, kind, new, comparison = min(
            observed, key=lambda c: (-(c[4][0] - c[4][1]), {'restore': 0, 'title': 1, 'promotion': 2}[c[2]], c[0]))
        before_count, after_count, metric_refs = comparison
        loss = before_count - after_count
        context = (f'В двух сопоставимых периодах подтверждены обращения объявления: '
                   f'{before_count} → {after_count} (−{loss}). '
                   'Наибольшая наблюдаемая потеря среди подходящих кандидатов с падением '
                   f'(проверено: {len(observed)}); полный рейтинг аккаунта не доказан. ')
    else:
        budget = _avito_budget_candidate(result, scope, draft)
        if budget:
            return budget
        new_listing = _avito_new_listing_candidate(result, scope, draft)
        if new_listing:
            return new_listing
        if len(choices) != 1 or choices[0][2] != 'title':
            return None
        object_id, record, kind, new, _ = choices[0]
        context = 'Единственный наблюдаемый подходящий вариант, без сравнительного ранга. '

    if kind == 'restore':
        return _proposal(scope, code='hub1_avito_listing_restore_review', object_id=object_id,
            title=f'Авито, объявление {object_id}: проверить возможность восстановления размещения',
            rationale=context + 'Сохранённый статус объявления неактивен. Он не устанавливает дату '
                      'прекращения размещения или причину потери обращений. Восстановление — '
                      'условный ручной проект, только если предложение актуально; цена неизвестна.',
            before={'status': record['data']['status']}, after={'status': 'active'},
            evidence=[record['evidence_id']] + metric_refs, expected_kpi='account_contacts',
            pending_checks=['В выбранном аккаунте сверить актуальный статус, категорию и актуальность предложения',
                            'Проверить причину неактивности, допустимость восстановления и точную стоимость/лимит; без отдельного согласования ничего не оплачивать',
                            'При отдельном одобрении выполнить вручную; проверить статус и обращения в сопоставимых периодах'],
            draft=draft)

    if kind == 'promotion':
        day, slug, amount, charge = promotion
        observed_charge = {'date': day, 'category': 'promotion', 'service_slug': slug or None,
                           'amount_rub': format(amount, 'f')}
        service = f'услуга {slug}' if slug else 'категория продвижения'
        return _proposal(scope, code='hub1_avito_promotion_quote_review', object_id=object_id,
            title=f'Авито, объявление {object_id}: подготовить вариант продвижения без подключения',
            rationale=context + f'В аккаунте сохранено списание {day}: {service}, '
                      f'{format(amount, "f")} ₽. Это отдельное историческое списание аккаунта, '
                      'не стоимость продвижения этого объявления и не доказательство эффекта услуги. '
                      'Текущая услуга, цена нового подключения и лимит неизвестны. '
                      'Предлагается ручной проект проверки применимости и цены, без подключения.',
            before={'status': record['data']['status'], 'promotion_status': None,
                    'observed_account_charge': observed_charge},
            after={'proposal_to_prepare': 'promotion_quote', 'service_slug': slug or None,
                   'promotion_status': None, 'new_cost_rub': None, 'max_cost_rub': None},
            evidence=[record['evidence_id'], charge['evidence_id']] + metric_refs,
            expected_kpi='account_contacts',
            pending_checks=['В выбранном аккаунте проверить актуальность объявления и уже подключённые услуги',
                            'Проверить применимость указанной услуги или подобрать вариант по категории, получить цену, срок и лимит',
                            'Не подключать и не оплачивать без отдельного согласования точного действия; сравнить обращения за сопоставимые периоды'],
            draft=draft)

    old = _safe_text(record['data']['title'], 128)
    rationale = context
    if metric_refs:
        rationale += 'Падение не доказывает, что его вызвал заголовок. '
    rationale += ('В сохранённом названии конкретного объявления употреблено единственное число. '
                  'Предлагается редакционный вариант с общепринятой формулировкой «Кухни на заказ». '
                  'Влияние на обращения пока не установлено.')
    return _proposal(scope, code='hub1_avito_title_variant', object_id=object_id,
        title=f'Авито, объявление {object_id}: подготовить вариант заголовка «{new}»',
        rationale=rationale,
        before={'title': old}, after={'title': new},
        evidence=[record['evidence_id']] + metric_refs, expected_kpi='account_contacts',
        pending_checks=['Сверить актуальный заголовок и категорию в выбранном аккаунте',
                        'Подтвердить изменение отдельно; измерить обращения в сопоставимых периодах'],
        draft=draft)


def _direct_campaign_comparison(metrics: list, scope: dict, cid: str,
                                ordered: list, duration: int) -> tuple | None:
    """Compare exact saved campaign metrics; never infer import completeness."""
    values={}
    refs=[]
    for field in ('conversions','spend'):
        pair=[]
        for period in ordered:
            matches=[m for m in metrics if isinstance(m,dict)
                and m.get('definition_id')=='direct.saved.campaign.'+field
                and m.get('object_id')==cid and m.get('period')==period
                and m.get('source')=='yandex_direct' and m.get('account_id')==scope['account_id']
                and m.get('account_external_id')==scope['account_external_id']]
            if len(matches)!=1:
                return None
            m=matches[0]
            cov=m.get('coverage') or {}
            value=_decimal(m.get('value'))
            if (not isinstance(cov,dict) or
                    m.get('state') not in ('unverified','confirmed','verified') or
                    m.get('unit')!=('count' if field=='conversions' else 'RUB') or
                    m.get('is_partial_sum') is not False or
                    cov.get('saved_calendar_complete') is not True or
                    cov.get('expected_days')!=duration or cov.get('observed_days')!=duration or
                    m.get('provenance')!={'kind':'saved_table','table':'hub_metrics_daily'} or
                    value is None or not isinstance(m.get('evidence_id'),str) or not m['evidence_id']):
                return None
            pair.append(value)
            refs.append(m['evidence_id'])
        values[field]=pair
    return (values,refs) if len(set(refs))==4 else None


def _direct_budget_candidate(result: dict, scope: dict, site: dict,
                             settings: dict, draft=None) -> dict | None:
    """Review excess observed spend, not the unknown configured budget.

    The earlier actual spend is a comparison scenario for a same-length
    future interval, not a daily budget, estimate of savings, or payload.
    """
    periods=scope.get('periods') or []
    selected={str(x) for x in (scope.get('objects') or [])}
    metrics=(result.get('evidence') or {}).get('metrics') or []
    if not selected or len(periods)!=2 or not isinstance(metrics,list):
        return None
    try:
        ordered=sorted(periods,key=lambda p:p['from'])
        windows=[(date.fromisoformat(p['from']),date.fromisoformat(p['to'])) for p in ordered]
    except (ValueError,KeyError,TypeError):
        return None
    duration=(windows[0][1]-windows[0][0]).days+1
    if duration<=0 or duration!=(windows[1][1]-windows[1][0]).days+1 or windows[0][1]>=windows[1][0]:
        return None
    choices=[]
    for cid in sorted(selected):
        rows=settings.get(cid,[])
        if len(rows)!=1:
            continue
        setting=rows[0]
        sd=setting['data']
        if (str(setting.get('object_id') or '')!=cid or
                not KITCHEN_CAMPAIGN.search(_safe_text(sd.get('campaign_name'),160)) or
                sd.get('state')!='ON' or sd.get('status')!='ACCEPTED'):
            continue
        comparison=_direct_campaign_comparison(metrics,scope,cid,ordered,duration)
        if comparison is None:
            continue
        values,refs=comparison
        refs=[setting['evidence_id'],site['evidence_id']]+refs
        a,b=values['conversions']
        cost_a,cost_b=values['spend']
        # A zero prior spend or no prior measured conversions cannot serve
        # as a reference scenario for spend containment.
        if len(set(refs))!=6 or cost_a<=0 or cost_b<=cost_a or a<=b:
            continue
        choices.append((cost_b-cost_a,cid,a,b,cost_a,cost_b,refs))
    if not choices:
        return None
    increase,cid,a,b,cost_a,cost_b,refs=min(choices,key=lambda x:(-x[0],x[1]))
    # The current campaign snapshot is independent of historical daily
    # spend. Keep a separate evidence reference; never derive a campaign
    # total by adding channel limits or call this a past setting.
    from hub1_yandex_import import saved_budget_snapshot, budget_observation_lines
    snapshot_rows = [r for r in _evidence(result, scope, 'campaign_snapshot')
                     if str(r.get('object_id') or '') == cid]
    snapshot = None
    if len(snapshot_rows) == 1:
        row = snapshot_rows[0]
        data = row['data']
        if (str(data.get('external_id') or '') == cid and data.get('status') == 'ON'
                and data.get('enabled') in (1, True, '1')
                and row['evidence_id'] not in refs):
            try:
                snapshot = saved_budget_snapshot(json.loads(data.get('budget_observation_json') or 'null'))
            except (ValueError, TypeError):
                snapshot = None
            if snapshot:
                refs.append(row['evidence_id'])
    before = {'observed_spend_rub':format(cost_b,'f'),'period':ordered[1],
              'configured_budget_rub':None}
    if snapshot:
        before['observed_channel_limits'] = snapshot
    budget_note = ('Сохранённые лимиты каналов (не общий бюджет): ' +
                   '; '.join(budget_observation_lines(snapshot)) + '. ' if snapshot else
                   'Настроенный бюджет неизвестен; ')
    return _proposal(scope,code='hub1_direct_budget_review',object_id=cid,
        title=f'Директ, кампания {cid}: проверить сценарий с прежним объёмом расхода',
        rationale=(f'За два равных периода сохранённый расход вырос с {cost_a:f} до {cost_b:f} ₽ '
                   f'(+{increase:f} ₽), конверсии снизились с {a:f} до {b:f}. '
                   'Это не доказанная переплата или причинная связь. ' + budget_note +
                   'Конверсии не являются подтверждёнными обращениями. Не увеличивать лимит по этому наблюдению.'),
        before=before,
        after={'comparison_spend_rub':format(cost_a,'f'),'reference_period':ordered[0],
               'comparison_days':duration,'configured_budget_rub':None,'manual_review_only':True},
        evidence=refs,expected_kpi='confirmed_direct_contacts',
        pending_checks=['Сверить актуальный бюджет и валюту, стратегию, полноту импорта и атрибуцию',
                        'Оценить риск потери объёма обращений при меньшем расходе; сравнение не прогноз экономии',
                        'Подготовить точные параметры и получить отдельное решение до изменения бюджета'],
        draft=draft)


def _direct_strategy_candidate(result: dict, scope: dict, site: dict,
                               settings: dict, draft=None) -> dict | None:
    """A manual comparison project, not a reconstruction of past settings.

    An observation interval is NOT proof of continuous use or change date.
    Require two separate, unambiguous snapshots, campaign-level saved-day
    conversion and cost comparisons, and explicit selected campaign scope.
    The alternative is a previously observed mode to evaluate, never an
    executable strategy payload or an instruction to switch.
    """
    periods = scope.get('periods') or []
    selected = {str(x) for x in (scope.get('objects') or [])}
    if not selected or len(periods) != 2:
        return None
    try:
        ordered = sorted(periods, key=lambda p:p['from'])
        windows = [(date.fromisoformat(p['from']),date.fromisoformat(p['to'])) for p in ordered]
    except (ValueError, KeyError, TypeError):
        return None
    duration = (windows[0][1]-windows[0][0]).days+1
    if duration<=0 or duration!=(windows[1][1]-windows[1][0]).days+1 or windows[0][1]>=windows[1][0]:
        return None
    evidence = result.get('evidence') or {}
    events = evidence.get('events') or []
    metrics = evidence.get('metrics') or []
    if not isinstance(events,list) or not isinstance(metrics,list):
        return None
    choices=[]
    for cid in sorted(selected):
        rows=settings.get(cid,[])
        if len(rows)!=1:
            continue
        setting=rows[0]
        sd=setting['data']
        if (str(setting.get('object_id') or '')!=cid or
                not KITCHEN_CAMPAIGN.search(_safe_text(sd.get('campaign_name'),160)) or
                sd.get('state')!='ON' or sd.get('status')!='ACCEPTED'):
            continue
        relevant=[e for e in events if _eligible_record(e,scope,'campaign_observation')
                  and str(e.get('object_id') or '')==cid]
        # An unknown/truncated or contradictory history cannot establish a
        # unique observed alternative. Do not ignore invalid sibling events.
        observed=[[],[]]
        ambiguous=False
        for e in relevant:
            d=e['data']
            if (str(d.get('campaign_external_id') or '')!=cid or
                    d.get('source_code')!='yandex_direct_campaigns_api' or
                    e.get('temporal_kind')!='observation_interval' or
                    e.get('history_selection_truncated') is not False or
                    e.get('causal_claim_verified') is not False):
                ambiguous=True
                break
            try:
                first=datetime.fromisoformat(d['first_seen_at'])
                last=datetime.fromisoformat(d['last_seen_at'])
                if first>last or e.get('observed_from')!=d['first_seen_at'] or e.get('observed_to')!=d['last_seen_at']:
                    raise ValueError('inconsistent interval')
            except (ValueError, KeyError, TypeError):
                ambiguous=True
                break
            for i,(start,end) in enumerate(windows):
                if first.date()<=end and last.date()>=start:
                    observed[i].append(e)
        if ambiguous or any(len(group)!=1 for group in observed):
            continue
        old,new=(group[0] for group in observed)
        od,nd=old['data'],new['data']
        old_mode,new_mode=od.get('strategy_type'),nd.get('strategy_type')
        if (old['evidence_id']==new['evidence_id'] or old_mode==new_mode or
                any(not isinstance(m,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}',m)
                    for m in (old_mode,new_mode)) or
                any(d.get('state')!='ON' or d.get('status')!='ACCEPTED' or
                    d.get('campaign_type')!=sd.get('campaign_type') for d in (od,nd))):
            continue
        comparison=_direct_campaign_comparison(metrics,scope,cid,ordered,duration)
        if comparison is None:
            continue
        values,metric_refs=comparison
        refs=[setting['evidence_id'],site['evidence_id'],old['evidence_id'],new['evidence_id']]+metric_refs
        if len(set(refs))!=8:
            continue
        a,b=values['conversions']
        cost_a,cost_b=values['spend']
        if a<=b or cost_b<cost_a or cost_b<=0:
            continue
        choices.append((a-b,cid,old_mode,new_mode,a,b,cost_a,cost_b,refs))
    if not choices:
        return None
    _,cid,old_mode,new_mode,a,b,cost_a,cost_b,refs=min(choices,key=lambda x:(-x[0],x[1]))
    return _proposal(scope,code='hub1_direct_strategy_review',object_id=cid,
        title=f'Директ, кампания {cid}: проверить ранее наблюдавшийся режим {old_mode}',
        rationale=(f'В двух равных периодах сохранённые конверсии кампании: {a:f} → {b:f}, '
                   f'расход: {cost_a:f} → {cost_b:f} ₽. Наблюдались режимы {old_mode} и {new_mode}. '
                   'Это не подтверждённые обращения, не дата переключения и не доказательство '
                   'причинности или полноты импорта. Полные параметры стратегии, география и '
                   'лимит бюджета не установлены; не переключать режим по одному наблюдению.'),
        before={'observed_strategy_type':new_mode},
        after={'strategy_type_to_review':old_mode,'manual_review_only':True},
        evidence=refs,expected_kpi='confirmed_direct_contacts',
        pending_checks=['Сверить актуальный режим, параметры стратегии, цели и географию в выбранной кампании',
                        'Сопоставить определения конверсий, настройки атрибуции, бюджет и остальные изменения; обращения пока неизвестны',
                        'Подготовить точную конфигурацию и лимит для отдельного решения; без него режим не менять'],
        draft=draft)



def _direct_geography_candidate(result: dict, scope: dict, site: dict,
                                settings: dict, draft=None) -> dict | None:
    """Review one measured presence region, never rewrite group targeting."""
    from hub1_yandex_import import saved_geography_snapshot
    periods = scope.get('periods') or []
    selected = {str(x) for x in (scope.get('objects') or [])}
    metrics = (result.get('evidence') or {}).get('metrics') or []
    if not selected or len(periods) != 1 or not isinstance(metrics, list):
        return None
    period = periods[0]
    try:
        duration = (date.fromisoformat(period['to']) - date.fromisoformat(period['from'])).days + 1
    except (ValueError, KeyError, TypeError):
        return None
    if not 1 <= duration <= 91:
        return None
    choices = []
    for cid in sorted(selected):
        setting_rows = settings.get(cid, [])
        campaign_rows = [r for r in _evidence(result, scope, 'campaign_snapshot')
                         if str(r.get('object_id') or '') == cid]
        if len(setting_rows) != 1 or len(campaign_rows) != 1:
            continue
        setting, campaign = setting_rows[0], campaign_rows[0]
        sd, cd = setting['data'], campaign['data']
        if (str(setting.get('object_id') or '') != cid or
                str(sd.get('campaign_external_id') or '') != cid or
                str(cd.get('external_id') or '') != cid or
                sd.get('state') != 'ON' or sd.get('status') != 'ACCEPTED' or
                cd.get('status') != 'ON' or cd.get('enabled') not in (1, True, '1') or
                not KITCHEN_CAMPAIGN.search(_safe_text(sd.get('campaign_name'), 160))):
            continue
        try:
            snap = saved_geography_snapshot(json.loads(cd.get('geography_observation_json') or 'null'))
        except (ValueError, TypeError):
            snap = None
        if (not snap or snap['from'] != period['from'] or snap['to'] != period['to']
                or len(snap['saved_days']) != duration):
            continue
        # Independently recheck the selected campaign's saved totals. A
        # later conflicting daily refresh cannot justify a stale observation.
        refs = [setting['evidence_id'], campaign['evidence_id'], site['evidence_id']]
        for field in ('impressions', 'clicks', 'spend', 'conversions'):
            matches = [m for m in metrics if isinstance(m, dict)
                       and m.get('definition_id') == 'direct.saved.campaign.' + field
                       and m.get('object_id') == cid and m.get('period') == period
                       and m.get('source') == 'yandex_direct' and m.get('account_id') == scope['account_id']
                       and m.get('account_external_id') == scope['account_external_id']]
            if len(matches) != 1:
                break
            m = matches[0]
            cov = m.get('coverage') or {}
            value = _decimal(m.get('value'))
            total = sum((Decimal(str(row[field])) for row in snap['regions']), Decimal(0))
            if (not isinstance(cov, dict) or m.get('state') not in ('unverified', 'confirmed', 'verified')
                    or m.get('unit') != ('RUB' if field == 'spend' else 'count')
                    or m.get('is_partial_sum') is not False
                    or cov.get('saved_calendar_complete') is not True
                    or cov.get('expected_days') != duration or cov.get('observed_days') != duration
                    or m.get('provenance') != {'kind':'saved_table','table':'hub_metrics_daily'}
                    or value is None or value != total
                    or not isinstance(m.get('evidence_id'), str) or not m['evidence_id']):
                break
            refs.append(m['evidence_id'])
        if len(set(refs)) != 7:
            continue
        comparable = [x for x in snap['regions'] if x['region_id'] != 'unknown'
                      and x['clicks'] > 0 and Decimal(x['spend']) > 0]
        positive = [x for x in comparable if Decimal(x['conversions']) > 0]
        if not positive:
            continue
        reference = min(positive, key=lambda x: (-Decimal(x['conversions']), x['region_id']))
        for region in comparable:
            if Decimal(region['conversions']) == 0:
                choices.append((Decimal(region['spend']), cid, region, reference, refs))
    if not choices:
        return None
    _, cid, region, reference, refs = min(choices, key=lambda x: (-x[0], x[1], x[2]['region_id']))
    name, other = region['region_name'], reference['region_name']
    return _proposal(scope, code='hub1_direct_geography_review', object_id=cid,
        title=f'Директ, кампания {cid}: проверить географию трафика — {name}',
        rationale=(f'За {period["from"]} — {period["to"]} сохранено для местонахождения «{name}»: '
                   f'{region["clicks"]} кликов, {region["spend"]} ₽, {region["conversions"]} конверсий. '
                   f'Для «{other}»: {reference["clicks"]} кликов, {reference["spend"]} ₽, '
                   f'{reference["conversions"]} конверсий. Суммы регионов сверены с сохранённой кампанией, '
                   'но полнота провайдера и причинность не доказаны. Это местонахождение пользователя, '
                   'не настройки таргетинга и не подтверждённые обращения. Нулевые конверсии не доказывают '
                   'бесполезность региона. Не исключать регион по этому наблюдению.'),
        before={'period':period,'observed_presence_region':region,'comparison_presence_region':reference,
                'configured_targeting_region_ids':None},
        after={'presence_region_id_to_review':region['region_id'],'presence_region_name_to_review':name,
               'configured_targeting_region_ids':None,'manual_review_only':True},
        evidence=refs,expected_kpi='confirmed_direct_contacts',
        pending_checks=['Сверить актуальные RegionIds групп и географию обслуживания, включая расширенный геотаргетинг',
                        'Проверить полноту импорта, качество целей и реальные обращения по региону',
                        'Не исключать регион без точных настроек групп и отдельного решения руководителя'],
        draft=draft)

def _direct_goal_candidate(result: dict, scope: dict, site: dict,
                           settings: dict, draft=None) -> dict | None:
    """Review a declining explicitly selected goal; not a campaign attribution.

    Goal reaches are observations of a counter. A manual trigger check is
    useful even without the deferred CRM event ledger or editable goal rules.
    """
    from datetime import timedelta
    campaigns=scope.get('objects') or []
    counters=scope.get('counter_ids') or []
    goals=scope.get('goal_ids') or []
    if len(campaigns)!=1 or len(counters)!=1 or len(goals)!=1:
        return None
    cid,counter,gid=map(str,(campaigns[0],counters[0],goals[0]))
    if (not all(re.fullmatch(r'[1-9][0-9]{0,19}', v) for v in (cid,counter,gid))
            or str(site['data'].get('counter_id'))!=counter):
        return None
    rows=settings.get(cid,[])
    if (len(rows)!=1 or str(rows[0].get('object_id'))!=cid or
            not KITCHEN_CAMPAIGN.search(_safe_text(rows[0]['data'].get('campaign_name'),160))):
        return None
    periods=scope.get('periods') or []
    if len(periods)!=2:
        return None
    try:
        ordered=sorted(periods,key=lambda x:x['from'])
        spans=[(date.fromisoformat(x['from']),date.fromisoformat(x['to'])) for x in ordered]
        duration=(spans[0][1]-spans[0][0]).days+1
        if not 1<=duration<=366 or spans[0][1]>=spans[1][0] or (spans[1][1]-spans[1][0]).days+1!=duration:
            return None
    except (ValueError,TypeError,KeyError):
        return None
    values=[]
    refs=[site['evidence_id'],rows[0]['evidence_id']]
    metrics=(result.get('evidence') or {}).get('metrics') or []
    for period,(start,end) in zip(ordered,spans):
        matches=[m for m in metrics if isinstance(m,dict)
                 and m.get('definition_id')=='metrica.saved.goal.reaches'
                 and m.get('source')=='yandex_metrica' and m.get('account_id')==scope['account_id']
                 and m.get('account_external_id')==scope['account_external_id']
                 and str(m.get('counter_id') or m.get('object_id'))==counter
                 and str(m.get('object_id') or counter)==counter
                 and str(m.get('goal_id'))==gid and m.get('period')==period]
        if len(matches)!=1:
            return None
        m=matches[0]
        cov=m.get('coverage') or {}
        v=_decimal(m.get('value'))
        dates=[(start+timedelta(days=i)).isoformat() for i in range(duration)]
        if (m.get('state') not in ('unverified','confirmed','verified') or m.get('unit')!='count'
                or m.get('is_partial_sum') is not False or not isinstance(cov,dict)
                or cov.get('saved_calendar_complete') is not True or cov.get('truncated') is True
                or cov.get('expected_days')!=duration or cov.get('observed_days')!=duration
                or cov.get('observed_dates')!=dates or cov.get('missing_dates')!=[]
                or m.get('provenance')!={'kind':'saved_table','table':'hub_yandex_metrica_goal_daily'}
                or v is None or v!=v.to_integral_value()
                or not isinstance(m.get('evidence_id'),str) or not m['evidence_id']):
            return None
        values.append(int(v))
        refs.append(m['evidence_id'])
    if len(set(refs))!=4 or values[0]<=values[1]:
        return None
    return _proposal(scope,code='hub1_metrica_goal_review',object_id=cid,
        title=f'Метрика, счётчик {counter}, цель {gid}: проверить срабатывание',
        rationale=f'На выбранном счётчике kitchen.felice.ru достижения цели {gid} снизились '
                  f'с {values[0]} до {values[1]} за равные сохранённые периоды. '
                  'Это не подтверждённые обращения и не атрибуция к кампании; '
                  'полнота импорта и причина снижения не доказаны.',
        before={'counter_id':counter,'goal_id':gid,'site':'kitchen.felice.ru',
                'earlier_period':ordered[0],'later_period':ordered[1],
                'earlier_reaches':values[0],'later_reaches':values[1],
                'configured_trigger':None,'campaign_attribution_verified':False},
        after={'counter_id':counter,'goal_id':gid,'test_goal_trigger':True,
               'manual_review_only':True,'configured_trigger':None},
        evidence=refs,expected_kpi='confirmed_direct_contacts',
        pending_checks=['В интерфейсе Метрики открыть указанную цель и сверить её текущий тип и условие.',
                        'Проверить ожидаемое событие и отсутствие ложных срабатываний в изолированном тесте; не отправлять рабочую заявку.',
                        'Не изменять цель или оптимизацию кампании по одному наблюдению; повторно сравнить равные периоды.'],
        draft=draft)


def _direct_ad_text_candidate(result: dict, scope: dict, site: dict,
                              settings: dict, draft=None) -> dict | None:
    """Prepare a new manual text variant for a known group, never edit an ad.

    The native query report has group identity, keyword and query observations,
    not existing ad text or ad ID. One row can ground a variant for review,
    not a diagnosis of the whole group's copy or a predicted result.
    """
    from collections import Counter
    order_intent = re.compile(r'(?iu)(?:кухн(?:я|и|ю)\s+на\s+заказ|заказать\s+кухню|изготовление\s+кухни)')
    uncertain_intent = re.compile(r'(?iu)(?:бесплатн|б/у|своими\s+руками|ремонт|ваканс|б\s+у\b)')
    records = _evidence(result, scope, 'search_query')
    ref_counts = Counter(r['evidence_id'] for r in records)
    candidates = []
    selected = {str(x) for x in (scope.get('objects') or [])}
    for rec in records:
        data = rec['data']
        cid = str(data.get('campaign_external_id') or '')
        gid = str(data.get('adgroup_external_id') or '')
        if (not all(re.fullmatch(r'[1-9][0-9]{0,19}', v) for v in (cid,gid))
                or str(rec.get('object_id')) != cid
                or (selected and cid not in selected)
                or ref_counts[rec['evidence_id']] != 1
                or not _on_requested_days(rec,scope)):
            continue
        saved = settings.get(cid,[])
        if (len(saved)!=1 or str(saved[0].get('object_id'))!=cid
                or saved[0]['data'].get('state')!='ON'
                or not KITCHEN_CAMPAIGN.search(_safe_text(saved[0]['data'].get('campaign_name'),160))
                or not KITCHEN_CAMPAIGN.search(_safe_text(data.get('campaign_name'),160))):
            continue
        query, keyword = data.get('query_text'), data.get('matched_keyword')
        if any(not isinstance(v,str) or not v.strip() or len(v.strip())>160
               or any(ord(c)<32 for c in v) for v in (query,keyword)):
            continue
        query,keyword=query.strip(),keyword.strip()
        if any(not order_intent.search(v) or UNWANTED_FITTINGS.search(v)
               or uncertain_intent.search(v) for v in (query,keyword)):
            continue
        clicks,spend,conversions=(_decimal(data.get(k)) for k in ('clicks','spend','conversions'))
        if (clicks is None or clicks<=0 or clicks!=clicks.to_integral_value()
                or spend is None or spend<=0 or conversions!=Decimal(0)):
            continue
        refs=[site['evidence_id'],saved[0]['evidence_id'],rec['evidence_id']]
        if len(set(refs))!=3:
            continue
        candidates.append((spend,clicks,cid,gid,query,keyword,rec,refs))
    if not candidates:
        return None
    spend,clicks,cid,gid,query,keyword,rec,refs=sorted(
        candidates,key=lambda v:(-v[0],-v[1],v[2],v[3],v[4],v[6]['evidence_id']))[0]
    observed_day=str(rec['data']['metric_date'])[:10]
    return _proposal(scope,code='hub1_direct_ad_text_variant',object_id=cid,
        title=f'Директ, кампания {cid}, группа {gid}: подготовить вариант текста для кухни на заказ',
        rationale=(f'В сохранённой строке {observed_day} группы {gid} запрос «{query}» '
                   f'и ключ «{keyword}» отражают интерес к кухне на заказ: '
                   f'{int(clicks)} кликов, {spend:f} ₽, 0 рекламных конверсий. '
                   'Это не полный итог группы, не подтверждённые обращения и не доказательство плохого текста. '
                   'Текущие объявления не прочитаны; предлагается только новый вариант для ручного сравнения.'),
        before={'adgroup_id':gid,'observed_day':observed_day,'observed_query':query,
                'matched_keyword':keyword,'observed_clicks':int(clicks),
                'observed_spend_rub':format(spend,'f'),'observed_conversions':0,
                'current_ad_id':None,'current_title':None,'current_text':None},
        after={'adgroup_id':gid,'draft_title':'Кухни на заказ — обсудим проект',
               'draft_text':'Расскажите о размерах и пожеланиях. Узнайте условия изготовления кухни.',
               'manual_review_only':True,'new_variant_not_existing_ad':True},
        evidence=refs,expected_kpi='confirmed_direct_contacts',
        pending_checks=['Открыть указанную группу, сверить текущие объявления, посадочную страницу и релевантность текста.',
                        'Проверить требования формата, актуальность обещаний и условия размещения; это не замена существующего объявления.',
                        'Отдельно согласовать точный вариант и оценку; не публиковать и не запускать эксперимент автоматически.'],
        draft=draft)


def _direct_candidate(result: dict, scope: dict, draft=None) -> dict | None:
    records = (result.get('evidence') or {}).get('records') or []
    if not isinstance(records, list):
        return None
    site = _selected_site(records, scope)
    if site is None:
        return None
    settings = _evidence(result, scope, 'campaign_settings_snapshot')
    per_campaign: dict[str, list[dict]] = {}
    for s in settings:
        cid = str(s['data'].get('campaign_external_id') or s.get('object_id') or '')
        per_campaign.setdefault(cid, []).append(s)
    eligible = []
    for rec in _evidence(result, scope, 'search_query'):
        data = rec['data']
        cid = str(data.get('campaign_external_id') or '')
        raw_query = data.get('query_text')
        # Never suggest an exclusion of a silently truncated search phrase.
        if not isinstance(raw_query, str) or len(raw_query.strip()) > 160 or any(ord(c) < 32 for c in raw_query):
            continue
        query = raw_query.strip()
        camp = _safe_text(data.get('campaign_name'), 160)
        if not cid or str(rec.get('object_id') or '') != cid or not query or not KITCHEN_CAMPAIGN.search(camp) or not UNWANTED_FITTINGS.search(query):
            continue
        # A query mentioning kitchens as well as fittings may be a genuine
        # kitchen order (or a fittings-only search). The saved phrase alone
        # does not resolve that intent: do not propose excluding it by default.
        if KITCHEN_CAMPAIGN.search(query):
            continue
        if not _on_requested_days(rec, scope):
            continue
        selected = {str(x) for x in (scope.get('objects') or [])}
        if selected and cid not in selected:
            continue
        settings_rows = per_campaign.get(cid, [])
        if len(settings_rows) != 1:
            # Without a unique saved campaign configuration, there is no real settings diff.
            continue
        saved = settings_rows[0]
        if (str(saved.get('object_id') or '') != cid or
                not KITCHEN_CAMPAIGN.search(_safe_text(saved['data'].get('campaign_name'), 160))):
            continue
        existing = _parse_negatives(saved['data'].get('negative_keywords_json'))
        if existing is None or query.casefold() in {w.casefold() for w in existing}:
            continue
        spend = _decimal(data.get('spend'))
        eligible.append((spend or Decimal(0), cid, query, rec, settings_rows[0], existing))
    if not eligible:
        return (_direct_goal_candidate(result,scope,site,per_campaign,draft) or
                _direct_strategy_candidate(result,scope,site,per_campaign,draft) or
                _direct_budget_candidate(result,scope,site,per_campaign,draft) or
                _direct_geography_candidate(result,scope,site,per_campaign,draft) or
                _direct_ad_text_candidate(result,scope,site,per_campaign,draft))
    # Spend ranks observed queries, but never proves causal loss or conversion quality.
    _, cid, query, rec, setting, current = sorted(eligible, key=lambda x: (-x[0], x[1], x[2]))[0]
    before = {'negative_keywords': current}
    after = {'negative_keywords': current + [query]}
    return _proposal(scope, code='hub1_direct_negative_query_review', object_id=cid,
        title=f'Директ, кампания {cid}: рассмотреть исключение запроса «{query}»',
        rationale='Запрос о фурнитуре сохранён для кампании по кухням и при наличии выбранной '
                  'привязки kitchen.felice.ru. Это кандидат на точное исключение, '
                  'а не доказательство бесполезности всей кампании или гарантированная экономия.',
        before=before, after=after,
        evidence=[rec['evidence_id'], setting['evidence_id'], site['evidence_id']],
        expected_kpi='confirmed_direct_contacts',
        pending_checks=['Проверить смысл полного поискового запроса и правила синтаксиса минус-фраз Директа',
                        'Проверить актуальную конфигурацию кампании и право её изменения',
                        'Отдельно согласовать проект и его предполагаемые расходы/риски'],
        draft=draft)


def enhance_proposals(built: dict, result: dict, draft=None) -> dict:
    """Add at most one grounded object-specific project; retain legacy reporting."""
    if not isinstance(built, dict) or not isinstance(result, dict):
        return built
    scope = _scope(result)
    if (scope.get('domain') not in ('avito', 'direct') or
        not isinstance(scope.get('account_id'), int) or isinstance(scope.get('account_id'), bool) or
        scope.get('account_id', 0) <= 0 or not isinstance(scope.get('account_external_id'), str) or
        not scope['account_external_id'].strip()):
        return built
    candidate = _avito_candidate(result, scope, draft) if scope['domain'] == 'avito' else _direct_candidate(result, scope, draft)
    if not candidate:
        return built
    old = built.get('priorities') or []
    priorities = [candidate] + [dict(p) for p in old if isinstance(p, dict) and p.get('code') != candidate['code']][:2]
    for idx, item in enumerate(priorities, 1):
        item['priority'] = idx
    enriched = dict(built, priorities=priorities, read_only=True, external_writes_performed=False)
    enriched['hub1_grounded_project_count'] = 1
    return enriched