<?php
declare(strict_types=1);
define('HUB1_EXECUTION_FIXTURES_ONLY',true);
require __DIR__.'/test_hub1_php_direct_execution.php';
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/direct_effect.php';

class EffectStatement extends ExecutionStatement {
    private $fdb;private string $fsql;private array $fargs=[],$frows=[];private bool $handled=false;
    function __construct($db,string $sql){parent::__construct($db,$sql);$this->fdb=$db;$this->fsql=$sql;}
    function bind_param(string $types,&...$args):bool{$this->fargs=$args;return parent::bind_param($types,...$args);}
    function execute():bool{
        if(str_contains($this->fsql,'FROM hub_agent_action_log WHERE id=? AND action_type=?')){
            $a=$this->fargs;$this->frows=array_values(array_filter($this->fdb->logs,fn($r)=>$r['id']===$a[0]&&$r['action_type']===$a[1]));
            $this->handled=true;return true;
        }return parent::execute();
    }
    function get_result():ReadResult{return$this->handled?new ReadResult($this->frows):parent::get_result();}
}
class EffectDb extends ExecutionDb {
    function prepare(string $sql):ReadStatement{return new EffectStatement($this,$sql);}
}
function effectFixture(bool $applied=true):array{
    $f=executionFixture();$db=new EffectDb();foreach(get_object_vars($f[0]) as $key=>$v)$db->$key=$v;
    $f[0]=$db;$f[1]=new FeliceHub1ProviderReadJournal($db);$f[6]=new FeliceHub1DirectExecutionJournal($db);
    if($applied){
        confirmExecution($f);executionOutcome($f,'applied',true,true);
        // Move the entire synthetic execution history back together, including
        // its original observation/grant. Re-hash the exact immutable plan.
        [, $before]=storedExecution($f);$oldHash=$before['plan']['operation_sha256'];
        $shift=static function($v,$key='')use(&$shift){
            if(is_array($v)){foreach($v as $k=>&$value)$value=$shift($value,(string)$k);unset($value);return$v;}
            if(is_string($v)&&in_array($key,['observed_at','requested_at','expires_at','execution_attempt_started_at','attempt_started_at','decided_at'],true)&&strtotime($v)!==false)
                return gmdate('Y-m-d\TH:i:s\Z',strtotime($v)-20*86400);
            return$v;
        };
        foreach($db->jobs as &$row)$row['payload_json']=json_encode($shift(json_decode($row['payload_json'],true)),JSON_UNESCAPED_UNICODE);unset($row);
        foreach($db->logs as &$row)foreach(['payload_json','result_json'] as $key){
            $raw=$row[$key]??'{}';$row[$key]=trim($raw)==='{}'?'{}':json_encode($shift(json_decode($raw,true)),JSON_UNESCAPED_UNICODE);
        }unset($row);
        [, $entry]=storedExecution($f);$newHash=FeliceHub1DirectExecutionJournal::planHash($entry['plan']);
        foreach($db->jobs as &$row)$row['payload_json']=str_replace($oldHash,$newHash,$row['payload_json']);unset($row);
        foreach($db->logs as &$row)foreach(['payload_json','result_json'] as $key)$row[$key]=str_replace($oldHash,$newHash,$row[$key]);unset($row);
        $out=json_decode($db->logs[count($db->logs)-1]['result_json'],true);$payload=json_decode($db->jobs[79]['payload_json'],true);
        $payload['execution_result']=$out;$db->jobs[79]['payload_json']=json_encode($payload,JSON_UNESCAPED_UNICODE);
    }
    $f[7]=new FeliceHub1DirectEffectJournal($db);return$f;
}
function effectView(array $f):array{return$f[7]->current($f[3],$f[4],$f[5],77);}
function queueEffect(array $f,?int $previous=null):array{
    $v=effectView($f);return$f[7]->request(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],$f[5]['revision'],79,$previous??$v['last_request_audit_id']);
}
function effectDecision(array $f,string $decision,?string $hash=null,?int $revision=null):array{
    $v=effectView($f);$e=$v['experience'];
    return$f[7]->decide(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],$f[5]['revision'],$revision??$e['revision'],$decision,
        $hash??($decision==='revoked'?$e['approved_hash']:$e['candidate_hash']));
}
function effectOutcome(array $f):array{
    $v=effectView($f);$basis=$f[6]->appliedBasis($f[3],$f[4],$f[5],77);$d=$basis['descriptor'];$id=$v['effect_job_id'];
    $first=new DateTimeImmutable(substr($basis['execution_attempt_started_at'],0,10).'T00:00:00Z');
    $last=new DateTimeImmutable(substr($basis['execution_observed_at'],0,10).'T00:00:00Z');
    $metrics=[];foreach([['impressions','Показы','count',140],['clicks','Клики','count',14],['spend','Расходы','RUB','140.00'],['conversions','Рекламные конверсии','count','2.0000']] as [$code,$label,$unit,$value]){
        $cell=['value'=>$value,'expected_days'=>7,'observed_days'=>7,'missing_dates'=>[]];
        $metrics[]=['code'=>$code,'label'=>$label,'unit'=>$unit,'before'=>$cell,'after'=>$cell,'delta'=>null];
    }
    $out=['schema'=>'felice.hub1.direct_effect.outcome.v1','status'=>'unverified','reason'=>'saved_import_completeness_unproven',
        'effect_job_id'=>$id,'execute_job_id'=>79,'execution_request_audit_id'=>$basis['execution_request_audit_id'],
        'execution_result_audit_id'=>$basis['execution_result_audit_id'],'operation_sha256'=>$basis['operation_sha256']];
    foreach(['owner_id','job_id','case_id','proposal_id','payload_hash','source','account_id','account_external_id','object_id'] as $key)$out[$key]=$d[$key];
    $out+=['evaluated_at'=>gmdate('Y-m-d\TH:i:s\Z'),'execution_attempt_started_at'=>$basis['execution_attempt_started_at'],
        'execution_observed_at'=>$basis['execution_observed_at'],'timezone'=>'UTC','window_days'=>7,
        'periods'=>['before'=>['from'=>$first->modify('-7 days')->format('Y-m-d'),'to'=>$first->modify('-1 day')->format('Y-m-d')],
            'after'=>['from'=>$last->modify('+1 day')->format('Y-m-d'),'to'=>$last->modify('+7 days')->format('Y-m-d')],
            'excluded_from'=>$first->format('Y-m-d'),'excluded_to'=>$last->format('Y-m-d')],
        'available_after'=>$last->modify('+8 days')->format('c'),'metrics'=>$metrics,
        'quality'=>['day_rows_complete'=>true,'metric_coverage_confirmed'=>false,'import_completeness_proven'=>false,'truncated'=>false,
            'rows_read'=>14,'source_table'=>'hub_metrics_daily','source_snapshot_sha256'=>str_repeat('d',64),'duplicate_dates'=>[],
            'invalid_dates'=>[],'source_times'=>['first'=>null,'last'=>null,'timestamp_timezone'=>'source_or_database_unspecified'],
            'limitations'=>['saved_import_completeness_unproven','report_date_timezone_unproven','conversion_zero_may_be_normalized','ad_conversion_is_not_confirmed_contact','other_changes_and_seasonality_not_controlled']],
        'confirmed_contacts'=>null,'causal_effect_established'=>false,'business_effect_measured'=>false,
        'external_reads_performed'=>false,'external_writes_performed'=>false,'memory_eligible'=>true];
    $out['assessment_sha256']=FeliceHub1DirectEffectJournal::hash($out,'assessment_sha256');
    $db=$f[0];$db->jobs[$id]['status']='done';$p=json_decode($db->jobs[$id]['payload_json'],true);$p['effect_started_at']=gmdate('c');$p['effect_result']=$out;
    $db->jobs[$id]['payload_json']=json_encode($p,JSON_UNESCAPED_UNICODE);
    $db->logs[]=['id'=>++$db->logSeq,'action_type'=>'hub1_direct_effect_result','scope_key'=>'hub1_effect_result:'.$id,'actor_user_id'=>3,'status'=>'recorded',
        'payload_json'=>json_encode(['schema'=>'felice.hub1.direct_effect.result.v1','effect_job_id'=>$id,'effect_request_audit_id'=>$v['last_request_audit_id'],
            'execute_job_id'=>79,'execution_result_audit_id'=>$basis['execution_result_audit_id'],'operation_sha256'=>$basis['operation_sha256']]),
        'result_json'=>json_encode($out,JSON_UNESCAPED_UNICODE)];return$out;
}
function effectTables(array $f):array{
    $logs=$f[0]->logs;foreach($logs as &$row){$row['domain']=$row['domain']??'direct';$row['executed_at']=$row['executed_at']??null;}unset($row);
    return['case'=>$f[0]->case,'jobs'=>array_values($f[0]->jobs),'logs'=>$logs];
}

if(($argv[1]??'')==='--export-fixture'){
    $f=effectFixture();queueEffect($f);echo json_encode(effectTables($f),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;
}
if(in_array($argv[1]??'',['--project-fixture','--approve-experience','--revoke-experience'],true)){
    $data=json_decode(stream_get_contents(STDIN,1048576),true,64,JSON_THROW_ON_ERROR);$f=effectFixture(false);
    $f[0]->case=$data['case'];$f[0]->logs=$data['logs'];$f[0]->jobs=[];
    foreach($data['jobs'] as $row)$f[0]->jobs[$row['id']]=$row;
    $f[0]->jobSeq=max(array_keys($f[0]->jobs));$f[0]->logSeq=max(array_column($f[0]->logs,'id'));
    [$f[3],$f[4],$f[5]]=$f[1]->context(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],1);
    if($argv[1]==='--project-fixture')echo json_encode(effectView($f),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
    else{effectDecision($f,$argv[1]==='--approve-experience'?'approved':'revoked');echo json_encode(effectTables($f),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);}exit;
}

$f=effectFixture(false);check(effectView($f)['state']==='not_ready'&&!effectView($f)['can_request'],'approval does not permit effect assessment');
$f=effectFixture();$v=effectView($f);check($v['state']==='idle'&&$v['can_request'],'verified applied has separate assessment command');
$queued=queueEffect($f);check($queued['state']==='pending'&&$queued['effect_job_id']===80,'saved assessment queued');
queueEffect($f,0);check(count($f[0]->jobs)===4,'lost response duplicate does not requeue');
$out=effectOutcome($f);$v=effectView($f);
check($v['state']==='unverified'&&$v['assessment']['metrics'][2]['before']['value']==='140.00','decimal saved observations preserved');
check($v['experience']['can_approve']&&str_contains($v['experience']['summary'],'Эффект изменения и причинная связь не установлены'),'bounded experience candidate');
$hash=$v['experience']['candidate_hash'];denied(fn()=>effectDecision($f,'approved',str_repeat('b',64)),409);
$approved=effectDecision($f,'approved');check($approved['experience']['status']==='approved'&&$approved['experience']['can_revoke'],'explicit memory approval');
$count=count($f[0]->logs);effectDecision($f,'approved',$hash,0);check(count($f[0]->logs)===$count,'memory approval double click idempotent');
denied(fn()=>effectDecision($f,'rejected',$hash),409);
$v=effectDecision($f,'revoked');check($v['experience']['status']==='revoked'&&!$v['experience']['can_revoke'],'explicit memory revocation');
denied(fn()=>effectDecision($f,'approved',$hash,0),409);
effectDecision($f,'approved');$oldHash=effectView($f)['experience']['approved_hash'];
queueEffect($f);effectOutcome($f);$v=effectView($f);
check($v['experience']['status']==='approved'&&!$v['experience']['is_current']&&$v['experience']['approved_hash']===$oldHash&&$v['experience']['can_approve'],'new assessment cannot replace approved experience automatically');
effectDecision($f,'approved');check(effectView($f)['experience']['is_current'],'explicit replacement approved');
$event=json_decode($f[0]->logs[0]['payload_json'],true);$event['status']='rejected';$event['revision']=2;$f[0]->logs[0]['payload_json']=json_encode($event);
$f[5]=(new FeliceHub1ProposalJournal($f[0]))->current(88,$f[4],77);
check(effectView($f)['experience']['status']==='approved','historical experience survives later proposal revocation');

$fx=effectFixture();queueEffect($fx);effectOutcome($fx);effectDecision($fx,'approved');
queueEffect($fx);effectOutcome($fx);$fx[0]->logs[count($fx[0]->logs)-1]['result_json']='broken';
$v=effectView($fx);
check($v['state']==='unavailable'&&$v['experience']['status']==='approved'&&$v['experience']['can_revoke']&&!$v['experience']['can_approve'],
    'broken new assessment preserves separately verified prior experience');
effectDecision($fx,'revoked');check(effectView($fx)['experience']['status']==='revoked','prior experience remains revocable after new assessment failure');

foreach(['hash','actor','scope','precision','causality','period','anchor','missing','job','quality','snapshot','limitations'] as $failure){
    $fx=effectFixture();queueEffect($fx);$o=effectOutcome($fx);$idx=count($fx[0]->logs)-1;
    if($failure==='actor')$fx[0]->logs[$idx]['actor_user_id']=4;
    elseif($failure==='hash')$o['assessment_sha256']=str_repeat('b',64);
    elseif($failure==='scope')$o['account_external_id']='foreign';
    elseif($failure==='precision')$o['metrics'][2]['before']['value']=140;
    elseif($failure==='causality')$o['causal_effect_established']=true;
    elseif($failure==='period')$o['periods']['after']['from']='2000-01-01';
    elseif($failure==='anchor')$o['execution_observed_at']=gmdate('c');
    elseif($failure==='missing')$o['metrics'][0]['before']['missing_dates']=['2000-01-01'];
    elseif($failure==='quality')$o['quality']['rows_read']=999;
    elseif($failure==='snapshot')$o['quality']['source_snapshot_sha256']='bad';
    elseif($failure==='limitations')$o['quality']['limitations']=[];
    if($failure!=='hash')$o['assessment_sha256']=FeliceHub1DirectEffectJournal::hash($o,'assessment_sha256');
    $fx[0]->logs[$idx]['result_json']=json_encode($o);$p=json_decode($fx[0]->jobs[80]['payload_json'],true);$p['effect_result']=$o;
    $fx[0]->jobs[80]['payload_json']=json_encode($p);if($failure==='job')$fx[0]->jobs[80]['status']='error';
    $v=effectView($fx);check($v['state']==='unavailable'&&!$v['experience']['can_approve'],'invalid evidence fails closed '.$failure);
}
$fx=effectFixture();$fx[0]->failAudit=true;
try{queueEffect($fx);throw new LogicException('Expected rollback');}catch(RuntimeException $e){check($e->getMessage()==='simulated audit failure','effect audit failure surfaced');}
check(count($fx[0]->jobs)===3,'assessment job rolls back with failed request event');
$fx=effectFixture();queueEffect($fx);effectOutcome($fx);$count=count($fx[0]->logs);$fx[0]->failAudit=true;
try{effectDecision($fx,'approved');throw new LogicException('Expected rollback');}catch(RuntimeException $e){check($e->getMessage()==='simulated audit failure','memory audit failure surfaced');}
check(count($fx[0]->logs)===$count&&!effectView($fx)['experience']['can_revoke'],'failed memory approval leaves no active experience');
$fx=effectFixture();$fx[2]['permissions']['layer_direct']=false;denied(fn()=>queueEffect($fx),403);
echo "Direct effect/experience: OK (exact applied history, saved queue, decimal observations, explicit review/revoke, no automatic replacement, evidence bindings, rollback)\n";
