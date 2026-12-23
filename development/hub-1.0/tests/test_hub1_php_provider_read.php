<?php
declare(strict_types=1);
/** Execute the real queue, existing management validator, observation projection. */
require_once __DIR__.'/../overlay/felice_hub/classes/hub_v100/provider_read.php';
$candidate=getenv('HUB1_CANDIDATE_DIR');
if(!$candidate)throw new RuntimeException('HUB1_CANDIDATE_DIR is required for the native management validator');
require_once $candidate.'/felice_hub/classes/hub_v0979/management.php';
function check($ok,string $label):void{if(!$ok)throw new RuntimeException('FAIL '.$label);}
function denied(callable $fn,int $code):void{
    try{$fn();}catch(FeliceHub1ProposalError $e){check($e->getCode()===$code,'expected denial '.$code);return;}
    throw new RuntimeException('Expected denial '.$code);
}
class ReadResult {
    private array $rows;
    function __construct(array $rows){$this->rows=$rows;}
    function fetch_assoc():?array{return array_shift($this->rows);}
    function free():void{}
}
class ReadStatement {
    private $db;private string $sql;private array $args=[],$rows=[];
    public int $affected_rows=0,$insert_id=0;
    function __construct($db,string $sql){$this->db=$db;$this->sql=$sql;}
    function bind_param(string $types,&...$args):bool{check(strlen($types)===count($args),'bind count');$this->args=$args;return true;}
    function execute():bool{
        $s=$this->sql;$a=$this->args;$db=$this->db;$db->queries[]=$s;
        if(str_starts_with($s,'SELECT id FROM hub_agent_strategy_memory')){
            check($db->tx,'case lock inside transaction');$db->locked=true;
            if($db->changeOnLock){$db->case['action_json']=$db->changeOnLock;$db->changeOnLock=null;}
            $this->rows=$a[0]===$db->case['id']&&$a[1]===$db->case['created_by']?[['id'=>$a[0]]]:[];
        }elseif(str_contains($s,'FROM hub_agent_strategy_memory')){
            $this->rows=in_array($db->case['id'],$a,true)?[$db->case]:[];
        }elseif(str_starts_with($s,'SELECT')&&str_contains($s,'FROM hub_agent_jobs')){
            $row=$db->jobs[$a[0]]??null;$type=str_contains($s,"job_type='user_request'")?'user_request':'hub1_direct_read';
            $this->rows=$row&&$row['created_by']===$a[1]&&$row['job_type']===$type?[$row]:[];
        }elseif(str_starts_with($s,'SELECT')&&str_contains($s,'FROM hub_agent_action_log')){
            preg_match("/action_type='([^']+)'/",$s,$m);$type=$m[1];
            $rows=array_values(array_filter($db->logs,fn($r)=>$r['scope_key']===$a[0]&&$r['action_type']===$type));
            $this->rows=$rows?[end($rows)]:[];
        }elseif(str_starts_with($s,'INSERT INTO hub_agent_jobs')){
            check($db->tx&&$db->locked,'queue shares approval lock');
            $this->insert_id=++$db->jobSeq;$this->affected_rows=1;
            $db->jobs[$this->insert_id]=['id'=>$this->insert_id,'job_type'=>'hub1_direct_read','status'=>'pending','payload_json'=>$a[0],'created_by'=>$a[1]];
        }elseif(str_starts_with($s,'INSERT INTO hub_agent_action_log')){
            check($db->tx&&$db->locked,'atomic consent journal');
            check(str_contains($s,"'recorded'")&&str_contains($s,'NULL'),'observation is not execution');
            if($db->failAudit)throw new RuntimeException('simulated audit failure');
            $this->insert_id=++$db->logSeq;$this->affected_rows=1;
            $db->logs[]=['id'=>$this->insert_id,'action_type'=>'hub1_provider_read_request','scope_key'=>$a[0],
                'actor_user_id'=>$a[1],'status'=>'recorded','payload_json'=>$a[4],'result_json'=>$a[5]];
        }elseif(str_starts_with($s,'UPDATE hub_agent_jobs SET payload_json=')){
            check($db->tx&&$db->locked,'bind queue before commit');
            $db->jobs[$a[1]]['payload_json']=$a[0];$this->affected_rows=1;
        }else throw new RuntimeException('Unexpected SQL: '.$s);
        return true;
    }
    function get_result():ReadResult{return new ReadResult($this->rows);}
    function close():void{}
}
class ReadDb {
    public array $jobs=[],$logs=[],$case=[],$queries=[],$snapshot=[];
    public int $jobSeq=77,$logSeq=20;
    public bool $tx=false,$locked=false,$failAudit=false;
    public ?string $changeOnLock=null;
    function prepare(string $sql):ReadStatement{return new ReadStatement($this,$sql);}
    function begin_transaction():bool{$this->snapshot=[$this->jobs,$this->logs,$this->jobSeq,$this->logSeq];$this->locked=false;return$this->tx=true;}
    function commit():bool{$this->tx=false;$this->locked=false;return true;}
    function rollback():bool{[$this->jobs,$this->logs,$this->jobSeq,$this->logSeq]=$this->snapshot;$this->tx=false;$this->locked=false;return true;}
}
function fixture():array{
    $db=new ReadDb();$uid=3;$jobId=77;$caseId=88;
    $actor=['is_admin'=>true,'user_id'=>$uid,'group_id'=>0,'permissions'=>['layer_agent'=>true,'layer_direct'=>true,'agent_manual_request'=>true]];
    $scope=['domain'=>'direct','source'=>'yandex_direct','account_id'=>7,'account_external_id'=>'direct7'];
    $draft=['schema'=>'felice.hub.proposal_draft.v1','source'=>'yandex_direct','account_id'=>7,'account_external_id'=>'direct7','object_id'=>'123',
        'proposal_id'=>'hp1_1234567890abcdef1234','before'=>['negative_keywords'=>['бесплатно']],
        'after'=>['negative_keywords'=>['бесплатно','петли отдельно']],'evidence_refs'=>['mgmt:evidence1'],
        'expected_kpi'=>'account_contacts','can_execute'=>false];
    $baseline=['schema'=>'felice.management_case.baseline.v1','owner_id'=>3,'analysis_job_id'=>77,'scope'=>$scope,
        'read_policy'=>['mode'=>'saved_only','max_external_requests'=>0]];
    $action=['schema'=>'felice.management_case.action.v1','revision'=>2,'decision'=>['status'=>'proposed'],
        'proposal'=>['strategy_review'=>['schema'=>'felice.management.priorities.v1','priorities'=>[
            ['action'=>'Уточнить минус-фразы','rationale'=>'Сохранённый анализ','hub1_proposal'=>$draft]]]]];
    $db->case=['id'=>88,'created_by'=>3,'memory_type'=>'management_case','source_ref'=>'management_case:'.str_repeat('a',32),
        'domain'=>'direct','status'=>'proposed','title'=>'Кухни','baseline_json'=>json_encode($baseline),'action_json'=>json_encode($action),'outcome_json'=>'{}'];
    $db->jobs[77]=['id'=>77,'created_by'=>3,'job_type'=>'user_request','status'=>'done','payload_json'=>json_encode([
        'understanding'=>['skill'=>'direct','account_id'=>7,'account_external_id'=>'direct7'],'answer_meta'=>['management_case_id'=>88],
        'read_policy'=>['mode'=>'saved_only'],'saved_only'=>true])];
    $case=['id'=>88,'scope'=>$scope,'baseline'=>$baseline,'action'=>$action,'can_manage'=>true];
    $project=felice_hub1_case_projects($case)[$draft['proposal_id']];
    $event=['schema'=>'felice.hub1.proposal.decision.v1','case_id'=>88,'job_id'=>77,'proposal_id'=>$project['proposal_id'],
        'payload_hash'=>$project['payload_hash'],'revision'=>1,'status'=>'approved_for_preparation','comment'=>'',
        'execution_allowed'=>false,'external_writes_performed'=>false];
    $db->logs[]=['id'=>20,'actor_user_id'=>3,'status'=>'recorded','action_type'=>'hub1_proposal_decision',
        'scope_key'=>'hub1_proposal:88:'.$project['proposal_id'],'payload_json'=>json_encode($event)];
    $approval=(new FeliceHub1ProposalJournal($db))->current(88,$project,77);
    return[$db,new FeliceHub1ProviderReadJournal($db),$actor,$case,$project,$approval];
}
function queue(array $f,int $expected=0):array{
    [$db,$journal,$actor,$case,$project,$approval]=$f;
    return$journal->request(3,$actor,77,88,$project['proposal_id'],$project['payload_hash'],$approval['revision'],$expected);
}
function observation(array $f,array $terms,int $ago=0):void{
    [$db,$journal,$actor,$case,$project,$approval]=$f;$request=end($db->logs);$event=json_decode($request['payload_json'],true);
    $d=$event['descriptor'];$jid=$event['read_job_id'];$hash=FeliceHub1ProviderReadJournal::descriptorHash($d);
    $response=['result'=>['Campaigns'=>[['Id'=>123,'Type'=>'UNIFIED_CAMPAIGN','NegativeKeywords'=>['Items'=>$terms]]]]];
    $evidence=[];foreach(['case_id','job_id','owner_id','proposal_id','payload_hash','approval_audit_id','approval_revision','account_id','account_external_id','object_id'] as $key)$evidence[$key]=$d[$key];
    $evidence+=['schema'=>'felice.hub1.provider_read.observation.v1','purpose'=>'observation_only','source'=>'yandex_direct',
        'transport'=>'existing_unified_agent_client','observed_at'=>gmdate('Y-m-d\TH:i:s\Z',time()-$ago),
        'descriptor_sha256'=>$hash,'response_sha256'=>hash('sha256',felice_hub1_proposal_json($response))];
    $result=['schema'=>'felice.hub1.direct_live_read.v1','status'=>'read','reason'=>'current_campaign_read',
        'provider_response'=>$response,'read_evidence'=>$evidence,'request_count'=>1,'external_writes_performed'=>false];
    $db->jobs[$jid]['status']='done';
    $db->logs[]=['id'=>++$db->logSeq,'action_type'=>'hub1_provider_read_result','actor_user_id'=>3,'status'=>'recorded',
        'scope_key'=>'hub1_read_result:'.$jid,
        'payload_json'=>felice_hub1_proposal_json(['schema'=>FeliceHub1ProviderReadJournal::RESULT_SCHEMA,
            'read_job_id'=>$jid,'read_request_audit_id'=>$request['id'],'descriptor_sha256'=>$hash]),
        'result_json'=>felice_hub1_proposal_json($result)];
}
function view(array $f):array{return$f[1]->current($f[3],$f[4],$f[5],77);}

if(defined('HUB1_READ_FIXTURES_ONLY')&&HUB1_READ_FIXTURES_ONLY)return;

// Test-only PHP↔worker bridge. Production actions do not accept these objects.
if(($argv[1]??'')==='--export-fixture'){
    $f=fixture();queue($f);
    echo json_encode(['case'=>$f[0]->case,'jobs'=>array_values($f[0]->jobs),'logs'=>$f[0]->logs],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;
}
if(($argv[1]??'')==='--project-fixture'){
    $data=json_decode(stream_get_contents(STDIN,1048576),true,64,JSON_THROW_ON_ERROR);$f=fixture();
    $f[0]->case=$data['case'];$f[0]->logs=$data['logs'];$f[0]->jobs=[];
    foreach($data['jobs'] as $row)$f[0]->jobs[$row['id']]=$row;
    [$case,$project,$approval]=$f[1]->context(3,$f[2],77,88,$f[4]['proposal_id'],$f[4]['payload_hash'],1);
    echo json_encode($f[1]->current($case,$project,$approval,77),JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);exit;
}

$f=fixture();$before=$f[0]->jobs[77];check(view($f)['state']==='idle','approved initial state');
$queued=queue($f);check($queued['state']==='pending'&&$queued['read_job_id']===78,'existing queue used');
check($f[0]->jobs[77]===$before,'saved-only original question not mutated');
check($f[0]->case['baseline_json']===json_encode($f[3]['baseline']),'analysis baseline remains saved-only');
$event=json_decode($f[0]->logs[1]['payload_json'],true);$policy=$event['execution_policy'];
check($policy['mode']==='allow_api_reads'&&$policy['max_external_requests']===1&&$policy['external_writes_allowed']===false,'one new read consent');
check($policy['allowed_accounts']===['yandex_direct'=>[['account_id'=>7,'account_external_id'=>'direct7']]],'exact account');
check(strtotime($event['expires_at'])-strtotime($event['requested_at'])===900,'bounded consent');
check(queue($f)['read_job_id']===78&&queue($f,21)['read_job_id']===78&&count($f[0]->jobs)===2,'double click idempotent');
$queries=count($f[0]->queries);view($f);
foreach(array_slice($f[0]->queries,$queries) as $sql)check(str_starts_with($sql,'SELECT'),'status only reads');

observation($f,['бесплатно']);$v=view($f);
check($v['state']==='read'&&$v['current_terms']===['бесплатно']&&$v['proposed_terms']===['бесплатно','петли отдельно'],'exact preview');
check($v['can_execute']===false&&$v['external_writes_performed']===false,'observation never authorizes execution');
check(queue($f)['read_job_id']===78,'lost submit response recovers completed job');
$new=queue($f,21);check($new['read_job_id']===79,'explicit refresh with current request revision');
$oldResult=$f[0]->logs[2];observation($f,['бесплатно']);
$oldResult['id']=++$f[0]->logSeq;$f[0]->logs[]=$oldResult;
check(view($f)['state']==='read'&&view($f)['read_job_id']===79,'late old job cannot mask newer result');

foreach([['бесплатно','петли отдельно'],['дорого']] as $terms){
    $fx=fixture();queue($fx);observation($fx,$terms);$v=view($fx);
    check($v['state']===($terms===['дорого']?'stale':'already_applied'),'drift or target already exists');
    check($v['proposed_terms']===null,'no valid change for drift/already applied');
}
$fx=fixture();queue($fx);observation($fx,['бесплатно'],301);check(view($fx)['state']==='stale','old observation expires');
$fx=fixture();queue($fx);observation($fx,['бесплатно']);
$r=json_decode($fx[0]->logs[2]['result_json'],true);$r['provider_response']['result']['Campaigns'][0]['NegativeKeywords']['Items'][]='tampered';
$fx[0]->logs[2]['result_json']=json_encode($r);check(view($fx)['state']==='unavailable','response hash checked');
$fx=fixture();queue($fx);observation($fx,['бесплатно']);
$r=json_decode($fx[0]->logs[2]['result_json'],true);$r['read_evidence']['approval_revision']=99;
$fx[0]->logs[2]['result_json']=json_encode($r);check(view($fx)['state']==='unavailable','exact approval bound');
$fx=fixture();queue($fx);observation($fx,['бесплатно']);
$e=json_decode($fx[0]->logs[0]['payload_json'],true);$e['status']='rejected';$e['revision']=2;$fx[0]->logs[0]['payload_json']=json_encode($e);
check(view($fx)['state']==='stale'&&view($fx)['current_terms']===null,'revoked approval discards observation');
$fx[5]=(new FeliceHub1ProposalJournal($fx[0]))->current(88,$fx[4],77);
check(view($fx)['state']==='not_approved','current rejected state');
$e['status']='approved_for_preparation';$e['revision']=3;$fx[0]->logs[0]['payload_json']=json_encode($e);$fx[0]->logs[0]['id']=23;
$fx[5]=(new FeliceHub1ProposalJournal($fx[0]))->current(88,$fx[4],77);
check(view($fx)['state']==='stale','reapproval never reuses prior consent');

$fx=fixture();$noAdmin=$fx[2];$noAdmin['is_admin']=false;
denied(fn()=>$fx[1]->request(3,$noAdmin,77,88,$fx[4]['proposal_id'],$fx[4]['payload_hash'],1,0),403);
denied(fn()=>$fx[1]->request(3,$fx[2],77,88,$fx[4]['proposal_id'],$fx[4]['payload_hash'],9,0),409);
denied(fn()=>$fx[1]->request(3,$fx[2],77,88,$fx[4]['proposal_id'],str_repeat('b',64),1,0),409);
$fx[0]->case['created_by']=4;denied(fn()=>queue($fx),404);
check(count($fx[0]->jobs)===1,'denials enqueue nothing');
$fx=fixture();$fx[0]->failAudit=true;
try{queue($fx);throw new LogicException('Expected audit failure');}catch(RuntimeException $e){check($e->getMessage()==='simulated audit failure','audit failure surfaced');}
check(count($fx[0]->jobs)===1&&count($fx[0]->logs)===1,'failed consent rolls back job');
$fx=fixture();$changed=$fx[3]['action'];$changed['proposal']['strategy_review']['priorities'][0]['hub1_proposal']['after']['negative_keywords'][]='новое';
$fx[0]->changeOnLock=json_encode($changed);denied(fn()=>queue($fx),409);
check(count($fx[0]->jobs)===1,'canonical draft reloaded after lock');
$fx=fixture();queue($fx);$event=json_decode($fx[0]->logs[1]['payload_json'],true);$event['expires_at']=gmdate('c',time()-1);
$fx[0]->logs[1]['payload_json']=json_encode($event);check(view($fx)['state']==='stale','stuck consent expires');
check(queue($fx,21)['read_job_id']===79,'expired job superseded only by new explicit command');
echo "Provider read queue/view: OK (ownership, native context, consent, transactions, replay, drift, expiry, observations)\n";
