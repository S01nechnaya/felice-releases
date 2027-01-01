"""C3: actual staged Yandex collectors, native SQL, replaced report transport."""
import json
from decimal import Decimal
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import unified_agent as worker


def verify_yandex_import_lifecycle(t):
    con=t.con
    # The published Direct daily table has NOT NULL numeric columns. The
    # Metrica fixture follows the native collector's SQL column contract.
    # No production database or credential is opened.
    ddl="""
    ALTER TABLE hub_accounts ADD COLUMN IF NOT EXISTS status VARCHAR(32) DEFAULT 'configured';
    CREATE TABLE hub_sources(code VARCHAR(40) PRIMARY KEY,status VARCHAR(32),last_sync_at DATETIME);
    CREATE TABLE hub_source_connections(source_code VARCHAR(40),account_id BIGINT,
        connector_type VARCHAR(80),status VARCHAR(32),credential_ref VARCHAR(100),
        settings_json LONGTEXT,last_success_at DATETIME,last_error TEXT,
        PRIMARY KEY(source_code,account_id,connector_type));
    CREATE TABLE hub_campaigns(source_code VARCHAR(40),account_id BIGINT,external_id VARCHAR(160),
        name VARCHAR(255),status VARCHAR(32),enabled INT,settings_json LONGTEXT,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(source_code,external_id));
    CREATE TABLE hub_metrics_daily(metric_date DATE NOT NULL,source_code VARCHAR(40) NOT NULL,
        scope_type VARCHAR(20) NOT NULL,scope_external_id VARCHAR(160) NOT NULL,
        account_external_id VARCHAR(160) NOT NULL DEFAULT '',campaign_external_id VARCHAR(160) NOT NULL DEFAULT '',
        impressions BIGINT NOT NULL DEFAULT 0,views BIGINT NOT NULL DEFAULT 0,clicks BIGINT NOT NULL DEFAULT 0,
        contacts BIGINT NOT NULL DEFAULT 0,leads BIGINT NOT NULL DEFAULT 0,qualified_leads BIGINT NOT NULL DEFAULT 0,
        conversions DECIMAL(18,4) NOT NULL DEFAULT 0,orders DECIMAL(18,4) NOT NULL DEFAULT 0,
        spend DECIMAL(18,2) NOT NULL DEFAULT 0,revenue DECIMAL(18,2) NOT NULL DEFAULT 0,
        profit DECIMAL(18,2) NOT NULL DEFAULT 0,currency VARCHAR(12) NOT NULL DEFAULT 'RUB',
        provenance VARCHAR(80) NOT NULL DEFAULT '',source_updated_at DATETIME NULL,
        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(metric_date,source_code,scope_type,scope_external_id));
    CREATE TABLE hub_yandex_metrica_counters(account_id BIGINT,counter_id BIGINT,selected INT,
        name VARCHAR(255),site VARCHAR(255),PRIMARY KEY(account_id,counter_id));
    CREATE TABLE hub_yandex_metrica_goals(account_id BIGINT,counter_id BIGINT,goal_id BIGINT,
        name VARCHAR(255),goal_type VARCHAR(64),status VARCHAR(32),
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(account_id,counter_id,goal_id));
    CREATE TABLE hub_yandex_metrica_daily(metric_date DATE,account_id BIGINT,counter_id BIGINT,
        visits BIGINT NOT NULL,users BIGINT NOT NULL,pageviews BIGINT NOT NULL,
        bounce_rate DECIMAL(12,4) NOT NULL,goal_reaches BIGINT NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(metric_date,account_id,counter_id));
    CREATE TABLE hub_yandex_metrica_goal_daily(metric_date DATE,account_id BIGINT,counter_id BIGINT,
        goal_id BIGINT,reaches BIGINT NOT NULL,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        PRIMARY KEY(metric_date,account_id,counter_id,goal_id));
    """
    for stmt in ddl.split(';'):
        if stmt.strip():t.execute(stmt)
    t.execute("INSERT INTO hub_sources VALUES('yandex_direct','configured',NULL)")
    t.execute("INSERT INTO hub_accounts(id,external_id,name,source_code,enabled,status) VALUES "
              "(77,'direct-77','Test Direct','yandex_direct',1,'configured'),"
              "(88,'foreign-direct','Foreign Direct','yandex_direct',1,'configured')")
    for connector in ('yandex_direct_live_api','yandex_metrica_live_api'):
        t.execute("INSERT INTO hub_source_connections VALUES('yandex_direct',77,%s,'configured','fixture',%s,NULL,NULL)",
                  (connector,json.dumps({'counter_selected_explicitly':True})))
    t.execute("INSERT INTO hub_yandex_metrica_counters VALUES(77,701,1,'Selected','https://kitchen.felice.ru'),"
              "(77,702,0,'Not selected','other.example'),(88,703,1,'Foreign','foreign.example')")
    t.execute("INSERT INTO hub_yandex_metrica_daily(metric_date,account_id,counter_id,visits,users,pageviews,bounce_rate,goal_reaches) "
              "VALUES('2026-11-20',88,703,100,100,100,0,100)")
    state={'bad_direct':False,'bad_query':False,'bad_metrica':False,'strategy':'HIGHEST_POSITION','review_strategy':False}
    calls=[]
    def campaigns(token,login):
        t.assertEqual((token,login),('fixture-token','fixture-login'))
        result={'Id':501,'Name':'Кухни на заказ — поиск','NegativeKeywords':{'Items':['шкафы бесплатно']},
                'State':'ON','Status':'ACCEPTED','Type':'TEXT_CAMPAIGN','Currency':'RUB',
                'TextCampaign':{'BiddingStrategy':{'Search':{'BiddingStrategyType':state['strategy']}}}}
        if state.get('budget'):
            result['TextCampaign']['BiddingStrategy']['Search']['AverageCpa']={'WeeklySpendLimit':12000000001}
            result['TextCampaign']['BiddingStrategy']['Network']={'BiddingStrategyType':'AVERAGE_CPC',
                'AverageCpc':{'BudgetType':'CUSTOM_PERIOD_BUDGET','CustomPeriodBudget':{
                    'SpendLimit':25000000000,'StartDate':'2026-11-20','EndDate':'2026-11-30','AutoContinue':'NO'}}}
        return [result]
    def direct(token,login,a,b,*,geography=False):
        if geography:
            calls.append(('geography',a,b))
            return ('Date\tCampaignId\tImpressions\tClicks\tCost\tConversions\tLocationOfPresenceId\tLocationOfPresenceName\n'
                    f'{a}\t501\t10\t2\t20.50\t'+('4' if state['review_strategy'] else '0')+'\t172\tУфа\n'
                    f'{b}\t501\t15\t3\t'+('30.49' if state.get('bad_geo') else '30.50')+'\t1.25\t54\tЕкатеринбург\n')
        calls.append(('direct',a,b))
        return ('Date\tCampaignId\tImpressions\tClicks\tCost\tConversions\n'
                f'{a}\t501\t10\t2\t20.50\t'+('4' if state['review_strategy'] else '0')+'\n'
                f'{b}\t501\t15\t3\t30.50\t'+('--' if state['bad_direct'] else '1.25')+'\n')
    def queries(token,login,a,b):
        calls.append(('queries',a,b))
        if state.get('text_review'):
            return ('Date\tCampaignId\tImpressions\tClicks\tCost\tConversions\tAdGroupId\tAdGroupName\tQuery\tMatchedKeyword\tMatchType\tCampaignName\n'
                    f'{a}\t501\t3\t1\t5.50\t0\t601\tКухни\tкухни на заказ\tкухни на заказ\tEXACT\tКухни на заказ — поиск\n')
        return ('Date\tCampaignId\tImpressions\tClicks\tCost\tConversions\tAdGroupId\tQuery\tMatchedKeyword\tMatchType\tCampaignName\n'
                f'{a}\t501\t3\t1\t5.50\t'+('--' if state['bad_query'] else '0.5')+'\t601\tпетли для мебели купить\tкухни на заказ\tEXACT\tКухни на заказ — поиск\n')
    def metrica(method,url,headers):
        t.assertEqual(method,'GET')
        t.assertEqual(headers,{'Authorization':'OAuth fixture-token'})
        u=urlparse(url)
        if '/management/v1/counter/' in u.path:
            t.assertTrue(u.path.endswith('/701/goals'))
            calls.append(('goals',701))
            return {'goals':[{'id':i,'name':f'goal-{i}'} for i in range(1,17)]}
        q=parse_qs(u.query)
        t.assertEqual(q['ids'],['701'])
        a,b=q['date1'][0],q['date2'][0]
        fields=q['metrics'][0].split(',')
        calls.append(('metrica',tuple(fields),a,b))
        if fields[0]=='ym:s:visits':
            aa,bb=[2,2,3,0],[3,2,5,12.5]
        else:
            aa,bb=[0]*len(fields),[1]*len(fields)
            if state.get('goal_drop') and 'ym:s:goal16reaches' in fields:
                index=fields.index('ym:s:goal16reaches')
                aa[index],bb[index]=3,0
            if state['bad_metrica'] and fields==['ym:s:goal16reaches']:
                bb=[]
        return {'sampled':False,'total_rows':2,'data':[
            {'dimensions':[{'name':a}],'metrics':aa},
            {'dimensions':[{'name':b}],'metrics':bb}]}
    def connection(name):
        return t.one(con,"SELECT status,last_success_at,last_error FROM hub_source_connections WHERE account_id=77 AND connector_type=%s",(name,))
    def rows():
        return (t.many("SELECT * FROM hub_metrics_daily ORDER BY metric_date"),
                t.many("SELECT * FROM hub_yandex_search_query_daily ORDER BY metric_date"),
                t.many("SELECT * FROM hub_yandex_metrica_daily ORDER BY account_id,metric_date"),
                t.many("SELECT * FROM hub_yandex_metrica_goal_daily ORDER BY metric_date,goal_id"))

    # Exercise the actual existing Campaigns.get request and its fallback,
    # with a replaced transport; no new API endpoint or credential.
    campaign_calls=[]
    def campaign_transport(method,url,headers,body):
        t.assertEqual(method,'POST')
        t.assertTrue(url.endswith('/campaigns'))
        t.assertEqual(body['method'],'get')
        t.assertIn('Currency',body['params']['FieldNames'])
        campaign_calls.append(body)
        if len(campaign_calls)==1:
            raise RuntimeError('HTTP 400 fixture unsupported nested fields')
        return {'result':{'Campaigns':[{'Id':501,'Currency':'RUB','Type':'TEXT_CAMPAIGN'}]}}
    with patch.object(worker,'_http_json',side_effect=campaign_transport):
        fallback=worker._direct_campaigns('fixture-token','fixture-login')
    t.assertEqual(len(campaign_calls),2)
    t.assertIn('TextCampaignFieldNames',campaign_calls[0]['params'])
    t.assertNotIn('TextCampaignFieldNames',campaign_calls[1]['params'])
    t.assertEqual(fallback[0]['Currency'],'RUB')

    with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
         patch.object(worker,'_yandex_cred',return_value={'token':'fixture-token','client_login':'fixture-login'}), \
         patch.object(worker,'_direct_campaigns',side_effect=campaigns), \
         patch.object(worker,'_direct_report_tsv',side_effect=direct), \
         patch.object(worker,'_direct_keywords',return_value=[]), \
         patch.object(worker,'_direct_search_query_report_tsv',side_effect=queries), \
         patch.object(worker,'_http_json',side_effect=metrica):
        result=worker.sync_yandex_live(con,days=2)
        t.assertEqual(result,{'direct_rows':2,'metrica_rows':2,'errors':[]})
        direct_rows, query_rows, metrica_rows, goals_rows=rows()
        t.assertEqual([x['conversions'] for x in direct_rows],[Decimal(0),Decimal('1.25')])
        t.assertEqual([x['conversions'] for x in query_rows],[Decimal('.5')])
        t.assertEqual([x['goal_reaches'] for x in metrica_rows if x['account_id']==77],[0,16])
        t.assertEqual(len(goals_rows),32)
        t.assertEqual([x['goal_reaches'] for x in metrica_rows if x['account_id']==88],[100])
        t.assertEqual(connection('yandex_direct_live_api')['status'],'live')
        t.assertEqual(connection('yandex_metrica_live_api')['status'],'live')
        # Native campaign snapshot contains the separate, reconciled presence
        # report. It must not produce extra daily totals or imply targeting.
        from hub1_yandex_import import saved_geography_snapshot
        def geo_snapshot():
            raw=t.one(con,"SELECT settings_json FROM hub_campaigns WHERE account_id=77 AND external_id='501'")['settings_json']
            return saved_geography_snapshot(json.loads(raw).get('direct_geography_snapshot'))
        geo=geo_snapshot()
        t.assertIsNotNone(geo)
        t.assertEqual([(x['region_id'],x['spend']) for x in geo['regions']],
                      [('172','20.50'),('54','30.50')])
        t.assertEqual(geo['saved_days'],[str(x['metric_date']) for x in direct_rows])
        t.assertTrue(any(x[0]=='geography' for x in calls))
        t.assertEqual(len(direct_rows),2)
        # A missing conversion or final goal cell must not update a previous
        # measurement, even when earlier cells/chunks were valid.
        state.update(bad_direct=True,bad_metrica=True)
        before=rows()
        old_direct=connection('yandex_direct_live_api')
        old_metrica=connection('yandex_metrica_live_api')
        bad=worker.sync_yandex_live(con,days=2)
        t.assertEqual((bad['direct_rows'],bad['metrica_rows']), (0,0))
        t.assertEqual(len(bad['errors']),2)
        t.assertEqual(rows(),before)
        for name,old,reason in (
                ('yandex_direct_live_api',old_direct,'Conversions'),
                ('yandex_metrica_live_api',old_metrica,'missing daily metric cells')):
            new=connection(name)
            t.assertEqual(new['status'],'error')
            t.assertEqual(new['last_success_at'],old['last_success_at'])
            t.assertIn(reason,new['last_error'])
        # Valid daily campaigns still refresh if only optional query report is
        # incomplete; the query data are not refreshed and the warning is stored.
        state.update(bad_direct=False,bad_metrica=False,bad_query=True)
        a,b=str(direct_rows[0]['metric_date']),str(direct_rows[-1]['metric_date'])
        query_before=rows()[1]
        recovery=worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        t.assertEqual((recovery['rows'],recovery['query_rows']),(2,0))
        t.assertIn('Conversions',recovery['warnings'][0])
        t.assertEqual(rows()[1],query_before)
        t.assertEqual(connection('yandex_direct_live_api')['status'],'live')
        t.assertIn('search_queries',connection('yandex_direct_live_api')['last_error'])
        state['bad_query']=False
        recovery=worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        t.assertEqual(recovery['query_rows'],1)
        t.assertIsNone(connection('yandex_direct_live_api')['last_error'])
        # A mismatched geographical report must not contaminate the native
        # campaign totals, retain a stale observation, or report a success.
        state['bad_geo']=True
        recovery=worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        t.assertEqual((recovery['rows'],recovery['geography_campaigns']),(2,0))
        t.assertIsNone(geo_snapshot())
        t.assertIn('geography:',connection('yandex_direct_live_api')['last_error'])
        t.assertEqual(len(rows()[0]),2)
        state['bad_geo']=False
        recovery=worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        t.assertEqual(recovery['geography_campaigns'],1)
        t.assertIsNotNone(geo_snapshot())
        t.assertIsNone(connection('yandex_direct_live_api')['last_error'])
        # All report calls used only the replaced transport and selected counter.
        t.assertTrue(any(x[0]=='goals' for x in calls))

        # The same imported campaign rows must now be usable by the account reader.
        import agent_management_readers as readers
        import agent_hub1_strategy as strategy
        sc={'domain':'direct','source':'yandex_direct','account_id':77,'account_external_id':'direct-77',
            'objects':[],'counter_ids':['701'],'goal_ids':[],
            'periods':[{'from':a,'to':a},{'from':b,'to':b}]}
        session=readers.ReadSession(con,budget={'max_rows':200,'max_queries':30,'per_query_rows':100})
        saved=readers.direct_metrics(session,sc)
        metrica_saved=readers.metrica_metrics(session,sc)
        geo_read=readers.direct_campaigns(session,sc)
        geo_record=next(x for x in geo_read['records'] if str(x['object_id'])=='501')
        t.assertEqual(json.loads(geo_record['data']['geography_observation_json']),geo_snapshot())
        cv=[m for m in saved['metrics'] if m['name']=='conversions']
        t.assertEqual([m['value'] for m in cv],[0,1.25])
        t.assertTrue(all(m['coverage']['saved_calendar_complete'] for m in cv))
        t.assertTrue(all(not m['coverage']['complete'] for m in cv))
        evidence={'execution':{'request_scope':sc,'scope_hash':'native-import','steps':[]},
                  'evidence':{'metrics':saved['metrics']+metrica_saved['metrics'],'records':[]}}
        draft=lambda *args: {'code':args[0],'status':'draft'}
        review=strategy.build(evidence,lambda *args:None,lambda *args:[],lambda *args:[],draft)
        t.assertIn('0 → 1.25 (+1.25)',review['headline'])
        t.assertIn('0 → 16 (+16)',review['headline'])
        t.assertNotIn('verified_direct_contacts',review)
        t.assertEqual(len(rows()[0]),2)

        # Ordinary authorized account request, not manually assembled evidence.
        # Missing unrelated metadata readers may remain partial, but the
        # valid account and selected counter must reach the actual answer.
        import agent_management as management
        request=dict(sc,no_state_save=True)
        actor={'user_id':1,'is_admin':True,'permissions':{}}
        scope=management.scope_for_request(request)
        outcome=management.run_management(con,request,
            'Сравни сохранённые показатели Директа и Метрики за два периода.',
            actor,{},context={'no_state_save':True,
                              'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}})
        t.assertEqual(outcome['validation_errors'],[],outcome.get('answer'))
        t.assertEqual(management.validate_execution(outcome,scope,1),[])
        t.assertNotEqual(outcome['status'],'error')
        actual=outcome['strategy_review']
        t.assertIn('0 → 1.25 (+1.25)',actual['headline'])
        t.assertIn('0 → 16 (+16)',actual['headline'])
        t.assertIn('сумма сохранённых кампаний',actual['headline'])
        t.assertNotIn('verified_direct_contacts',actual)
        t.assertIn('0 → 1.25 (+1.25)',outcome['answer'])
        t.assertEqual(len(rows()[0]),2)

        # Native kitchen project must be based on the actual imported query,
        # settings and selected site, not a synthetic strategy record.
        projects=[p['hub1_proposal'] for p in actual['priorities'] if p.get('hub1_proposal')]
        t.assertEqual(len(projects),1,actual)
        project=projects[0]
        t.assertEqual(project['object_id'],'501')
        t.assertEqual(project['before'],{'negative_keywords':['шкафы бесплатно']})
        t.assertEqual(project['after'],{'negative_keywords':['шкафы бесплатно','петли для мебели купить']})
        t.assertFalse(project['can_execute'])
        proof={r['evidence_id']:r for r in outcome['evidence']['records']}
        t.assertEqual({proof[r]['kind'] for r in project['evidence_refs']},
                      {'site_binding','campaign_settings_snapshot','search_query'})
        binding=next(proof[r] for r in project['evidence_refs'] if proof[r]['kind']=='site_binding')
        t.assertEqual(str(binding['data']['counter_id']),'701')
        t.assertEqual(binding['data']['site'],'https://kitchen.felice.ru')

        # Persist an ordinary owned case and run its actual queued follow-up
        # through the existing worker. Render the saved question and its
        # normalized case with the same PHP route used for Avito.
        import agent_management_cases as cases
        import agent_management_host as host
        import subprocess
        from pathlib import Path
        checkpoint=t.start_job(90)
        owned=management.run_management(con,dict(request,no_state_save=False),
            'Проверь поисковые запросы кухни и сравни показатели рекламы.',
            actor,{},context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},
            checkpoint=checkpoint)
        t.assertEqual(management.validate_execution(owned,scope,1),[])
        t.finish_job(90)
        case=cases.save_analysis(con,1,90,owned,{'mode':'saved_only'})
        jid=91
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        observations=rows()
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],scope,1),[])
        saved_project=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities']
                           if p.get('hub1_proposal'))
        t.assertEqual(saved_project['proposal_id'],project['proposal_id'])
        t.assertEqual(saved_project['before'],project['before'])
        t.assertEqual(saved_project['after'],project['after'])
        t.assertFalse(saved_project['can_execute'])
        t.assertEqual(rows(),observations)
        script=Path(__file__).with_name('php_cross_review_lifecycle.php')
        def render(owner):
            output=subprocess.run(['php',str(script),str(t.php_fixture_root),'render_native'],
                input=json.dumps({'job_id':jid,'uid':owner,'admin':True,'csrf':'fixture-csrf'},ensure_ascii=False),
                text=True,capture_output=True,check=True)
            t.assertNotIn('render fallback',output.stderr)
            return output.stdout
        page=render(1)
        t.assertIn('Яндекс Директ · Объект 501',page)
        import re
        import html
        before_html=re.search(r'<strong>На момент анализа</strong><pre>(.*?)</pre>',page,re.S)
        after_html=re.search(r'<strong>Предлагается</strong><pre>(.*?)</pre>',page,re.S)
        t.assertIsNotNone(before_html)
        t.assertIsNotNone(after_html)
        before_label,before_json=html.unescape(before_html.group(1)).split('\n',1)
        after_label,after_json=html.unescape(after_html.group(1)).split('\n',1)
        t.assertEqual(before_label,'Минус-фраз сейчас: 1')
        t.assertEqual(after_label,'Добавить минус-фразу: петли для мебели купить')
        t.assertEqual(json.loads(before_json),saved_project['before'])
        t.assertEqual(json.loads(after_json),saved_project['after'])
        t.assertIn('data-hub1-review-form',page)
        t.assertIn('name="hub1_proposal_id" value="'+saved_project['proposal_id']+'"',page)
        # Direct already has a JS-updated execution form. Its disabled,
        # hidden control is deliberately present before approval, but neither
        # the saved state nor its confirmation payload may authorize execution.
        t.assertIn('data-hub1-execute-confirm disabled hidden',page)
        match=re.search(r'<script type="application/json" data-hub1-execution-state>(.*?)</script>',page,re.S)
        t.assertIsNotNone(match)
        execution=json.loads(match.group(1))
        t.assertEqual(execution['state'],'not_ready')
        t.assertFalse(execution['can_confirm'])
        t.assertIsNone(execution['confirmation_hash'])
        t.assertIsNone(execution['execute_job_id'])
        t.assertFalse(execution['write_attempted'])
        t.assertFalse(execution['external_writes_performed'])
        t.assertEqual(render(2),'')
        t.assertEqual(rows(),observations)

        # Explicit campaign and goal request: two individual goals remain
        # separate; neither the counter total nor an account total is used.
        chosen=dict(request,objects=['501'],goal_ids=['1','16'])
        chosen_scope=management.scope_for_request(chosen)
        selected=management.run_management(con,chosen,
            'Сравни кампанию 501 и цели 1 и 16 счётчика 701.',actor,{},
            context={'no_state_save':True,'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}})
        t.assertEqual(selected['validation_errors'],[],selected.get('answer'))
        t.assertEqual(management.validate_execution(selected,chosen_scope,1),[])
        compared=selected['strategy_review']['interim_marketing_comparisons']
        t.assertEqual([(c['campaign_id'],c['before_count'],c['after_count']) for c in compared if c['campaign_id']],
                      [('501',0,1.25)])
        t.assertEqual([(c['goal_id'],c['before_count'],c['after_count']) for c in compared if c['goal_id']],
                      [('1',0,1),('16',0,1)])
        t.assertTrue(all(not c['is_confirmed_contacts'] for c in compared))
        t.assertNotIn('verified_direct_contacts',selected['strategy_review'])
        t.assertIn('цель 16',selected['answer'])
        # A second native campaign observation with an independently saved
        # mode. Freeze its dates in this fixture, not in product code. The
        # first observation began before the earlier selected day. No
        # provider write or budget change.
        from datetime import date, timedelta
        old_start=(date.fromisoformat(a)-timedelta(days=2)).isoformat()
        old_end=a+' 23:59:59'
        t.execute("UPDATE hub_yandex_campaign_observations SET first_seen_at=%s,last_seen_at=%s "
                  "WHERE account_id=77 AND campaign_external_id='501'",(old_start+' 00:00:00',old_end))
        middle=(date.fromisoformat(a)-timedelta(days=1)).isoformat()
        history_scope=dict(sc,objects=['501'],periods=[{'from':middle,'to':middle}])
        history=readers.direct_history(readers.ReadSession(con,budget={'max_rows':50,'max_queries':10,'per_query_rows':30}),history_scope)
        t.assertEqual(len(history['events']),1,history)
        t.assertEqual(history['events'][0]['data']['strategy_type'],'HIGHEST_POSITION')
        t.assertFalse(history['events'][0]['history_selection_truncated'])
        state.update(strategy='AVERAGE_CPA',review_strategy=True)
        worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        t.execute("UPDATE hub_yandex_campaign_observations SET first_seen_at=%s,last_seen_at=%s "
                  "WHERE account_id=77 AND campaign_external_id='501' AND strategy_type='AVERAGE_CPA'",
                  (b+' 12:00:00',b+' 12:00:00'))
        # Isolate the strategy alternative by making the observed query
        # ambiguous; the native exclusion path was already tested above.
        t.execute("UPDATE hub_yandex_search_query_daily SET query_text='кухни и петли' WHERE account_id=77")
        strategy_request=dict(request,objects=['501'])
        strategy_scope=management.scope_for_request(strategy_request)
        before_strategy=rows()
        review=management.run_management(con,strategy_request,
            'Сравни режимы кампании 501 и предложи корректировку.',actor,{},
            context={'no_state_save':True,'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}})
        t.assertEqual(review['validation_errors'],[],review.get('answer'))
        t.assertEqual(management.validate_execution(review,strategy_scope,1),[])
        items=[p for p in review['strategy_review']['priorities'] if p.get('hub1_proposal')]
        t.assertEqual(len(items),1,review.get('strategy_review'))
        t.assertEqual(items[0]['code'],'hub1_direct_strategy_review')
        d=items[0]['hub1_proposal']
        t.assertEqual(d['before'],{'observed_strategy_type':'AVERAGE_CPA'})
        t.assertEqual(d['after'],{'strategy_type_to_review':'HIGHEST_POSITION','manual_review_only':True})
        t.assertFalse(d['can_execute'])
        t.assertEqual(len(d['evidence_refs']),8)
        t.assertIn('4 → 1.25',items[0]['rationale'])
        t.assertEqual(rows(),before_strategy)
        # Reuse the ordinary owned case / worker / PHP route for this
        # manual project as well. Unlike a negative phrase it must not
        # become an executable configuration even after preparation.
        checkpoint=t.start_job(92)
        owned=management.run_management(con,dict(strategy_request,no_state_save=False),
            'Сравни режимы кампании 501 и предложи корректировку.',actor,{},
            context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},checkpoint=checkpoint)
        t.assertEqual(management.validate_execution(owned,strategy_scope,1),[])
        t.finish_job(92)
        case=cases.save_analysis(con,1,92,owned,{'mode':'saved_only'})
        jid=93
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],strategy_scope,1),[])
        stored=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities']
                    if p.get('hub1_proposal'))
        t.assertEqual(stored['proposal_id'],d['proposal_id'])
        t.assertEqual(stored['before'],d['before'])
        t.assertEqual(stored['after'],d['after'])
        t.assertFalse(stored['can_execute'])
        page=render(1)
        t.assertIn('Сохранённое наблюдение режима: AVERAGE_CPA',page)
        t.assertIn('Ручная проверка ранее наблюдавшегося режима: HIGHEST_POSITION',page)
        t.assertIn('Не переключать стратегию по этому наблюдению',page)
        t.assertIn('name="hub1_proposal_id" value="'+stored['proposal_id']+'"',page)
        t.assertEqual(render(2),'')
        t.assertNotIn('data-hub1-execute-confirm',page)
        t.assertNotIn('data-hub1-execution-state',page)
        t.assertEqual(rows(),before_strategy)
        # No distinct observed earlier mode: the same imported spend and
        # conversion facts can ground an independent, manual budget review.
        # Remove only synthetic history in this fixture; do not model an API write.
        t.execute("DELETE FROM hub_yandex_campaign_observations WHERE account_id=77 AND campaign_external_id='501' AND strategy_type='HIGHEST_POSITION'")
        state['budget']=True
        worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        # The new import restores the provider query. Keep the same ambiguous
        # fixture as in the strategy-review test; the proven negative query
        # legitimately has priority over a manual budget review.
        t.execute("UPDATE hub_yandex_search_query_daily SET query_text='кухни и петли' WHERE account_id=77")
        # Re-import with budget settings creates a new native observation of
        # the same active mode, not a second prior strategy.
        before_budget=rows()
        budget_data=t.one(con,"SELECT settings_json FROM hub_campaigns WHERE account_id=77 AND external_id='501'")
        snapshot=json.loads(budget_data['settings_json'])['direct_budget_snapshot']
        t.assertEqual([x['amount_micros'] for x in snapshot['limits']],[12000000001,25000000000])
        checkpoint=t.start_job(94)
        budget_review=management.run_management(con,dict(strategy_request,no_state_save=False),
            'Оцени расход и бюджет кампании 501.',actor,{},
            context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},checkpoint=checkpoint)
        t.assertEqual(budget_review['validation_errors'],[],budget_review.get('answer'))
        t.assertEqual(management.validate_execution(budget_review,strategy_scope,1),[])
        t.finish_job(94)
        bp=next(p for p in budget_review['strategy_review']['priorities'] if p.get('hub1_proposal'))
        t.assertEqual(bp['code'],'hub1_direct_budget_review')
        bd=bp['hub1_proposal']
        t.assertEqual(Decimal(bd['before']['observed_spend_rub']),Decimal('30.50'))
        t.assertEqual(Decimal(bd['after']['comparison_spend_rub']),Decimal('20.50'))
        t.assertIsNone(bd['before']['configured_budget_rub'])
        t.assertIsNone(bd['after']['configured_budget_rub'])
        t.assertEqual(len(bd['evidence_refs']),7)
        t.assertEqual(bd['before']['observed_channel_limits'],snapshot)
        case=cases.save_analysis(con,1,94,budget_review,{'mode':'saved_only'})
        jid=95
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],strategy_scope,1),[])
        stored_budget=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities']
                           if p.get('hub1_proposal'))
        t.assertEqual(stored_budget['proposal_id'],bd['proposal_id'])
        t.assertEqual(stored_budget['after'],bd['after'])
        t.assertFalse(stored_budget['can_execute'])
        page=render(1)
        t.assertIn('Поиск: 12000.000001 RUB в неделю',page)
        t.assertIn('РСЯ: 25000 RUB за 2026-11-20 — 2026-11-30',page)
        t.assertIn('Общий настроенный бюджет неизвестен',page)
        t.assertIn('Не новый лимит',page)
        t.assertIn('Ручная оценка расхода, не изменение бюджета',page)
        t.assertIn('name="hub1_proposal_id" value="'+bd['proposal_id']+'"',page)
        t.assertNotIn('data-hub1-execute-confirm',page)
        t.assertNotIn('data-hub1-execution-state',page)
        t.assertEqual(render(2),'')
        t.assertEqual(rows(),before_budget)
        # Restore the independent advertising comparison fixture before the
        # following existing site-binding negative test.
        state.update(strategy='HIGHEST_POSITION',review_strategy=False,budget=False)
        worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        budget_data=t.one(con,"SELECT settings_json FROM hub_campaigns WHERE account_id=77 AND external_id='501'")
        t.assertIsNone(json.loads(budget_data['settings_json'])['direct_budget_snapshot'])

        # A complete exact-window presence report grounds a specific manual
        # geographic review. Keep the existing negative-query priority and
        # make that independent test query ambiguous in this fixture.
        t.execute("UPDATE hub_yandex_search_query_daily SET query_text='кухни и петли' WHERE account_id=77")
        geography_request=dict(request,objects=['501'],periods=[{'from':a,'to':b}])
        geography_scope=management.scope_for_request(geography_request)
        before_geo=rows()
        checkpoint=t.start_job(96)
        geography_review=management.run_management(con,dict(geography_request,no_state_save=False),
            'Проверь географию кампании 501.',actor,{},
            context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},checkpoint=checkpoint)
        t.assertEqual(geography_review['validation_errors'],[],geography_review.get('answer'))
        t.assertEqual(management.validate_execution(geography_review,geography_scope,1),[])
        t.finish_job(96)
        gp=next(p for p in geography_review['strategy_review']['priorities'] if p.get('hub1_proposal'))
        t.assertEqual(gp['code'],'hub1_direct_geography_review')
        gd=gp['hub1_proposal']
        t.assertEqual(gd['before']['observed_presence_region']['region_id'],'172')
        t.assertEqual(gd['before']['comparison_presence_region']['region_id'],'54')
        t.assertEqual(gd['after']['presence_region_id_to_review'],'172')
        t.assertIsNone(gd['before']['configured_targeting_region_ids'])
        t.assertIsNone(gd['after']['configured_targeting_region_ids'])
        t.assertEqual(len(gd['evidence_refs']),7)
        t.assertFalse(gd['can_execute'])
        t.assertIn('не подтверждённые обращения',gp['rationale'])
        case=cases.save_analysis(con,1,96,geography_review,{'mode':'saved_only'})
        jid=97
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],geography_scope,1),[])
        stored_geo=next(p['hub1_proposal'] for p in payload['management_run']['strategy_review']['priorities']
                        if p.get('hub1_proposal'))
        t.assertEqual(stored_geo['proposal_id'],gd['proposal_id'])
        t.assertEqual(stored_geo['before'],gd['before'])
        t.assertEqual(stored_geo['after'],gd['after'])
        t.assertFalse(stored_geo['can_execute'])
        page=render(1)
        t.assertIn('Уфа (ID 172): 2 кликов, 20.50 ₽, 0 конверсий.',page)
        t.assertIn('Екатеринбург (ID 54): 3 кликов, 30.50 ₽, 1.25 конверсий.',page)
        t.assertIn('Настройки геотаргетинга неизвестны',page)
        t.assertIn('Ручная проверка географии: Уфа (ID 172)',page)
        t.assertIn('Не исключать регион по этому наблюдению',page)
        t.assertIn('name="hub1_proposal_id" value="'+gd['proposal_id']+'"',page)
        t.assertNotIn('data-hub1-execute-confirm',page)
        t.assertNotIn('data-hub1-execution-state',page)
        t.assertEqual(render(2),'')
        t.assertEqual(rows(),before_geo)
        # An independently changed daily observation invalidates the region
        # comparison instead of allowing an old campaign snapshot to win.
        t.execute("UPDATE hub_metrics_daily SET spend=spend+1 WHERE source_code='yandex_direct' AND scope_type='campaign' AND scope_external_id='501' AND metric_date=%s",(a,))
        inconsistent=management.run_management(con,geography_request,'Проверь географию кампании 501.',
            actor,{},context={'no_state_save':True,'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}})
        t.assertEqual(inconsistent['validation_errors'],[],inconsistent.get('answer'))
        t.assertFalse(any(p.get('code')=='hub1_direct_geography_review' for p in inconsistent['strategy_review']['priorities']))
        t.execute("UPDATE hub_metrics_daily SET spend=spend-1 WHERE source_code='yandex_direct' AND scope_type='campaign' AND scope_external_id='501' AND metric_date=%s",(a,))
        # Re-import a selected goal decline with the real saved reader. No
        # campaign attribution or goal trigger configuration is fabricated.
        state['goal_drop']=True
        worker.sync_yandex_metrica_live(con,77,date_from=a,date_to=b)
        goal_request=dict(request,objects=['501'],goal_ids=['16'])
        goal_scope=management.scope_for_request(goal_request)
        before_goal=rows()
        checkpoint=t.start_job(98)
        goal_review=management.run_management(con,dict(goal_request,no_state_save=False),
            'Проверь цель 16 счётчика 701 для кампании 501.',actor,{},
            context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},checkpoint=checkpoint)
        t.assertEqual(goal_review['validation_errors'],[],goal_review.get('answer'))
        t.assertEqual(management.validate_execution(goal_review,goal_scope,1),[])
        t.finish_job(98)
        goal_priorities=goal_review['strategy_review']['priorities']
        goal_project=next((x for x in goal_priorities if x.get('code')=='hub1_metrica_goal_review'),None)
        t.assertIsNotNone(goal_project,goal_review['evidence']['metrics'])
        gd=goal_project['hub1_proposal']
        t.assertEqual((gd['before']['earlier_reaches'],gd['before']['later_reaches']),(3,0))
        t.assertEqual(gd['before']['counter_id'],'701')
        t.assertEqual(gd['before']['goal_id'],'16')
        t.assertFalse(gd['before']['campaign_attribution_verified'])
        t.assertFalse(gd['can_execute'])
        case=cases.save_analysis(con,1,98,goal_review,{'mode':'saved_only'})
        jid=99
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],goal_scope,1),[])
        stored=next(x['hub1_proposal'] for x in payload['management_run']['strategy_review']['priorities']
                    if x.get('code')=='hub1_metrica_goal_review')
        t.assertEqual(stored['proposal_id'],gd['proposal_id'])
        page=render(1)
        t.assertIn('Счётчик 701, цель 16: 3 → 0 достижений',page)
        t.assertIn('Ручная проверка срабатывания цели 16',page)
        t.assertIn('Условие цели неизвестно',page)
        t.assertNotIn('data-hub1-execute-confirm',page)
        t.assertEqual(render(2),'')
        t.assertEqual(rows(),before_goal)
        state['goal_drop']=False
        worker.sync_yandex_metrica_live(con,77,date_from=a,date_to=b)
        # Reuse the same native query report and actual group fields. The
        # report has no ad ID or text: the card is a new manual variant.
        state['text_review']=True
        worker.sync_yandex_direct_live(con,77,date_from=a,date_to=b)
        text_request=dict(request,objects=['501'],periods=[{'from':a,'to':a}])
        text_scope=management.scope_for_request(text_request)
        before_text=rows()
        checkpoint=t.start_job(100)
        text_review=management.run_management(con,dict(text_request,no_state_save=False),
            'Подготовь вариант текста для группы кампании 501.',actor,{},
            context={'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}},checkpoint=checkpoint)
        t.assertEqual(text_review['validation_errors'],[],text_review.get('answer'))
        t.assertEqual(management.validate_execution(text_review,text_scope,1),[])
        t.finish_job(100)
        draft=next((x for x in text_review['strategy_review']['priorities']
                    if x.get('code')=='hub1_direct_ad_text_variant'),None)
        t.assertIsNotNone(draft,text_review['evidence']['records'])
        td=draft['hub1_proposal']
        t.assertEqual(td['before']['adgroup_id'],'601')
        t.assertEqual(td['before']['observed_query'],'кухни на заказ')
        t.assertIsNone(td['before']['current_ad_id'])
        t.assertIsNone(td['before']['current_text'])
        t.assertTrue(td['after']['new_variant_not_existing_ad'])
        t.assertFalse(td['can_execute'])
        case=cases.save_analysis(con,1,100,text_review,{'mode':'saved_only'})
        jid=101
        t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) VALUES (%s,1,'user_request','pending',%s)",
                  (jid,json.dumps({'text':'Продолжи анализ Директа','case_id':case['id'],
                                   'actor_context':actor},ensure_ascii=False)))
        with patch.object(worker,'_interpret_question_impl',return_value={
                'skill':'unknown','intent':'management_insight','needs_clarification':False}), \
             patch.object(host,'_services',return_value={}), \
             patch.object(worker,'agent_policy',return_value={'level':0}), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('unexpected action')), \
             patch.object(worker,'sync_all',side_effect=AssertionError('unexpected refresh')), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            t.assertEqual(worker.process_jobs(con),1)
        job=t.job(jid)
        t.assertEqual(job['status'],'done',job['error_text'])
        payload=json.loads(job['payload_json'])
        t.assertTrue(payload['answer_validation']['publishable'])
        t.assertEqual(management.validate_execution(payload['management_run'],text_scope,1),[])
        stored=next(x['hub1_proposal'] for x in payload['management_run']['strategy_review']['priorities']
                    if x.get('code')=='hub1_direct_ad_text_variant')
        t.assertEqual(stored['proposal_id'],td['proposal_id'])
        t.assertEqual(stored['after'],td['after'])
        page=render(1)
        t.assertIn('Группа 601, сохранённая строка',page)
        t.assertIn('Текущий ID объявления и текст неизвестны',page)
        t.assertIn('Ручной черновик нового варианта, не замена объявления',page)
        t.assertIn('Кухни на заказ — обсудим проект',page)
        t.assertIn('Расскажите о размерах и пожеланиях',page)
        t.assertNotIn('data-hub1-execute-confirm',page)
        t.assertNotIn('data-hub1-execution-state',page)
        t.assertEqual(render(2),'')
        t.assertEqual(rows(),before_text)
        state['text_review']=False
        # Removing the selected site's binding must suppress the proposed
        # exclusion, not suppress the independent saved advertising data.
        t.execute("UPDATE hub_yandex_metrica_counters SET site='other.example' WHERE account_id=77 AND counter_id=701")
        without_site=management.run_management(con,request,
            'Сравни сохранённые показатели Директа и Метрики за два периода.',
            actor,{},context={'no_state_save':True,
                              'budget':{'max_rows':500,'max_queries':45,'per_query_rows':200}})
        t.assertEqual(without_site['validation_errors'],[],without_site.get('answer'))
        t.assertFalse(any(p.get('hub1_proposal') for p in without_site['strategy_review']['priorities']))
        t.assertIn('0 → 1.25 (+1.25)',without_site['answer'])
        t.assertEqual(len(rows()[0]),2)
