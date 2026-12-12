<?php
declare(strict_types=1);
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/project_progress.php';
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
   $type=str_contains($s,'AND scope_key=?')&&str_contains($s,"action_type='hub1_proposal_decision'")?'hub1_proposal_decision':($a[0]??'');
   $key=$type==='hub1_proposal_decision'?($a[0]??''):($a[1]??'');
   $out=array_values(array_filter($this->db->events,fn($e)=>$e['action_type']===$type&&$e['scope_key']===$key));
   $this->rows=$out?[end($out)]:[];
  }elseif(str_starts_with($s,'INSERT INTO hub_agent_action_log')){
   is_ok($this->db->inTransaction,'audit within transaction');
   is_ok(str_contains($s,"'recorded'"),'no executed status');
   $type=str_contains($s,"'hub1_proposal_decision'")?'hub1_proposal_decision':$a[0];
   $offset=$type==='hub1_proposal_decision'?0:1;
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
$db=new StubProgressDb();$case=fakeCase();$plist=felice_hub1_case_projects($case);$project=reset($plist);
$journal=new FeliceHub1ProposalJournal($db);$progress=new FeliceHub1ProgressJournal($db);
$hash=$project['payload_hash'];
is_ok($progress->state(88,$project,77)['approved']===false,'not approved before decision');
must_fail(fn()=>$progress->reportPrepared(3,$case,77,$project,$hash,1,'подготовлено объявление'),409);
$approve=$journal->decide(3,$case,77,$project,$hash,0,'approved_for_preparation','');
is_ok($approve['status']==='approved_for_preparation','approval exists');
must_fail(fn()=>$progress->observe(3,$case,77,$project,$hash,1),409);
must_fail(fn()=>$progress->reportPrepared(3,$case,77,$project,$hash,1,'мало'),400);
must_fail(fn()=>$progress->reportPrepared(3,$case,77,$project,str_repeat('f',64),1,'Подготовлен проект'),409);
must_fail(fn()=>$progress->reportPrepared(3,$case,77,$project,$hash,2,'Подготовлен проект'),409);
$wrong=$case;$wrong['can_manage']=false;
must_fail(fn()=>$progress->reportPrepared(3,$wrong,77,$project,$hash,1,'Подготовлен проект'),403);
$report=$progress->reportPrepared(3,$case,77,$project,$hash,1,'Подготовлен вариант заголовка; публикации нет.');
is_ok($report['status']==='reported_prepared'&&$report['idempotent']===false,'manual prepared recorded');
$report2=$progress->reportPrepared(3,$case,77,$project,$hash,1,'Подготовлен вариант заголовка; публикации нет.');
is_ok($report2['idempotent']===true&&count($db->events)===2,'prepared duplicate idempotent');
must_fail(fn()=>$progress->reportPrepared(3,$case,77,$project,$hash,1,'Другое описание подготовки.'),409);
$state=$progress->state(88,$project,77);
is_ok($state['approved']&&$state['preparation']['status']==='reported_prepared','state reads prepared');
is_ok($state['observation']===null,'no observation until readback');
$observed=$progress->observe(3,$case,77,$project,$hash,1);
is_ok($observed['status']==='matches_original_state','before readback');
is_ok($observed['source_table']==='hub_avito_items','real saved Avito source');
is_ok($observed['external_write_performed']===false&&$observed['causal_effect_established']===false,'no false execution attribution');
is_ok(count($db->events)===3,'observation separate append only');
$repeat=$progress->observe(3,$case,77,$project,$hash,1);
is_ok($repeat['idempotent']===true&&count($db->events)===3,'duplicate readback collapsed');
$db->title='Кухни на заказ';
$changed=$progress->observe(3,$case,77,$project,$hash,1);
is_ok($changed['status']==='matches_proposed_state'&&!$changed['idempotent'],'observed exact proposed title');
is_ok(count($db->events)===4,'new observed state appended');
is_ok($progress->state(88,$project,77)['observation']['status']==='matches_proposed_state','latest observation');
$isolation=$progress->state(88,$project,78);
is_ok($isolation['approved']===false,'another job not same project');
$revoke=$journal->decide(3,$case,77,$project,$hash,1,'rejected','');
is_ok($progress->state(88,$project,77)['approved']===false,'revoked approval hides progress');
must_fail(fn()=>$progress->observe(3,$case,77,$project,$hash,1),409);
$db2=new StubProgressDb();$db2->owner=999;
$journal2=new FeliceHub1ProposalJournal($db2);$progress2=new FeliceHub1ProgressJournal($db2);
$case2=fakeCase();$plist2=felice_hub1_case_projects($case2);$p2=reset($plist2);
must_fail(fn()=>$journal2->decide(3,$case2,77,$p2,$p2['payload_hash'],0,'approved_for_preparation',''),404);

$db3=new StubProgressDb();$dc=fakeCase('direct');$dplist=felice_hub1_case_projects($dc);$dp=reset($dplist);
$jd=new FeliceHub1ProposalJournal($db3);$pd=new FeliceHub1ProgressJournal($db3);
$jd->decide(3,$dc,79,$dp,$dp['payload_hash'],0,'approved_for_preparation','');
$pd->reportPrepared(3,$dc,79,$dp,$dp['payload_hash'],1,'Готов проект добавления точного запроса.');
is_ok($pd->observe(3,$dc,79,$dp,$dp['payload_hash'],1)['status']==='matches_original_state','Direct original negative list');
$db3->negatives=['установка','петли для мебели'];
is_ok($pd->observe(3,$dc,79,$dp,$dp['payload_hash'],1)['status']==='matches_proposed_state','Direct exact new negatives');
$db3->negatives=['неожиданное значение'];
is_ok($pd->observe(3,$dc,79,$dp,$dp['payload_hash'],1)['status']==='differs_from_both','Direct drift');

$db4=new StubProgressDb();$ic=fakeCase('inventory');$iplist=felice_hub1_case_projects($ic);$ip=reset($iplist);
$ji=new FeliceHub1ProposalJournal($db4);$pi=new FeliceHub1ProgressJournal($db4);
$ji->decide(3,$ic,80,$ip,$ip['payload_hash'],0,'approved_for_preparation','');
$pi->reportPrepared(3,$ic,80,$ip,$ip['payload_hash'],1,'Подготовлена сверка уже созданных закупок.');
$ir=$pi->observe(3,$ic,80,$ip,$ip['payload_hash'],1);
is_ok($ir['status']==='manual_review_required','stock not inferred as purchase execution');
is_ok($ir['observed']===null,'no synthetic order result');

$root=dirname(__DIR__).'/overlay/felice_hub';
$source=file_get_contents($root.'/modules/agent/actions/hub1_project_progress.php');
$view=file_get_contents($root.'/modules/agent/views/hub1_project_progress.php');
is_ok(str_contains($source,'FeliceHub09661QuestionHistory'),'progress endpoint verifies owner');
is_ok(str_contains($source,'is_admin'),'progress admin only');
is_ok(str_contains($source,'hash_equals'),'CSRF');
is_ok(!str_contains($source,'management_decision'),'separate from legacy decisions');
is_ok(str_contains($view,'hub1_project_progress'),'independent form');
is_ok(str_contains($view,'felice080_e('),'HTML escaped');
foreach($db->events as $e){is_ok(in_array($e['action_type'],['hub1_proposal_decision','hub1_proposal_prepared','hub1_proposal_observed'],true),'audit types');}
echo "Project progress/readback: OK (approval, owner, idempotency, exact values, audit, no external writes)\n";