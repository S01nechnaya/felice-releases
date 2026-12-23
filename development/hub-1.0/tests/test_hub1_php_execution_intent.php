<?php
declare(strict_types=1);
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/execution_intent.php';
function is_ok(bool $ok,string $description):void{if(!$ok)throw new RuntimeException('ASSERTION FAILED: '.$description);}
function must_fail(callable $fn,int $code):void{
 try{$fn();}catch(FeliceHub1ProposalError $e){is_ok($e->getCode()===$code,'status '.$code);return;}
 throw new RuntimeException('Expected failure '.$code);
}
function fakeCase(string $domain='avito'):array {
 $source=['avito'=>'avito','direct'=>'yandex_direct','inventory'=>'inventory'][$domain];
 $data=$domain==='inventory'
  ? ['schema'=>'felice.hub.stock_advisory.v2','source'=>'inventory','object_id'=>'27','warehouse'=>'ЮГ',
     'source_movement_ids'=>[31],'purchase_document_ids'=>[52],'stock_quantity'=>'2','critical_stock'=>'10','can_execute'=>false]
  : ['schema'=>'felice.hub.proposal_draft.v1','source'=>$source,'account_id'=>7,'account_external_id'=>'ad7',
     'object_id'=>'123','before'=>$source==='avito'?['title'=>'Кухня на заказ']:['negative_keywords'=>['установка']],
     'after'=>$source==='avito'?['title'=>'Кухни на заказ']:['negative_keywords'=>['установка','петли для мебели']],
     'evidence_refs'=>['mgmt:abc'],'expected_kpi'=>'contacts','proposal_id'=>'hp1_1234567890abcdef1234','can_execute'=>false];
 return ['id'=>88,'can_manage'=>true,'status'=>'proposed','revision'=>2,'baseline'=>['owner_id'=>3],
  'scope'=>['domain'=>$domain,'account_id'=>7,'account_external_id'=>'ad7'],
  'action'=>['proposal'=>['strategy_review'=>['schema'=>'felice.management.priorities.v1','priorities'=>[
    ['action'=>'Подготовить изменение','reason'=>'Проверить сначала','hub1_proposal'=>$data]]]]]];
}
class StubRows {
 private array $rows;
 public function __construct(array $rows){$this->rows=$rows;}
 public function fetch_assoc():?array{return array_shift($this->rows);}
 public function free():void{}
}
class StubProgressStmt {
 private StubProgressDb $db;private string $sql;private array $args=[];private array $rows=[];
 public int $affected_rows=0;public int $insert_id=0;
 function __construct(StubProgressDb $db,string $sql){$this->db=$db;$this->sql=$sql;}
 function bind_param(string $types,&...$args):bool{is_ok(strlen($types)===count($args),'bind count');$this->args=$args;return true;}
 function execute():bool{
  $s=$this->sql;$a=$this->args;$this->db->queryCount++;
  if(str_contains($s,'SELECT id FROM hub_agent_strategy_memory')){
   $this->rows=(($a[0]??null)===$this->db->caseId&&($a[1]??null)===$this->db->owner)?[['id'=>$this->db->caseId]]:[];
  }elseif(str_contains($s,'SELECT id,actor_user_id,payload_json,result_json FROM hub_agent_action_log')||
          str_contains($s,'SELECT id,actor_user_id,payload_json FROM hub_agent_action_log')){
   $type=str_contains($s,"action_type='hub1_proposal_decision'")?'hub1_proposal_decision':(
      str_contains($s,"action_type='hub1_execution_intent'")?'hub1_execution_intent':($a[0]??''));
   $key=in_array($type,['hub1_proposal_decision','hub1_execution_intent'],true)?($a[0]??''):($a[1]??'');
   $out=array_values(array_filter($this->db->events,fn($e)=>$e['action_type']===$type&&$e['scope_key']===$key));
   $this->rows=$out?[end($out)]:[];
  }elseif(str_starts_with($s,'INSERT INTO hub_agent_action_log')){
   is_ok($this->db->inTransaction,'audit within transaction');
   is_ok(str_contains($s,"'recorded'"),'no executed status');
   $type=str_contains($s,"'hub1_proposal_decision'")?'hub1_proposal_decision':(
       str_contains($s,"'hub1_execution_intent'")?'hub1_execution_intent':$a[0]);
   $offset=in_array($type,['hub1_proposal_decision','hub1_execution_intent'],true)?0:1;
   $this->insert_id=count($this->db->events)+1;$this->affected_rows=1;
   $this->db->events[]=['id'=>$this->insert_id,'action_type'=>$type,'scope_key'=>$a[$offset+1],
     'actor_user_id'=>$a[$offset+2],'evidence_json'=>$a[$offset+4],
     'payload_json'=>$a[$offset+5],'result_json'=>$a[$offset+6]];
  }elseif(str_starts_with($s,'SELECT title FROM hub_avito_items')){
   $this->rows=[];
   if(($a[0]??null)===7&&($a[1]??null)==='123'&&$this->db->title!==null){
    $this->rows=[['title'=>$this->db->title]];
   }
  }elseif(str_starts_with($s,'SELECT negative_keywords_json FROM hub_yandex_campaign_settings')){
   $this->rows=[];
   if(($a[0]??null)===7&&($a[1]??null)==='123'&&$this->db->negatives!==null){
    $this->rows=[['negative_keywords_json'=>json_encode($this->db->negatives,JSON_UNESCAPED_UNICODE)]];
   }
  }else throw new RuntimeException('Unexpected SQL: '.$s);
  return true;
 }
 function get_result():StubRows{return new StubRows($this->rows);}
 function close():void{}
}
class StubProgressDb {
 public array $events=[];public int $caseId=88,$owner=3,$queryCount=0;public bool $inTransaction=false;
 public ?string $title='Кухня на заказ';public ?array $negatives=['установка'];
 public function prepare(string $sql):StubProgressStmt{return new StubProgressStmt($this,$sql);}
 public function begin_transaction():bool{return $this->inTransaction=true;}
 public function commit():bool{$this->inTransaction=false;return true;}
 public function rollback():bool{$this->inTransaction=false;return true;}
}

$db=new StubProgressDb();$case=fakeCase();$all=felice_hub1_case_projects($case);$project=reset($all);
$approvals=new FeliceHub1ProposalJournal($db);$progress=new FeliceHub1ProgressJournal($db);
$intent=new FeliceHub1ExecutionIntent($db);$hash=$project['payload_hash'];
$initial=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($initial['ready_to_request']===false&&$initial['reason']==='new_preparation_approval_required','unapproved project not requestable');
$approve=$approvals->decide(3,$case,77,$project,$hash,0,'approved_for_preparation','');
$pending=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($pending['reason']==='preparation_not_recorded','preparation required');
$progress->reportPrepared(3,$case,77,$project,$hash,1,'Подготовлен вариант заголовка; публикации нет.');
$pending=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($pending['reason']==='saved_state_not_read','saved observation required');
$progress->observe(3,$case,77,$project,$hash,1);
$preview=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($preview['ready_to_request']===true,'eligible to request only');
is_ok($preview['plan']['operation']==='avito.listing_title_replace_exact','Avito title only');
is_ok($preview['plan']['before']['title']==='Кухня на заказ','exact before');
is_ok($preview['plan']['after']['title']==='Кухни на заказ','exact after');
is_ok($preview['plan']['execution_enabled']===false&&!$preview['execution_enabled'],'no executor from plan');
is_ok($preview['plan']['provider_preflight_required']===true,'live preflight mandatory');
is_ok(strlen($preview['intent_hash'])===64,'unique intent hash');
$event=$intent->request(3,$case,77,$project,$hash,$preview['intent_hash'],1);
is_ok($event['status']===FeliceHub1ExecutionIntent::STATUS&&!$event['external_writes_performed'],'event is intent only');
is_ok($event['idempotent']===false&&count($db->events)===4,'appended exact single intent');
$again=$intent->request(3,$case,77,$project,$hash,$preview['intent_hash'],1);
is_ok($again['idempotent']===true&&count($db->events)===4,'repeated request idempotent');
$read=$intent->current($project,88,77);
is_ok($read['intent_hash']===$preview['intent_hash']&&$read['audit_id']===$event['audit_id'],'current intent read');
$last=end($db->events);$payload=json_decode($last['payload_json'],true);$result=json_decode($last['result_json'],true);
is_ok($last['action_type']==='hub1_execution_intent','separate action type');
is_ok($payload['requested_status']==='intent_only_not_approval','request is not final execution approval');
is_ok($result['external_writes_performed']===false&&$result['execution_authorization_issued']===false,'no outward execution');
is_ok($result['live_preflight_performed']===false,'do not claim live preflight');
must_fail(fn()=>$intent->request(3,$case,77,$project,str_repeat('f',64),$preview['intent_hash'],1),409);
must_fail(fn()=>$intent->request(3,$case,77,$project,$hash,str_repeat('f',64),1),409);
must_fail(fn()=>$intent->request(3,$case,77,$project,$hash,$preview['intent_hash'],2),409);
$wrong=$case;$wrong['can_manage']=false;
must_fail(fn()=>$intent->request(3,$wrong,77,$project,$hash,$preview['intent_hash'],1),403);
must_fail(fn()=>$intent->request(4,$case,77,$project,$hash,$preview['intent_hash'],1),403);
$db->title='Кухни на заказ';
$progress->observe(3,$case,77,$project,$hash,1);
$stale=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($stale['reason']==='already_observed_proposed'&&!$stale['ready_to_request'],'already applied not requestable');
must_fail(fn()=>$intent->request(3,$case,77,$project,$hash,$preview['intent_hash'],1),409);
$approvals->decide(3,$case,77,$project,$hash,1,'rejected','');
$revoked=FeliceHub1ExecutionIntent::preview($case,$project,$approvals->current(88,$project,77),$progress->state(88,$project,77),77);
is_ok($revoked['reason']==='new_preparation_approval_required','revoked approval closes execution path');

// Contract refuses broad campaign setting replacement and two-phrase changes.
$dc=fakeCase('direct');$all=felice_hub1_case_projects($dc);$dp=reset($all);
$change=FeliceHub1ExecutionIntent::change($dp);
is_ok($change['operation']==='yandex_direct.add_exact_negative_phrase','Direct one exact phrase');
is_ok($change['single_added_phrase']==='петли для мебели','correct phrase');
$bad=$dp;$bad['before']=['negative_keywords'=>['установка']];$bad['after']=['negative_keywords'=>['a','b','c']];
is_ok(FeliceHub1ExecutionIntent::change($bad)===null,'multiple modifications blocked');
$bad=$dp;$bad['before']=['negative_keywords'=>['установка']];$bad['after']=['negative_keywords'=>['петли для мебели']];
is_ok(FeliceHub1ExecutionIntent::change($bad)===null,'removing existing phrase blocked');
$bad=$dp;$bad['after']['negative_keywords'][]='<script>alert(1)</script>';
is_ok(FeliceHub1ExecutionIntent::change($bad)===null,'tampered payload rejected');
$ic=fakeCase('inventory');$all=felice_hub1_case_projects($ic);$ip=reset($all);
is_ok(FeliceHub1ExecutionIntent::change($ip)===null,'no stock writer');
$db2=new StubProgressDb();$dc=fakeCase('direct');$all=felice_hub1_case_projects($dc);$dp=reset($all);
$ja=new FeliceHub1ProposalJournal($db2);$pr=new FeliceHub1ProgressJournal($db2);$ei=new FeliceHub1ExecutionIntent($db2);
$ja->decide(3,$dc,79,$dp,$dp['payload_hash'],0,'approved_for_preparation','');
$pr->reportPrepared(3,$dc,79,$dp,$dp['payload_hash'],1,'Подготовлена точная минус-фраза для кампании.');
$pr->observe(3,$dc,79,$dp,$dp['payload_hash'],1);
$plan=FeliceHub1ExecutionIntent::preview($dc,$dp,$ja->current(88,$dp,79),$pr->state(88,$dp,79),79);
is_ok($plan['ready_to_request']===true,'Direct preflight request ready');
$intentEvent=$ei->request(3,$dc,79,$dp,$dp['payload_hash'],$plan['intent_hash'],1);
is_ok($intentEvent['status']===FeliceHub1ExecutionIntent::STATUS,'Direct only request created');
$db2->negatives=['установка','новая фраза'];
must_fail(fn()=>$ei->request(3,$dc,79,$dp,$dp['payload_hash'],$plan['intent_hash'],1),409);
foreach([$db,$db2] as $dbtest){
 foreach($dbtest->events as $entry) {
   is_ok(in_array($entry['action_type'],['hub1_proposal_decision','hub1_proposal_prepared','hub1_proposal_observed','hub1_execution_intent'],true),'allowlisted audit only');
 }
}
$src=dirname(__DIR__).'/overlay/felice_hub';
$controller=file_get_contents($src.'/modules/agent/actions/hub1_execution_request.php');
$ui=file_get_contents($src.'/modules/agent/views/hub1_execution_intent.php');
is_ok(str_contains($controller,'FeliceHub09661QuestionHistory'),'question ownership checked');
is_ok(str_contains($controller,'is_admin'),'admin required');
is_ok(str_contains($controller,'hash_equals'),'CSRF checked');
is_ok(str_contains($controller,'felice_hub1_case_projects'),'exact stored project chosen');
is_ok(!str_contains($controller,'management_decision'),'not legacy case approval');
is_ok(str_contains($ui,'external')||str_contains($ui,'поставщик'),'mentions no provider execution');
is_ok(str_contains($ui,'felice080_e('),'HTML escaped');
// Real PHP view renders a request, without an execute button, when prerequisites are met.
if(!function_exists('felice080_e')){
 function felice080_e($s):string{return htmlspecialchars((string)$s,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');}
}
$db5=new StubProgressDb();$cc=fakeCase();$all=felice_hub1_case_projects($cc);$pp=reset($all);
$aj=new FeliceHub1ProposalJournal($db5);$pj=new FeliceHub1ProgressJournal($db5);
$aj->decide(3,$cc,90,$pp,$pp['payload_hash'],0,'approved_for_preparation','');
$pj->reportPrepared(3,$cc,90,$pp,$pp['payload_hash'],1,'Подготовлен вариант, не применён.');
$pj->observe(3,$cc,90,$pp,$pp['payload_hash'],1);
$mc=$cc;$hub1Project=$pp;$hub1Id=$pp['proposal_id'];$hub1State=$aj->current(88,$pp,90);
$hub1ProgressState=$pj->state(88,$pp,90);$hub1ExecutionJournal=new FeliceHub1ExecutionIntent($db5);
$jobId=90;$csrf='safecsrf';$tabUrl=fn($tab)=>'/agent?tab='.urlencode($tab);
ob_start();require __DIR__.'/../overlay/felice_hub/modules/agent/views/hub1_execution_intent.php';$rendered=ob_get_clean();
is_ok(str_contains($rendered,'hub1_execution_request'),'UI has only inert intent route');
is_ok(str_contains($rendered,'Заявк')||str_contains($rendered,'заявк'),'UI says request, not execution');
is_ok(str_contains($rendered,'без запуска'),'UI explicitly not executing');
is_ok(str_contains($rendered,htmlspecialchars($pp['payload_hash'],ENT_QUOTES,'UTF-8')),'UI pins exact hash');
is_ok(!str_contains($rendered,'name="management_decision"'),'not legacy case decision');
is_ok(!str_contains($rendered,'name="agent_action" value="execute"'),'no execution command');
echo "Execution intent gate: OK (exact Avito/Direct changes, admin+owner, stale snapshot, idempotency, disabled execution)\n";