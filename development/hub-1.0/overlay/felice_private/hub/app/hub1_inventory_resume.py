"""Owner-bound analytical continuation via the existing completed HUB job."""
from __future__ import annotations

import json
import re
from copy import deepcopy

from hub1_entity30_reader import RAW_FIELDS

_CONTINUE = re.compile(r'^\s*(?:продолж(?:и|ить|айте|им)(?:\s+(?:полный\s+)?(?:анализ|расч[её]т|чтение)(?:\s+склада)?)?|дочитай(?:те)?\s+движения)[\s.!?]*$',re.I)


def load_owned_resume(runtime, con, text, request, case, actor, scope, validate_execution):
    """Read only a completed same-owner and same-scope analysis.

    Client fields cannot choose the previous job ID or provide its result.
    Missing/legacy checkpoints fall back to a normal fresh read.
    """
    domain=scope.get('domain')
    if not case or request.get('management_operation')=='recheck' or not request.get('management_followup'):
        return None
    if domain=='avito':
        from hub1_avito_reader import is_continue
        if (scope.get('source')!='avito' or scope.get('scope_kind')!='account' or not is_continue(text)
                or request.get('no_state_save') or request.get('save_result') is False
                or (request.get('task_contract') or {}).get('no_internal_save')):
            return None
    elif domain!='inventory' or scope.get('entity30_after_id') or not _CONTINUE.fullmatch(str(text or '')):
        return None
    baseline=case.get('baseline') or {}
    if baseline.get('scope')!=scope:
        return None
    job_id=baseline.get('analysis_job_id')
    if domain=='avito':
        # The case retains its original baseline for comparison. Each successful
        # follow-up may advance the stored latest analysis without replacing
        # that baseline. Use the latest owned job, never a client-provided ID.
        latest=(case.get('outcome') or {}).get('latest_analysis') or {}
        latest_job=latest.get('analysis_job_id')
        if type(latest_job) is int and type(job_id) is int and latest_job>job_id:
            job_id=latest_job
    current=request.get('current_job_id')
    owner=actor.get('user_id')
    if (type(job_id) is not int or type(current) is not int or type(owner) is not int
            or not 0<job_id<current or owner<=0):
        return None
    lookup=runtime.get('one')
    if not callable(lookup):
        return None
    try:
        row=lookup(con,"SELECT payload_json FROM hub_agent_jobs WHERE id=%s AND created_by=%s "
                       "AND job_type='user_request' AND status='done' LIMIT 1",(job_id,owner))
        if not row:
            return None
        payload=json.loads(row['payload_json'])
        prior=payload.get('management_run')
        if (not isinstance(prior,dict) or prior.get('status') not in ('ok','partial')
                or prior.get('validation_errors')!=[]
                or (prior.get('execution') or {}).get('read_policy',{}).get('internal_checkpoint_allowed') is not True
                or validate_execution(prior,scope,owner)):
            return None
        if domain=='avito':
            from hub1_avito_reader import extract_owned
            return extract_owned(prior,scope,job_id,owner)
        return _extract(prior,scope,job_id,owner)
    except (ValueError,TypeError,KeyError,AttributeError,RuntimeError):
        return None


def _extract(prior,scope,job_id,owner):
    execution=prior['execution']
    step_ids={s['id'] for s in execution['steps'] if s.get('capability')=='inventory.movements_saved'
              and s.get('status') in ('ok','partial','empty')}
    if len(step_ids)!=1:
        return None
    records=[r for r in prior['evidence']['records'] if r.get('step_id') in step_ids
             and r.get('source')=='inventory' and r.get('account_id')==scope.get('account_id')
             and r.get('dataset')==scope.get('dataset')
             and (r.get('provenance') or {}).get('table')=='app_entity_30']
    result={}
    catalog={}
    needs_retry=False
    for period in scope['periods']:
        selected=[r for r in records if r.get('period')==period]
        pages=[r['data'] for r in selected if r.get('kind')=='crm_entity30_page']
        rows=[r['data'] for r in selected if r.get('kind')=='crm_entity30_movement']
        if len(pages)!=1:
            continue
        page=pages[0]; paging=page.get('paging') or {}
        if (not isinstance(page.get('warehouse_names'),dict) or not page.get('timezone')
                or paging.get('after_id')!=0 or not rows
                or any(not isinstance(m.get('source_row'),dict) or set(m['source_row'])!=set(RAW_FIELDS) for m in rows)):
            continue
        ids=[m.get('movement_id') for m in rows]
        if (any(type(i) is not int or i<=0 for i in ids) or ids!=sorted(set(ids))
                or paging.get('last_id')!=ids[-1]
                or any(m['source_row']['id']!=m['movement_id'] for m in rows)):
            continue
        incomplete=page.get('status')=='partial' and page.get('has_more') is True and page.get('complete_read') is False and page.get('next_after_id')==ids[-1]
        complete=page.get('status')=='ok' and page.get('has_more') is False and page.get('complete_read') is True
        if not (incomplete or complete):
            continue
        # All movement rows may fit while the remaining session budget is
        # insufficient for product/unit enrichment. Rechecking this complete
        # prefix is cheaper than fetching every movement again.
        missing_enrichment = any(m.get('unit_resolved') is not True for m in rows)
        # A complete movement series may also have exhausted the shared read
        # budget before the independent opening-balance aggregate. Recheck
        # the prefix and read that aggregate again rather than trusting a
        # stale pre-period total. Invalid source data is not a retry signal.
        opening=page.get('opening_balances')
        missing_opening=isinstance(opening,list) and any(
            isinstance(f,dict) and f.get('reason') in ('opening_read_incomplete','opening_read_unavailable')
            for f in opening)
        needs_retry=needs_retry or incomplete or (complete and (missing_enrichment or missing_opening))
        result[(period['from'],period['to'])]={'marker':deepcopy(page),'movements':deepcopy(rows),'job_id':job_id}
    # Catalog checkpoints use the same validated, owner-bound execution and
    # scope as movement checkpoints, including completely empty journals.
    catalog_records=[r for r in prior['evidence']['records'] if r.get('step_id') in step_ids
             and r.get('source')=='inventory' and r.get('account_id')==scope.get('account_id')
             and r.get('dataset')==scope.get('dataset')
             and (r.get('provenance') or {}).get('table')=='app_entity_27'
             and r.get('kind')=='crm_entity27_idle_page']
    for period in scope['periods']:
        pages=[r.get('data') for r in catalog_records if r.get('period')==period]
        if len(pages)!=1 or not isinstance(pages[0],dict):
            continue
        page=pages[0]; rows=page.get('catalog_prefix_rows'); last=page.get('last_catalog_id')
        if (page.get('movement_complete') is not True or not isinstance(rows,list)
                or type(last) is not int or last<0 or page.get('rows_scanned')!=len(rows)):
            continue
        if rows and (not isinstance(rows[-1],dict) or rows[-1].get('id')!=last or last<=0):
            continue
        if not rows and last!=0:
            continue
        # If the budget expired before the first catalog row, a new owned
        # read still needs to prioritize the catalog over optional context.
        incomplete=page.get('catalog_complete') is False and (
            (last>0 and page.get('next_after_id')==last)
            or (last==0 and page.get('next_after_id') is None and page.get('reason') in
                ('catalog_read_budget_exhausted','catalog_read_error','row_budget_exhausted',
                 'query_budget_exhausted','deadline_exhausted','statement_timeout','saved_read_failed')))
        complete=page.get('catalog_complete') is True and page.get('next_after_id') is None
        if not (complete or incomplete):
            continue
        # A partial catalog can be resumed even if all movements were read
        # and enriched, or there were no dated movements at all.
        # A complete catalog can still lack the independent opening aggregate
        # for idle pairs. With an empty dated journal the movement checkpoint
        # above deliberately has no rows, so it cannot carry this retry.
        # Revalidate the catalog prefix, then read the current opening totals;
        # never treat the saved current stock as historical stock.
        movement_pages=[r['data'] for r in records if r.get('period')==period
                        and r.get('kind')=='crm_entity30_page']
        opening=movement_pages[0].get('opening_balances') if len(movement_pages)==1 else None
        missing_opening=complete and bool(rows) and isinstance(opening,list) and any(
            isinstance(f,dict) and f.get('reason') in ('opening_read_incomplete','opening_read_unavailable')
            for f in opening)
        needs_retry=needs_retry or incomplete or missing_opening
        catalog[(period['from'],period['to'])]={'marker':deepcopy(page),'job_id':job_id}
    return {'scope':deepcopy(scope),'owner':owner,'periods':result,'catalog':catalog} if needs_retry and (result or catalog) else None


def attach_to_session(session,scope,actor_id,services):
    """Bind the host-supplied result only after current scope authorization."""
    prior=services.get('hub1_inventory_resume')
    if (isinstance(prior,dict) and prior.get('owner')==actor_id and prior.get('scope')==scope
            and scope.get('domain')=='inventory' and not scope.get('entity30_after_id')):
        session._hub1_inventory_resume=prior['periods']
        session._hub1_catalog_resume=prior.get('catalog') or {}


def preserve_checkpoint_on_failed_resume(prior, result):
    """Do not overwrite a usable owned checkpoint with an unsuccessful retry.

    The current answer still reports current evidence, never the old unverified
    rows. All previously saved periods must have a usable new movement marker
    before the normal case persistence path may refresh the checkpoint.
    A fully read empty period is valid (the underlying rows may have changed).
    """
    if not prior:
        return False
    if 'avito' in prior:
        from hub1_avito_reader import preserve_failed_resume
        return preserve_failed_resume(prior,result)
    records = (result.get('evidence') or {}).get('records') or []
    for bounds in prior['periods']:
        period = {'from': bounds[0], 'to': bounds[1]}
        matching = [r for r in records if r.get('kind') == 'crm_entity30_page'
                    and r.get('period') == period
                    and r.get('source') == 'inventory'
                    and (r.get('provenance') or {}).get('table') == 'app_entity_30']
        if len(matching) != 1:
            return True
        marker = matching[0].get('data') or {}
        if marker.get('status') == 'ok' and marker.get('complete_read') is True:
            continue
        if marker.get('status') != 'partial' or marker.get('has_more') is not True:
            return True
        paging = marker.get('paging') or {}
        if (paging.get('after_id') != 0 or type(paging.get('last_id')) is not int
                or paging['last_id'] <= 0 or paging.get('next_after_id') != paging['last_id']):
            return True
        if not any(r.get('kind') == 'crm_entity30_movement' and r.get('period') == period
                   and r.get('source') == 'inventory'
                   and (r.get('data') or {}).get('movement_id') == paging['last_id']
                   for r in records):
            return True
    for bounds in prior.get('catalog',{}):
        period={'from':bounds[0],'to':bounds[1]}
        matching=[r for r in records if r.get('kind')=='crm_entity27_idle_page'
                  and r.get('period')==period and r.get('source')=='inventory'
                  and (r.get('provenance') or {}).get('table')=='app_entity_27']
        if len(matching)!=1:
            return True
        marker=matching[0].get('data') or {}
        if marker.get('catalog_complete') is True:
            continue
        if (marker.get('catalog_prefix_recheck_failed') or marker.get('movement_complete') is not True
                or type(marker.get('next_after_id')) is not int or marker['next_after_id']<=0
                or not marker.get('catalog_prefix_rows')):
            return True
    return False

# The same completed-question history also retains a forecast as it was
# issued. No new ledger, learning rule, job type, or external write.
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from zoneinfo import ZoneInfo
from hub1_inventory_enhance import _decimal, _native_records, _period_coverage


def _now_utc():
    return datetime.now(timezone.utc)


def _inventory_scope(result):
    scope=(result.get('execution') or {}).get('request_scope') or {}
    if (scope.get('domain')=='inventory' and scope.get('source')=='inventory'
            and not scope.get('entity30_after_id')):
        return scope
    return None


def _selection(scope):
    return {k:v for k,v in scope.items() if k!='periods'}


def _selection_hash(scope):
    return sha256(json.dumps(_selection(scope),sort_keys=True,separators=(',',':'),
                             ensure_ascii=False).encode()).hexdigest()


def _same_selection(a,b):
    # Compare every existing scope field except the selected dates. A change
    # of account, dataset, selected products or warehouses is not comparable.
    return _selection(a)==_selection(b)


def _series(result):
    """Only proven native pairs, with actual warehouse ID and source zone."""
    scope=_inventory_scope(result)
    if not scope:
        return []
    records=(result.get('evidence') or {}).get('records') or []
    rows,pages=_native_records(records,scope)
    coverage=_period_coverage(scope,pages)
    review=result.get('strategy_review') or {}
    signals=review.get('hub1_native_product_warehouse_signals') or []
    idle=(review.get('hub1_native_idle_catalog') or {}).get('rows') or []
    # Index once: reports can contain hundreds of SKUs and thousands of
    # movements. Repeated full scans per product would exhaust analysis time.
    rows_by_pair=defaultdict(list)
    for row,period in rows:
        key=(period['from'],period['to'],str(row.get('product_id')))
        for wid in {str(w) for w in (row.get('native_from_id'),row.get('native_to_id')) if w is not None}:
            rows_by_pair[key+(wid,)].append(row)
    series=[]
    for item in list(signals)+list(idle):
        period=item.get('period')
        matching=[p for p in pages if p.get('period')==period]
        if (len(matching)!=1 or not any(p['period']==period and p['complete_read'] for p in coverage)
                or not item.get('unit')):
            continue
        page=matching[0]
        if not page.get('timezone'):
            continue
        names=page.get('warehouse_names') or {}
        wids=[str(wid) for wid,name in names.items() if name==item.get('warehouse')]
        if len(wids)!=1:
            continue
        wid=wids[0]
        is_idle='dated_movement_count' in item
        if is_idle:
            if (item.get('unit_resolved') is not True or item.get('dated_movement_read_complete') is not True
                    or item.get('dated_movement_count')!=0 or str(item.get('warehouse_id'))!=wid):
                continue
        elif (item.get('read_complete') is not True
                or (item.get('data_quality') or {}).get('valid_for_forecast') is not True):
            continue
        pid=str(item.get('product_id') or '')
        if not pid:
            continue
        pair_rows=rows_by_pair[(period['from'],period['to'],pid,wid)]
        # A conflicting unit may not be folded into a single quantity.
        if any(r.get('unit_resolved') is not True or r.get('unit')!=item['unit']
               or _decimal(r.get('quantity')) is None or not r.get('movement_date')
               for r in pair_rows):
            continue
        if is_idle and pair_rows:
            continue
        series.append({'product_id':pid,'warehouse_id':wid,'warehouse':item['warehouse'],
                       'unit':item['unit'],'period':period,'timezone':page['timezone'],
                       'forecast':item.get('forecast'),'rows':pair_rows})
    return series


def capture_forecast(result, recorded_at):
    """Snapshot a current forecast, not a retroactive historical backtest.

    The first future full day is tomorrow in the CRM source zone. The
    original training period remains explicit, including a possibly still
    open current day. A historical report ending earlier is not re-labelled
    as a newly issued forecast.
    """
    if recorded_at.tzinfo is None:
        return None
    snapshots=[]
    for s in _series(result):
        forecast=s['forecast']
        if not isinstance(forecast,dict):
            continue
        try:
            local_day=recorded_at.astimezone(ZoneInfo(s['timezone'])).date()
            end=date.fromisoformat(s['period']['to'])
        except (ValueError,TypeError,KeyError):
            continue
        if end not in (local_day,local_day-timedelta(days=1)):
            continue
        start=local_day+timedelta(days=1)
        for horizon in (14,30):
            quantity=_decimal(forecast.get(f'expected_{horizon}d'))
            if quantity is None or quantity<0:
                continue
            snapshots.append({k:s[k] for k in ('product_id','warehouse_id','warehouse','unit','timezone')} |
                {'training_period':s['period'],'training_last_day_open':end==local_day,
                 'forecast_period':{'from':start.isoformat(),'to':(start+timedelta(days=horizon-1)).isoformat()},
                 'horizon_days':horizon,'predicted_quantity':str(quantity)})
    if not snapshots:
        return None
    starts={row['forecast_period']['from'] for row in snapshots}
    if len(starts)!=1:
        return None  # one CRM report cannot have ambiguous forecast origin
    return {'recorded_at_utc':recorded_at.astimezone(timezone.utc).isoformat(),
            'selection_sha256':_selection_hash(_inventory_scope(result)),
            'forecast_start':next(iter(starts)),
            'method':'existing_daily_average_next_full_local_day','rows':snapshots}


def compare_forecast(snapshot, result, observed_at):
    """Measure only a fully elapsed window within completely read evidence.

    Zero is allowed when a proven pair has no customer issue in that window,
    not when the pair or its unit is missing. Transfers are never demand.
    """
    if not snapshot or observed_at.tzinfo is None:
        return []
    current=defaultdict(list)
    keys=('product_id','warehouse_id','unit','timezone')
    for s in _series(result):
        current[tuple(s[k] for k in keys)].append(s)
    comparisons=[]
    for row in snapshot['rows']:
        bounds=row['forecast_period']
        try:
            start,end=date.fromisoformat(bounds['from']),date.fromisoformat(bounds['to'])
            local_day=observed_at.astimezone(ZoneInfo(row['timezone'])).date()
        except (ValueError,TypeError,KeyError):
            continue
        if end>=local_day:
            continue
        eligible=[s for s in current[tuple(row[k] for k in keys)]
                  if s['period']['from']<=bounds['from'] and s['period']['to']>=bounds['to']]
        if len(eligible)!=1:
            continue
        series=eligible[0]
        issues=[r for r in series['rows'] if r.get('movement_kind')=='issue_to_customer'
                and r.get('demand_counted') is True
                and str(r.get('native_from_id'))==row['warehouse_id']
                and bounds['from']<=r['movement_date']<=bounds['to']]
        actual=sum((_decimal(r['quantity']) for r in issues),Decimal(0))
        predicted=_decimal(row['predicted_quantity'])
        if predicted is None:
            continue
        error=actual-predicted
        comparisons.append(dict(row,actual_quantity=str(actual),
            signed_error_actual_minus_forecast=str(error),absolute_error=str(abs(error)),
            actual_source_movement_ids=[r['movement_id'] for r in issues],
            actual_covered_period=series['period'],error_cause='not_established',
            method='previously_recorded_forecast_vs_customer_issue',read_only=True))
    return comparisons


def forecast_history(runtime,con,request,actor,result,validate_execution):
    """Use only the authenticated owner's earlier completed question payload.

    Keep the canonical management result unchanged; the existing answer_meta
    and answer_text persist the as-issued forecast and later measurements.
    The bounded history scan is explicit, never an assertion of all history.
    """
    scope=_inventory_scope(result)
    owner=actor.get('user_id')
    jid=request.get('current_job_id')
    if (not scope or type(owner) is not int or owner<=0 or type(jid) is not int or jid<=0
            or result.get('status') not in ('ok','partial') or result.get('validation_errors')!=[]
            or validate_execution(result,scope,owner)):
        return None
    now=_now_utc()
    captured=capture_forecast(result,now)
    out={'forecast':captured,'comparison':None,'history_status':'not_searched',
         'max_prior_forecasts':12,'prior_forecasts_checked':0,'read_only':True}
    lookup=runtime.get('one')
    if not callable(lookup):
        out['history_status']='history_read_unavailable'
        return out
    # Only prior snapshots in the same selection and potentially covered
    # horizon qualify. Unrelated chat/marketing/history questions cannot push
    # a valid forecast out of the scan limit. The stored digest is a SQL
    # prefilter, never a substitute for scope/owner/evidence validation below.
    records=(result.get('evidence') or {}).get('records') or []
    _,pages=_native_records(records,scope)
    windows=[]
    for p in _period_coverage(scope,pages):
        if not p['complete_read']:
            continue
        a=date.fromisoformat(p['period']['from'])
        b=date.fromisoformat(p['period']['to'])-timedelta(days=13)
        if b>=a:
            windows.append((a.isoformat(),b.isoformat()))
    if not windows:
        out['history_status']='no_complete_14_day_fact_window'
        return out
    # CASE guards malformed legacy JSON. REPLACE handles quoted JSON scalars
    # in MariaDB and unquoted text in SQLite fixtures without a new table.
    prefix='$.answer_meta.inventory_forecast_history.forecast.'
    digest_sql=f"""CASE WHEN JSON_VALID(payload_json) THEN REPLACE(JSON_EXTRACT(payload_json,'{prefix}selection_sha256'),'"','') END"""
    start_sql=f"""CASE WHEN JSON_VALID(payload_json) THEN REPLACE(JSON_EXTRACT(payload_json,'{prefix}forecast_start'),'"','') END"""
    range_sql=' OR '.join(f'({start_sql} BETWEEN %s AND %s)' for _ in windows)
    before=jid
    out['history_status']='no_comparable_forecast_in_matching_history'
    for _ in range(out['max_prior_forecasts']):
        try:
            previous=lookup(con,"SELECT id,payload_json FROM hub_agent_jobs WHERE created_by=%s "
                "AND id<%s AND job_type='user_request' AND status='done' "
                f"AND {digest_sql}=%s AND ({range_sql}) ORDER BY id DESC LIMIT 1",
                (owner,before,_selection_hash(scope),*(v for window in windows for v in window)))
        except Exception:
            out['history_status']='history_read_unavailable'
            break
        if not previous:
            break
        prior_id=previous.get('id')
        if type(prior_id) is not int or not 0<prior_id<before:
            out['history_status']='history_read_unavailable'
            break
        before=prior_id
        out['prior_forecasts_checked']+=1
        try:
            payload=json.loads(previous['payload_json'])
            prior=payload.get('management_run') or {}
            prior_scope=_inventory_scope(prior)
            snapshot=(payload.get('answer_meta') or {}).get('inventory_forecast_history',{}).get('forecast')
            if (not prior_scope or not _same_selection(scope,prior_scope) or not snapshot
                    or prior.get('status') not in ('ok','partial') or prior.get('validation_errors')!=[]
                    or validate_execution(prior,prior_scope,owner)):
                continue
            # Recompute the immutable projection from the previous validated
            # evidence, not from arbitrary submitted numbers or a client job ID.
            recorded=datetime.fromisoformat(snapshot['recorded_at_utc'])
            if recorded.tzinfo is None or recorded>=now or capture_forecast(prior,recorded)!=snapshot:
                continue
            rows=compare_forecast(snapshot,result,now)
            if rows:
                out['comparison']={'forecast_job_id':prior_id,'recorded_at_utc':snapshot['recorded_at_utc'],
                                   'actual_job_id':jid,'rows':rows}
                out['history_status']='compared'
                break
        except (ValueError,TypeError,KeyError,AttributeError,RuntimeError):
            continue
    else:
        out['history_status']='matching_history_scan_limit_reached'
    return out


def render_forecast_history(history):
    if not history:
        return ''
    lines=[]
    captured=history.get('forecast')
    if captured:
        periods=sorted({(r['forecast_period']['from'],r['forecast_period']['to']) for r in captured['rows']})
        lines.append('Сохранён прогноз расхода на будущие полные дни: '+', '.join(a+' — '+b for a,b in periods)+'.')
        if any(r['training_last_day_open'] for r in captured['rows']):
            lines.append('Последний день обучения ещё не завершён; это ограничение исходного прогноза сохранено.')
    comparison=history.get('comparison')
    if comparison:
        lines.append(f"Сопоставление с ранее сохранённым прогнозом (вопрос №{comparison['forecast_job_id']}):")
        for r in comparison['rows'][:8]:
            lines.append(f"Товар {r['product_id']}, склад {r['warehouse']}, {r['horizon_days']} дней "
                         f"({r['forecast_period']['from']} — {r['forecast_period']['to']}): "
                         f"прогноз {r['predicted_quantity']}, выдано клиентам {r['actual_quantity']}, "
                         f"отклонение {r['signed_error_actual_minus_forecast']} {r['unit']}.")
        if len(comparison['rows'])>8:
            lines.append(f"Всего сопоставлено рядов: {len(comparison['rows'])}; полный расчёт сохранён в истории вопроса.")
        lines.append('Причина отклонения не установлена; это не автоматическое изменение закупки или правила.')
    elif history['history_status']=='history_read_unavailable':
        lines.append('Историю ранее сохранённых прогнозов прочитать не удалось.')
    elif history['history_status']=='matching_history_scan_limit_reached':
        lines.append('Сопоставление прогнозов ограничено бюджетом проверки подходящей истории; результат не полный.')
    elif history['history_status']=='no_comparable_forecast_in_matching_history':
        lines.append('В подходящей истории пока нет сопоставимого сохранённого прогноза для полного окна факта.')
    return '\n'.join(lines)

