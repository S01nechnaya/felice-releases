"""C2: native dialogue drafts, manager feedback and account-local Trainer replay.

Only saved synthetic messages and receipts are used. PHP's actual feedback
and pattern-approval methods operate on the disposable MariaDB service.
No customer message is sent. The unrelated lead extraction and base
dialogue wording are isolated; the pending-message decision, draft
persistence, replay, approval validation and subsequent draft are native.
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
      account_id BIGINT, source_message_id VARCHAR(180), status VARCHAR(32),
      PRIMARY KEY(account_id,source_message_id)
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
        good = 'Добрый день! Расскажите, какое изделие вам нужно.'
        t.execute("""INSERT INTO hub_avito_history_patterns
            (account_id,pattern_key,source_type,intent,trigger_text,response_text,status,approved_by)
            VALUES (1,'style-approved','customer','general',%s,%s,'candidate',0)""",(style_query,good))
        good_id = t.one(con,"SELECT id FROM hub_avito_history_patterns WHERE account_id=1 AND pattern_key='style-approved'",())['id']
        t.assertTrue(php_call(method='pattern',account=1,id=good_id,status='approved',text=good)['ok'])
        t.assertEqual(worker._approved_account_reply_style(con,1,style_query,'general')['template'],good)
        t.assertEqual(worker._approved_account_reply_style(con,2,style_query,'general')['template'],'')
        t.assertEqual(t.one(con,"SELECT COUNT(*) n FROM hub_avito_messages WHERE direction='out'",())['n'],8)
