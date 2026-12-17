<?php
declare(strict_types=1);
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/proposal_review.php';
function must($condition,$name){if(!$condition)throw new RuntimeException('FAIL '.$name);}
function denial(callable $fn,int $code){try{$fn();}catch(FeliceHub1ProposalError $e){must($e->getCode()===$code,'expected denial '.$code);return;}throw new RuntimeException('Expected denial '.$code);}
function ccase(string $domain='avito'){
 $source=['avito'=>'avito','direct'=>'yandex_direct','inventory'=>'inventory'][$domain];
 $d=$domain==='inventory'?['schema'=>'felice.hub.stock_advisory.v2','source'=>'inventory','object_id'=>'27','warehouse'=>'ЮГ',
 'source_movement_ids'=>[101,102],'stock_quantity'=>'2','critical_stock'=>'10','purchase_document_ids'=>['55'],'purchase_quantity'=>null,'can_execute'=>false]
 :['schema'=>'felice.hub.proposal_draft.v1','source'=>$source,'account_id'=>7,'account_external_id'=>'avito7','object_id'=>'123',
 'before'=>['title'=>'Кухня на заказ'],'after'=>['title'=>'Кухни на заказ'],'evidence_refs'=>['mgmt:evidence1'],
 'expected_kpi'=>'account_contacts','can_execute'=>false,'proposal_id'=>'hp1_1234567890abcdef1234'];
 return ['id'=>88,'revision'=>2,'status'=>'proposed','can_manage'=>true,
 'scope'=>['domain'=>$domain,'source'=>$source,'account_id'=>7,'account_external_id'=>'avito7','warehouses'=>['ЮГ']],
 'action'=>['proposal'=>['strategy_review'=>['schema'=>'felice.management.priorities.v1','priorities'=>[
 ['action'=>'Проверить предложение','reason'=>'По данным CRM','hub1_proposal'=>$d]]]]]];
}
class StubResult {
 private array $rows;function __construct(array $rows){$this->rows=$rows;}
 function fetch_assoc():?array{return array_shift($this->rows);}function free(){}
}
class StubStmt {
 private $db,$sql,$args=[],$rows=[];public int $affected_rows=0,$insert_id=0;
 function __construct($db,$sql){$this->db=$db;$this->sql=$sql;}
 function bind_param(string $types,&...$args):bool{must(strlen($types)===count($args),'bind count');$this->args=$args;return true;}
 function execute():bool{
  if(str_contains($this->sql,'SELECT id FROM hub_agent_strategy_memory')){
    $this->rows=($this->args[0]===$this->db->caseId&&$this->args[1]===$this->db->owner)?[['id'=>88]]:[];
  }elseif(str_contains($this->sql,'SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs')){
    $this->rows=($this->args[0]===$this->db->job['id']&&$this->args[1]===$this->db->job['created_by']&&$this->db->job['status']==='done')?[$this->db->job]:[];
  }elseif(str_contains($this->sql,'SELECT id,actor_user_id,payload_json FROM hub_agent_action_log')){
    $arr=array_values(array_filter($this->db->events,fn($x)=>$x['scope_key']===$this->args[0]));$this->rows=$arr?[end($arr)]:[];
  }elseif(str_contains($this->sql,'INSERT INTO hub_agent_action_log')){
    must($this->db->inTransaction,'transactional audit');must(str_contains($this->sql,"'recorded'"),'not executed');
    $this->insert_id=count($this->db->events)+1;$this->affected_rows=1;
    $this->db->events[]=['id'=>$this->insert_id,'scope_key'=>$this->args[1],'actor_user_id'=>$this->args[2],
      'payload_json'=>$this->args[5],'result_json'=>$this->args[6]];
  }else throw new RuntimeException('Unexpected SQL: '.$this->sql);
  return true;
 }
 function get_result(){return new StubResult($this->rows);}function close(){}
}
class StubDb {
 public array $events=[],$job=[];public int $caseId=88,$owner=3;public bool $inTransaction=false;
 function prepare($sql){return new StubStmt($this,$sql);}
 function begin_transaction(){return $this->inTransaction=true;}
 function commit(){$this->inTransaction=false;return true;}
 function rollback(){$this->inTransaction=false;return true;}
}
$avito=ccase();$ap=felice_hub1_case_projects($avito);$a=reset($ap);
must($a['proposal_id']==='hp1_1234567890abcdef1234','stable id');
must($a['before']['title']==='Кухня на заказ','before');
must($a['can_execute']===false&&$a['approval_scope']==='preparation_only','not executable');
$cross=ccase();$cross['scope']['account_external_id']='foreign';
must(felice_hub1_case_projects($cross)===[],'account isolation');
$direct=ccase('direct');$direct['scope']['account_external_id']='avito7';
must(count(felice_hub1_case_projects($direct))===1,'direct draft supported');
$stock=ccase('inventory');$sp=felice_hub1_case_projects($stock);$st=reset($sp);
must(str_starts_with($st['proposal_id'],'hs1_'),'stock id');
must($st['after']['purchase_quantity']===null,'no synthetic order');
must($st['evidence_refs']===['30:101','30:102','52:55'],'CRM source IDs');
$bad=ccase('inventory');$bad['action']['proposal']['strategy_review']['priorities'][0]['hub1_proposal']['source_movement_ids']=[];
must(felice_hub1_case_projects($bad)===[],'stock without movement proof hidden');
$bad=ccase();$bad['action']['proposal']['strategy_review']['priorities'][0]['hub1_proposal']['can_execute']=true;
must(felice_hub1_case_projects($bad)===[],'executable denied');
$db=new StubDb();$journal=new FeliceHub1ProposalJournal($db);
must($journal->current(88,$a,77)['revision']===0,'initial revision');
$first=$journal->decide(3,$avito,77,$a,$a['payload_hash'],0,'approved_for_preparation','проверить');
must($first['revision']===1&&count($db->events)===1,'audit committed');
must($first===$journal->current(88,$a,77),'new approval equals verified durable projection strictly');
$entry=json_decode($db->events[0]['payload_json'],true,16,JSON_THROW_ON_ERROR);
$outcome=json_decode($db->events[0]['result_json'],true,16,JSON_THROW_ON_ERROR);
must($entry['job_id']===77&&$entry['case_id']===88,'bound to job');
must($entry['execution_allowed']===false&&$outcome['external_write_performed']===false,'no external call');
must($avito['status']==='proposed'&&$avito['revision']===2,'legacy case unchanged');
$again=$journal->decide(3,$avito,77,$a,$a['payload_hash'],0,'approved_for_preparation','проверить');
must($again['revision']===1&&count($db->events)===1,'idempotent retry');
denial(fn()=>$journal->decide(3,$avito,77,$a,$a['payload_hash'],0,'rejected',''),409);
$reject=$journal->decide(3,$avito,77,$a,$a['payload_hash'],1,'rejected','отклоняю');
must($reject['revision']===2&&count($db->events)===2,'append-only revision');
must($journal->current(88,$a,77)['status']==='rejected','current state');
denial(fn()=>$journal->decide(3,$avito,77,$a,'deadbeef',2,'deferred',''),409);
$noAdmin=$avito;$noAdmin['can_manage']=false;
denial(fn()=>$journal->decide(3,$noAdmin,77,$a,$a['payload_hash'],2,'deferred',''),403);
$db2=new StubDb();$db2->owner=999;
denial(fn()=>(new FeliceHub1ProposalJournal($db2))->decide(3,$avito,77,$a,$a['payload_hash'],0,'deferred',''),404);
must(count($db2->events)===0,'no owner leak');
$otherHash=$a;$otherHash['payload_hash']=str_repeat('a',64);
must($journal->current(88,$otherHash,77)['status']==='not_requested','changed payload resets approval');
must($journal->current(88,$a,78)['status']==='not_requested','other question not approved');
must($db->events[0]['scope_key']==='hub1_proposal:88:hp1_1234567890abcdef1234','isolated audit scope');
echo "Separate proposal decisions: OK (scopes, hashes, admin, audit, idempotency, no execution)\n";

// Separate cards and endpoint must never POST the legacy management-case decision.
$view=file_get_contents(__DIR__.'/../overlay/felice_hub/modules/agent/views/hub1_project_cards.php');
$endpoint=file_get_contents(__DIR__.'/../overlay/felice_hub/modules/agent/actions/hub1_proposal_decision.php');
must(str_contains($view,'name="agent_action" value="hub1_proposal_decision"'),'independent form');
must(!str_contains($view,'name="decision_status"'),'no legacy decision in new project form');
must(str_contains($view,'felice080_e('),'HTML escaped');
must(str_contains($endpoint,'FeliceHub09661QuestionHistory'),'question owner validation');
must(str_contains($endpoint,'is_admin'),'administrator only');
must(str_contains($endpoint,'hash_equals'),'CSRF and exact payload');
print("Separate proposal UI/endpoint guards: OK\n");

// The real cross contract maps to independent cards and the existing journal.
// An approval in cross history cannot become a single-source case approval.
function crossJobFixture():array{
    $jobId=77;$owner=3;$periods=[['from'=>'2026-09-01','to'=>'2026-10-12']];
    $account=['account_id'=>7,'account_external_id'=>'avito7','account_name'=>'Фабрика мебели'];
    $scope=['account_id'=>7,'account_external_id'=>'avito7','dataset'=>null,'periods'=>$periods];
    $stockScope=['account_id'=>0,'account_external_id'=>'','dataset'=>'crm_hardware_materials','periods'=>$periods,'warehouses'=>['yug']];
    $pin=['schema'=>'felice.business.cross.v1','domains'=>['avito','sales'],
        'accounts'=>['avito'=>$account,'sales'=>['dataset'=>'crm_hardware_materials','warehouses'=>['yug']]],
        'periods'=>$periods];
    $p=ccase()['action']['proposal']['strategy_review']['priorities'][0];
    $p['hub1_proposal']+=['approval_status'=>'not_requested','execution_status'=>'not_started'];
    $p+=['priority'=>1,'ranking_status'=>'evidence_priority_v1','domain'=>'avito','mode'=>'draft_only',
        'execution_state'=>'not_executed','external_writes_enabled'=>false,'scope'=>$scope,
        'evidence_digest'=>str_repeat('b',64),'source_evidence_refs'=>['mgmt:evidence1']];
    $p2=$p;$p2['priority']=2;$p2['hub1_proposal']['object_id']='456';
    $p2['hub1_proposal']['proposal_id']='hp1_abcdef1234567890abcd';
    $p2['hub1_proposal']['after']=['title'=>'Кухни по размерам'];
    $cross=['schema'=>'felice.business.cross.v1','scope'=>$pin,'policy'=>'saved_only','new_api_requests'=>0,
        'external_writes'=>false,'sha256'=>str_repeat('c',64),'proposals'=>[$p,$p2],
        'results'=>[['domain'=>'avito','source'=>'avito','scope'=>$scope,'evidence_digest'=>str_repeat('b',64)],
            ['domain'=>'sales','source'=>'inventory','scope'=>$stockScope,'evidence_digest'=>str_repeat('d',64),'status'=>'unavailable']]];
    $m=['handler'=>'management_cross_source','cross_source_verified'=>true,'cross_source_review'=>$cross,
        'management_proposal'=>['priorities'=>$cross['proposals']]];
    foreach(['external_write_performed','crm_write_performed','business_write_performed','internal_write_performed','new_api_requests'] as $k)$m[$k]=false;
    return ['id'=>$jobId,'created_by'=>$owner,'job_type'=>'user_request','status'=>'done',
        'understanding'=>['skill'=>'business_cross','cross_pin'=>$pin],'answer_meta'=>$m,
        'answer_validation'=>['publishable'=>true,'checks'=>['cross_proposals_evidence_and_scopes'],'answer_meta'=>$m]];
}
$job=crossJobFixture();$actor=['user_id'=>3,'is_admin'=>true];
$case=felice_hub1_cross_case($job,$actor);
must(count($case['projects'])===2,'two ranked same-source cards');
must(array_values($case['projects'])[1]['priority']===2,'priority preserved');
$cp=reset($case['projects']);$cp2=array_values($case['projects'])[1];
must($cp['cross_candidate']===$job['answer_meta']['cross_source_review']['proposals'][0],'exact object payload');
must($cp['payload_hash']!==$a['payload_hash'],'cross proof bound to hash');
must(felice_hub1_cross_case($job,['user_id'=>4,'is_admin'=>true])===[],'foreign question denied');
must(felice_hub1_cross_case($job,['user_id'=>3,'is_admin'=>false])===[],'admin boundary');
$pending=$job;$pending['status']='running';must(felice_hub1_cross_case($pending,$actor)===[],'unfinished job denied');
$bad=$job;$bad['answer_meta']['cross_source_review']['proposals'][0]['hub1_proposal']['account_external_id']='foreign';
must(felice_hub1_cross_case($bad,$actor)===[],'changed answer not validated');
$db3=new StubDb();$db3->job=$job+['payload_json'=>json_encode($job,JSON_THROW_ON_ERROR)];
$j3=new FeliceHub1ProposalJournal($db3);
$approved=$j3->decide(3,$case,77,$cp,$cp['payload_hash'],0,'approved_for_preparation','');
must($approved['revision']===1&&count($db3->events)===1,'cross approval recorded');
must($db3->events[0]['scope_key']==='hub1_cross_proposal:77:'.$cp['proposal_id'],'separate cross journal key');
must($j3->current(77,$cp2,77)['revision']===0,'second object independent');
must($j3->current(77,$a,77)['revision']===0,'legacy approval not inherited');
must($j3->decide(3,$case,77,$cp,$cp['payload_hash'],0,'approved_for_preparation','')['revision']===1,'cross idempotency');
denial(fn()=>$j3->decide(3,$case,77,$cp,$cp['payload_hash'],0,'rejected',''),409);
$db3->job['payload_json']=json_encode($bad,JSON_THROW_ON_ERROR);
denial(fn()=>$j3->decide(3,$case,77,$cp,$cp['payload_hash'],1,'rejected',''),409);
must(count($db3->events)===1,'modified persisted answer cannot record a decision');
$db3->job['created_by']=4;
denial(fn()=>$j3->decide(3,$case,77,$cp,$cp['payload_hash'],1,'rejected',''),404);
echo "Cross proposal cards and journal: OK\n";
