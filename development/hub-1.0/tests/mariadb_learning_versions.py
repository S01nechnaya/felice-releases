"""C5: native PHP approval/version/revoke and actual worker rule selection.

The proof here is deliberately a synthetic evaluator receipt used only to
exercise the review gate; independent candidate evaluation is a separate gate.
No application or production sources are used.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

import agent_learning as policy
import learning_candidate_runner as runner
import unified_agent as worker


def verify_learning_versions(t):
    t.execute("""CREATE TABLE hub_agent_learning_rules_v089 (
        id BIGINT PRIMARY KEY, source_job_id BIGINT, source_feedback_id BIGINT,
        user_id BIGINT, status VARCHAR(32), question_text TEXT, comment TEXT,
        rule_json LONGTEXT, learning_message TEXT, applied_count INT DEFAULT 0,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) DEFAULT CHARSET=utf8mb4""")
    app = Path(os.environ['HUB1_CANDIDATE_DIR'])/'felice_private/hub/app'
    root = Path(os.environ['HUB1_CANDIDATE_DIR'])/'felice_hub'
    registry = json.loads((app/'trainer_cases_v1.json').read_text())
    case = next(c for c in registry['cases'] if c['case_id']=='avito_second_public')
    t.assertEqual(case['kind'], 'handler')
    question = case['input']['question']
    intent = case['expected']['intent']
    u = {'user_id':1,'skill':'avito','domain':'marketing','business_domain':'furniture',
         'intent':intent,'platform':'avito','account_id':1,'account_external_id':'avito-1',
         'account_name':'Фабрика мебели'}
    rule = policy.build_candidate({'skill':'avito','metrics':['contacts'],
        'rule_category':'parameter_understanding','rule_scope':'specific_correction'},
        {'id':910,'job_id':910,'user_id':1,'feedback_type':'wrong_understanding',
         'comment':'Нужны обращения','question_text':question},u)
    encoded = lambda v: json.dumps(v,ensure_ascii=False,separators=(',',':'))
    t.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(910,1,'user_request','done',%s)",
              (encoded({'understanding':u}),))
    t.execute("""INSERT INTO hub_agent_learning_rules_v089
                 (id,source_job_id,source_feedback_id,user_id,status,question_text,comment,rule_json,learning_message)
                 VALUES(910,910,910,1,'review',%s,'fixture',%s,'candidate')""",(question,encoded(rule)))

    php = r"""
    require $argv[1].'/classes/hub_v0968/learning_review.php';
    $db=new mysqli('127.0.0.1','hub1_test','hub1_fixture_only','hub1_test',(int)getenv('HUB1_TEST_MARIADB_PORT'));
    $db->set_charset('utf8mb4');
    $a=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
    $review=new FeliceHubLearningReviewV0968($a['owner'],['is_admin'=>$a['admin'],'permissions'=>['agent_learning'=>true]],$db,$argv[2]);
    try {
      if($a['op']==='dashboard') $value=$review->dashboard();
      elseif($a['op']==='render'){
        $felice_learning_review_dashboard=$review->dashboard();$csrf='fixture';$canTechnical=false;
        if(!function_exists('felice080_e')){function felice080_e($v){return htmlspecialchars((string)$v,ENT_QUOTES,'UTF-8');}}
        ob_start();require $argv[1].'/modules/agent/views/learning_review.php';$value=ob_get_clean();
      }
      elseif($a['op']==='test'){ $review->requestTest((int)$a['rule_id'],$a['fingerprint'],json_encode($a['expected']),$a['case'],true);$value=true;}
      elseif($a['op']==='approve'){ $review->approve((int)$a['rule_id'],$a['fingerprint']);$value=true;}
      elseif($a['op']==='revoke'){ $review->rollback((int)$a['rule_id'],$a['fingerprint']);$value=true;}
      else throw new RuntimeException('Unexpected fixture op');
      echo json_encode(['ok'=>true,'value'=>$value],JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);
    }catch(RuntimeException $e){echo json_encode(['ok'=>false,'error'=>$e->getMessage()],JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE);}
    """
    def call(op,owner=1,admin=True,rule_id=910,**args):
        p=subprocess.run(['php','-r',php,str(root),str(app)],input=encoded(
            dict(op=op,owner=owner,admin=admin,rule_id=rule_id,**args)),text=True,capture_output=True,check=True)
        t.assertEqual(p.stderr,'')
        return json.loads(p.stdout)

    def row():
        return t.one(t.con,'SELECT * FROM hub_agent_learning_rules_v089 WHERE id=910',())

    def fp():
        return hashlib.sha256(row()['rule_json'].encode()).hexdigest()

    def state():
        return call('dashboard')['value']['rules'][0]

    def select(request=u,owner=1):
        # Same isolated database configuration as the existing worker lifecycle.
        # Do not bypass table_exists or rule eligibility, and forbid live access.
        with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            chosen,_=worker._best_learning_rule(t.con,owner,question,request,910,True)
        return chosen

    t.assertIsNone(select())
    t.assertEqual(state()['review_state'],'candidate')
    t.assertIn('Версия правила',call('render')['value'])
    expected={'skill':'avito','intent':intent,'requested_metrics':['contacts']}
    t.assertTrue(call('test',fingerprint=fp(),expected=expected,case=case['case_id'])['ok'])
    t.assertEqual(state()['review_state'],'testing')
    t.assertFalse(call('approve',fingerprint=fp())['ok'])
    t.assertIsNone(select())

    tested=json.loads(row()['rule_json'])
    gov=tested['governance']
    sha=policy.candidate_digest(tested)
    fingerprints=runner.fingerprints()
    t.assertEqual(fingerprints,runner.cached_fingerprints())
    t.assertIn('hub1_proposals.py',fingerprints)
    t.assertIn('hub1_approved_experience.py',fingerprints)
    gov['state']='tested'
    gov['validation']={'status':'passed','rule_sha256':sha,'case_ids':['fixture_receipt_only'],
        'suite_sha256':fingerprints['trainer_cases_v1.json'],'worker_sha256':fingerprints['unified_agent.py'],
        'runtime_fingerprints':dict(fingerprints)}
    gov['test_request']['status']='done'
    def persist():
        t.execute("UPDATE hub_agent_learning_rules_v089 SET rule_json=%s WHERE id=910",(encoded(tested),))
    for component in ('agent_management_host.py','hub1_proposals.py'):
        gov['validation']['runtime_fingerprints'][component]='0'*64
        persist()
        t.assertEqual(state()['review_state'],'needs_revalidation')
        t.assertFalse(call('approve',fingerprint=fp())['ok'])
        t.assertIn('Не действует: требуется повторная проверка',call('render')['value'])
        t.assertNotIn('Активировать проверенное правило',call('render')['value'])
        gov['validation']['runtime_fingerprints'][component]=fingerprints[component]
    persist()
    t.assertEqual(state()['review_state'],'tested')
    t.assertFalse(call('approve',admin=False,fingerprint=fp())['ok'])
    t.assertFalse(call('approve',owner=2,fingerprint=fp())['ok'])
    old_fingerprint=fp()
    t.assertTrue(call('approve',fingerprint=old_fingerprint)['ok'])
    t.assertFalse(call('approve',fingerprint=old_fingerprint)['ok'])
    t.assertEqual(state()['review_state'],'active')
    t.assertEqual(state()['review_version'],sha)
    t.assertEqual(select()['id'],910)
    t.assertIsNone(select(dict(u,account_id=2,account_external_id='fixture-2')))
    t.assertIsNone(select(dict(u,user_id=2),2))
    t.assertEqual(call('dashboard',owner=2)['value']['rules'],[])
    active_raw=row()['rule_json']
    active=json.loads(active_raw)
    active['governance']['validation']['runtime_fingerprints']['hub1_proposals.py']='0'*64
    t.execute("UPDATE hub_agent_learning_rules_v089 SET rule_json=%s WHERE id=910",(encoded(active),))
    t.assertEqual(state()['review_state'],'needs_revalidation')
    t.assertIsNone(select())
    t.execute("UPDATE hub_agent_learning_rules_v089 SET rule_json=%s WHERE id=910",(active_raw,))
    t.assertTrue(call('revoke',fingerprint=fp())['ok'])
    t.assertEqual(state()['review_state'],'rolled_back')
    t.assertEqual(state()['review_version'],sha)
    t.assertIsNone(select())
    t.assertFalse(call('approve',fingerprint=old_fingerprint)['ok'])
    t.assertTrue(state()['governance']['history'])
    print('Native PHP rule version gate → worker selection/account isolation → revoke; synthetic evaluator receipt only: OK',flush=True)

    # A separate candidate must earn a real receipt. Reuse the published
    # Trainer's factual second-account handler without rewriting its oracle.
    # The reviewed default is deliberately narrower than the normal summary.
    real_id=911
    real_question='Авито ФеличеПРО. Покажи статистику за 5–18 ноября 2026 года.'
    reviewed_metrics=['views','contacts']
    # Obtain the actual untrained interpretation in the existing isolated
    # Trainer child. Never synthesize a parser result or patch its classifier.
    baseline_code=r"""
import json,sys
sys.path.insert(0,sys.argv[1])
import learning_candidate_runner as runner
trainer=runner._load_trainer()
suite=trainer.registry()
agent=trainer.load_agent(suite)
u=agent.interpret_question(None,sys.argv[2],1,request_payload={'actor_context':trainer.fixture_actor(suite,1)})
print(json.dumps(u,ensure_ascii=False,default=str))
"""
    with tempfile.TemporaryDirectory(prefix='hub1-learning-baseline-') as tmp:
        child=subprocess.run([sys.executable,'-I','-B','-c',baseline_code,str(app),real_question],
            cwd=tmp,env={'PATH':os.defpath,'LANG':'C.UTF-8','FELICE_TRAINING_MODE':'1'},
            stdin=subprocess.DEVNULL,text=True,capture_output=True,timeout=35)
    t.assertEqual(child.returncode,0,child.stderr[-3000:])
    original=json.loads(child.stdout)
    t.assertEqual((original['skill'],original['intent'],original['account_id'],original['account_external_id']),
                  ('avito','account_summary',902,'fixture-b'),original)
    t.assertFalse(original.get('needs_clarification'),original)
    t.assertFalse(original.get('metrics_explicit'),original)
    t.assertNotEqual(original['requested_metrics'],reviewed_metrics,
        'The fixed candidate must demonstrate a real correction, not just repeat existing defaults')
    real_rule=policy.build_candidate({'skill':'avito','metrics':reviewed_metrics,
        'rule_category':'parameter_understanding','rule_scope':'specific_correction'},
        {'id':real_id,'job_id':real_id,'user_id':1,'feedback_type':'wrong_understanding',
         'comment':'Для этого вопроса нужны просмотры и обращения','question_text':real_question},original)
    t.execute("INSERT INTO hub_agent_jobs(id,created_by,job_type,status,payload_json) VALUES(%s,1,'user_request','done',%s)",
              (real_id,encoded({'understanding':original})))
    t.execute("""INSERT INTO hub_agent_learning_rules_v089
                 (id,source_job_id,source_feedback_id,user_id,status,question_text,comment,rule_json,learning_message)
                 VALUES(%s,%s,%s,1,'review',%s,'fixture',%s,'candidate')""",
              (real_id,real_id,real_id,real_question,encoded(real_rule)))

    def real_row():
        return t.one(t.con,'SELECT * FROM hub_agent_learning_rules_v089 WHERE id=%s',(real_id,))
    def real_fp():
        return hashlib.sha256(real_row()['rule_json'].encode()).hexdigest()
    def real_state():
        return next(v for v in call('dashboard')['value']['rules'] if int(v['id'])==real_id)
    def real_select(request=original,owner=1,question=real_question):
        with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
             patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
            chosen,_=worker._best_learning_rule(t.con,owner,question,request,0,False)
        return chosen
    t.assertIsNone(real_select())
    expected={'skill':'avito','intent':'account_summary','requested_metrics':reviewed_metrics}
    t.assertTrue(call('test',rule_id=real_id,fingerprint=real_fp(),expected=expected,case=case['case_id'])['ok'])
    t.assertFalse(call('approve',rule_id=real_id,fingerprint=real_fp())['ok'])
    # Native queue, compare-and-set, actual isolated child evaluator, and
    # persistence. No synthetic proof and no mocked subprocess/evaluator.
    with patch.object(worker,'cfg',return_value={'database':'hub1_test'}), \
         patch('urllib.request.urlopen',side_effect=AssertionError('unexpected network')):
        result=runner.run_cycle(worker,t.con)
    validation=json.loads(real_row()['rule_json'])['governance']['validation']
    t.assertEqual(result,{'processed':1,'saved':True,'status':'passed','rule_id':real_id},validation)
    t.assertEqual(validation['original_before']['requested_metrics'],original['requested_metrics'])
    t.assertEqual(validation['original_after']['requested_metrics'],reviewed_metrics)
    t.assertIn('candidate_original:'+case['case_id'],validation['case_ids'])
    t.assertIn('candidate_negative:other_account',validation['case_ids'])
    t.assertIn('full_regression',validation['checks'])
    t.assertFalse(validation['regression']['acceptance_blocked'])
    t.assertEqual(validation['runtime_fingerprints'],runner.fingerprints())
    t.assertEqual(real_state()['review_state'],'tested')
    t.assertIsNone(real_select())
    t.assertTrue(call('approve',rule_id=real_id,fingerprint=real_fp())['ok'])
    t.assertEqual(real_state()['review_state'],'active')
    chosen=real_select()
    t.assertIsNotNone(chosen)
    t.assertEqual(chosen['id'],real_id)
    actual=worker._apply_learning_rule(original,chosen)
    t.assertTrue(actual['learning_applied'])
    t.assertEqual(actual['requested_metrics'],reviewed_metrics)
    for key in ('account_id','account_external_id','period_from','period_to','intent'):
        t.assertEqual(actual[key],original[key],key)
    t.assertIsNone(real_select(dict(original,account_id=901,account_external_id='fixture-a')))
    t.assertIsNone(real_select(dict(original,user_id=2),2))
    t.assertIsNone(real_select(question='Пожалуйста, '+real_question))
    t.assertTrue(call('revoke',rule_id=real_id,fingerprint=real_fp())['ok'])
    t.assertEqual(real_state()['review_state'],'rolled_back')
    t.assertIsNone(real_select())
    t.assertFalse(call('approve',rule_id=real_id,fingerprint=real_fp())['ok'])
    print('Native PHP request → real candidate child and full regression → approved worker parameter application → revoke: OK',flush=True)
