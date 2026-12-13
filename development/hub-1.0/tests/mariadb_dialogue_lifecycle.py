"""C2: native dialogue drafts, manager feedback and account-local Trainer replay.

Only synthetic messages and receipts are used. PHP's actual feedback and
pattern-approval methods operate on the disposable MariaDB service.
No customer message is sent. The unrelated lead extraction and base
dialogue wording are isolated in the Trainer fixture; the pending-message
decision, draft persistence, replay, approval and subsequent draft are native.
The ordinary Agent reply handler and system-only greeting use actual account
permissions, approved templates and SQL. The latter uses a replaced HTTP
boundary; no real API call is made.
"""
import json
import os
from pathlib import Path
import subprocess
from unittest.mock import patch

import unified_agent as worker


def verify_dialogue_lifecycle(t):
    con = t.con
    ddl = """
    CREATE TABLE hub_avito_messages (
      account_id BIGINT NOT NULL, chat_id VARCHAR(160) NOT NULL,
      message_id VARCHAR(180) NOT NULL, direction VARCHAR(16) NOT NULL,
      message_type VARCHAR(32) NOT NULL DEFAULT 'text', flow_id VARCHAR(160) DEFAULT '',
      message_text TEXT, message_at DATETIME NOT NULL, content_json LONGTEXT,
      PRIMARY KEY(account_id,chat_id,message_id)
    ) DEFAULT CHARSET=utf8mb4;
    CREATE TABLE hub_avito_reply_drafts (
      id BIGINT AUTO_INCREMENT PRIMARY KEY, account_id BIGINT NOT NULL,
      chat_id VARCHAR(160) NOT NULL, source_message_id VARCHAR(180) NOT NULL,
      customer_text TEXT, intent VARCHAR(64) NOT NULL, draft_text TEXT NOT NULL,
      status VARCHAR(24) NOT NULL DEFAULT 'proposed', sent_text TEXT,
      sent_by BIGINT NOT NULL DEFAULT 0, sent_at DATETIME,
      draft_used INTEGER NOT NULL DEFAULT 0, feedback_type VARCHAR(32) DEFAULT '',
      feedback_comment TEXT, feedback_reason VARCHAR(128) DEFAULT '',
      feedback_by BIGINT DEFAULT 0, feedback_at DATETIME,
      is_gold INTEGER DEFAULT 0, agent_goal VARCHAR(128), agent_reasoning TEXT,
      missing_fields_json LONGTEXT, scenario_code VARCHAR(64),
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      UNIQUE KEY uq_reply(account_id,source_message_id)
    ) DEFAULT CHARSET=utf8mb4;
    CREATE TABLE hub_avito_history_patterns (
      id BIGINT AUTO_INCREMENT PRIMARY KEY, account_id BIGINT NOT NULL,
      pattern_key VARCHAR(64) NOT NULL, source_type VARCHAR(32) NOT NULL,
      intent VARCHAR(64) NOT NULL, trigger_text TEXT, response_text TEXT,
      occurrences INTEGER DEFAULT 1, chat_count INTEGER DEFAULT 1,
      confidence DECIMAL(6,4) DEFAULT 0, status VARCHAR(24) DEFAULT 'candidate',
      approved_by BIGINT DEFAULT 0,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      UNIQUE KEY uq_pattern(account_id,pattern_key)
    ) DEFAULT CHARSET=utf8mb4;
    CREATE TABLE hub_avito_leads (
      account_id BIGINT, chat_id VARCHAR(160), field_history_json LONGTEXT,
      stage VARCHAR(32), stage_locked INTEGER DEFAULT 0,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
    ) DEFAULT CHARSET=utf8mb4;
    CREATE TABLE hub_avito_system_auto_reply_log (
      account_id BIGINT, chat_id VARCHAR(160), source_message_id VARCHAR(180),
      event_code VARCHAR(64), trigger_text TEXT, reply_text TEXT, status VARCHAR(32),
      attempt_count INT NOT NULL DEFAULT 0, last_error TEXT,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      avito_response_json LONGTEXT, sent_at DATETIME,
      PRIMARY KEY(account_id,source_message_id)
    ) DEFAULT CHARSET=utf8mb4;
    CREATE TABLE hub_avito_system_auto_reply_rules (
      account_id BIGINT, event_code VARCHAR(64), enabled INT,
      template_text TEXT, promo_opt_in_at_utc DATETIME, updated_by BIGINT,
      updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
      promo_approval_sha256 VARCHAR(64), promo_approved_by BIGINT,
      promo_approved_at_utc DATETIME, promo_template_source VARCHAR(64),
      PRIMARY KEY(account_id,event_code)
    ) DEFAULT CHARSET=utf8mb4;
    """
    for stmt in ddl.split(';'):
        if stmt.strip():
            t.execute(stmt)
    for stmt in worker.TRAINER_DDL:
        t.execute(stmt)
    for aid in (1, 2):
        t.execute("INSERT INTO hub_agent_trainer_state(account_id,status) VALUES (%s,'running')", (aid,))

    # Use the actual PHP class without opening its configured CRM connection.
    # The fixture injects the CI mysqli handle; public methods and SQL are not mocked.
    php = Path(os.environ['HUB1_CANDIDATE_DIR'])/'felice_hub/classes/hub_v093/avito_messenger.php'
    php_code = r"""
    require $argv[1];
    $db=new mysqli('127.0.0.1','hub1_test','hub1_fixture_only','hub1_test',(int)getenv('HUB1_TEST_MARIADB_PORT'));
    $db->set_charset('utf8mb4');
    $rc=new ReflectionClass(FeliceHubAvitoMessengerV093::class);
    $m=$rc->newInstanceWithoutConstructor();
    $p=$rc->getProperty('db'); $p->setAccessible(true); $p->setValue($m,$db);
    $a=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
    try {
      if($a['method']==='feedback') $m->saveDraftFeedback($a['account'],$a['id'],$a['status'],'synthetic review',11,'fixture',$a['gold']??false);
      elseif($a['method']==='pattern') $m->setHistoryPatternStatus($a['account'],$a['id'],$a['status'],11,$a['text']);
      elseif($a['method']==='trainer') {
        $method=$rc->getMethod('trainerApprovedReply'); $method->setAccessible(true);
        echo json_encode(['ok'=>true,'text'=>$method->invoke($m,$a['account'],$a['scenario'],$a['intent'],$a['missing'])],JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE); return;
      } else throw new RuntimeException('Unexpected fixture method');
      echo json_encode(['ok'=>true],JSON_THROW_ON_ERROR);
    } catch (RuntimeException $e) {echo json_encode(['ok'=>false,'error'=>$e->getMessage()],JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);}
    """
    def php_call(**data):
        p = subprocess.run(['php','-r',php_code,str(php)],
            input=json.dumps(data,ensure_ascii=False),text=True,capture_output=True,check=True)
        t.assertEqual(p.stderr,'')
        return json.loads(p.stdout)

    scenario, intent = 'identify_product', 'greeting'
    missing = ('product_type',)
    corrected = worker.TRAINER_VARIANTS[scenario][1]
    baseline = 'Опишите задачу.'
    customer = 'Здравствуйте! Хочу заказать мебель.'
    lead = {'product_type':''}
    base_plan = {'scenario':scenario,'text':baseline,'goal':'qualify','reason':'fixture qualification'}

    def message(aid, chat, source, direction='in', text=customer, typ='text'):
        # Keep a deterministic order, including a manual outgoing receipt.
        t.execute("""INSERT INTO hub_avito_messages(account_id,chat_id,message_id,direction,
                     message_type,message_text,message_at,content_json)
                     VALUES(%s,%s,%s,%s,%s,%s,DATE_ADD(UTC_TIMESTAMP(),INTERVAL %s SECOND),'{}')""",
                     (aid,chat,source,direction,typ,text,1 if direction=='out' else 0))

    def draft(aid, chat, source):
        message(aid,chat,source)
        decision = worker._conversation_decision(con,aid,chat,lead)
        t.assertTrue(decision['should_draft'],decision)
        t.assertEqual(decision['last_message']['message_id'],source)
        worker._ensure_avito_draft(con,aid,chat)
        worker._ensure_avito_draft(con,aid,chat)  # idempotent on source message
        rows = t.many("SELECT * FROM hub_avito_reply_drafts WHERE account_id=%s AND source_message_id=%s",(aid,source))
        t.assertEqual(len(rows),1)
        return rows[0]

    def trainer_text(aid):
        return worker._trainer_approved_reply(con,aid,scenario,intent,missing)

    def php_trainer(aid):
        return php_call(method='trainer',account=aid,scenario=scenario,intent=intent,
                        missing=list(missing))['text']

    with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
         patch.object(worker,'_refresh_avito_lead',return_value=lead), \
         patch.object(worker,'_lead_missing',return_value=[('product_type','Тип изделия')]), \
         patch.object(worker,'_dialogue_plan',return_value=base_plan), \
         patch.object(worker,'_knowledge_answer',return_value=''), \
         patch.object(worker,'_estimate_lead',return_value=None), \
         patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
        # Eight disjoint dialogues; actual draft and review, synthetic saved receipt
        # of the manager's corrected reply (never invoke the live sendText method).
        for k in range(8):
            chat, source = 'trainer-chat-'+str(k), 'trainer-in-'+str(k)
            row = draft(1,chat,source)
            t.assertEqual(row['draft_text'],baseline)
            t.assertEqual(row['intent'],intent)
            t.assertEqual(row['status'],'proposed')
            if k == 0:
                wrong_account = php_call(method='feedback',account=2,id=row['id'],status='needs_edit')
                t.assertFalse(wrong_account['ok'])
            t.assertTrue(php_call(method='feedback',account=1,id=row['id'],status='needs_edit')['ok'])
            reviewed = t.one(con,"SELECT * FROM hub_avito_reply_drafts WHERE id=%s",(row['id'],))
            t.assertEqual((reviewed['status'],reviewed['feedback_type'],reviewed['feedback_by']),('reviewed','needs_edit',11))
            t.execute("""UPDATE hub_avito_reply_drafts SET status='sent',sent_text=%s,sent_by=11,
                      sent_at=UTC_TIMESTAMP(),draft_used=1,feedback_type='edited' WHERE id=%s AND account_id=1""",
                      (corrected,row['id']))
            message(1,chat,'trainer-out-'+str(k),'out',corrected)

        stats = worker._trainer_run_account(con,1)
        t.assertEqual(stats['positive_examples_window'],8)
        t.assertEqual(stats['reply_edited'],8)
        t.assertEqual(stats['replay_passed'],1)
        pattern = t.one(con,"SELECT * FROM hub_avito_history_patterns WHERE account_id=1 AND source_type='trainer_reply'",())
        meta = json.loads(pattern['trigger_text'])
        t.assertEqual((meta['train_n'],meta['test_n'],meta['regressions']),(5,3,0))
        t.assertEqual(pattern['response_text'],corrected)
        t.assertEqual((pattern['status'],pattern['approved_by']),('candidate',0))
        t.assertEqual(trainer_text(1),'')
        t.assertEqual(php_trainer(1),'')
        t.assertEqual(draft(1,'before-approval','before-approval')['draft_text'],baseline)

        for account, text in ((2,corrected),(1,corrected+' Изменено.')):
            t.assertFalse(php_call(method='pattern',account=account,id=pattern['id'],status='approved',text=text)['ok'])
        t.assertTrue(php_call(method='pattern',account=1,id=pattern['id'],status='approved',text=corrected)['ok'])
        t.assertEqual(trainer_text(1),corrected)
        t.assertEqual(php_trainer(1),corrected)
        t.assertEqual(trainer_text(2),'')
        t.assertEqual(php_trainer(2),'')
        own = draft(1,'after-approval','same-source')
        other = draft(2,'after-approval','same-source')
        t.assertEqual(own['draft_text'],corrected)
        t.assertIn('Agent Trainer',own['agent_reasoning'])
        t.assertEqual(other['draft_text'],baseline)
        t.assertEqual(own['status'],'proposed')
        t.assertEqual(other['status'],'proposed')

        # Existing separate system mode must never process ordinary inbound drafts.
        enabled = {'enabled':True,'level':4,'require_approval':False,'external_write_enabled':True}
        t.assertEqual(worker._process_system_auto_replies(con,1,111,'after-approval',enabled),0)
        t.assertEqual(worker._process_system_auto_replies(con,1,111,'after-approval',dict(enabled,enabled=False)),0)
        t.assertEqual(t.one(con,'SELECT COUNT(*) n FROM hub_avito_system_auto_reply_log',())['n'],0)
        # Repeated replay is idempotent; approval and original wording are preserved.
        repeat = worker._trainer_run_account(con,1)
        t.assertEqual(repeat['reply_edited'],8)
        t.assertEqual(trainer_text(1),corrected)
        t.assertEqual(worker._trainer_run_account(con,2)['replay_passed'],0)
        t.assertTrue(php_call(method='pattern',account=1,id=pattern['id'],status='rejected',text='')['ok'])
        t.assertEqual(trainer_text(1),'')
        t.assertEqual(php_trainer(1),'')
        t.assertEqual(draft(1,'after-revoke','after-revoke')['draft_text'],baseline)

        # The independent agent reply style path must not use a wrong or automatic
        # gold example, or a status-only pattern lacking an actual approver.
        style_query = 'Нужна необычная мебель для комнаты'
        bad_style = 'Добрый вечер! Неподтверждённый шаблон.'
        for k, feedback, sent_by in ((1,'wrong',11),(2,'auto_system',11),(3,'approved',0)):
            t.execute("""INSERT INTO hub_avito_reply_drafts
                (account_id,chat_id,source_message_id,customer_text,intent,draft_text,status,sent_text,sent_by,feedback_type,is_gold)
                VALUES (2,%s,%s,%s,'general',%s,'sent',%s,%s,%s,1)""",
                ('bad-'+str(k),'bad-'+str(k),style_query,baseline,bad_style,sent_by,feedback))
        t.execute("""INSERT INTO hub_avito_history_patterns
            (account_id,pattern_key,source_type,intent,trigger_text,response_text,status,approved_by)
            VALUES (2,'no-approver','customer','general',%s,%s,'approved',0)""",(style_query,bad_style))
        t.assertEqual(worker._approved_account_reply_style(con,2,style_query,'general')['template'],'')
        t.assertNotIn(bad_style,worker._safe_reply_draft(con,2,style_query,{})['draft'])
        good = 'Добрый день! С удовольствием поможем с вашим проектом.'
        t.execute("""INSERT INTO hub_avito_history_patterns
            (account_id,pattern_key,source_type,intent,trigger_text,response_text,status,approved_by)
            VALUES (1,'style-approved','customer','general',%s,%s,'candidate',0)""",(style_query,good))
        good_id = t.one(con,"SELECT id FROM hub_avito_history_patterns WHERE account_id=1 AND pattern_key='style-approved'",())['id']
        t.assertTrue(php_call(method='pattern',account=1,id=good_id,status='approved',text=good)['ok'])
        t.assertEqual(worker._approved_account_reply_style(con,1,style_query,'general')['template'],good)
        t.assertEqual(worker._approved_account_reply_style(con,2,style_query,'general')['template'],'')
        # Actual ordinary Agent handler, not a synthetic-intent permission bypass.
        # The message text comes from the user's draft request (no chat sync).
        def actor_for(aid, draft_permission=True):
            return {'actor_context':{
                'user_id':11,'is_admin':False,
                'permissions':{'layer_avito':True,'agent_analytics':True,
                               'agent_client_reply_draft':draft_permission},
                'allowed_sources':['avito'],'avito_account_ids':[aid],
                'allowed_accounts':{'avito':[{'account_id':aid,
                                              'account_external_id':'fixture-'+str(aid)}]}}}
        def understanding(aid):
            return {'user_id':11,'skill':'avito','intent':'messenger_reply_draft',
                    'account_id':aid,'account_external_id':'fixture-'+str(aid),
                    'account_name':'Тест '+str(aid),'draft_customer_text':style_query}
        def ordinary(aid):
            u=understanding(aid)
            worker.enforce_actor_permissions(actor_for(aid),u)
            return worker._avito_messenger_reply_draft_answer(con,u)
        # The existing job table and native classifier now exercise the same
        # ordinary UI request. No synthetic flag or direct handler shortcut.
        import hashlib
        import agent_management_host as host
        # Native account catalog selects region/status/settings_json, not just
        # the five fields needed by the previous inventory fixture.
        t.execute("ALTER TABLE hub_accounts ADD COLUMN region VARCHAR(255) DEFAULT '',"
                  " ADD COLUMN status VARCHAR(32) DEFAULT 'configured',"
                  " ADD COLUMN settings_json LONGTEXT")
        t.execute("INSERT INTO hub_accounts(id,external_id,name,source_code,enabled) "
                  "VALUES (2,'fixture-2','ФеличеПРО','avito',1)")
        account_names = {1:'Фабрика мебели',2:'ФеличеПРО'}
        account_external = {1:'avito-1',2:'fixture-2'}
        def queued(jid, aid, *, permission=True, actor_id=None, customer_text=style_query, goal=''):
            user = jid + 1000  # no previous request/learning context
            actor = actor_for(actor_id or aid,permission)['actor_context']
            actor['user_id'] = user
            allowed = actor_id or aid
            actor['allowed_accounts']['avito'][0]['account_external_id'] = account_external[allowed]
            question = ('Авито '+account_names[aid]+': подготовь только черновик ответа клиенту: «'
                        +customer_text+'». '+goal+' Ничего не отправляй, задачи не создавай.')
            payload = {'text':question,'actor_context':actor}
            t.execute("INSERT INTO hub_agent_jobs (id,created_by,job_type,status,payload_json) "
                      "VALUES (%s,%s,'user_request','pending',%s)",
                      (jid,user,json.dumps(payload,ensure_ascii=False)))
            with patch.object(host,'_services',return_value={}), \
                 patch.object(worker,'agent_policy',return_value={'level':0}), \
                 patch.object(worker,'sync_all',side_effect=AssertionError('ordinary draft refreshed all sources')):
                t.assertEqual(worker.process_jobs(con),1)
            job = t.job(jid)
            saved = json.loads(job['payload_json'])
            return job,saved

        def assert_queued_draft(jid, aid, approved):
            job,saved = queued(jid,aid)
            t.assertEqual(job['status'],'done',(job['error_text'],saved.get('job_diagnostics')))
            t.assertTrue(saved['answer_validation']['publishable'])
            t.assertIn('messenger_reply_account_isolation',saved['answer_validation']['checks'])
            t.assertIn('messenger_reply_no_side_effects',saved['answer_validation']['checks'])
            t.assertEqual(saved['answer_sha256'],hashlib.sha256(job['result_text'].encode()).hexdigest())
            u, meta = saved['understanding'],saved['answer_meta']
            t.assertFalse(u.get('synthetic'))
            t.assertEqual(u['intent'],'messenger_reply_draft')
            t.assertEqual(u['account_id'],aid)
            t.assertEqual(u['account_external_id'],account_external[aid])
            t.assertEqual(meta['handler'],'avito_messenger_reply_draft')
            t.assertEqual(meta['account_rules_account_id'],aid)
            t.assertEqual(meta['account_rules_applied'],approved)
            t.assertEqual(meta['customer_text'],style_query)
            t.assertFalse(meta['new_api_requests'])
            t.assertTrue(meta['no_side_effects'])
            if approved:
                t.assertEqual(meta['draft_text'],good)
                t.assertIn(good,job['result_text'])
            else:
                t.assertNotIn(good,job['result_text'])
            return saved

        def commercial(jid, aid, customer_text, goal, expected):
            job,saved = queued(jid,aid,customer_text=customer_text,goal=goal)
            t.assertEqual(job['status'],'done',(job['error_text'],saved.get('job_diagnostics')))
            validation = saved['answer_validation']
            t.assertTrue(validation['publishable'])
            for check in ('commercial_subintents_preserved','commercial_required_elements_present',
                          'contact_request_optional_and_benefit_explained',
                          'messenger_reply_no_side_effects','messenger_reply_account_isolation'):
                t.assertIn(check,validation['checks'])
            u, meta = saved['understanding'],saved['answer_meta']
            t.assertFalse(u.get('synthetic'))
            t.assertEqual(u['intent'],'messenger_reply_draft')
            t.assertEqual(u['account_id'],aid)
            t.assertEqual(meta['account_rules_account_id'],aid)
            t.assertEqual(set(u['commercial_intents']),set(expected))
            t.assertEqual(set(meta['commercial_intents']),set(expected))
            t.assertEqual(meta['customer_text'],customer_text)
            t.assertTrue(meta['no_side_effects'])
            t.assertFalse(meta['new_api_requests'])
            t.assertEqual(meta['reasked_known_fields'],[])
            t.assertFalse(meta['price_claim_present'])
            t.assertFalse(meta['deadline_claim_present'])
            t.assertTrue(meta['has_preliminary_quote_offer'])
            t.assertEqual(saved['answer_sha256'],hashlib.sha256(job['result_text'].encode()).hexdigest())
            t.assertIn(meta['draft_text'],job['result_text'])
            return meta

        with patch.object(worker,'_avito_http',side_effect=AssertionError('ordinary draft invoked HTTP')), \
             patch.object(worker,'queue_governed_action',side_effect=AssertionError('ordinary draft queued action')):
            answer,meta=ordinary(1)
            t.assertEqual(meta['handler'],'avito_messenger_reply_draft')
            t.assertEqual(meta['account_rules_account_id'],1)
            t.assertTrue(meta['account_rules_applied'])
            t.assertEqual(meta['draft_text'],good)
            t.assertIn('Ничего не отправлено и задачи не создавались',answer)
            t.assertEqual(meta['reasked_known_fields'],[])
            t.assertFalse(meta['price_claim_present'])
            t.assertFalse(meta['deadline_claim_present'])
            other,other_meta=ordinary(2)
            t.assertFalse(other_meta['account_rules_applied'])
            t.assertEqual(other_meta['account_rules_account_id'],2)
            t.assertNotIn(good,other)
            for payload in (actor_for(2),actor_for(1,False),{}):
                with t.assertRaises(RuntimeError):
                    worker.enforce_actor_permissions(payload,understanding(1))
            # Existing real request worker + route and answer validation + persisted
            # result. Explicit draft-only policy must not queue a customer action.
            before_drafts = t.many("SELECT * FROM hub_avito_reply_drafts ORDER BY id")
            before_messages = t.many("SELECT * FROM hub_avito_messages ORDER BY account_id,chat_id,message_id")
            assert_queued_draft(120,1,True)
            assert_queued_draft(121,2,False)
            # Ordinary commercial goals through the same actual worker, not a
            # synthetic training turn or direct handler shortcut. An approved
            # general template contributes its greeting, not unsafe full text.
            engage = commercial(125,1,style_query,'Нужно заинтересовать клиента.',('lead_engagement',))
            t.assertTrue(engage['account_rules_applied'])
            t.assertTrue(engage['draft_text'].startswith('Добрый день!'))
            t.assertTrue(engage['has_qualification_question'])
            t.assertFalse(engage['has_contact_request'])
            t.assertNotEqual(engage['draft_text'],good)
            other_engage = commercial(126,2,style_query,'Нужно заинтересовать клиента.',('lead_engagement',))
            t.assertFalse(other_engage['account_rules_applied'])
            t.assertTrue(other_engage['draft_text'].startswith('Здравствуйте!'))
            qualify = commercial(127,1,'Хочу заказать кухню.','Нужно уточнить параметры.',('lead_qualification',))
            t.assertTrue(qualify['has_qualification_question'])
            t.assertFalse(qualify['has_contact_request'])
            contact = commercial(128,1,'Хочу заказать кухню.','Нужно получить контакт.',('contact_request',))
            t.assertTrue(contact['has_contact_request'])
            t.assertTrue(contact['contact_optional'])
            t.assertTrue(contact['contact_benefit_present'])
            t.assertTrue(contact['avito_continuation_present'])
            refused = commercial(129,1,'Хочу заказать кухню. Не хочу оставлять телефон.',
                                 'Нужно получить контакт.',('contact_request',))
            t.assertTrue(refused['contact_declined'])
            t.assertFalse(refused['has_contact_request'])
            t.assertTrue(refused['avito_continuation_present'])
            known = commercial(130,1,'Хочу заказать кухню. Телефон +7 900 000-00-00.',
                               'Нужно получить контакт.',('contact_request',))
            t.assertTrue(known['phone_known'])
            t.assertFalse(known['has_contact_request'])
            t.assertTrue(known['manager_task_candidate'])
            denied_commercial, denied_meta = queued(131,1,permission=False,
                customer_text=style_query,goal='Нужно заинтересовать клиента и получить контакт.')
            t.assertEqual(denied_commercial['status'],'error',denied_meta.get('job_diagnostics'))
            denied, denied_payload = queued(122,1,permission=False)
            t.assertEqual(denied['status'],'error',denied_payload.get('job_diagnostics'))
            t.assertNotIn(good,denied.get('result_text') or '')
            foreign, foreign_payload = queued(123,1,actor_id=2)
            t.assertNotIn(good,foreign.get('result_text') or '')
            t.assertNotEqual((foreign_payload.get('answer_meta') or {}).get('account_rules_account_id'),1)
            t.assertEqual(t.many("SELECT * FROM hub_avito_reply_drafts ORDER BY id"),before_drafts)
            t.assertEqual(t.many("SELECT * FROM hub_avito_messages ORDER BY account_id,chat_id,message_id"),before_messages)
            t.assertTrue(php_call(method='pattern',account=1,id=good_id,status='rejected',text='')['ok'])
            revoked,revoked_meta=ordinary(1)
            t.assertFalse(revoked_meta['account_rules_applied'])
            t.assertNotIn(good,revoked)
            assert_queued_draft(124,1,False)

        # The system-only path has an independently approved, event-scoped rule.
        # Its actual SQL reservation and dedupe are checked at the fake transport
        # boundary. Existing client messages, other accounts and uncertain sends
        # cannot cause another POST. The source's real event parser is retained.
        event='chat_open_interest'
        event_key=event+'__any'
        notice='Покупатель открыл чат'
        greeting='Здравствуйте! Подскажите, чем можем помочь?'
        flow='two_way_chats'
        t.execute("""INSERT INTO hub_avito_system_auto_reply_rules
            (account_id,event_code,enabled,template_text,promo_opt_in_at_utc,updated_by,
             promo_approval_sha256,promo_approved_by,promo_approved_at_utc,promo_template_source)
            VALUES (1,%s,1,%s,UTC_TIMESTAMP()-INTERVAL 1 HOUR,11,%s,11,
                    UTC_TIMESTAMP()-INTERVAL 1 HOUR,'fixture')""",
            (event_key,greeting,worker._promo_approval_hash(1,event_key,greeting)))
        rule,key=worker._promo_select_rule(con,1,event,'any')
        t.assertEqual(key,event_key)
        t.assertTrue(rule['enabled'])
        t.assertFalse(worker._promo_select_rule(con,2,event,'any')[0]['approved'])
        live={}
        def system_message(aid,chat):
            source='sys-'+chat
            t.execute("""INSERT INTO hub_avito_messages
                (account_id,chat_id,message_id,direction,message_type,flow_id,message_text,message_at,content_json)
                VALUES (%s,%s,%s,'system','system',%s,%s,
                        UTC_TIMESTAMP()-INTERVAL 60 SECOND,'{}')""",
                (aid,chat,source,flow,notice))
            saved=t.one(con,"SELECT * FROM hub_avito_messages WHERE account_id=%s AND chat_id=%s AND message_id=%s",
                        (aid,chat,source))
            t.assertEqual(worker._promo_row_event(saved),event)
            stamp=saved['message_at']
            live[chat]=[{'id':source,'type':'system','flow_id':flow,
                         'content':{'text':notice},'created_at':str(stamp)}]
            return source
        for aid,chat in ((1,'system-ok'),(1,'system-local-client'),(1,'system-live-client'),
                         (1,'system-timeout'),(2,'system-foreign')):
            system_message(aid,chat)
        message(1,'system-local-client','client-local')
        live['system-live-client'].append({'id':'client-live','type':'text',
                                          'content':{'text':customer}})
        calls=[]
        def fake_http(method,path,**kwargs):
            chat=path.split('/chats/')[1].split('/')[0]
            calls.append((method,chat))
            t.assertEqual(kwargs.get('token'),'fixture-token')
            if method=='GET':
                return {'messages':live[chat]}
            t.assertEqual(method,'POST')
            t.assertIn(chat,('system-ok','system-timeout'))
            t.assertEqual(kwargs['body'],{'message':{'text':greeting},'type':'text'})
            saved=t.one(con,"SELECT status,attempt_count FROM hub_avito_system_auto_reply_log WHERE account_id=1 AND source_message_id=%s",
                        ('sys-'+chat,))
            t.assertEqual((saved['status'],saved['attempt_count']),('sending',1))
            if chat=='system-timeout':
                raise TimeoutError('synthetic timeout, no external call')
            return {'id':'fixture-receipt'}
        def log(aid,chat):
            return t.one(con,"SELECT status,attempt_count FROM hub_avito_system_auto_reply_log WHERE account_id=%s AND source_message_id=%s",
                         (aid,'sys-'+chat))
        with patch.object(worker,'agent_policy',return_value=enabled), \
             patch.object(worker,'_avito_token',return_value='fixture-token'), \
             patch.object(worker,'_avito_http',side_effect=fake_http):
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-ok',enabled),1)
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-ok',enabled),0)
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-local-client',enabled),0)
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-live-client',enabled),0)
            t.assertEqual(worker._process_system_auto_replies(con,2,222,'system-foreign',enabled),0)
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-timeout',enabled),0)
            t.assertEqual(worker._process_system_auto_replies(con,1,111,'system-timeout',enabled),0)
        t.assertEqual(calls,[('GET','system-ok'),('POST','system-ok'),
                             ('GET','system-live-client'),('GET','system-timeout'),
                             ('POST','system-timeout')])
        for aid,chat,status,attempts in ((1,'system-ok','sent',1),
                (1,'system-local-client','blocked_existing_dialogue',0),
                (1,'system-live-client','blocked_existing_dialogue',0),
                (2,'system-foreign','manual_review',0),(1,'system-timeout','uncertain',1)):
            saved=log(aid,chat)
            t.assertEqual((saved['status'],saved['attempt_count']),(status,attempts))
        # Receipts above never create ordinary client messages in the source.
        t.assertEqual(t.one(con,"SELECT COUNT(*) n FROM hub_avito_messages WHERE direction='out'",())['n'],8)
