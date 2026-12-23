<?php
declare(strict_types=1);
define('HUB1_READ_FIXTURES_ONLY',true);
require __DIR__.'/test_hub1_php_provider_read.php';
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/direct_execution.php';

class ExecutionStatement extends ReadStatement {
    private $edb;private string $esql;private array $eargs=[],$erows=[];private bool $handled=false;
    function __construct($db,string $sql){parent::__construct($db,$sql);$this->edb=$db;$this->esql=$sql;}
    function bind_param(string $types,&...$args):bool{$this->eargs=$args;return parent::bind_param($types,...$args);}
    function execute():bool{
        $s=$this->esql;$a=$this->eargs;$db=$this->edb;
        if(str_starts_with($s,'SELECT GET_LOCK(')){
            $this->erows=[['acquired'=>1]];
        }elseif(str_starts_with($s,'SELECT RELEASE_LOCK(')){
            $this->erows=[['released'=>1]];
        }elseif(str_contains($s,'WHERE id=? AND action_type=? AND scope_key=?')){
            $this->erows=array_values(array_filter($db->logs,fn($r)=>$r['id']===$a[0]&&$r['action_type']===$a[1]&&$r['scope_key']===$a[2]));
        }elseif(str_contains($s,'WHERE action_type=? AND scope_key=?')){
            $rows=array_values(array_filter($db->logs,fn($r)=>$r['action_type']===$a[0]&&$r['scope_key']===$a[1]));
            $this->erows=$rows?[end($rows)]:[];
        }elseif(str_contains($s,'FROM hub_agent_jobs')&&str_contains($s,'job_type=?')){
            $r=$db->jobs[$a[0]]??null;$this->erows=$r&&$r['created_by']===$a[1]&&$r['job_type']===$a[2]?[$r]:[];
        }elseif(str_starts_with($s,'INSERT INTO hub_agent_jobs')&&str_contains($s,"VALUES(?,'pending'")){
            check($db->tx&&$db->locked,'final consent atomic job');$this->insert_id=++$db->jobSeq;$this->affected_rows=1;
            $db->jobs[$this->insert_id]=['id'=>$this->insert_id,'job_type'=>$a[0],'status'=>'pending','payload_json'=>$a[1],'created_by'=>$a[2]];
        }elseif(str_starts_with($s,'INSERT INTO hub_agent_action_log')&&str_contains($s,"VALUES(?,'direct'")){
            check($db->tx&&$db->locked,'final consent journal under same lock');
            if($db->failAudit)throw new RuntimeException('simulated audit failure');
            $this->insert_id=++$db->logSeq;$this->affected_rows=1;
            $db->logs[]=['id'=>$this->insert_id,'action_type'=>$a[0],'scope_key'=>$a[1],'actor_user_id'=>$a[2],
                'status'=>'recorded','payload_json'=>$a[4],'result_json'=>'{}'];
        }else return parent::execute();
        $db->queries[]=$s;$this->handled=true;return true;
    }
    function get_result():ReadResult{return$this->handled?new ReadResult($this->erows):parent::get_result();}
}
class ExecutionDb extends ReadDb {
    function prepare(string $sql):ReadStatement{return new ExecutionStatement($this,$sql);}
}
function executionFixture(bool $observed=true):array{
    $f=fixture();$db=new ExecutionDb();foreach(get_object_vars($f[0]) as $key=>$value)$db->$key=$value;
    $f[0]=$db;$f[1]=new FeliceHub1ProviderReadJournal($db);$f[2]['permissions']['marketing_manage_direct']=true;
    if($observed){queue($f);observation($f,['бесплатно']);}
    $f[6]=new FeliceHub1DirectExecutionJournal($db);return$f;
}
function executionView(array $f):array{return$f[6]->current($f[3],$f[4],$f[5],77);}
function confirmExecution(array $f,?string $hash=null,int $previous=0):array{
    $v=executionView($f);
    return$f[6]->confirm(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],$f[5]['revision'],$hash??$v['confirmation_hash'],$previous);
}
function storedExecution(array $f):array{
    foreach(array_reverse($f[0]->logs) as $row)if($row['action_type']==='hub1_direct_execute_request')
        return[$row,json_decode($row['payload_json'],true,64,JSON_THROW_ON_ERROR)];
    throw new RuntimeException('Missing consent');
}
function executionOutcome(array $f,string $status,bool $attempted,?bool $written):void{
    [$request,$entry]=storedExecution($f);$db=$f[0];$plan=$entry['plan'];$id=$entry['execute_job_id'];
    if($attempted){
        $jobPayload=json_decode($db->jobs[$id]['payload_json'],true,64,JSON_THROW_ON_ERROR);
        $jobPayload['execution_attempt_started_at']=gmdate('c');$db->jobs[$id]['payload_json']=json_encode($jobPayload);
        $db->logs[]=['id'=>++$db->logSeq,'action_type'=>'hub1_direct_write_attempt','scope_key'=>'hub1_campaign:7:123',
            'actor_user_id'=>3,'status'=>'recorded','payload_json'=>json_encode(['schema'=>'felice.hub1.direct_execute.attempt.v1',
                'execute_job_id'=>$id,'execution_request_audit_id'=>$request['id'],'operation_sha256'=>$plan['operation_sha256'],
                'attempt_started_at'=>gmdate('c'),'provider_outcome'=>'unknown_until_result','external_writes_performed'=>null]),'result_json'=>'{}'];
    }
    $db->jobs[$id]['status']='done';
    $out=['schema'=>'felice.hub1.direct_execute.outcome.v1','status'=>$status,'reason'=>'test_fixture',
        'execute_job_id'=>$id,'operation_sha256'=>$plan['operation_sha256'],'update_attempted'=>$attempted,
        'update_acknowledged'=>$written===true,'application_verified'=>$status==='applied',
        'desired_state_observed'=>$status==='applied'||$status==='already_applied','external_writes_performed'=>$written,
        'read_requests'=>in_array($status,['applied','unknown'],true)?2:1,'write_requests'=>$attempted?1:0,'observed_at'=>gmdate('c'),'current_terms'=>$plan['target_terms'],
        'error_codes'=>$status==='failed'?[9800]:[],'warning_codes'=>[],'reconciliation_required'=>$status==='unknown','business_effect_measured'=>false];
    $db->logs[]=['id'=>++$db->logSeq,'action_type'=>'hub1_direct_execute_result','scope_key'=>'hub1_execute_result:'.$id,
        'actor_user_id'=>3,'status'=>'recorded','payload_json'=>json_encode(['schema'=>'felice.hub1.direct_execute.result.v1',
            'execute_job_id'=>$id,'execution_request_audit_id'=>$request['id'],'operation_sha256'=>$plan['operation_sha256']]),
        'result_json'=>json_encode($out)];
}

if(defined('HUB1_EXECUTION_FIXTURES_ONLY')&&HUB1_EXECUTION_FIXTURES_ONLY)return;
if(($argv[1]??'')==='--export-fixture'){
    $f=executionFixture();confirmExecution($f);
    echo json_encode(['case'=>$f[0]->case,'jobs'=>array_values($f[0]->jobs),'logs'=>$f[0]->logs],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;
}
if(in_array($argv[1]??'',['--project-fixture','--enqueue-reconcile','--review-unknown'],true)){
    $data=json_decode(stream_get_contents(STDIN,1048576),true,64,JSON_THROW_ON_ERROR);$f=executionFixture(false);
    $f[0]->case=$data['case'];$f[0]->logs=$data['logs'];$f[0]->jobs=[];
    foreach($data['jobs'] as $row)$f[0]->jobs[$row['id']]=$row;
    $f[0]->jobSeq=max(array_keys($f[0]->jobs));$f[0]->logSeq=max(array_column($f[0]->logs,'id'));
    [$f[3],$f[4],$f[5]]=$f[1]->context(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],1);
    if($argv[1]==='--project-fixture')echo json_encode(executionView($f),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    else{
        $v=executionView($f);
        if($argv[1]==='--review-unknown'){
            $b=$v['reconciliation']['review_basis'];
            $f[6]->reviewUnknown(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],1,$v['execute_job_id'],
                $b['reconcile_result_audit_id'],$b['reconcile_result_sha256']);
        }else $f[6]->reconcile(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],1,$v['execute_job_id'],0);
        echo json_encode(['case'=>$f[0]->case,'jobs'=>array_values($f[0]->jobs),'logs'=>$f[0]->logs],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    }exit;
}

$f=executionFixture(false);check(executionView($f)['can_confirm']===false,'approval alone cannot execute');
$f=executionFixture();$v=executionView($f);$hash=$v['confirmation_hash'];
check($v['state']==='ready'&&$v['can_confirm']===true,'verified worker observation ready');
check($v['current_terms']===['бесплатно']&&$v['target_terms']===['бесплатно','петли отдельно'],'exact confirmation lists');
check(strtotime($v['confirmation_expires_at'])<=time()+300,'confirmation expires');
$plan=$f[6]->plan($f[3],$f[4],$f[5],77);$reordered=array_reverse($plan,true);
check(FeliceHub1DirectExecutionJournal::planHash($plan)===FeliceHub1DirectExecutionJournal::planHash($reordered),'key order independent hash');
$changed=$plan;$changed['target_terms'][]='unauthorized';
check(FeliceHub1DirectExecutionJournal::planHash($changed)!==$hash,'target hash binding');
denied(fn()=>confirmExecution($f,str_repeat('b',64)),409);
check(count($f[0]->jobs)===2,'invalid final hash creates nothing');
$queued=confirmExecution($f);check($queued['state']==='pending'&&$queued['execute_job_id']===79,'final job queued');
check(confirmExecution($f,$hash)['execute_job_id']===79&&count($f[0]->jobs)===3,'duplicate final command idempotent');
[$request,$entry]=storedExecution($f);check($entry['explicit_execution_consent']===true&&strtotime($entry['expires_at'])-strtotime($entry['requested_at'])===300,'explicit five minute grant');
check($entry['plan']['operation_sha256']===$hash&&$entry['plan']['read_result_audit_id']===22,'consent binds exact observation audit');
check(json_decode($f[0]->jobs[77]['payload_json'],true)['saved_only']===true,'original savedonly unchanged');

foreach([['applied',true,true],['already_applied',false,false],['failed',true,false],['unknown',true,null]] as [$status,$attempted,$written]){
    $fx=executionFixture();confirmExecution($fx);executionOutcome($fx,$status,$attempted,$written);$v=executionView($fx);
    check($v['state']===$status&&$v['external_writes_performed']===$written,'honest outcome '.$status);
    check(!$v['can_confirm'],'completed or attempted change cannot repeat');
    check($v['can_reconcile']===($status==='unknown'),'read-only reconciliation offered for unknown');
}
$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'applied',true,true);
$decision=json_decode($fx[0]->logs[0]['payload_json'],true);$decision['status']='rejected';$decision['revision']=2;$fx[0]->logs[0]['payload_json']=json_encode($decision);
$fx[5]=(new FeliceHub1ProposalJournal($fx[0]))->current(88,$fx[4],77);
check(executionView($fx)['state']==='applied','late revocation does not erase applied history');
$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'unknown',true,null);
$before=count($fx[0]->jobs);$r=$fx[6]->reconcile(3,$fx[2],77,88,$fx[4]['proposal_id'],$fx[4]['payload_hash'],1,79,0);
check(count($fx[0]->jobs)===$before+1&&$fx[0]->jobs[80]['job_type']==='hub1_direct_reconcile','unknown creates read-only reconciliation');
check($r['state']==='unknown'&&$r['reconciliation']['state']==='pending'&&!$r['can_confirm'],'reconcile does not lift write fence');
$fx[6]->reconcile(3,$fx[2],77,88,$fx[4]['proposal_id'],$fx[4]['payload_hash'],1,79,0);
check(count($fx[0]->jobs)===$before+1,'reconcile double click dedup');

$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'unknown',true,null);
array_pop($fx[0]->logs);$fx[0]->jobs[79]['status']='error';
check(executionView($fx)['state']==='unknown'&&executionView($fx)['external_writes_performed']===null,'crash after attempt never claims no change');
$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'unknown',true,null);
$index=count($fx[0]->logs)-1;$out=json_decode($fx[0]->logs[$index]['result_json'],true);
$out['update_attempted']=false;$out['write_requests']=0;$fx[0]->logs[$index]['result_json']=json_encode($out);
$v=executionView($fx);
check($v['state']==='unknown'&&$v['write_attempted']&&$v['can_reconcile']&&!$v['can_confirm'],'durable attempt before dispatch still allows read-only reconciliation');
foreach([
    ['status'=>'stale'],['status'=>'already_applied','external_writes_performed'=>true],
    ['reconciliation_required'=>false],['external_writes_performed'=>false],['write_requests'=>0]
] as $mutation){
    $fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'unknown',true,null);
    $index=count($fx[0]->logs)-1;$out=json_decode($fx[0]->logs[$index]['result_json'],true);
    $fx[0]->logs[$index]['result_json']=json_encode(array_replace($out,$mutation));$v=executionView($fx);
    check($v['state']==='unavailable'&&!$v['can_confirm']&&$v['external_writes_performed']===null,'contradictory result cannot claim no effects');
}
$fx=executionFixture();confirmExecution($fx);$fx[0]->logs[count($fx[0]->logs)-1]['payload_json']='invalid';
check(executionView($fx)['external_writes_performed']===null,'unreadable existing execution history never asserts no effects');
$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'blocked',false,false);
check(!executionView($fx)['can_confirm'],'old observation cannot reauthorize prewrite failure');
$read=queue($fx,21);observation($fx,['бесплатно']);
check(executionView($fx)['can_confirm']&&executionView($fx)['confirmation_hash']!==$hash,'new observation required for new final command');
$fx=executionFixture();confirmExecution($fx);executionOutcome($fx,'unknown',true,null);
$requestIndex=3;unset($fx[0]->logs[$requestIndex]);$fx[0]->logs=array_values($fx[0]->logs);
check(executionView($fx)['state']==='blocked'&&!executionView($fx)['can_confirm'],'campaign attempt fences other case requests');
foreach(['applied','failed'] as $status){
    foreach(['status','actor','outcome'] as $invalid){
        $fx=executionFixture();confirmExecution($fx);executionOutcome($fx,$status,true,$status==='applied');
        $index=count($fx[0]->logs)-1;
        if($invalid==='status')$fx[0]->logs[$index]['status']='error';
        elseif($invalid==='actor')$fx[0]->logs[$index]['actor_user_id']=4;
        else{
            $out=json_decode($fx[0]->logs[$index]['result_json'],true);$out['update_acknowledged']=$status!=='applied';
            $fx[0]->logs[$index]['result_json']=json_encode($out);
        }
        unset($fx[0]->logs[3]);$fx[0]->logs=array_values($fx[0]->logs);
        check(!executionView($fx)['can_confirm'],'invalid terminal history keeps campaign fence '.$status.'/'.$invalid);
    }
}
$fx=executionFixture();$fx[0]->failAudit=true;
try{confirmExecution($fx);throw new LogicException('Expected final consent failure');}catch(RuntimeException $e){check($e->getMessage()==='simulated audit failure','final audit error surfaced');}
check(count($fx[0]->jobs)===2,'failed final grant rolls back pending job');
$fx=executionFixture();$fx[2]['permissions']['marketing_manage_direct']=false;
denied(fn()=>confirmExecution($fx),403);
echo "Direct final consent/history: OK (fresh exact plan, native context, idempotency, expiry, ownership, write permission, unknown fence, reconciliation)\n";
