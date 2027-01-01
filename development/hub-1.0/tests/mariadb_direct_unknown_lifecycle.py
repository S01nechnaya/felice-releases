"""C5 integration: real project cards/HTTP, MariaDB and staged exact executor.

Only stored synthetic analyses, CRM identity/actor probe and external transport
are fixtures. No production config, API credentials or network calls.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
from unittest.mock import patch

import pymysql

from playwright.sync_api import expect, sync_playwright
import unified_agent as worker
import hub1_direct_read_job as read_job
import hub1_direct_live_reader as live_reader
import hub1_direct_execute_job as execute_job
import hub1_direct_effect_job as effect_job
import hub1_approved_experience as experience
import agent_management as management


def verify_direct_unknown_lifecycle(t):
    # Runs at the end of the disposable native lifecycle after the Yandex
    # fixture. Restore the native auto-ID contract needed by queued jobs.
    t.execute("ALTER TABLE hub_agent_jobs MODIFY id BIGINT AUTO_INCREMENT")
    t.execute("ALTER TABLE hub_sources ADD COLUMN IF NOT EXISTS enabled INT DEFAULT 1")
    t.execute("UPDATE hub_sources SET status='configured',enabled=1 WHERE code='yandex_direct'")
    t.execute("UPDATE hub_accounts SET status='configured',enabled=1 WHERE id=77 AND source_code='yandex_direct'")
    t.execute("UPDATE hub_source_connections SET credential_ref='hub_yandex/direct_account_77.json',settings_json=%s,status='connected' WHERE account_id=77 AND connector_type='yandex_direct_live_api'", (json.dumps({'client_login':''}),))
    def encode(obj):
        return json.dumps(obj, ensure_ascii=False)
    # Seed independent, completed saved-only analyses, not an execution receipt
    # or a read/consent journal. Every approval and IO request comes via HTTP.
    for jid,cid,pid,before,after in [
        (910001,910001,'hp1_1234567890abcdef1234',['бесплатно'],['бесплатно','петли отдельно']),
        (910002,910002,'hp1_aaaaaaaaaaaaaaaaaaaa',['бесплатно','петли отдельно'],['бесплатно','петли отдельно','ремонт отдельно']),
        (910003,910003,'hp1_bbbbbbbbbbbbbbbbbbbb',['бесплатно','петли отдельно'],['бесплатно','петли отдельно','ремонт отдельно'])]:
        scope={'domain':'direct','source':'yandex_direct','account_id':77,'account_external_id':'direct-77'}
        baseline={'schema':'felice.management_case.baseline.v1','owner_id':3,'analysis_job_id':jid,
                  'scope':scope,'read_policy':{'mode':'saved_only','max_external_requests':0}}
        draft={'schema':'felice.hub.proposal_draft.v1','source':'yandex_direct','account_id':77,
               'account_external_id':'direct-77','object_id':'123','proposal_id':pid,
               'before':{'negative_keywords':before},'after':{'negative_keywords':after},
               'evidence_refs':['mgmt:evidence1'],'expected_kpi':'account_contacts','can_execute':False}
        action={'schema':'felice.management_case.action.v1','revision':2,'decision':{'status':'proposed'},
                'proposal':{'strategy_review':{'schema':'felice.management.priorities.v1','priorities':[
                    {'action':'Уточнить минус-фразы','rationale':'Изолированный сохранённый анализ','hub1_proposal':draft}]}}}
        payload={'text':'Проверить минус-фразы кампании 123','understanding':dict(scope,skill='direct'),
                 'answer_meta':{'management_case_id':cid},'read_policy':{'mode':'saved_only'},'saved_only':True}
        t.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json,result_text) VALUES(%s,3,'user_request','done',%s,'Сохранённый анализ')",(jid,encode(payload)))
        t.execute("INSERT INTO hub_agent_strategy_memory(id,created_by,memory_type,domain,status,title,source_ref,baseline_json,action_json,outcome_json) VALUES(%s,3,'management_case','direct','proposed','Кухни',%s,%s,%s,'{}')",
                  (cid,'management_case:'+format(cid,'032x'),encode(baseline),encode(action)))
    t.execute("UPDATE hub_accounts SET settings_json=%s WHERE id=77",(encode({'timezone':'UTC'}),))
    original_jobs=[t.job(i)['payload_json'] for i in (910001,910002,910003)]
    # Advance only the isolated test clocks, not any saved receipt, grant,
    # journal hash, observation or production implementation.
    clock_offset=timedelta(days=-20)
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz)+clock_offset

    terms=['бесплатно'];calls=[];on_get=[]
    def fake_urlopen(request,timeout):
        assert request.full_url.endswith('/campaigns'), request.full_url
        body=json.loads(request.data);calls.append(deepcopy(body))
        if body['method']=='update':
            changes=body['params']['Campaigns']
            assert len(changes)==1 and changes[0]['Id']==123
            terms[:]=changes[0]['NegativeKeywords']['Items']
            if sum(x['method']=='update' for x in calls)==1:
                raise TimeoutError('isolated lost acknowledgement')
            raw=encode({'result':{'UpdateResults':[{'Id':123}]}}).encode()
        else:
            assert body['method']=='get' and body['params']['SelectionCriteria']['Ids']==[123],body
            if on_get:
                on_get.pop()()
            raw=encode({'result':{'Campaigns':[{'Id':123,'Type':'UNIFIED_CAMPAIGN','NegativeKeywords':{'Items':terms}}]}}).encode()
        class Reply:
            status=200
            def __enter__(self):return self
            def __exit__(self,*args):return False
            def read(self):return raw
        return Reply()
    def probe(runtime,uid):
        assert uid==3,uid
    def credential(kind,aid):
        assert (kind,aid)==('direct',77),(kind,aid)
        return {'token':'ISOLATED_TEST_ONLY','client_login':''}
    def process(kind,jid,connection=None):
        con=t.con if connection is None else connection
        row=t.one(con,'SELECT * FROM hub_agent_jobs WHERE id=%s',(jid,))
        assert row['job_type']==kind and row['created_by']==3 and row['status']=='pending',row
        with con.cursor() as cur:
            assert cur.execute("UPDATE hub_agent_jobs SET status='running' WHERE id=%s AND status='pending'",(jid,))==1
        handler={'hub1_direct_read':worker.hub1_process_direct_read_job,
                 'hub1_direct_execute':worker.hub1_process_direct_execute_job,
                 'hub1_direct_reconcile':worker.hub1_process_direct_reconcile_job,
                 'hub1_direct_effect':worker.hub1_process_direct_effect_job}[kind]
        transport=fake_urlopen if kind!='hub1_direct_effect' else None
        with patch.object(read_job,'_probe_actor',side_effect=probe), \
             patch.object(worker,'_yandex_cred',side_effect=credential if transport else AssertionError('effect must not access credentials')), \
             patch('urllib.request.urlopen',side_effect=transport or AssertionError('effect must not access network')), \
             patch.object(read_job,'datetime',FixtureClock),patch.object(live_reader,'datetime',FixtureClock), \
             patch.object(execute_job,'datetime',FixtureClock),patch.object(effect_job,'datetime',FixtureClock):
            result=handler(con,t.one(con,'SELECT * FROM hub_agent_jobs WHERE id=%s',(jid,)))
        assert t.one(con,'SELECT status FROM hub_agent_jobs WHERE id=%s',(jid,))['status']=='done',result
        return result
    executable=next((p for name in ('google-chrome','google-chrome-stable','chromium','chromium-browser') if (p:=shutil.which(name))),None)
    assert executable,'Chromium required for C5 gate'
    with tempfile.TemporaryDirectory(prefix='hub1-direct-browser-') as tmp:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        address=f'http://127.0.0.1:{port}'
        clock_file=Path(tmp)/'fixture-clock'
        clock_file.write_text('-20d\n')
        library=os.environ['HUB1_TEST_FAKETIME_LIBRARY']
        assert Path(library).is_file(),library
        env=dict(os.environ,HUB1_BROWSER_FIXTURE='1',HUB1_BROWSER_FIXTURE_ROOT=str(t.php_fixture_root),
                 LD_PRELOAD=library,FAKETIME_TIMESTAMP_FILE=str(clock_file),
                 FAKETIME_NO_CACHE='1',FAKETIME_DONT_FAKE_MONOTONIC='1')
        def check_php_clock():
            stamp=int(subprocess.check_output(['php','-r','echo time();'],env=env,text=True,timeout=10))
            assert abs(stamp-FixtureClock.now(timezone.utc).timestamp())<10,stamp
        check_php_clock()
        log=Path(tmp)/'php.log'
        with log.open('wb') as stream:
            proc=subprocess.Popen(['php','-d',f'session.save_path={tmp}','-d','session.use_strict_mode=1','-d','session.gc_probability=0','-S',f'127.0.0.1:{port}',str(Path(__file__).with_name('php_direct_unknown_lifecycle.php'))],cwd=tmp,env=env,stdout=stream,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    assert proc.poll() is None,'PHP fixture exited'
                    try:
                        with socket.create_connection(('127.0.0.1',port),timeout=.2):break
                    except OSError:time.sleep(.05)
                else:raise AssertionError('PHP not ready')
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(executable_path=executable,headless=True,args=['--no-sandbox'])
                    try:
                        context=browser.new_context(service_workers='block')
                        blocked=[];errors=[]
                        def local_only(route):
                            if route.request.url.startswith(address+'/'):route.continue_()
                            else:blocked.append(route.request.url);route.abort()
                        context.route('**/*',local_only)
                        page=context.new_page();page.on('pageerror',lambda exc:errors.append(str(exc)))
                        # Keep browser Date on the same isolated timeline as PHP
                        # and the worker. Real polling timers continue to run.
                        # The UI's actual expiry checks must remain enabled.
                        page.clock.set_fixed_time(FixtureClock.now(timezone.utc))
                        def open_card(jid):
                            response=page.goto(address+'/?job='+str(jid),wait_until='domcontentloaded')
                            assert response is not None and response.ok
                            expect(page.locator('[data-hub1-project-id]')).to_have_count(1)
                        def action(selector,action_name):
                            with page.expect_response(lambda r:r.request.method=='POST' and action_name in (r.request.post_data or '')) as pending:
                                page.locator(selector).click()
                            response=pending.value
                            assert response.ok,response.text()
                            body=response.json();assert body['ok'] is True,body
                            return body
                        def approve():
                            body=action('button[value="approved_for_preparation"]','hub1_proposal_decision')
                            assert body['revision']==1 and body['external_writes_performed'] is False,body
                            assert body['provider_read']['can_request'] is True,body
                            expect(page.locator('[data-hub1-read-request]')).to_be_enabled()
                        def fresh_read():
                            body=action('[data-hub1-read-request]','hub1_provider_read_request')
                            rid=body['provider_read']['read_job_id']
                            result=process('hub1_direct_read',rid)
                            assert result['status']=='read',result
                            expect(page.locator('[data-hub1-execute-confirm]')).to_be_visible(timeout=12000)
                            return rid
                        def confirm():
                            body=action('[data-hub1-execute-confirm]','hub1_direct_execute_confirm')
                            return body['provider_execution']['execute_job_id']
                        open_card(910001);approve()
                        first_read=fresh_read();first=confirm()
                        unknown=process('hub1_direct_execute',first)
                        assert unknown['status']=='unknown' and unknown['external_writes_performed'] is None,unknown
                        assert unknown['desired_state_observed'] and not unknown['application_verified'],unknown
                        expect(page.locator('[data-hub1-execute-reconcile]')).to_be_visible(timeout=12000)
                        expect(page.locator('[data-hub1-execute-confirm]')).to_be_hidden()
                        body=action('[data-hub1-execute-reconcile]','hub1_direct_execute_reconcile')
                        rid=body['provider_execution']['reconciliation']['job_id']
                        observed=process('hub1_direct_reconcile',rid)
                        assert observed['status']=='target_observed' and not observed['application_attribution_confirmed'],observed
                        expect(page.locator('[data-hub1-execute-review]')).to_be_visible(timeout=12000)
                        expect(page.locator('[data-hub1-execute-observed-terms]')).to_contain_text('петли отдельно')
                        body=action('[data-hub1-execute-review]','hub1_direct_execute_review')
                        view=body['provider_execution']
                        assert view['state']=='unknown' and view['unknown_review']['state']=='reviewed' and view['external_writes_performed'] is None,view
                        expect(page.locator('[data-hub1-execute-reviewed-time]')).to_be_visible()
                        open_card(910001)
                        expect(page.locator('[data-hub1-execute-reviewed-time]')).to_be_visible()
                        expect(page.locator('[data-hub1-execute-confirm]')).to_be_hidden()
                        expect(page.locator('[data-hub1-execute-reconcile]')).to_be_hidden()
                        assert [c['method'] for c in calls]==['get','get','update','get','get'],calls
                        # Distinct project, no reuse of prior observation or grant.
                        open_card(910002);approve()
                        expect(page.locator('[data-hub1-execute-confirm]')).to_be_hidden()
                        second_read=fresh_read();second=confirm()
                        # A distinct card authorizes exactly the same change.
                        # Queue both through the real HTTP controller before
                        # either executor starts. Interleave at the winner's
                        # provider GET, while its real MariaDB advisory lock
                        # is held; the other worker uses a separate connection.
                        open_card(910003);approve()
                        third_read=fresh_read();third=confirm()
                        assert len({first,second,third})==3 and len({first_read,second_read,third_read})==3
                        concurrent=[]
                        def contender_worker(winner):
                            # The competing worker must have its own execution-policy
                            # context, just as a separate production worker would.
                            # A nested call in the winner's GET inherits its read-only
                            # scope and is rejected before the campaign lock is tested.
                            assert worker.execution_policy.current_policy() is None
                            with pymysql.connect(host='127.0.0.1',
                                    port=int(os.environ['HUB1_TEST_MARIADB_PORT']),
                                    user='hub1_test',password='hub1_fixture_only',
                                    database='hub1_test',charset='utf8mb4',autocommit=True,
                                    cursorclass=pymysql.cursors.DictCursor,
                                    connect_timeout=5,read_timeout=20,write_timeout=20) as con:
                                # Prove this is a different server session and
                                # that the winner actually holds the native lock.
                                other=t.one(con,'SELECT CONNECTION_ID() AS id',())['id']
                                held=t.one(con,"SELECT IS_USED_LOCK('hub1_direct:77:123') AS id",())['id']
                                assert winner!=other and held==winner,(winner,other,held)
                                return process('hub1_direct_execute',third,con)
                        def contend():
                            winner=t.one(t.con,'SELECT CONNECTION_ID() AS id',())['id']
                            assert worker.execution_policy.current_policy() is not None
                            # Wait while the winner is paused inside the fake GET,
                            # retaining the real lock. Only the contender thread
                            # accesses its own connection; no policy bypass or
                            # lock/SQL mock is involved.
                            with ThreadPoolExecutor(max_workers=1) as pool:
                                concurrent.append(pool.submit(contender_worker,winner).result(timeout=30))
                        on_get.append(contend)
                        applied=process('hub1_direct_execute',second)
                        assert not on_get and len(concurrent)==1,concurrent
                        loser=concurrent[0]
                        assert loser['status']=='blocked' and loser['reason']=='campaign_execution_busy',loser
                        assert loser['write_requests']==0 and loser['read_requests']==0,loser
                        assert 'execution_attempt_started_at' not in json.loads(t.job(third)['payload_json'])
                        assert t.one(t.con,"SELECT IS_USED_LOCK('hub1_direct:77:123') AS id",())['id'] is None
                        print('C6: two separately confirmed identical Direct changes, real MariaDB lock contention, exactly one winner: OK')
                        assert applied['status']=='applied' and applied['application_verified'],applied
                        assert not applied['business_effect_measured']
                        open_card(910002)
                        expect(page.locator('[data-hub1-execute-confirm]')).to_be_hidden()
                        assert first!=second and first_read!=second_read
                        assert [c['method'] for c in calls]==['get','get','update','get','get','get','get','get','update','get'],calls
                        assert terms==['бесплатно','петли отдельно','ремонт отдельно']
                        # The verified execution is the real earlier browser
                        # request and worker receipt. Wait a simulated 20 days,
                        # with no editing of past history or time-bound grants.
                        clock_file.write_text('+0s\n')
                        clock_offset=timedelta(0)
                        check_php_clock()
                        page.clock.set_fixed_time(FixtureClock.now(timezone.utc))
                        attempt=json.loads(t.job(second)['payload_json'])['execution_attempt_started_at']
                        observed=applied['observed_at']
                        from zoneinfo import ZoneInfo
                        periods,available=effect_job._windows(attempt,observed,ZoneInfo('UTC'))
                        assert datetime.fromisoformat(available)<datetime.now(timezone.utc)
                        # Complete saved row coverage with fractional ad
                        # conversions; the source still cannot prove attribution.
                        for side in ('before','after'):
                            for day in effect_job._dates(periods[side]):
                                t.execute("INSERT INTO hub_metrics_daily(metric_date,source_code,scope_type,scope_external_id,account_external_id,campaign_external_id,impressions,clicks,spend,conversions,currency,provenance) VALUES(%s,'yandex_direct','campaign','123','direct-77','123',20,2,10,%s,'RUB','isolated_c5')",
                                          (day,'0.25' if side=='before' else '0.5'))
                        # Run an ordinary saved management plan against the
                        # native reader and validator, not a synthetic recall.
                        actor={'user_id':3,'is_admin':True,'group_id':0,'permissions':{
                            'layer_agent':True,'agent_manual_request':True,'layer_direct':True,'marketing_manage_direct':True}}
                        def subsequent_analysis(expected,owner=3,account=77,external='direct-77',objects=None):
                            request={'skill':'direct','platform':'yandex_direct','account_id':account,
                                     'account_external_id':external,'objects':['123'] if objects is None else objects,
                                     'periods':[periods['before'],periods['after']],'timezone':'UTC','no_state_save':True}
                            with patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
                                result=management.run_management(t.con,request,'Управленческий анализ',dict(actor,user_id=owner),{})
                            assert result['validation_errors']==[],result
                            assert result['execution']['new_api_requests']==0,result
                            step=next(s for s in result['execution']['steps'] if s['capability']==experience.CAPABILITY)
                            records=[x for x in result['evidence']['records'] if x.get('kind')=='approved_experience']
                            assert len(records)==expected,(step,records)
                            if expected:
                                assert step['status']=='ok',step
                                assert 'Утверждённое наблюдение по кампании' in result['answer'],result['answer']
                                assert records[0]['data']['experience']['assessment']==assessment
                                assert 'approved_experience' in result['strategy_review']
                            else:
                                assert 'Утверждённое наблюдение по кампании' not in result['answer'],result['answer']
                        open_card(910002)
                        expect(page.locator('[data-hub1-effect-request]')).to_be_visible()
                        body=action('[data-hub1-effect-request]','hub1_direct_effect_request')
                        assessment=process('hub1_direct_effect',body['provider_effect']['effect_job_id'])
                        assert assessment['status']=='unverified' and assessment['memory_eligible'],assessment
                        assert assessment['quality']['rows_read']==14 and assessment['quality']['day_rows_complete'],assessment
                        assert not assessment['quality']['import_completeness_proven'],assessment
                        assert assessment['confirmed_contacts'] is None and not assessment['causal_effect_established'],assessment
                        assert not assessment['external_reads_performed'] and not assessment['external_writes_performed'],assessment
                        conversions=next(m for m in assessment['metrics'] if m['code']=='conversions')
                        assert (conversions['before']['value'],conversions['after']['value'],conversions['delta'])==('1.7500','3.5000',None),conversions
                        expect(page.locator('[data-hub1-experience-approve]')).to_be_visible(timeout=12000)
                        expect(page.locator('[data-hub1-effect-saved-experience]')).to_be_hidden()
                        subsequent_analysis(0)
                        body=action('[data-hub1-experience-approve]','hub1_direct_experience_decide')
                        assert body['provider_effect']['experience']['status']=='approved',body
                        expect(page.locator('[data-hub1-effect-saved-experience]')).to_be_visible()
                        open_card(910002)
                        expect(page.locator('[data-hub1-effect-saved-experience]')).to_contain_text('Утверждённое наблюдение (не правило)')
                        subsequent_analysis(1)
                        subsequent_analysis(0,owner=4)
                        subsequent_analysis(0,account=88,external='foreign-direct')
                        subsequent_analysis(0,objects=['501'])
                        body=action('[data-hub1-experience-revoke]','hub1_direct_experience_decide')
                        assert body['provider_effect']['experience']['status']=='revoked',body
                        open_card(910002)
                        expect(page.locator('[data-hub1-effect-saved-experience]')).to_be_hidden()
                        subsequent_analysis(0)
                        assert len(calls)==10,calls
                        print('Native saved effect → explicit browser approval → validated scoped management recall → revoke: OK')
                        assert not errors,errors
                        assert not blocked,blocked
                        context.close()
                    finally:browser.close()
            except BaseException:
                stream.flush();print(log.read_text(errors='replace')[-16000:]);raise
            finally:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
    reviews=t.many("SELECT id,payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_unknown_review' AND actor_user_id=3")
    assert len(reviews)==1,reviews
    assert not json.loads(reviews[0]['payload_json'])['application_attribution_confirmed']
    attempts=t.many("SELECT id,payload_json FROM hub_agent_action_log WHERE action_type='hub1_direct_write_attempt' AND actor_user_id=3 ORDER BY id")
    assert len(attempts)==2 and attempts[0]['id']<reviews[0]['id']<attempts[1]['id'],attempts
    assert [t.job(i)['payload_json'] for i in (910001,910002,910003)]==original_jobs
    print('Chromium/MariaDB C5: approval → exact read → unknown → observed → human review → separate new approval/read/write: OK')
