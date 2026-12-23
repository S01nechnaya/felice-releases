"""Read-only operational indicators for Direct / Metrica while CRM forms are not linked.

These are *goal achievements and ad platform conversions*, not confirmed leads.
No database, no network, no execution, and no inferred attribution to a website.
The inputs are the metrics already collected by authorized HUB readers.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any

SCHEMA = 'felice.hub.interim_marketing.v1'
FIELDS = {
    'direct.saved.account.conversions': ('yandex_direct', 'ad_platform_conversions', 'Конверсии Директа'),
    'direct.saved.campaign.conversions': ('yandex_direct', 'ad_platform_campaign_conversions', 'Конверсии Директа'),
    'metrica.saved.counter.goal_reaches': ('yandex_metrica', 'metrica_goal_reaches', 'Достижения целей Метрики'),
    'metrica.saved.goal.reaches': ('yandex_metrica', 'metrica_selected_goal_reaches', 'Достижения выбранной цели Метрики'),
}


def _counter_decimal(value: Any, *, integral: bool) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = Decimal(str(value))
        if (v.is_finite() and v >= 0 and isfinite(float(v)) and
                (not integral or v == v.to_integral_value())):
            return v
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        pass
    return None


def _json_number(v: Decimal) -> int | float:
    return int(v) if v == v.to_integral_value() else float(v)


def _signed_number(v: int | float) -> str:
    return ('+' if v >= 0 else '-') + format(abs(Decimal(str(v))), 'f')


def _period(item: Any) -> tuple[str,str] | None:
    if not isinstance(item, dict):
        return None
    a, b = item.get('from'), item.get('to')
    try:
        if (not isinstance(a,str) or not isinstance(b,str) or
                date.fromisoformat(a).isoformat()!=a or date.fromisoformat(b).isoformat()!=b or b<a):
            return None
    except (ValueError,TypeError):
        return None
    return a,b


def _days(p: tuple[str, str]) -> int:
    return (date.fromisoformat(p[1])-date.fromisoformat(p[0])).days+1


def mark_saved_daily_counter(metric: dict, rows: list[dict], period: dict,
                             field: str, prefix: str, cut: bool) -> None:
    """Native daily reader hook: exact saved-row coverage, not import proof.

    The published reader always leaves metric_complete/complete false. A
    unique, valid saved value per calendar day still allows a comparison of
    stored observations. Never promote it to complete import or contacts.
    """
    if (prefix,field) not in {
            ('direct.saved.account','conversions'),
            ('direct.saved.campaign','conversions'),
            ('direct.saved.campaign','spend'),
            ('direct.saved.campaign','impressions'),
            ('direct.saved.campaign','clicks'),
            ('metrica.saved.counter','goal_reaches'),
            ('metrica.saved.goal','reaches')}:
        return
    p=_period(period)
    if p is None:
        return
    expected=[(date.fromisoformat(p[0])+timedelta(days=i)).isoformat() for i in range(_days(p))]
    expected_set=set(expected)
    seen=set()
    values={}
    invalid=False
    for row in rows:
        day=str(row.get('metric_date') or '')
        if day not in expected_set or day in seen:
            invalid=True
            break
        seen.add(day)
        raw=row.get(field)
        if raw is None or raw=='':
            continue
        v=_counter_decimal(raw, integral=field in ('goal_reaches','reaches','impressions','clicks'))
        if v is None:
            invalid=True
            break
        values[day]=v
    if invalid:
        values={}
        metric['limitations']=list(metric.get('limitations') or [])+[
            'Дублирующиеся дни или некорректное значение сохранённого счётчика; сумма не определена.']
    observed=sorted(values)
    coverage=dict(metric.get('coverage') or {})
    coverage.update(expected_days=len(expected),observed_days=len(observed),
                    observed_dates=observed,missing_dates=sorted(expected_set-set(observed)),
                    day_coverage_complete=len(observed)==len(expected),
                    saved_calendar_complete=not cut and not invalid and len(observed)==len(expected))
    # Do not mutate the source rows and do not claim a complete external import.
    metric['coverage']=coverage
    metric['value']=_json_number(sum(values.values(), Decimal(0))) if values else None
    metric['state']='unverified' if values else 'missing'
    metric['is_partial_sum']=bool(cut or invalid or len(observed)!=len(expected))


def fill_direct_account_days(session, scope, rows, cut):
    """Use campaign observations only for days without an explicit account row.

    Aggregate in SQL before applying the existing bounded read, not across a
    truncated page of campaigns. Never store another copy of the totals.
    """
    if cut or scope.get('objects'):
        return rows, cut
    wanted=set()
    for period in scope['periods']:
        p=_period(period)
        if p is None:
            return rows, cut
        wanted.update((date.fromisoformat(p[0])+timedelta(days=i)).isoformat()
                      for i in range(_days(p)))
    missing=sorted(wanted-{str(row.get('metric_date'))[:10] for row in rows})
    if not missing:
        return rows, cut
    # The source columns are numeric in the native Direct schema. Reject a
    # duplicate or unidentified campaign rather than inflating its day.
    identity="COUNT(*)=COUNT(DISTINCT scope_external_id) AND MIN(scope_external_id)<>''"
    fields=('impressions','clicks','spend','conversions')
    measures=','.join(f'CASE WHEN {identity} AND COUNT({f})=COUNT(*) AND MIN({f})>=0 '
                      f'THEN SUM({f}) ELSE NULL END AS {f}' for f in fields)
    saved, bounded=session.query(
        'SELECT metric_date,COUNT(*) AS campaign_rows,'+measures+
        ',CASE WHEN COUNT(source_updated_at)=COUNT(*) THEN MIN(source_updated_at) ELSE NULL END AS source_updated_at'
        ',CASE WHEN COUNT(updated_at)=COUNT(*) THEN MIN(updated_at) ELSE NULL END AS updated_at'
        ' FROM hub_metrics_daily WHERE source_code=%s AND account_external_id=%s AND scope_type=%s'
        ' AND metric_date IN ('+','.join(['%s']*len(missing))+') GROUP BY metric_date ORDER BY metric_date',
        ['yandex_direct',scope['account_external_id'],'campaign']+missing,
        label='direct_account_campaign_days')
    # No account-day replacement even when the explicit measurement is NULL.
    derived=[dict(row,scope_type='account',scope_external_id=scope['account_external_id'],
                  account_external_id=scope['account_external_id'],
                  provenance='hub1_saved_campaign_day_sum') for row in saved]
    return sorted(list(rows)+derived,key=lambda row:str(row.get('metric_date'))), bool(bounded)


def mark_direct_account_aggregate(metrics, rows):
    for metric in metrics:
        p=_period(metric.get('period'))
        if p is None:
            continue
        selected=[r for r in rows if p[0]<=str(r.get('metric_date'))[:10]<=p[1]]
        derived=[str(r['metric_date'])[:10] for r in selected
                 if r.get('provenance')=='hub1_saved_campaign_day_sum']
        if not derived:
            continue
        metric['provenance']=dict(metric.get('provenance') or {},
            kind='saved_table_with_campaign_day_sums', derived_dates=sorted(derived))
        metric['coverage']=dict(metric.get('coverage') or {}, derived_campaign_dates=sorted(derived))
        metric['limitations']=list(metric.get('limitations') or [])+[
            'В дни без строки аккаунта — сумма сохранённых кампаний; полнота списка кампаний и импорта не доказана.']
        metric['is_partial_sum']=bool(metric.get('is_partial_sum') or
            metric['coverage'].get('observed_days')!=metric['coverage'].get('expected_days'))


def _comparisons(signals: list[dict], wanted: list[tuple[str,str]]) -> list[dict]:
    """Compare equal, disjoint windows with complete metric or saved-day coverage.

    The latter is explicitly a comparison of stored observations, not proof
    that the external import was complete. No contacts or causal attribution.
    Different counters or definitions are never combined.
    """
    if len(wanted)!=2:
        return []
    first,second=sorted(wanted)
    if first[1]>=second[0] or _days(first)!=_days(second):
        return []
    pairs={}
    for s in signals:
        if s['coverage']['partial'] and not s['coverage']['saved_calendar_complete']:
            continue
        p=_period(s['period'])
        pairs.setdefault((s['kind'],s['counter_id'],s.get('goal_id'),s.get('campaign_id')),{})[p]=s
    result=[]
    for group in pairs.values():
        if first not in group or second not in group:
            continue
        a,b=group[first],group[second]
        result.append({'schema':SCHEMA,'kind':a['kind'],'source':a['source'],
                       'definition_id':a['definition_id'],'counter_id':a['counter_id'],
                       'goal_id':a.get('goal_id'),'campaign_id':a.get('campaign_id'),
                       'label':a['label'],'before_period':a['period'],'after_period':b['period'],
                       'before_count':a['observed_count'],'after_count':b['observed_count'],
                       'delta':_json_number(Decimal(str(b['observed_count']))-Decimal(str(a['observed_count']))),
                       'days_per_period':_days(first),'is_confirmed_contacts':False,
                       'coverage_kind':('saved_calendar_only' if a['coverage']['partial'] or b['coverage']['partial']
                                        else 'complete_metric'),
                       'causality_established':False,'can_execute':False})
    return result


def append_interim_goals(built: dict, result: dict) -> dict:
    """Show exact stored signals, never combine them or use them as a lead KPI.

    This is deliberately separate from confirmed_contacts and its headline.
    A goal may have been completed several times by one person or may be
    unconnected to the desired site, so the value is merely an observed counter.
    """
    if not isinstance(built,dict) or not isinstance(result,dict):
        return built
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if (scope.get('domain')!='direct' or scope.get('source')!='yandex_direct' or
            not isinstance(scope.get('account_id'),int) or isinstance(scope.get('account_id'),bool) or
            scope['account_id']<=0 or not isinstance(scope.get('account_external_id'),str) or
            not scope['account_external_id'].strip()):
        return built
    periods=scope.get('periods') or []
    wanted=[_period(p) for p in periods]
    if not 1<=len(wanted)<=2 or None in wanted or len(set(wanted))!=len(wanted):
        return built
    evidence=(result.get('evidence') or {}).get('metrics') or []
    if not isinstance(evidence,list):
        return built
    groups:dict[tuple, list[dict]]={}
    for item in evidence:
        if not isinstance(item,dict):
            continue
        spec=FIELDS.get(item.get('definition_id'))
        if spec is None or item.get('source')!=spec[0]:
            continue
        if (item.get('account_id')!=scope['account_id'] or
            item.get('account_external_id')!=scope['account_external_id'] or
            item.get('state') not in ('unverified','confirmed','verified')):
            continue
        p=_period(item.get('period'))
        if p not in wanted:
            continue
        value=_counter_decimal(item.get('value'), integral=spec[0]=='yandex_metrica')
        if value is None:
            continue
        value=_json_number(value)
        counter=goal=campaign=None
        if spec[0]=='yandex_metrica':
            # Keep each counter separate; there is NO cross-counter deduplication.
            counter=item.get('counter_id') or item.get('object_id')
            if counter is None or isinstance(counter,bool) or not str(counter).strip():
                continue
            if (item.get('counter_id') not in (None,'') and item.get('object_id') not in (None,'')
                    and str(item['counter_id'])!=str(item['object_id'])):
                continue
            allowed=scope.get('counter_ids') or []
            if allowed and str(counter) not in {str(c) for c in allowed}:
                continue
            selected_goals={str(g) for g in (scope.get('goal_ids') or [])}
            if spec[1]=='metrica_selected_goal_reaches':
                raw_goal=item.get('goal_id')
                if (raw_goal is None or isinstance(raw_goal,bool) or not str(raw_goal).strip()
                        or str(raw_goal) not in selected_goals):
                    continue
                goal=str(raw_goal)
            elif selected_goals or item.get('goal_id') not in (None,''):
                # The counter total is not the selected goal's measurement.
                continue
        elif spec[1]=='ad_platform_campaign_conversions':
            raw_campaign=item.get('object_id')
            selected_campaigns={str(c) for c in (scope.get('objects') or [])}
            if (raw_campaign is None or isinstance(raw_campaign,bool) or not str(raw_campaign).strip()
                    or str(raw_campaign) not in selected_campaigns):
                continue
            campaign=str(raw_campaign)
        elif item.get('object_id') not in (None,'') or scope.get('objects'):
            # Account aggregates must not masquerade as selected campaigns.
            continue
        cov=item.get('coverage') or {}
        if not isinstance(cov,dict):
            continue
        expected=cov.get('expected_days')
        observed=cov.get('observed_days')
        if (not isinstance(expected,int) or isinstance(expected,bool) or expected!=_days(p) or
                not isinstance(observed,int) or isinstance(observed,bool) or not 1<=observed<=expected):
            continue
        key=(spec[1],str(counter or ''),str(goal or ''),str(campaign or ''),p)
        groups.setdefault(key,[]).append({'value':value,'metric':item,'label':spec[2],
                                           'expected':expected,'observed':observed})
    signals=[]
    for (kind,counter,goal,campaign,p),records in sorted(groups.items()):
        # Conflicting or duplicated aggregations have no canonical total.
        if len(records)!=1:
            continue
        item=records[0]
        detail=item['metric']
        cov=detail.get('coverage') or {}
        cut=detail.get('is_partial_sum') is True or cov.get('truncated') is True
        partial=(item['observed'] < item['expected'] or cut or cov.get('complete') is not True)
        expected_dates=[(date.fromisoformat(p[0])+timedelta(days=i)).isoformat() for i in range(_days(p))]
        calendar_complete=(not cut and item['observed']==item['expected'] and
                           cov.get('saved_calendar_complete') is True and
                           cov.get('observed_dates')==expected_dates and cov.get('missing_dates')==[])
        signals.append({'schema':SCHEMA,'kind':kind,'source':detail['source'],
           'counter_id':counter or None,'goal_id':goal or None,'campaign_id':campaign or None,
           'period':{'from':p[0],'to':p[1]},
           'observed_count':item['value'],'coverage':{
               'expected_days':item['expected'],'observed_days':item['observed'],
               'partial':partial,'saved_calendar_complete':calendar_complete,
               'derived_campaign_dates':cov.get('derived_campaign_dates') or []},
           'status':'partial_observation' if partial else 'stored_goal_observation',
           'definition_id':detail['definition_id'],'is_confirmed_contacts':False,
           'can_execute':False,'label':item['label']})
    if not signals:
        return built
    def signal_label(s):
        name=s['label']
        if s['counter_id']:
            name+=' (счётчик '+str(s['counter_id'])[:30]+')'
        if s.get('goal_id'):
            name+=' (цель '+str(s['goal_id'])[:30]+')'
        if s.get('campaign_id'):
            name+=' (кампания '+str(s['campaign_id'])[:30]+')'
        return name
    display=[]
    for s in signals:
        name=signal_label(s)
        suffix=(f'за {s["coverage"]["observed_days"]}/{s["coverage"]["expected_days"]} дней'
                if s['coverage']['partial'] else 'по сохранённым данным')
        if s['coverage']['partial'] and s['coverage']['saved_calendar_complete']:
            suffix+='; полнота импорта не доказана'
        if s['coverage'].get('derived_campaign_dates'):
            suffix+='; сумма сохранённых кампаний в дни без строки аккаунта'
        p=s['period']
        display.append(f'{name}: {s["observed_count"]} ({p["from"]}—{p["to"]}, {suffix})')
    enhanced=dict(built)
    enhanced['interim_marketing_signals']=signals
    enhanced['headline']=str(built.get('headline') or '').rstrip()+' Дополнительные сигналы: '+ '; '.join(display)+'. Это достижения целей/конверсии, не число подтверждённых обращений.'
    comparisons=_comparisons(signals,wanted)
    if comparisons:
        changes=[]
        for comparison in comparisons:
            name=signal_label(comparison)
            changes.append(f'{name}: {comparison["before_count"]} → {comparison["after_count"]} '
                           f'({_signed_number(comparison["delta"])})')
        enhanced['interim_marketing_comparisons']=comparisons
        enhanced['headline']+=' Сравнение сохранённых значений за равные непересекающиеся периоды: '+ '; '.join(changes)+'.'
        if any(c['coverage_kind']=='saved_calendar_only' for c in comparisons):
            enhanced['headline']+=' Все календарные дни соответствующего сравнения сохранены, но полнота импорта не подтверждена.'
        enhanced['headline']+=' Изменение показателя не доказывает причину или рост обращений.'
    enhanced['read_only']=True
    enhanced['external_writes_performed']=False
    return enhanced