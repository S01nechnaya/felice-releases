#!/usr/bin/env python3
"""Rebuild an isolated code-only 0.9.84 candidate from published GitHub artifacts.

Uses the full 0.9.81 source ZIP and exact 0.9.82 ... 0.9.84 patch chain.
Rejects broken SHA256/before-SHA256 dependency. No production server/API/DB.
This produces an internal CI source tree, NEVER an installable release.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[3]
RELEASES = ROOT / 'releases'
DEV = ROOT / 'development' / 'hub-1.0'
SOURCE_ZIP = ROOT / 'development' / 'hub-management-0.9.81-source.zip'
CHAIN = ('0_9_82', '0_9_82_1', '0_9_82_2', '0_9_83', '0_9_83_1', '0_9_84')
HOOK = 'import agent_management_readers as readers\n'
INJECTION = ('import agent_management_readers as readers\n'
             'import hub1_direct_reader as _hub1_direct_reader\n'
             '_hub1_direct_reader.attach(readers)\n'
             'import hub1_inventory_reader as _hub1_inventory_reader\n'
             '_hub1_inventory_reader.attach(readers)\n'
             'import hub1_approved_experience as _hub1_approved_experience\n')


def _hash(contents: bytes) -> str:
    return hashlib.sha256(contents).hexdigest()


def _safe_name(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or '\\' in name:
        raise RuntimeError('Unsafe archive member')
    return p


def _load_base(target: Path) -> int:
    copied=0
    with zipfile.ZipFile(SOURCE_ZIP) as archive:
        for entry in archive.infolist():
            parts = _safe_name(entry.filename).parts
            if entry.is_dir():
                continue
            if ((entry.external_attr >> 16) & 0o170000) == 0o120000:
                raise RuntimeError('Symlink forbidden in public source ZIP')
            start=next((i for i,p in enumerate(parts) if p in ('felice_hub','felice_private')),None)
            if start is None:
                continue
            relative = Path(*parts[start:])
            if not (relative.as_posix().startswith('felice_private/hub/') or
                    relative.as_posix() == 'felice_private/module_manifest.json' or
                    relative.as_posix().startswith('felice_hub/')):
                continue
            contents=archive.read(entry)
            if len(contents)>8_000_000:
                raise RuntimeError('Oversized code archive member')
            out=target/relative
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(contents)
            copied+=1
    if copied<20 or not (target/'felice_private/hub/app/hub72_insights.py').is_file():
        raise RuntimeError('The 0.9.81 source ZIP lacks required HUB files')
    return copied


def _apply_release(target: Path, version: str, expected_base: str) -> int:
    report=json.loads((RELEASES/f'FELICE_HUB_v{version}_PACKAGE_CHECK.json').read_text(encoding='utf-8'))
    if report['release'].replace('.','_')!=version or report['base_release']!=expected_base:
        raise RuntimeError('Published update chain discontinuity')
    pkg=RELEASES/report['archive']
    if _hash(pkg.read_bytes())!=report['sha256']:
        raise RuntimeError('Archive differs from published check: '+version)
    with tarfile.open(pkg,'r:gz') as archive:
        ms=archive.getmembers()
        for item in ms:
            if item.issym() or item.islnk() or item.name.startswith('/') or '..' in _safe_name(item.name).parts:
                raise RuntimeError('Unsafe published archive')
        for path,metadata in report['changed_files'].items():
            _safe_name(path)
            found=[m for m in ms if m.isfile() and (m.name.lstrip('./')==path or m.name.endswith('/'+path))]
            if len(found)!=1:
                raise RuntimeError('Expected exactly one code path in '+version+': '+path)
            file=archive.extractfile(found[0]);assert file is not None
            contents=file.read()
            if len(contents)!=metadata['size'] or _hash(contents)!=metadata['sha256']:
                raise RuntimeError('Published source content differs: '+path)
            out=target/path
            before=metadata.get('before_sha256')
            if before is not None:
                if not out.is_file() or _hash(out.read_bytes())!=before:
                    raise RuntimeError(f'Update base collision at {version}: {path}')
            elif out.exists():
                raise RuntimeError(f'Update creates an existing file at {version}: {path}')
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(contents)
    return len(report['changed_files'])



def _patch_avito_saved_pages(app: Path) -> None:
    """Keep the original reader calculations/proofs; replace only bounded SELECTs."""
    reader = app / 'agent_management_readers.py'
    code = reader.read_text(encoding='utf-8')
    anchor = 'import agent_capabilities\n'
    if code.count(anchor) != 1 or '_hub1_read_avito_pages' in code:
        raise RuntimeError('Published Avito reader import changed')
    code = code.replace(anchor, anchor +
        'from hub1_avito_reader import read_pages as _hub1_read_avito_pages, checkpoint_records as _hub1_avito_checkpoint_records\n', 1)
    for function, label, keys in (
            ('avito_items', 'avito_items', ('item_id',)),
            ('avito_account_metrics_saved', 'avito_account_metrics_saved', ('metric_date', 'metric_code')),
            ('avito_item_metrics', 'avito_item_metrics', ('item_id', 'metric_date', 'metric_code'))):
        start = code.index('\ndef ' + function + '(')
        end = code.index('\ndef ', start + 1)
        body = code[start:end]
        old = "label='" + label + "')"
        if body.count('session.query(') != 1 or body.count(old) != 1:
            raise RuntimeError('Published Avito SELECT changed: ' + function)
        body = body.replace('session.query(', '_hub1_read_avito_pages(session, ', 1)
        body = body.replace(old, "label='" + label + "', keys=" + repr(keys) + ")", 1)
        body = body.replace('def ' + function + '(', 'def _hub1_native_' + function + '(', 1)
        wrapper = ('\n\ndef ' + function + '(session, scope):\n'
                   '    outcome = _hub1_native_' + function + '(session, scope)\n'
                   '    return _hub1_avito_checkpoint_records(outcome, session, scope, ' + repr(label) + ')\n')
        code = code[:start] + body + wrapper + code[end:]
    reader.write_text(code, encoding='utf-8')


def _patch_saved_marketing_calendar(app: Path) -> None:
    """Distinguish exact saved daily rows from complete external import."""
    reader = app / 'agent_management_readers.py'
    code = reader.read_text(encoding='utf-8')
    anchor = 'import agent_capabilities\n'
    if code.count(anchor) != 1 or '_hub1_mark_saved_daily_counter' in code:
        raise RuntimeError('Published daily reader import changed')
    code = code.replace(anchor, anchor +
        'from hub1_interim_goals import mark_saved_daily_counter as _hub1_mark_saved_daily_counter, fill_direct_account_days as _hub1_fill_direct_account_days, mark_direct_account_aggregate as _hub1_mark_direct_account_aggregate\n', 1)
    start = code.index('\ndef _daily_metrics(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    tail = '    return metrics\n'
    if body.count(tail) != 1:
        raise RuntimeError('Published daily reader return changed')
    body = body.replace(tail,
        '                _hub1_mark_saved_daily_counter(metrics[-1], selected, period, field, prefix, cut)\n'
        + tail, 1)
    code = code[:start] + body + code[end:]
    start = code.index('\ndef direct_metrics(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    anchor = '    metrics = _daily_metrics(rows, scope,'
    tail = '    return result(rows, metrics=metrics, truncated=cut,'
    if body.count(anchor)!=1 or body.count(tail)!=1:
        raise RuntimeError('Published Direct daily reader changed')
    body = body.replace(anchor,
        "    if not scope['objects']:\n        rows, cut = _hub1_fill_direct_account_days(session, scope, rows, cut)\n"+anchor, 1)
    body = body.replace(tail,
        "    if not scope['objects']:\n        _hub1_mark_direct_account_aggregate(metrics, rows)\n"+tail, 1)
    code = code[:start] + body + code[end:]
    # Reuse the native account-scoped campaign reader. Expose only the
    # sanitized budget observation, not the raw settings JSON.
    start = code.index('\ndef direct_campaigns(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    old = "SELECT external_id,name,status,enabled,updated_at FROM hub_campaigns"
    tail = "    return result(rows, records="
    if body.count(old)!=1 or body.count(tail)!=1:
        raise RuntimeError('Published Direct campaign snapshot changed')
    body = body.replace(old, "SELECT external_id,name,status,enabled,updated_at,settings_json FROM hub_campaigns", 1)
    body = body.replace(tail,
        "    from hub1_yandex_import import project_campaign_budget\n"
        "    rows = [project_campaign_budget(r) for r in rows]\n" + tail, 1)
    code = code[:start] + body + code[end:]
    # The existing query collector already persists group ID/name. Expose
    # those exact fields through the same bounded, account-scoped reader.
    start = code.index('\ndef direct_queries(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    old = "SELECT metric_date,row_hash,campaign_external_id,campaign_name,query_text,"
    if body.count(old)!=1:
        raise RuntimeError('Published Direct query group projection changed')
    body = body.replace(old, "SELECT metric_date,row_hash,campaign_external_id,campaign_name,adgroup_external_id,adgroup_name,query_text,", 1)
    code = code[:start] + body + code[end:]
    # A saved observation can enclose an entire selected window without
    # either endpoint falling inside it. Select intervals by overlap, not
    # endpoint membership. Source start dates remain separate evidence.
    start = code.index('\ndef direct_history(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    old = "    a, aa = _period_where('first_seen_at', scope['periods'], True)\n    b, ba = _period_where('last_seen_at', scope['periods'], True)\n"
    new = ("    a = '(' + ' OR '.join('(first_seen_at<%s AND last_seen_at>=%s)' for p in scope['periods']) + ')'\n"
           "    aa = [v for p in scope['periods'] for v in ((date.fromisoformat(p['to'])+timedelta(days=1)).isoformat(),p['from'])]\n")
    if body.count(old)!=1 or body.count("a + ' OR ' + b + ' OR ' + c")!=1 or body.count("aa + ba + ca")!=1:
        raise RuntimeError('Published Direct history interval changed')
    body = body.replace(old,new,1).replace("a + ' OR ' + b + ' OR ' + c","a + ' OR ' + c",1).replace("aa + ba + ca","aa + ca",1)
    marker = 'causal_claim_verified=False)'
    if body.count(marker)!=1:
        raise RuntimeError('Published Direct history event changed')
    body = body.replace(marker,'causal_claim_verified=False, history_selection_truncated=bool(cut))',1)
    body = body.replace("Наблюдения, полностью охватывающие запрошенный период, могут не попадать в выборку границ; полный журнал изменений не подтверждён.", "Интервалы наблюдений пересекаются с выбранными датами; непрерывность режима и полный журнал изменений не подтверждены.")
    reader.write_text(code[:start] + body + code[end:], encoding='utf-8')


def _patch_saved_trainer_schema(app: Path) -> None:
    """Keep the original Trainer oracle; align its empty saved tables to native reads."""
    fixture = app / 'trainer_scenarios.py'
    code = fixture.read_text(encoding='utf-8')
    columns = (
        ('CREATE TABLE hub_campaigns(account_id INTEGER,source_code TEXT,external_id TEXT,name TEXT,status TEXT,enabled INTEGER,updated_at TEXT);',
         'CREATE TABLE hub_campaigns(account_id INTEGER,source_code TEXT,external_id TEXT,name TEXT,status TEXT,enabled INTEGER,updated_at TEXT,settings_json TEXT);'),
        ('CREATE TABLE hub_yandex_search_query_daily(account_id INTEGER,metric_date TEXT,row_hash TEXT,campaign_external_id TEXT,campaign_name TEXT,',
         'CREATE TABLE hub_yandex_search_query_daily(account_id INTEGER,metric_date TEXT,row_hash TEXT,campaign_external_id TEXT,campaign_name TEXT,adgroup_external_id TEXT,adgroup_name TEXT,'),
    )
    for old, new in columns:
        if code.count(old) != 1:
            raise RuntimeError('Published Trainer fixture schema changed')
        code = code.replace(old, new, 1)
    fixture.write_text(code, encoding='utf-8')


def _patch_yandex_import(code: str) -> str:
    """Keep the original collectors, credentials, SQL and connection lifecycle."""
    anchor = "\ndef sync_yandex_direct_live("
    if code.count(anchor) != 1 or 'import hub1_yandex_import' in code:
        raise RuntimeError('Published Yandex collector changed')
    code = code.replace(anchor, '\nimport hub1_yandex_import as _hub1_yandex_import\n' + anchor, 1)

    def replace_once(body, old, new):
        if body.count(old) != 1:
            raise RuntimeError('Published Yandex collector anchor changed: ' + old[:100])
        return body.replace(old, new, 1)

    start = code.index('\ndef upsert_metric(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    # The strict collector already has exact ints/Decimals. Other historic
    # callers of the shared helper retain their published conversion contract.
    body = replace_once(body, 'i(impressions),i(views),i(clicks)',
        "int(impressions) if provenance=='yandex_direct_live_api_v0922' else i(impressions),i(views),int(clicks) if provenance=='yandex_direct_live_api_v0922' else i(clicks)")
    body = replace_once(body, 'n(conversions),n(orders),round(n(spend),2)',
        "conversions if provenance=='yandex_direct_live_api_v0922' else n(conversions),n(orders),spend if provenance=='yandex_direct_live_api_v0922' else round(n(spend),2)")
    code = code[:start] + body + code[end:]

    start = code.index('\ndef _direct_campaigns(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    fields = "'Id','Name','State','Status','Type','NegativeKeywords','StartDate'"
    if body.count(fields)!=2:
        raise RuntimeError('Published campaign request fields changed')
    body = body.replace(fields, fields + ",'Currency'")
    code = code[:start] + body + code[end:]

    # Use the same native Reports transport/policy and request parameters.
    # Geography is a separate segmentation, never a search-query report.
    start = code.index('\ndef _direct_report_tsv(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    body = replace_once(body, 'def _direct_report_tsv(token,client_login,date_from,date_to):',
                        'def _direct_report_tsv(token,client_login,date_from,date_to,*,geography=False):')
    body = replace_once(body, "    data=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf-8')",
        "    if geography:\n"
        "        body['params']['FieldNames'] += ['LocationOfPresenceId','LocationOfPresenceName']\n"
        "        body['params']['OrderBy'].append({'Field':'LocationOfPresenceId'})\n"
        "    data=json.dumps(body,ensure_ascii=False,separators=(',',':')).encode('utf-8')")
    code = code[:start] + body + code[end:]

    start = code.index('\ndef sync_yandex_direct_live(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    body = replace_once(body, "'negative_keywords':neg,'live_api':True}",
        "'negative_keywords':neg,'live_api':True,'direct_budget_snapshot':_hub1_yandex_import.campaign_budget_snapshot(x),'direct_geography_snapshot':None}")
    body = replace_once(body,
        'rows=_parse_tsv(_direct_report_tsv(token,login,date_from.isoformat(),date_to.isoformat()));count=0',
        'rows=_hub1_yandex_import.direct_rows(_direct_report_tsv(token,login,date_from.isoformat(),date_to.isoformat()),date_from,date_to);count=0')
    body = replace_once(body, "cv=0 if str(r.get('Conversions') or '') in ('','--') else n(r.get('Conversions'))",
                        "cv=r['Conversions']")
    body = replace_once(body,
        'for qr in _parse_tsv(_direct_search_query_report_tsv(token,login,date_from.isoformat(),date_to.isoformat())):',
        'for qr in _hub1_yandex_import.direct_rows(_direct_search_query_report_tsv(token,login,date_from.isoformat(),date_to.isoformat()),date_from,date_to,search=True):')
    body = replace_once(body, "cv=0 if str(qr.get('Conversions') or '') in ('','--') else n(qr.get('Conversions'))",
                        "cv=qr['Conversions']")
    body = replace_once(body, "i(qr.get('Impressions')),i(qr.get('Clicks')),n(qr.get('Cost')),cv",
                        "qr['Impressions'],qr['Clicks'],qr['Cost'],cv")
    # Clear previous geometry on every native campaign upsert; then publish
    # only a separately validated exact-window observation. Do not insert
    # regional rows into hub_metrics_daily or alter its campaign totals.
    body = replace_once(body, "    granular={'keywords':0,'query_rows':0,'warnings':[]}",
                        "    granular={'keywords':0,'query_rows':0,'geography_campaigns':0,'warnings':[]}")
    body = replace_once(body, "    if (date_to-date_from).days<=90:\n        try:",
        "    if (date_to-date_from).days<=90:\n"
        "        try:\n"
        "            geo=_hub1_yandex_import.geography_snapshots(_direct_report_tsv(token,login,date_from.isoformat(),date_to.isoformat(),geography=True),rows,date_from,date_to)\n"
        "            for cid in sorted(set(campaign_ids).intersection(geo)):\n"
        "                exec1(con,\"UPDATE hub_campaigns SET settings_json=JSON_SET(settings_json,'$.direct_geography_snapshot',JSON_EXTRACT(%s,'$')) WHERE source_code='yandex_direct' AND account_id=%s AND external_id=%s\",(json.dumps(geo[cid],ensure_ascii=False,separators=(',',':')),int(account_id),cid))\n"
        "                granular['geography_campaigns']+=1\n"
        "        except Exception as exc:granular['warnings'].append('geography: '+str(exc)[:500])\n"
        "        try:")
    # Granular failures must not erase a valid daily import or masquerade as
    # successfully refreshed search-query statistics in the connection detail.
    body = replace_once(body, "_set_yandex_connection(con,account_id,'yandex_direct_live_api','live',None);",
        "_set_yandex_connection(con,account_id,'yandex_direct_live_api','live',('; '.join(granular['warnings'])[:1800] or None));")
    code = code[:start] + body + code[end:]

    start = code.index('\ndef sync_yandex_metrica_live(')
    end = code.index('\ndef ', start + 1)
    body = code[start:end]
    body = replace_once(body, "goals=[g for g in (goals_x.get('goals') or []) if isinstance(g,dict)]",
                        "goals=_hub1_yandex_import.metrica_goals(goals_x)")
    a = body.index("    base=report(['ym:s:visits'")
    b = body.index('    for d,m in by.items():', a)
    original = body[a:b]
    if original.count('INSERT INTO hub_yandex_metrica_goal_daily') != 1 or original.count('goal_reaches') < 2:
        raise RuntimeError('Published Metrica daily report loop changed')
    # Preserve the native insert statement; only its fully validated inputs change.
    sql_start = original.index('                exec1(con,')
    insert = original[sql_start:]
    insert = '\n'.join(line[8:] for line in insert.splitlines()) + '\n'
    replacement = (
        "    by,goal_rows=_hub1_yandex_import.metrica_daily(report,goals,date_from,date_to)\n"
        "    for d,gid,reaches in goal_rows:\n" + insert)
    body = body[:a] + replacement + body[b:]
    return code[:start] + body + code[end:]



def _patch_learning_version_contract(target: Path) -> None:
    """Bind the existing rule lifecycle to the staged code, not just .84 files."""
    app = target / 'felice_private/hub/app'
    original = ('unified_agent.py', 'trainer_cases_v1.json', 'trainer_foundation.py',
                'trainer_scenarios.py', 'agent_contracts.py', 'agent_learning.py',
                'learning_candidate_runner.py', 'agent_capabilities.py', 'agent_tool_adapters.py',
                'trainer_tool_cases.py', 'agent_execution_policy.py', 'agent_management.py',
                'agent_management_readers.py', 'agent_management_host.py', 'agent_management_cases.py',
                'agent_management_digest.py')
    extra = ('agent_evidence.py', 'agent_hub1_strategy.py', 'hub1_direct_reader.py',
             'hub1_inventory_reader.py', 'hub1_entity30_reader.py', 'hub1_strategy_enhance.py',
             'hub1_interim_goals.py', 'hub1_inventory_enhance.py', 'hub1_proposals.py',
             'hub1_stock_context.py', 'hub1_direct_live_reader.py', 'hub1_direct_read_job.py',
             'hub1_direct_execute_job.py', 'hub1_approved_experience.py', 'hub1_direct_effect_job.py',
             'hub1_inventory_resume.py', 'hub1_avito_reader.py', 'hub1_yandex_import.py',
             'hub1_management_view.py')
    components = original + extra

    def replace_once(code, old, new):
        if code.count(old) != 1:
            raise RuntimeError('Published learning contract changed: ' + old[:100])
        return code.replace(old, new, 1)

    runner = app / 'learning_candidate_runner.py'
    code = runner.read_text(encoding='utf-8')
    anchor = "    names = ('unified_agent.py', 'trainer_cases_v1.json', 'trainer_foundation.py',\n"
    if code.count(anchor) != 2:
        raise RuntimeError('Published learning fingerprint functions changed')
    # Both fresh and cached fingerprints must cover the identical code.
    for _ in range(2):
        start = code.index(anchor)
        end = code.index("'agent_management_digest.py')", start) + len("'agent_management_digest.py')")
        code = code[:start] + '    names = ' + repr(components) + code[end:]
    runner.write_text(code, encoding='utf-8')

    review = target / 'felice_hub/classes/hub_v0968/learning_review.php'
    code = review.read_text(encoding='utf-8')
    old = "private const COMPONENTS=[" + ','.join(repr(x) for x in original[:10]) + "];"
    new = "private const COMPONENTS=[" + ','.join(repr(x) for x in components) + "];"
    code = replace_once(code, old, new)
    anchor = '    public function dashboard():array'
    helper = """    /** Projection only: history is retained; an obsolete proof is not an active rule. */
    private function currentValidation(stdClass $rule,bool $active):bool
    {
        $gov=self::object($rule->governance??null);$validation=self::object($gov->validation??null);
        $scope=self::object($rule->scope??null);$sha=self::ruleDigest($rule);
        if((int)($rule->learning_schema_version??0)<1||(int)($scope->user_id??0)!==$this->uid
            ||($gov->content_sha256??'')!==$sha||($validation->status??'')!=='passed'
            ||($validation->rule_sha256??'')!==$sha||!is_array($validation->case_ids??null)||!$validation->case_ids
            ||($gov->test_request->requested_by??0)!==$this->uid)return false;
        $proof=self::object($validation->runtime_fingerprints??null);
        foreach(self::COMPONENTS as $name){
            $path=$this->app.'/'.$name;
            if(!is_file($path)||!is_string($proof->{$name}??null)||!hash_equals(hash_file('sha256',$path),$proof->{$name}))return false;
        }
        if(($validation->suite_sha256??'')!==$proof->{'trainer_cases_v1.json'}
            ||($validation->worker_sha256??'')!==$proof->{'unified_agent.py'})return false;
        if($active){
            $approval=self::object($gov->approval??null);
            if(($approval->rule_sha256??'')!==$sha||(int)($approval->approved_by??0)!==$this->uid
                ||!is_string($approval->approved_at??null)||strtotime($approval->approved_at)===false)return false;
        }
        return true;
    }
"""
    code = replace_once(code, anchor, helper + anchor)
    old = "$row['review_state']=$gov['state']??(($row['status']==='active')?'legacy_review':$row['status']);unset($row['rule_json']);$out[]=$row;}"
    new = """$row['review_state']=$gov['state']??(($row['status']==='active')?'legacy_review':$row['status']);
            $row['review_version']='';
            try{$decoded=self::decodeRule($row);
                if((int)($decoded->learning_schema_version??0)>=1)$row['review_version']=self::ruleDigest($decoded);
                if(in_array($row['review_state'],['active','tested'],true)
                    &&(!$this->currentValidation($decoded,$row['review_state']==='active')
                       ||($row['review_state']==='active'&&$row['status']!=='active')
                       ||($row['review_state']==='tested'&&$row['status']!=='review')))$row['review_state']='needs_revalidation';
            }catch(Throwable $e){if(in_array($row['review_state'],['active','tested'],true))$row['review_state']='needs_revalidation';}
            unset($row['rule_json']);$out[]=$row;}"""
    code = replace_once(code, old, new)
    # Use the same version gate at activation; no change to the original role,
    # row lock, raw fingerprint, test request or compare-and-set checks.
    old = "if(($gov->state??'')!=='tested'||($validation->status??'')!=='passed'"
    new = "if(!$this->currentValidation($rule,false)||($gov->state??'')!=='tested'||($validation->status??'')!=='passed'"
    code = replace_once(code, old, new)
    review.write_text(code, encoding='utf-8')

    view = target / 'felice_hub/modules/agent/views/learning_review.php'
    code = view.read_text(encoding='utf-8')
    code = replace_once(code, "'active'=>'Активно',", "'active'=>'Действующее правило','needs_revalidation'=>'Не действует: требуется повторная проверка',")
    code = replace_once(code, 'Комментарий сохраняется как кандидат.', 'История обратной связи не является действующим правилом. Утверждённое наблюдение в карточке результата — отдельный факт, а не правило. Комментарий сохраняется как кандидат.')
    anchor = '<p style="margin-top:8px"><strong>Исходный вопрос:</strong>'
    code = replace_once(code, anchor,
        """<?php if(!empty($ruleRow['review_version'])):?><p><strong>Версия правила:</strong> <code title="<?php echo felice080_e($ruleRow['review_version']);?>"><?php echo felice080_e(substr($ruleRow['review_version'],0,12));?></code><?php if(!empty($lrScope['account_id'])):?> · Аккаунт <?php echo(int)$lrScope['account_id'];?><?php endif;?></p><?php endif;?>
<?php if($lrState==='needs_revalidation'):?><p class="text-warning">Сохранённая история не удалена. Эта версия не подтверждена текущим кодом и не должна применяться до нового теста и активации.</p><?php endif;?>
""" + anchor)
    view.write_text(code, encoding='utf-8')


def stage(target: Path) -> dict:
    target=target.resolve()
    if target==ROOT or target==DEV or ROOT in target.parents or target==Path('/'):
        raise RuntimeError('Destination must be outside the repository')
    if target.exists() and any(target.iterdir()):
        raise RuntimeError('Source destination must be empty; never overwrite existing candidate')
    target.mkdir(parents=True,exist_ok=True)
    base_files=_load_base(target)
    previous='0.9.81'
    verified=[]
    for key in CHAIN:
        applied=_apply_release(target,key,previous)
        verified.append({'release':key.replace('_','.'),'files':applied})
        previous=key.replace('_','.')
    app=target/'felice_private/hub/app'
    _patch_avito_saved_pages(app)
    _patch_saved_marketing_calendar(app)
    _patch_saved_trainer_schema(app)
    # Also support test harnesses importing this script by file location.
    import importlib.util
    cross_spec=importlib.util.spec_from_file_location('hub1_cross_stage_patch', DEV/'scripts/patch_cross_review.py')
    if cross_spec is None or cross_spec.loader is None:
        raise RuntimeError('Cross-source staging patch unavailable')
    cross_patch=importlib.util.module_from_spec(cross_spec)
    cross_spec.loader.exec_module(cross_patch)
    cross_patch.patch_cross_review(app)
    shutil.copyfile(DEV/'core/agent_evidence.py',app/'agent_evidence.py')
    for name in ('hub1_direct_reader.py','hub1_inventory_reader.py','hub1_entity30_reader.py',
                 'hub1_strategy_enhance.py','hub1_interim_goals.py',
                 'hub1_inventory_enhance.py','hub1_proposals.py',
                 'hub1_stock_context.py','hub1_direct_live_reader.py','hub1_direct_read_job.py','hub1_direct_execute_job.py',
                 'hub1_approved_experience.py','hub1_direct_effect_job.py','hub1_inventory_resume.py','hub1_avito_reader.py','hub1_yandex_import.py'):
        shutil.copyfile(DEV/'overlay/felice_private/hub/app'/name,app/name)
    # Register the bounded reader and explicitly consented queue job. Ordinary
    # management analysis and existing collectors retain their own dispatch.
    worker=app/'unified_agent.py'
    worker_code=worker.read_text(encoding='utf-8')
    worker_anchor="if __name__=='__main__':main()"
    if worker_code.count(worker_anchor)!=1 or 'hub1_direct_live_reader' in worker_code:
        raise RuntimeError('Published worker entry changed; no blind capability injection')
    worker_code=worker_code.replace(worker_anchor,
        "import hub1_direct_live_reader as _hub1_direct_live_reader\n"
        "_hub1_direct_live_reader.attach(globals())\n"
        "import hub1_direct_read_job as _hub1_direct_read_job\n"
        "_hub1_direct_read_job.attach(globals())\n"
        "import hub1_direct_execute_job as _hub1_direct_execute_job\n"
        "_hub1_direct_execute_job.attach(globals())\n"
        "import hub1_direct_effect_job as _hub1_direct_effect_job\n"
        "_hub1_direct_effect_job.attach(globals())\n\n"+worker_anchor,1)
    dispatch_anchor = ("            if j['job_type']!='refresh_analytics':\n"
                       "                try:p=json.loads(j.get('payload_json') or '{}')")
    if worker_code.count(dispatch_anchor) != 1:
        raise RuntimeError('Published job dispatcher changed; no blind read-job injection')
    worker_code = worker_code.replace(dispatch_anchor,
        "            if j['job_type']=='hub1_direct_read':\n"
        "                hub1_process_direct_read_job(con,j)\n"
        "                continue\n"
        "            if j['job_type']=='hub1_direct_execute':\n"
        "                hub1_process_direct_execute_job(con,j)\n"
        "                continue\n"
        "            if j['job_type']=='hub1_direct_reconcile':\n"
        "                hub1_process_direct_reconcile_job(con,j)\n"
        "                continue\n"
        "            if j['job_type']=='hub1_direct_effect':\n"
        "                hub1_process_direct_effect_job(con,j)\n"
        "                continue\n" + dispatch_anchor, 1)
    # A rejected or system-generated example is never approved client style,
    # even if a stale gold flag remains. Require a real approval/manager receipt.
    style_start = worker_code.index('\ndef _approved_account_reply_style(')
    style_end = worker_code.index('\ndef ', style_start + 1)
    style = worker_code[style_start:style_end]
    for old, new in (
            ("status='approved' AND source_type='customer'",
             "status='approved' AND approved_by>0 AND source_type='customer'"),
            ("status='sent' AND sent_text IS NOT NULL AND (is_gold=1 OR feedback_type='approved')",
             "status='sent' AND sent_by>0 AND sent_text IS NOT NULL AND COALESCE(feedback_type,'') NOT IN ('wrong','auto_system') AND (is_gold=1 OR feedback_type='approved')")):
        if style.count(old) != 1:
            raise RuntimeError('Published reply style approval guard changed')
        style = style.replace(old, new, 1)
    worker_code = worker_code[:style_start] + style + worker_code[style_end:]
    # Ordinary commercial requests use inflected Russian nouns. The old
    # trailing word boundary matched only bare stems (e.g. параметр, not
    # параметры). Preserve the native sub-intent and validator contract.
    for function, replacements in (
        ('_commercial_reply_intents', (
            (r'уточнить\s+(?:параметр|материал|фасад|комплектац)|квалифицир',
             r'уточнить\s+(?:параметр\w*|материал\w*|фасад\w*|комплектац\w*)|квалифицир\w*'),
        )),
        ('_contact_refused', (
            (r'|\b(?:только|давайте)\s+',
             r'|\b(?:не\s+дам|не\s+оставлю|не\s+хочу\s+оставлять|не\s+буду\s+оставлять)\s+(?:свой\s+)?(?:номер|телефон|контакт)\b|\b(?:только|давайте)\s+'),
        )),
    ):
        start = worker_code.index('\ndef ' + function + '(')
        end = worker_code.index('\ndef ', start + 1)
        body = worker_code[start:end]
        for old, new in replacements:
            if body.count(old) != 1:
                raise RuntimeError('Published commercial reply contract changed: ' + function)
            body = body.replace(old, new, 1)
        worker_code = worker_code[:start] + body + worker_code[end:]
    # Explicit new-listing drafts are manual management proposals, not
    # customer replies or implicit account-wide quality checks.
    listing_anchor = '\ndef _management_intent_plan(low):'
    listing_helper = r'''
def _avito_new_listing_draft_requested(text):
    x=agent_contracts.positive_request(str(text or '')).lower().replace('ё','е')
    return bool(re.search(r'\b(?:авито|avito)\b',x) and _new_listing_draft_phrase(x))

def _new_listing_draft_phrase(text):
    return re.search(r'\b(?:подготовь|подготовить|составь|составить|сформируй|сформировать|предложи)\s+(?:черновик|проект|вариант)\s+нового\s+объявления\b',text)
'''
    if worker_code.count(listing_anchor)!=1:
        raise RuntimeError('Published new listing helper anchor changed')
    worker_code=worker_code.replace(listing_anchor,'\n'+listing_helper+listing_anchor,1)
    listing_plan_anchor = "    stages=[]\n    # Order reflects the management cycle;"
    listing_plan_hook = (
        "    listing_draft=_avito_new_listing_draft_requested(low)\n"
        "    stages=['action_recommendation'] if listing_draft else []\n"
        "    # Order reflects the management cycle;")
    listing_start = worker_code.index('\ndef _management_intent_plan(')
    listing_end = worker_code.index('\ndef ', listing_start + 1)
    listing_body = worker_code[listing_start:listing_end]
    listing_no_create = "no_create=bool(_contains(raw,"
    for old,new in ((listing_plan_anchor,listing_plan_hook),
                    (listing_no_create,"no_create=bool(listing_draft or _contains(raw,")):
        if listing_body.count(old)!=1:
            raise RuntimeError('Published new listing management plan anchor changed')
        listing_body=listing_body.replace(old,new,1)
    worker_code=worker_code[:listing_start]+listing_body+worker_code[listing_end:]
    # Keep explicit quality/causes requests; exclude only the implicit
    # account-wide inference for a requested listing draft with selected ID.
    listing_quality_anchor = "quality=quality or (metrics and period_compare and not re.search("
    if worker_code.count(listing_quality_anchor)!=1:
        raise RuntimeError('Published listing quality inference anchor changed')
    worker_code=worker_code.replace(listing_quality_anchor,
        r"quality=quality or (metrics and period_compare and not (_avito_new_listing_draft_requested(x) and re.search(r'\bпо\s+объявлению\s+(?:id\s*)?\d+\b',x)) and not re.search(",1)
    # Strip only the listing preparation phrase from reply classification.
    # An additional explicit request for a customer reply remains visible.
    listing_reply_start=worker_code.index('\ndef _messenger_reply_draft_request(')
    listing_reply_end=worker_code.index('\ndef ',listing_reply_start+1)
    listing_reply_body=worker_code[listing_reply_start:listing_reply_end]
    listing_reply_anchor="    x=str(low or '').lower().replace('ё','е')"
    if listing_reply_body.count(listing_reply_anchor)!=1:
        raise RuntimeError('Published listing reply anchor changed')
    listing_reply_body=listing_reply_body.replace(listing_reply_anchor,listing_reply_anchor+
        "\n    if _avito_new_listing_draft_requested(x):\n"
        "        x=agent_contracts.positive_request(x).lower().replace('ё','е')\n"
        "        while (phrase:=_new_listing_draft_phrase(x)) is not None:\n"
        "            x=x[:phrase.start()]+' '+x[phrase.end():]",1)
    worker_code=worker_code[:listing_reply_start]+listing_reply_body+worker_code[listing_reply_end:]
    # Explicit real analytics must stay isolated from synthetic history,
    # but the diagnostic default must not discard the requested draft.
    listing_override="        else:\n            intent_hint={'intent':'anomaly_detection','skill':'avito','sources':['avito'],'confidence':.999,'why':'Явные требования текущего вопроса сохранены до подключения контекста:"
    if worker_code.count(listing_override)!=1:
        raise RuntimeError('Published listing real analytics anchor changed')
    worker_code=worker_code.replace(listing_override,
        "        elif (_avito_new_listing_draft_requested(original) and not request_contract_seed.get('quality_check_requested')\n"
        "              and not request_contract_seed.get('cause_analysis_requested') and not _messenger_reply_draft_request(low)):\n"
        "            intent_hint={'intent':'action_recommendation','skill':'avito','sources':['avito'],'confidence':.999,'why':'Явный ручной черновик нового объявления на фактах выбранного объявления.','expected_output':'action_recommendation','management_plan':_management_intent_plan(original)}\n"
        +listing_override,1)
    # A standalone inventory replenishment question is not a request about
    # purchase-price changes or an implicit continuation of old Avito context.
    # Extend the existing intent-first classifier, without a second dispatcher.
    stock_anchor = '\ndef _management_intent_plan(low):'
    stock_helper = r'''
def _stock_replenishment_request(text):
    x=agent_contracts.positive_request(str(text or '')).lower().replace('ё','е')
    return bool(re.search(r'\b(?:склад\w*|остат\w*)\b',x)
                and re.search(r'\b(?:докуп\w*|пополн\w*|(?:что|сколько)\s+(?:нужно\s+|надо\s+)?закуп\w*)\b',x)
                and not re.search(r'\b(?:авито|avito|директ\w*|метрик\w*|реклам\w*|маркетинг\w*)\b',x))
'''
    if worker_code.count(stock_anchor)!=1 or 'def _stock_replenishment_request(' in worker_code:
        raise RuntimeError('Published stock management route anchor changed')
    worker_code=worker_code.replace(stock_anchor,'\n'+stock_helper+stock_anchor,1)
    stock_route = "    explicit_marketing_sources=_explicit_marketing_sources(x);management_route="
    stock_branch = (
        "    if not (avito or direct or metrika or marketing_word) and _stock_replenishment_request(original or x):\n"
        "        plan={'stages':['management_insight'],'primary':'management_insight','no_create':True}\n"
        "        return {'intent':'management_insight','skill':'inventory','sources':['inventory'],'confidence':.995,\n"
        "                'why':'Явный самостоятельный вопрос о пополнении склада; нужен нативный прогноз и ручной проект закупки.',\n"
        "                'expected_output':'management_insight','management_plan':plan}\n")
    for old,new in (
        (stock_route,stock_branch+stock_route),
        ("separate_source=bool(primary_task_domain in ('sales','direct') or ",
         "separate_source=bool(_stock_replenishment_request(original) or primary_task_domain in ('sales','direct') or "),
        ("management_followup=bool(management_plan.get('primary') and not _explicit_marketing_sources(low)",
         "management_followup=bool(management_plan.get('primary') and not _stock_replenishment_request(original) and not _explicit_marketing_sources(low)"),
        ("'warehouses':list(invp.get('warehouses') or []) if skill=='inventory' and intent=='inventory_product_list' else []",
         "'warehouses':list(invp.get('warehouses') or []) if skill=='inventory' and (intent=='inventory_product_list' or _stock_replenishment_request(original)) else []"),
        ("bool(_management_marketing_answer_requested(low) or management_plan.get('primary'))",
         "bool(_management_marketing_answer_requested(low) or management_plan.get('primary') or _stock_replenishment_request(original))"),
    ):
        if worker_code.count(old)!=1:
            raise RuntimeError('Published replenishment classifier anchor changed: '+old)
        worker_code=worker_code.replace(old,new,1)
    # Pin user-stated lead time in the same understanding used by answer
    # validation; the host repeats the extraction at its own boundary.
    lead_input_anchor = "    u=agent_management_host.normalize_management_request(u)\n    original=str(u.get('original_task_text')"
    if worker_code.count(lead_input_anchor)!=1:
        raise RuntimeError('Published worker interpretation scope changed')
    worker_code=worker_code.replace(lead_input_anchor,
        "    u=agent_management_host.normalize_management_request(u)\n"
        "    from hub1_inventory_enhance import bind_purchase_input\n"
        "    u=bind_purchase_input(u,text,con=con,owner_id=user_id)\n"
        "    original=str(u.get('original_task_text')",1)
    lead_answer_anchor = "    if normalized_management is not u:u.update(normalized_management)\n"
    if worker_code.count(lead_answer_anchor)!=1:
        raise RuntimeError('Published worker answer scope changed')
    worker_code=worker_code.replace(lead_answer_anchor,lead_answer_anchor+
        "    from hub1_inventory_enhance import bind_purchase_input\n"
        "    bound=bind_purchase_input(u,text,con=con,owner_id=int(u.get('user_id') or 0))\n"
        "    u.clear();u.update(bound)\n",1)
    worker_code = _patch_yandex_import(worker_code)
    worker.write_text(worker_code,encoding='utf-8')
    shutil.copyfile(DEV/'overlay/felice_private/hub/app/hub1_management_view.py',app/'hub1_management_view.py')
    management=app/'agent_management.py'
    text=management.read_text(encoding='utf-8')
    if text.count(HOOK)!=1 or 'hub1_direct_reader' in text:
        raise RuntimeError('Published management reader import changed')
    # The native inventory reader and forecast already support 366 inclusive
    # days. Keep the published 93-day bound for other domains.
    period_guard = "if start > end or (end - start).days > 92:"
    period_error = "Периоды должны иметь точные даты и длину не более 93 дней."
    if text.count(period_guard) != 1 or text.count(period_error) != 1:
        raise RuntimeError('Published management period guard changed')
    text = text.replace(period_guard,
        "if start > end or (end - start).days > (365 if domain == 'inventory' else 92):",1)
    text = text.replace("'" + period_error + "'",
        "('Периоды склада должны иметь точные даты и длину не более 366 дней.' if domain == 'inventory' else '" + period_error + "')",1)
    # Extend the actual 0.9.84 scope normalizer rather than relying on a fixture-only
    # field. A continuation token is data scope, not an authority grant.
    cursor_anchor = "positive_only=raw.get('positive_only') is True)\n    return scope"
    if text.count(cursor_anchor) != 1 or text.count('def normalize_scope(request):') != 1:
        raise RuntimeError('Published inventory scope normalization changed')
    cursor_hook = """positive_only=raw.get('positive_only') is True)
        raw_cursor = raw.get('entity30_after_id', 0)
        if isinstance(raw_cursor, str) and raw_cursor.isdecimal() and len(raw_cursor) <= 19:
            raw_cursor = int(raw_cursor)
        if (type(raw_cursor) is not int or raw_cursor < 0 or raw_cursor > 9223372036854775807
                or (raw_cursor > 0 and len(normalized) != 1)):
            raise readers.ReadFailure('denied', 'invalid_movement_cursor', 'Некорректная страница истории склада.')
        scope['entity30_after_id'] = raw_cursor
        lead = raw.get('purchase_lead_time_days')
        if (type(lead) is int and -999999999 <= lead <= 999999999 and len(objects) == 1
                and len(warehouses) == 1 and len(normalized) == 1 and raw_cursor == 0):
            scope['purchase_lead_time_days'] = lead
    return scope"""
    text = text.replace(cursor_anchor, cursor_hook, 1)
    # Approved observations are scoped data in the existing read budget. The
    # current verified actor is supplied by the dispatcher, never request JSON.
    experience_label = "    'direct.history_saved': 'История наблюдений настроек кампаний',"
    experience_plan = "'direct.settings_saved', 'direct.history_saved', 'metrica.binding_saved'"
    experience_dispatch = "            elif capability == 'avito.collection_queue_saved':"
    experience_render = "    lines.extend(collection_diagnostic_lines(collection_diagnostics(result)))"
    for anchor in (experience_label, experience_plan, experience_dispatch, experience_render):
        if text.count(anchor) != 1:
            raise RuntimeError('Published approved-experience integration anchor changed')
    text = text.replace(experience_label, experience_label + "\n    'direct.approved_experience_saved': 'Утверждённые наблюдения этого аккаунта',", 1)
    text = text.replace(experience_plan, "'direct.settings_saved', 'direct.history_saved', 'direct.approved_experience_saved', 'metrica.binding_saved'", 1)
    text = text.replace(experience_dispatch,
        "            elif capability == 'direct.approved_experience_saved':\n"
        "                read_result = _hub1_approved_experience.read(session, deepcopy(step['scope']), actor_id)\n"
        "                step['row_count_measured'] = True\n"
        "                step['statement_timeout_enforced'] = session.native_timeout\n" + experience_dispatch, 1)
    text = text.replace(experience_render, experience_render + "\n    lines.extend(_hub1_approved_experience.render_lines(result))", 1)
    review_hook = "    result['strategy_review'] = agent_management_priorities.build_priorities(result)"
    if text.count(review_hook) != 1:
        raise RuntimeError('Published management proposal projection changed')
    # hub1_strategy_enhance includes the history projection in the canonical
    # builder, so first and repeated validate_execution() compare the same view.
    # Do not mutate strategy_review after the published validation boundary.
    # Reuse an owner-scoped completed job only after current authorization.
    session_anchor = "    if service_mode:\n        execution['api_policy_enforcement']"
    if text.count(session_anchor) != 1:
        raise RuntimeError('Published management session anchor changed')
    text = text.replace(session_anchor,
        "    if not service_mode:\n"
        "        from hub1_inventory_resume import attach_to_session\n"
        "        attach_to_session(session, scope, actor_id, services)\n"+session_anchor,1)
    avito_save_anchor = "    execution['read_policy']['internal_checkpoint_allowed'] = can_save\n"
    if text.count(avito_save_anchor) != 1:
        raise RuntimeError('Published management checkpoint policy changed')
    text = text.replace(avito_save_anchor, avito_save_anchor +
        "    if can_save and not service_mode:\n"
        "        from hub1_avito_reader import attach_to_session as attach_avito_checkpoint\n"
        "        attach_avito_checkpoint(session, scope, actor_id, services)\n", 1)
    management.write_text(text.replace(HOOK,INJECTION,1),encoding='utf-8')
    host=app/'agent_management_host.py'
    host_code=host.read_text(encoding='utf-8')
    # Pin only an explicit lead-time line from the actual user question.
    lead_anchor = "        expected_scope = agent_management.scope_for_request(u)"
    if host_code.count(lead_anchor)!=1:
        raise RuntimeError('Published host scope pin changed')
    host_code=host_code.replace(lead_anchor,
        "        from hub1_inventory_enhance import bind_purchase_input\n"
        "        u = bind_purchase_input(u, text, con=con, owner_id=actor['user_id'])\n"+lead_anchor,1)
    host_anchor = """        result = agent_management.run_management(con, u, text, actor, _services(runtime, con, text, u, actor),
                                                 context={'case_id': case_id} if case_id else None, checkpoint=checkpoint)"""
    if host_code.count(host_anchor)!=1:
        raise RuntimeError('Published management host continuation anchor changed')
    host_code=host_code.replace(host_anchor, """        services = _services(runtime, con, text, u, actor)
        from hub1_inventory_resume import load_owned_resume, preserve_checkpoint_on_failed_resume
        resume = load_owned_resume(runtime, con, text, u, case, actor, expected_scope, agent_management.validate_execution)
        if resume is not None:
            services['hub1_avito_resume' if expected_scope.get('domain')=='avito' else 'hub1_inventory_resume'] = resume
        result = agent_management.run_management(con, u, text, actor, services,
                                                 context={'case_id': case_id} if case_id else None, checkpoint=checkpoint)""",1)
    case_save_anchor = "        elif execution.get('steps') and any(s.get('status') in ('ok', 'empty', 'partial') for s in execution['steps']):"
    if host_code.count(case_save_anchor) != 1:
        raise RuntimeError('Published management host case persistence anchor changed')
    host_code = host_code.replace(case_save_anchor, """        elif resume is not None and preserve_checkpoint_on_failed_resume(resume, result):
            # Keep the owned original for the next retry. This response contains
            # only new verified evidence and is still saved in question history.
            meta.update(management_case_id=case_id, management_case_revision=case['revision'])
            meta['avito_resume_checkpoint_preserved' if expected_scope.get('domain')=='avito' else 'inventory_resume_checkpoint_preserved'] = True
            body += '\\nИсходная карточка и сохранённая точка чтения не изменены: повторная проверка не дала пригодного продолжения.'
""" + case_save_anchor, 1)
    # Forecast and subsequent fact belong to the existing completed question.
    # Preserve the canonical evidence and its repeated validation unchanged.
    host_code = host_code.replace(case_save_anchor, case_save_anchor + """
            from hub1_inventory_resume import forecast_history, render_forecast_history
            forecast_record = forecast_history(runtime, con, u, actor, result, agent_management.validate_execution)
            if forecast_record is not None:
                meta['inventory_forecast_history'] = forecast_record
                forecast_text = render_forecast_history(forecast_record)
                if forecast_text:
                    body += '\\n' + forecast_text
""", 1)
    host.write_text(host_code,encoding='utf-8')
    strategy=app/'agent_hub1_strategy.py'
    code=strategy.read_text(encoding='utf-8')
    if '\ndef build(' not in code or 'hub1_strategy_enhance' in code:
        raise RuntimeError('Published strategy function changed')
    strategy.write_text(code+'''

# 1.0 development overlay: read-only enrichment of proven Direct contact events.
from hub1_strategy_enhance import enhance as _hub1_enhance
_hub1_legacy_build = build

def build(result, pair, steps, refs, draft):
    baseline = _hub1_legacy_build(result, pair, steps, refs, draft)
    return _hub1_enhance(baseline, result, draft=draft)
''',encoding='utf-8')
    # Keep the legacy case and its actions available. When valid object projects
    # exist, their cards are the primary decision path; the general case stays
    # in collapsed history/details instead of a second visible approval chain.
    view=target/'felice_hub/modules/agent/views/management_case.php'
    html=view.read_text(encoding='utf-8')
    anchor = "<?php endif;?>\n<?php if(is_string($mcProposal['action']??null)"
    if html.count(anchor)!=1 or 'hub1_stock_history.php' in html:
        raise RuntimeError('Published management-case PHP view changed')
    replacements = [
        ("$mcStatus=(string)($mc['status']??'proposed');",
         "$mcStatus=(string)($mc['status']??'proposed');\n"
         "require_once dirname(__DIR__,3).'/classes/hub_v100/proposal_review.php';\n"
         "$hub1HasProjects=(bool)felice_hub1_case_projects($mc);"),
        ("echo$mc?'Проверка и решение':'Что проверил Agent';",
         "echo$hub1HasProjects?'Проверка и предложения':($mc?'Проверка и решение':'Что проверил Agent');"),
        ('<?php if($mc):?><span class="label label-',
         '<?php if($mc&&!$hub1HasProjects):?><span class="label label-'),
        ('Это не команды на изменение рекламы, отправку клиентам или изменение CRM. Кнопки решения относятся к поручению ниже.',
         '<?php if($hub1HasProjects):?>Выберите решение в карточке конкретного предложения.<?php else:?>'
         'Это не команды на изменение рекламы, отправку клиентам или изменение CRM. Кнопки решения относятся к поручению ниже.<?php endif;?>'),
        (anchor, "<?php endif;?>\n<?php require __DIR__.'/hub1_stock_history.php'; ?>\n"
         "<?php require __DIR__.'/hub1_project_cards.php'; ?>\n"
         '<?php if($hub1HasProjects):?><details class="felice-management-legacy">'
         '<summary>История и детали общего поручения</summary>\n'
         '<p class="text-muted">Статус поручения: <?php echo felice080_e($mcLabels[$mcStatus]??\'Состояние уточняется\');?></p>\n'
         "<?php endif;?>\n<?php if(is_string($mcProposal['action']??null)"),
        ('<div class="felice-management-message" role="status" aria-live="polite"></div>\n<?php endif;?>\n</section>',
         '<?php if($hub1HasProjects):?></details><?php endif;?>\n'
         '<div class="felice-management-message" role="status" aria-live="polite"></div>\n<?php endif;?>\n</section>'),
    ]
    for old, new in replacements:
        if html.count(old) != 1:
            raise RuntimeError('Published management-case decision layout changed')
        html = html.replace(old, new, 1)
    view.write_text(html,encoding='utf-8')
    for name in ('hub1_stock_history.php','hub1_project_cards.php','hub1_project_progress.php','hub1_execution_intent.php','hub1_provider_read.php','hub1_direct_execution.php','hub1_direct_effect.php'):
        shutil.copyfile(DEV/'overlay/felice_hub/modules/agent/views'/name,view.parent/name)
    # Reuse the authenticated normal and polling question renderer. Cross
    # reviews have no legacy management_case and must never manufacture one.
    question_view=view.parent/'question_renderer.php'
    question_code=question_view.read_text(encoding='utf-8')
    cross_actor_anchor="$managementCases=is_array($felice_agent_management_cases??null)?$felice_agent_management_cases:[];"
    cross_closure_anchor="$feliceRenderAnswerText,$managementCases):void{"
    cross_view_anchor="    if((string)($q['status']??'')==='done'&&($managementCase||$managementExecution))require __DIR__.'/management_case.php';"
    for marker in (cross_actor_anchor,cross_closure_anchor,cross_view_anchor):
        if question_code.count(marker)!=1:
            raise RuntimeError('Published cross question renderer anchor changed')
    question_code=question_code.replace(cross_actor_anchor,cross_actor_anchor+"\n"
        "require_once dirname(__DIR__,3).'/classes/hub_v100/proposal_review.php';\n"
        "$hub1CrossActor=[];if(isset($access))try{$hub1CrossActor=$access->permissionSnapshot();}catch(Throwable $e){}\n",1)
    question_code=question_code.replace(cross_closure_anchor,"$feliceRenderAnswerText,$managementCases,$hub1CrossActor):void{",1)
    question_code=question_code.replace(cross_view_anchor,cross_view_anchor+"\n"
        "    if(!$managementCase&&$canAsk){\n"
        "        $hub1CrossCase=felice_hub1_cross_case($q,$hub1CrossActor);\n"
        "        if($hub1CrossCase){$mc=$hub1CrossCase;require __DIR__.'/hub1_project_cards.php';$mc=[];}\n"
        "    }\n",1)
    question_view.write_text(question_code,encoding='utf-8')
    proposal_class=target/'felice_hub/classes/hub_v100/proposal_review.php'
    proposal_class.parent.mkdir(parents=True,exist_ok=True)
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/proposal_review.php', proposal_class)
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/project_progress.php', proposal_class.parent/'project_progress.php')
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/execution_intent.php', proposal_class.parent/'execution_intent.php')
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/provider_preflight.php', proposal_class.parent/'provider_preflight.php')
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/provider_read.php', proposal_class.parent/'provider_read.php')
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/direct_execution.php', proposal_class.parent/'direct_execution.php')
    shutil.copyfile(DEV/'overlay/felice_hub/classes/hub_v100/direct_effect.php', proposal_class.parent/'direct_effect.php')
    shutil.copyfile(DEV/'overlay/felice_hub/modules/agent/cli_read_actor.php', view.parent.parent/'cli_read_actor.php')
    # Authenticated stock-page POST is an independent read-only module action.
    actions=target/'felice_hub/modules/agent/actions/index.php'
    action_code=actions.read_text(encoding='utf-8')
    anchor="require_once dirname(__DIR__,3).'/classes/hub_v0979/management.php';"
    if action_code.count(anchor)!=1 or 'hub1_history_page' in action_code:
        raise RuntimeError('Published action controller entry changed; no blind patch')
    action_code=action_code.replace(anchor,anchor+'''
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && ($_POST['agent_action']??'')==='hub1_history_page'){
    require __DIR__.'/hub1_stock_page.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && ($_POST['agent_action']??'')==='hub1_proposal_decision'){
    require __DIR__.'/hub1_proposal_decision.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && in_array($_POST['agent_action']??'',['hub1_provider_read_request','hub1_provider_read_status'],true)){
    require __DIR__.'/hub1_provider_read.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && in_array($_POST['agent_action']??'',['hub1_direct_execute_confirm','hub1_direct_execute_status','hub1_direct_execute_reconcile','hub1_direct_execute_review'],true)){
    require __DIR__.'/hub1_direct_execution.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && in_array($_POST['agent_action']??'',['hub1_direct_effect_request','hub1_direct_effect_status','hub1_direct_experience_decide'],true)){
    require __DIR__.'/hub1_direct_effect.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && ($_POST['agent_action']??'')==='hub1_project_progress'){
    require __DIR__.'/hub1_project_progress.php';
    exit;
}
if(($_SERVER['REQUEST_METHOD']??'')==='POST' && ($_POST['agent_action']??'')==='hub1_execution_request'){
    require __DIR__.'/hub1_execution_request.php';
    exit;
}
''',1)
    actions.write_text(action_code,encoding='utf-8')
    for name in ('hub1_stock_page.php','hub1_stock_page_lib.php','hub1_proposal_decision.php','hub1_project_progress.php','hub1_execution_request.php','hub1_provider_read.php','hub1_direct_execution.php','hub1_direct_effect.php'):
        shutil.copyfile(DEV/'overlay/felice_hub/modules/agent/actions'/name,actions.parent/name)
    ui=target/'felice_hub/modules/agent/views/index.php'
    ui_code=ui.read_text(encoding='utf-8')
    footer_anchor="<?php require_once dirname(__DIR__,3).'/classes/hub_v0944/ui_position.php'; felice_hub_render_ui_position_keeper_v0944(); ?>"
    if ui_code.count(footer_anchor)!=1 or 'hub1_stock_navigation.php' in ui_code:
        raise RuntimeError('Published Agent UI footer changed; no blind patch')
    ui_code=ui_code.replace(footer_anchor,
        "<?php require __DIR__.'/hub1_stock_navigation.php'; ?>\n"
        "<?php require __DIR__.'/hub1_proposal_actions.php'; ?>\n"
        "<?php require __DIR__.'/hub1_provider_read_actions.php'; ?>\n"
        "<?php require __DIR__.'/hub1_direct_execution_actions.php'; ?>\n"
        "<?php require __DIR__.'/hub1_direct_effect_actions.php'; ?>\n"
        "<?php require __DIR__.'/hub1_project_progress_actions.php'; ?>\n"
        "<?php require __DIR__.'/hub1_execution_intent_actions.php'; ?>\n"+footer_anchor,1)
    ui.write_text(ui_code,encoding='utf-8')
    for name in ('hub1_stock_navigation.php','hub1_proposal_actions.php','hub1_project_progress_actions.php','hub1_execution_intent_actions.php','hub1_provider_read_actions.php','hub1_direct_execution_actions.php','hub1_direct_effect_actions.php'):
        shutil.copyfile(DEV/'overlay/felice_hub/modules/agent/views'/name,ui.parent/name)
    _patch_learning_version_contract(target)
    report={'schema':'felice.hub.1.0.staged.v2','status':'code_only_not_deployable',
            'baseline':'0.9.84','base_source':'0.9.81','source_zip_files':base_files,
            'verified_release_chain':verified,
            'patched_modules':['learning_candidate_runner.py','classes/hub_v0968/learning_review.php','views/learning_review.php','agent_management.py','agent_hub1_strategy.py','trainer_scenarios.py',
                               'agent_evidence.py','hub1_direct_reader.py','hub1_direct_live_reader.py','hub1_direct_read_job.py','hub1_direct_execute_job.py','hub1_direct_effect_job.py','unified_agent.py',
                               'hub1_strategy_enhance.py', 'hub1_proposals.py',
                               'hub1_interim_goals.py','hub1_inventory_reader.py','hub1_inventory_enhance.py','hub1_entity30_reader.py',
                               'hub1_stock_context.py','hub1_management_view.py','hub1_approved_experience.py',
                               'management_case.php','question_renderer.php','hub1_stock_history.php',
                               'actions/index.php','views/index.php','hub1_stock_page.php',
                               'hub1_stock_page_lib.php','hub1_stock_navigation.php',
                               'proposal_review.php','hub1_project_cards.php',
                               'hub1_proposal_decision.php','hub1_proposal_actions.php',
                               'provider_read.php','actions/hub1_provider_read.php','views/hub1_provider_read.php',
                               'hub1_provider_read_actions.php','cli_read_actor.php',
                               'direct_execution.php','actions/hub1_direct_execution.php','views/hub1_direct_execution.php','hub1_direct_execution_actions.php',
                               'direct_effect.php','actions/hub1_direct_effect.php','views/hub1_direct_effect.php','hub1_direct_effect_actions.php',
                               'project_progress.php','hub1_project_progress.php',
                               'hub1_project_progress_actions.php',
                               'execution_intent.php','provider_preflight.php','hub1_execution_intent.php','hub1_execution_request.php',
                               'hub1_execution_intent_actions.php'],
            'warning':'Native inventory, order and purchase lines are read from existing CRM entities 27/29/30/37/52/53; code-only, no installation package or production deployment'}
    (target/'HUB1_STAGING_REPORT.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--destination',default='/tmp/felice_hub_1_candidate')
    args=parser.parse_args()
    print(json.dumps(stage(Path(args.destination)),ensure_ascii=False))
