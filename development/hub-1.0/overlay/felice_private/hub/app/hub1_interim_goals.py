"""Read-only operational indicators for Direct / Metrica while CRM forms are not linked.

These are *goal achievements and ad platform conversions*, not confirmed leads.
No database, no network, no execution, and no inferred attribution to a website.
The inputs are the metrics already collected by authorized HUB readers.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

SCHEMA = 'felice.hub.interim_marketing.v1'
FIELDS = {
    'direct.saved.account.conversions': ('yandex_direct', 'ad_platform_conversions', 'Конверсии Директа'),
    'metrica.saved.counter.goal_reaches': ('yandex_metrica', 'metrica_goal_reaches', 'Достижения целей Метрики'),
}


def _int_counter(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = Decimal(str(value))
        if v.is_finite() and v >= 0 and v == v.to_integral_value():
            return int(v)
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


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
    if not 1<=len(wanted)<=2 or None in wanted:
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
        value=_int_counter(item.get('value'))
        if value is None:
            continue
        counter=None
        if spec[0]=='yandex_metrica':
            # Keep each counter separate; there is NO cross-counter deduplication.
            counter=item.get('counter_id') or item.get('object_id')
            if counter is None or not str(counter).strip():
                continue
            allowed=scope.get('counter_ids') or []
            if allowed and str(counter) not in {str(c) for c in allowed}:
                continue
        elif item.get('object_id') not in (None,''):
            # Account-level Direct aggregate only; campaigns could overlap.
            continue
        cov=item.get('coverage') or {}
        if not isinstance(cov,dict):
            continue
        expected=cov.get('expected_days')
        observed=cov.get('observed_days')
        if (not isinstance(expected,int) or isinstance(expected,bool) or expected<=0 or
                not isinstance(observed,int) or isinstance(observed,bool) or not 1<=observed<=expected):
            continue
        key=(spec[1],str(counter or ''),p)
        groups.setdefault(key,[]).append({'value':value,'metric':item,'label':spec[2],
                                           'expected':expected,'observed':observed})
    signals=[]
    for (kind,counter,p),records in sorted(groups.items()):
        # Conflicting or duplicated aggregations have no canonical total.
        if len(records)!=1:
            continue
        item=records[0]
        detail=item['metric']
        partial=(item['observed'] < item['expected'] or detail.get('is_partial_sum') is True or
                 (detail.get('coverage') or {}).get('complete') is not True)
        signals.append({'schema':SCHEMA,'kind':kind,'source':detail['source'],
           'counter_id':counter or None,'period':{'from':p[0],'to':p[1]},
           'observed_count':item['value'],'coverage':{
               'expected_days':item['expected'],'observed_days':item['observed'],
               'partial':partial},'status':'partial_observation' if partial else 'stored_goal_observation',
           'definition_id':detail['definition_id'],'is_confirmed_contacts':False,
           'can_execute':False,'label':item['label']})
    if not signals:
        return built
    display=[]
    for s in signals[:4]:
        name=s['label']
        if s['counter_id']:
            name+=' (счётчик '+str(s['counter_id'])[:30]+')'
        suffix=(f'за {s["coverage"]["observed_days"]}/{s["coverage"]["expected_days"]} дней'
                if s['coverage']['partial'] else 'по сохранённым данным')
        display.append(f'{name}: {s["observed_count"]} ({suffix})')
    enhanced=dict(built)
    enhanced['interim_marketing_signals']=signals[:4]
    enhanced['headline']=str(built.get('headline') or '').rstrip()+' Дополнительные сигналы: '+ '; '.join(display)+'. Это достижения целей/конверсии, не число подтверждённых обращений.'
    enhanced['read_only']=True
    enhanced['external_writes_performed']=False
    return enhanced