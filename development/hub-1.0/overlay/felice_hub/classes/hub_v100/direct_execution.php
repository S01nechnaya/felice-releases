<?php
declare(strict_types=1);
/** Exact final consent and immutable execution history. Network IO is in worker. */
require_once __DIR__.'/provider_read.php';

final class FeliceHub1DirectExecutionJournal
{
    public const PLAN_SCHEMA='felice.hub1.direct_execute.plan.v1';
    public const VIEW_SCHEMA='felice.hub1.direct_execute.view.v1';
    private $db;
    private bool $ownsDb;
    public function __construct($db=null){
        $this->ownsDb=$db===null;
        if($db===null){require_once dirname(__DIR__).'/hub_v080/db.php';$db=FeliceHub080Db::connect();}
        $this->db=$db;
    }
    public function __destruct(){if($this->ownsDb&&$this->db)try{$this->db->close();}catch(Throwable $e){}}
    public static function json(array $v):string{
        $raw=json_encode($v,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
        if(strlen($raw)>262144)throw new FeliceHub1ProposalError('Слишком большое описание изменения.',409);
        return$raw;
    }
    public static function planHash(array $plan):string{
        unset($plan['operation_sha256']);
        $sort=static function($v)use(&$sort){
            if(!is_array($v))return$v;
            if(!array_is_list($v))ksort($v,SORT_STRING);
            foreach($v as &$value)$value=$sort($value);unset($value);return$v;
        };
        return hash('sha256',self::json($sort($plan)));
    }
    private static function decode($raw):array{
        if(!is_string($raw)||strlen($raw)>262144)throw new RuntimeException('Execution record invalid');
        $v=json_decode($raw,true,64,JSON_THROW_ON_ERROR);
        if(!is_array($v))throw new RuntimeException('Execution record invalid');return$v;
    }
    private function rows(string $sql,array $args,string $types):array{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Execution query preparation failed');
        try{
            if($args&&!$st->bind_param($types,...$args))throw new RuntimeException('Execution binding failed');
            if(!$st->execute())throw new RuntimeException('Execution query failed');
            $rs=$st->get_result();if(!$rs)throw new RuntimeException('Execution result unavailable');
            $out=[];while(($row=$rs->fetch_assoc())!==null)$out[]=$row;$rs->free();return$out;
        }finally{$st->close();}
    }
    private function write(string $sql,array $args,string $types):int{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Execution write preparation failed');
        try{
            if(!$st->bind_param($types,...$args)||!$st->execute()||(int)$st->affected_rows!==1)
                throw new RuntimeException('Execution write not saved');
            return(int)$st->insert_id;
        }finally{$st->close();}
    }
    private function latest(string $type,string $scope):?array{
        return$this->rows('SELECT id,actor_user_id,status,payload_json,result_json FROM hub_agent_action_log WHERE action_type=? AND scope_key=? ORDER BY id DESC LIMIT 1',[$type,$scope],'ss')[0]??null;
    }
    private static function scope(int $caseId,string $pid):string{
        if($caseId<1||!preg_match('/^hp1_[a-f0-9]{20}$/D',$pid))throw new FeliceHub1ProposalError('Неверное предложение.',400);
        return'hub1_execute:'.$caseId.':'.$pid;
    }
    private static function actor(int $uid,array $actor):void{
        if($uid<1||($actor['user_id']??null)!==$uid||($actor['is_admin']??null)!==true||($actor['group_id']??null)!==0)
            throw new FeliceHub1ProposalError('Применение доступно действующему администратору.',403);
        foreach(['layer_agent','agent_manual_request','layer_direct','marketing_manage_direct'] as $key)
            if(($actor['permissions'][$key]??null)!==true)throw new FeliceHub1ProposalError('Нет права изменять настройки Директа.',403);
    }
    private function lockCase(int $uid,int $caseId):void{
        if(count($this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",[$caseId,$uid],'ii'))!==1)
            throw new FeliceHub1ProposalError('Исходная карточка недоступна.',404);
    }
    private function job(int $id,int $uid,string $type):array{
        $row=$this->rows('SELECT id,job_type,status,created_by,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type=? LIMIT 1',[$id,$uid,$type],'iis')[0]??null;
        if(!$row)throw new RuntimeException('Execution job unavailable');return$row;
    }
    private function entry(array $row,int $uid):array{
        $e=self::decode($row['payload_json']??null);$p=$e['plan']??null;
        if(($row['status']??null)!=='recorded'||(int)($row['actor_user_id']??0)!==$uid||
           ($e['schema']??null)!=='felice.hub1.direct_execute.request.v1'||($e['explicit_execution_consent']??null)!==true||
           !is_int($e['execute_job_id']??null)||$e['execute_job_id']<1||!is_array($p)||
           ($p['schema']??null)!==self::PLAN_SCHEMA||($p['descriptor']['owner_id']??null)!==$uid||
           ($p['operation_sha256']??null)!==self::planHash($p))throw new RuntimeException('Execution consent invalid');
        return$e;
    }
    /** A server-only plan derived from the verified worker observation. */
    public function plan(array $case,array $project,array $approval,int $jobId):?array{
        $read=(new FeliceHub1ProviderReadJournal($this->db))->current($case,$project,$approval,$jobId);
        if(($read['state']??null)!=='read')return null;
        $check=FeliceHub1ProviderPreflight::approvedProjectRequest($case,$project,$approval,$jobId);
        if(($check['state']??null)!=='read_request_prepared')return null;
        $row=$this->latest('hub1_provider_read_result','hub1_read_result:'.$read['read_job_id']);
        if(!$row||(int)$row['actor_user_id']!==$case['baseline']['owner_id']||$row['status']!=='recorded')return null;
        $id=self::decode($row['payload_json']);$result=self::decode($row['result_json']);
        if(($id['read_request_audit_id']??null)!==$read['last_request_audit_id']||
           ($id['read_job_id']??null)!==$read['read_job_id']||($result['status']??null)!=='read')return null;
        $evidence=$result['read_evidence']??[];$response=$result['provider_response']??[];
        $inspection=FeliceHub1ProviderPreflight::inspectGetResponse($check['read_descriptor'],$response);
        if(($inspection['state']??null)!=='candidate'||($evidence['observed_at']??null)!==$read['observed_at']||
           ($evidence['response_sha256']??null)!==hash('sha256',felice_hub1_proposal_json($response)))return null;
        $plan=['schema'=>self::PLAN_SCHEMA,'descriptor'=>$check['read_descriptor'],
            'read_job_id'=>$read['read_job_id'],'read_request_audit_id'=>$read['last_request_audit_id'],
            'read_result_audit_id'=>(int)$row['id'],'observed_at'=>$read['observed_at'],
            'response_sha256'=>$evidence['response_sha256'],'current_terms'=>$read['current_terms'],
            'target_terms'=>$read['proposed_terms'],'campaign_type'=>$response['result']['Campaigns'][0]['Type']];
        $plan['operation_sha256']=self::planHash($plan);return$plan;
    }
    private function outcome(int $jobId,int $auditId,array $plan):?array{
        $row=$this->latest('hub1_direct_execute_result','hub1_execute_result:'.$jobId);
        if(!$row)return null;
        $id=self::decode($row['payload_json']);$out=self::decode($row['result_json']);
        if($row['status']!=='recorded'||(int)$row['actor_user_id']!==$plan['descriptor']['owner_id']||
           ($id['schema']??null)!=='felice.hub1.direct_execute.result.v1'||
           ($id['execute_job_id']??null)!==$jobId||($id['execution_request_audit_id']??null)!==$auditId||
           ($id['operation_sha256']??null)!==$plan['operation_sha256']||
           ($out['schema']??null)!=='felice.hub1.direct_execute.outcome.v1'||($out['execute_job_id']??null)!==$jobId||
           ($out['operation_sha256']??null)!==$plan['operation_sha256']||
           !in_array($out['status']??null,['applied','already_applied','stale','blocked','failed','unknown'],true)||
           !is_bool($out['update_attempted']??null)||!is_bool($out['update_acknowledged']??null)||
           !is_bool($out['application_verified']??null)||!is_bool($out['reconciliation_required']??null)||
           !array_key_exists('desired_state_observed',$out)||!in_array($out['desired_state_observed'],[true,false,null],true)||
           !is_int($out['read_requests']??null)||$out['read_requests']<0||$out['read_requests']>2||
           !is_int($out['write_requests']??null)||$out['write_requests']<0||$out['write_requests']>1||
           $out['update_attempted']!==($out['write_requests']===1)||
           !is_array($out['error_codes']??null)||!is_array($out['warning_codes']??null)||
           !array_key_exists('external_writes_performed',$out)||
           !in_array($out['external_writes_performed'],[true,false,null],true)||($out['business_effect_measured']??null)!==false)
            throw new RuntimeException('Execution result binding invalid');
        foreach(array_merge($out['error_codes'],$out['warning_codes']) as $code)
            if(!is_int($code)||$code<0)throw new RuntimeException('Execution provider code invalid');
        if($out['status']==='applied'&&(!$out['update_attempted']||!$out['update_acknowledged']||!$out['application_verified']||
           $out['desired_state_observed']!==true||$out['external_writes_performed']!==true||$out['read_requests']!==2||
           $out['reconciliation_required']||$out['error_codes']))
            throw new RuntimeException('Unverified execution success');
        if($out['status']!=='applied'&&$out['application_verified'])throw new RuntimeException('Contradictory execution verification');
        if(in_array($out['status'],['already_applied','stale','blocked'],true)&&
           ($out['update_attempted']||$out['update_acknowledged']||$out['external_writes_performed']!==false||$out['reconciliation_required']))
            throw new RuntimeException('Read-only execution outcome has write effects');
        if($out['status']==='already_applied'&&($out['desired_state_observed']!==true||$out['read_requests']!==1))
            throw new RuntimeException('Unverified existing target');
        if($out['status']==='failed'&&(!$out['update_attempted']||$out['update_acknowledged']||
           $out['external_writes_performed']!==false||$out['reconciliation_required']||!$out['error_codes']))
            throw new RuntimeException('Unconfirmed provider rejection');
        if($out['status']==='unknown'&&(!$out['reconciliation_required']||
           $out['external_writes_performed']!==($out['update_acknowledged']?true:null)||
           ($out['update_acknowledged']&&!$out['update_attempted'])))
            throw new RuntimeException('Unknown execution effects invalid');
        return$out;
    }
    /** Unresolved attempts fence the entire campaign, including other cases. */
    private function campaignUncertain(array $d):bool{
        $row=$this->latest('hub1_direct_write_attempt','hub1_campaign:'.$d['account_id'].':'.$d['object_id']);
        if(!$row)return false;
        $attempt=self::decode($row['payload_json']);
        if($row['status']!=='recorded'||(int)$row['actor_user_id']<1||
           ($attempt['schema']??null)!=='felice.hub1.direct_execute.attempt.v1'||
           !is_int($attempt['execute_job_id']??null)||$attempt['execute_job_id']<1||
           !is_int($attempt['execution_request_audit_id']??null)||$attempt['execution_request_audit_id']<1||
           !is_string($attempt['operation_sha256']??null)||!preg_match('/^[a-f0-9]{64}$/D',$attempt['operation_sha256'])||
           ($attempt['provider_outcome']??null)!=='unknown_until_result'||
           !array_key_exists('external_writes_performed',$attempt)||$attempt['external_writes_performed']!==null)return true;
        $out=$this->outcome($attempt['execute_job_id'],$attempt['execution_request_audit_id'],
            ['descriptor'=>['owner_id'=>(int)$row['actor_user_id']],'operation_sha256'=>$attempt['operation_sha256']]);
        return!$out||!in_array($out['status'],['applied','failed'],true);
    }
    private static function base(array $case,array $project,array $approval,int $jobId):array{
        return['schema'=>self::VIEW_SCHEMA,'job_id'=>$jobId,'case_id'=>(int)$case['id'],
            'proposal_id'=>$project['proposal_id'],'payload_hash'=>$project['payload_hash'],
            'approval_revision'=>(int)$approval['revision'],'state'=>'not_ready',
            'message'=>'Согласуйте предложение и получите актуальные данные перед подтверждением изменения.',
            'can_confirm'=>false,'confirmation_hash'=>null,'confirmation_expires_at'=>null,
            'current_terms'=>null,'target_terms'=>null,'added_phrase'=>null,
            'account_id'=>(int)($case['scope']['account_id']??0),
            'account_name'=>(string)($case['account_name']??$case['scope']['account_name']??$case['scope']['account_external_id']??''),
            'object_id'=>$project['object_id'],'last_execution_request_audit_id'=>0,'execute_job_id'=>null,
            'write_attempted'=>false,'external_writes_performed'=>false,'can_reconcile'=>false,
            'reconciliation'=>['state'=>'idle','message'=>'','job_id'=>null,'last_request_audit_id'=>0,'observed_at'=>null,'current_terms'=>null]];
    }
    private function reconciliation(array $view,array $entry):array{
        $id=$entry['execute_job_id'];$plan=$entry['plan'];$uid=$plan['descriptor']['owner_id'];
        $row=$this->latest('hub1_direct_reconcile_request','hub1_reconcile:'.$id);
        if(!$row)return$view;
        $e=self::decode($row['payload_json']);
        if($row['status']!=='recorded'||(int)$row['actor_user_id']!==$uid||
           ($e['schema']??null)!=='felice.hub1.direct_reconcile.request.v1'||($e['execute_job_id']??null)!==$id||
           ($e['operation_sha256']??null)!==$plan['operation_sha256']||
           ($e['execution_request_audit_id']??null)!==$view['last_execution_request_audit_id']||
           ($e['explicit_read_consent']??null)!==true||!is_int($e['reconcile_job_id']??null))throw new RuntimeException('Reconcile consent invalid');
        $r=&$view['reconciliation'];$r['last_request_audit_id']=(int)$row['id'];$r['job_id']=$e['reconcile_job_id'];
        $job=$this->job($e['reconcile_job_id'],$uid,'hub1_direct_reconcile');
        $payload=self::decode($job['payload_json']);
        if(($payload['schema']??null)!=='felice.hub1.direct_reconcile.job.v1'||
           ($payload['reconcile_request_audit_id']??null)!==(int)$row['id']||($payload['execute_job_id']??null)!==$id)
            throw new RuntimeException('Reconcile job binding invalid');
        if(in_array($job['status'],['pending','running'],true)&&strtotime((string)$e['expires_at'])>=time()){
            $r['state']=$job['status'];$r['message']='Проверяем текущее состояние без повторного изменения.';$view['can_reconcile']=false;return$view;
        }
        $result=$this->latest('hub1_direct_reconcile_result','hub1_reconcile_result:'.$e['reconcile_job_id']);
        if(!$result||$job['status']!=='done'){$r['state']='unavailable';$r['message']='Сверка не завершена. Можно повторить только чтение.';return$view;}
        $identity=self::decode($result['payload_json']);$out=self::decode($result['result_json']);
        if($result['status']!=='recorded'||(int)$result['actor_user_id']!==$uid||
           ($identity['schema']??null)!=='felice.hub1.direct_reconcile.result.v1'||
           ($identity['reconcile_job_id']??null)!==$e['reconcile_job_id']||($identity['reconcile_request_audit_id']??null)!==(int)$row['id']||
           ($identity['execute_job_id']??null)!==$id||($identity['operation_sha256']??null)!==$plan['operation_sha256']||
           ($out['schema']??null)!=='felice.hub1.direct_reconcile.outcome.v1'||($out['execute_job_id']??null)!==$id||
           ($out['operation_sha256']??null)!==$plan['operation_sha256']||($out['external_writes_performed']??null)!==false||
           ($out['application_attribution_confirmed']??null)!==false||($out['execution_fence_cleared']??null)!==false||
           !in_array($out['status']??null,['target_observed','state_observed','unavailable','blocked'],true)||
           !is_int($out['read_requests']??null)||$out['read_requests']<0||$out['read_requests']>1||
           (in_array($out['status'],['target_observed','state_observed'],true)&&
               ($out['read_requests']!==1||!is_array($out['current_terms']??null)||!is_string($out['observed_at']??null)||
                ($out['desired_state_observed']??null)!==($out['status']==='target_observed'))))
            throw new RuntimeException('Reconcile result invalid');
        $r['observed_at']=is_string($out['observed_at']??null)?$out['observed_at']:null;
        $r['current_terms']=is_array($out['current_terms']??null)?$out['current_terms']:null;
        $r['state']=($out['status']??'')==='target_observed'?'target_observed':(($out['status']??'')==='state_observed'?'drift':'unavailable');
        $r['message']=$r['state']==='target_observed'?'Нужные настройки сейчас присутствуют. Исходная попытка остаётся неподтверждённой; повторное изменение заблокировано.':
            ($r['state']==='drift'?'Получено текущее состояние. Оно отличается от цели; исходная попытка не повторяется.':'Сверка временно недоступна. Повторное изменение не выполнялось.');
        return$view;
    }
    /** Local projection only. Confirmation availability is not an execution grant. */
    public function current(array $case,array $project,array $approval,int $jobId):array{
        $v=self::base($case,$project,$approval,$jobId);
        try{
            $latest=$this->latest('hub1_direct_execute_request',self::scope((int)$case['id'],$project['proposal_id']));
            $previousPlan=null;$allowFresh=true;
            if($latest){
                $v['external_writes_performed']=null;
                $entry=$this->entry($latest,$case['baseline']['owner_id']);$previousPlan=$entry['plan'];$d=$previousPlan['descriptor'];
                if($d['case_id']!==(int)$case['id']||$d['job_id']!==$jobId||$d['proposal_id']!==$project['proposal_id'])throw new RuntimeException('Execution history scope invalid');
                $v['last_execution_request_audit_id']=(int)$latest['id'];$v['execute_job_id']=$entry['execute_job_id'];
                $v['current_terms']=$previousPlan['current_terms'];$v['target_terms']=$previousPlan['target_terms'];$v['added_phrase']=$d['single_added_phrase'];
                $job=$this->job($entry['execute_job_id'],$d['owner_id'],'hub1_direct_execute');$payload=self::decode($job['payload_json']);
                if(($payload['schema']??null)!=='felice.hub1.direct_execute.job.v1'||($payload['execution_request_audit_id']??null)!==(int)$latest['id']||
                   ($payload['plan']['operation_sha256']??null)!==$previousPlan['operation_sha256']||
                   self::planHash($payload['plan'])!==$previousPlan['operation_sha256'])throw new RuntimeException('Execution job binding invalid');
                $attempt=$this->latest('hub1_direct_write_attempt','hub1_campaign:'.$d['account_id'].':'.$d['object_id']);
                $a=$attempt?self::decode($attempt['payload_json']):[];
                $durableAttempt=isset($payload['execution_attempt_started_at'])||($a['execute_job_id']??null)===$entry['execute_job_id'];
                $v['write_attempted']=$durableAttempt;
                $active=in_array($job['status'],['pending','running'],true)&&strtotime((string)$entry['expires_at'])>=time();
                if($active){$v['state']=$job['status'];$v['external_writes_performed']=$v['write_attempted']?null:false;$v['message']='Выполняется подтверждённое изменение. Ожидаем результат проверки.';return$v;}
                $out=$this->outcome($entry['execute_job_id'],(int)$latest['id'],$previousPlan);
                if($out){
                    $v['state']=$out['status'];$v['write_attempted']=$durableAttempt||$out['update_attempted'];$v['external_writes_performed']=$out['external_writes_performed'];
                    $messages=['applied'=>'Изменение принято Директом и подтверждено повторным чтением кампании.',
                        'already_applied'=>'Нужные настройки уже были в кампании. Исполнитель не отправлял изменение.',
                        'stale'=>'Настройки изменились после подтверждения. Изменение не отправлено; пересмотрите предложение.',
                        'blocked'=>'Условия применения не подтверждены. Изменение не отправлено.',
                        'failed'=>'Директ отклонил изменение. Пересмотрите предложение; автоматического повтора нет.',
                        'unknown'=>'Результат попытки не подтверждён. Повторное изменение заблокировано; можно проверить текущее состояние.'];
                    $v['message']=$messages[$v['state']];
                    $allowFresh=!$v['write_attempted']&&in_array($v['state'],['blocked','stale','failed'],true);
                }else{
                    $v['state']=$v['write_attempted']?'unknown':'blocked';$v['external_writes_performed']=$v['write_attempted']?null:false;
                    $v['message']=$v['write_attempted']?'Попытка изменения началась, но её результат не сохранён. Повтор запрещён; проверьте текущее состояние.':'Задание не дошло до отправки изменения. Получите новые данные перед повторным подтверждением.';
                    $allowFresh=!$v['write_attempted'];
                }
                $v['can_reconcile']=$v['state']==='unknown'&&$v['write_attempted'];
                $v=$this->reconciliation($v,$entry);
                if(!$allowFresh)return$v;
            }
            $plan=$this->plan($case,$project,$approval,$jobId);
            if(!$plan)return$v;
            if($previousPlan&&$previousPlan['read_job_id']===$plan['read_job_id'])return$v;
            if($this->campaignUncertain($plan['descriptor'])){$v['state']='blocked';$v['message']='Для этой кампании есть неподтверждённая попытка изменения. Повтор заблокирован; текущее состояние можно сверить в исходной карточке.';return$v;}
            $v['state']='ready';$v['message']='Подтвердите добавление указанной минус-фразы к показанному списку. Перед применением настройки будут проверены повторно.';
            $v['can_confirm']=true;$v['confirmation_hash']=$plan['operation_sha256'];
            $v['confirmation_expires_at']=gmdate('Y-m-d\TH:i:s\Z',strtotime($plan['observed_at'])+300);
            $v['current_terms']=$plan['current_terms'];$v['target_terms']=$plan['target_terms'];$v['added_phrase']=$plan['descriptor']['single_added_phrase'];return$v;
        }catch(Throwable $e){
            $v['state']='unavailable';$v['can_confirm']=false;$v['can_reconcile']=false;
            $v['message']='История применения временно недоступна. Обновите карточку; не повторяйте изменение вслепую.';return$v;
        }
    }
    private function insertJob(string $type,int $uid,array $payload):int{
        $id=$this->write("INSERT INTO hub_agent_jobs(job_type,status,payload_json,created_by,created_at) VALUES(?,'pending',?,?,NOW())",[$type,self::json($payload),$uid],'ssi');
        if($id<1)throw new RuntimeException('Execution job id unavailable');return$id;
    }
    /** Immutable applied evidence for later saved-data assessment, never a new write grant. */
    public function appliedBasis(array $case,array $project,array $approval,int $jobId):?array{
        $view=$this->current($case,$project,$approval,$jobId);
        if($view['state']!=='applied'||$view['external_writes_performed']!==true)return null;
        $request=$this->latest('hub1_direct_execute_request',self::scope((int)$case['id'],$project['proposal_id']));
        if(!$request)return null;
        $entry=$this->entry($request,$case['baseline']['owner_id']);$plan=$entry['plan'];$d=$plan['descriptor'];
        if($d['case_id']!==(int)$case['id']||$d['job_id']!==$jobId||$d['proposal_id']!==$project['proposal_id']||
           $d['payload_hash']!==$project['payload_hash']||$d['object_id']!==$project['object_id']||
           $d['account_id']!==(int)($case['scope']['account_id']??0)||
           $d['account_external_id']!==($case['scope']['account_external_id']??null))return null;
        $job=$this->job($entry['execute_job_id'],$d['owner_id'],'hub1_direct_execute');
        $payload=self::decode($job['payload_json']);$started=$payload['execution_attempt_started_at']??null;
        $result=$this->latest('hub1_direct_execute_result','hub1_execute_result:'.$entry['execute_job_id']);
        $out=$this->outcome($entry['execute_job_id'],(int)$request['id'],$plan);$observed=$out['observed_at']??null;$requested=$entry['requested_at']??null;
        if($job['status']!=='done'||!$result||!$out||$out['status']!=='applied'||
           !is_string($started)||strtotime($started)===false||!is_string($observed)||strtotime($observed)===false||
           !is_string($requested)||strtotime($requested)===false||strtotime($observed)<strtotime($started)||strtotime($requested)>strtotime($started)||
           !is_array($payload['execution_result']??null)||self::json($payload['execution_result'])!==self::json($out))return null;
        $check=FeliceHub1ProviderPreflight::inspectGetResponse($d,['result'=>['Campaigns'=>[
            ['Id'=>$d['object_id'],'Type'=>$plan['campaign_type'],'NegativeKeywords'=>['Items'=>$out['current_terms']??null]]]]]);
        if(($check['state']??null)!=='already_applied')return null;
        return['descriptor'=>$d,'plan'=>$plan,'execute_job_id'=>$entry['execute_job_id'],
            'execution_request_audit_id'=>(int)$request['id'],'execution_result_audit_id'=>(int)$result['id'],
            'operation_sha256'=>$plan['operation_sha256'],'execution_attempt_started_at'=>$started,
            'execution_observed_at'=>$observed];
    }
    private function audit(string $type,string $scope,int $uid,string $message,array $payload):int{
        $id=$this->write("INSERT INTO hub_agent_action_log(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES(?,'direct',?,?,0,'recorded',?,'{}',?,'{}',NULL)",[$type,$scope,$uid,$message,self::json($payload)],'ssiss');
        if($id<1)throw new RuntimeException('Execution audit id unavailable');return$id;
    }
    public function confirm(int $uid,array $actor,int $jobId,int $caseId,string $pid,string $hash,int $revision,string $confirmation,int $previous):array{
        self::actor($uid,$actor);
        if(!preg_match('/^[a-f0-9]{64}$/D',$confirmation)||$previous<0)throw new FeliceHub1ProposalError('Неверное подтверждение.',400);
        if(!$this->db->begin_transaction())throw new RuntimeException('Execution transaction unavailable');
        try{
            $this->lockCase($uid,$caseId);
            [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal($this->db))->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
            $latest=$this->latest('hub1_direct_execute_request',self::scope($caseId,$pid));$latestId=(int)($latest['id']??0);
            if($latest){
                $entry=$this->entry($latest,$uid);
                if(hash_equals($entry['plan']['operation_sha256'],$confirmation)){
                    if(!$this->db->commit())throw new RuntimeException('Execution duplicate commit failed');
                    return$this->current($case,$project,$approval,$jobId);
                }
            }
            if($previous!==$latestId)throw new FeliceHub1ProposalError('История изменения уже обновилась. Получите текущий статус.',409);
            $view=$this->current($case,$project,$approval,$jobId);
            if(!$view['can_confirm']||$view['confirmation_hash']!==$confirmation)
                throw new FeliceHub1ProposalError('Подтверждаемое изменение устарело или недоступно. Обновите карточку.',409);
            $plan=$this->plan($case,$project,$approval,$jobId);
            if(!$plan||!hash_equals($plan['operation_sha256'],$confirmation))throw new FeliceHub1ProposalError('Актуальные данные изменились.',409);
            $payload=['schema'=>'felice.hub1.direct_execute.job.v1','execution_request_audit_id'=>0,'plan'=>$plan];
            $id=$this->insertJob('hub1_direct_execute',$uid,$payload);$now=time();
            $entry=['schema'=>'felice.hub1.direct_execute.request.v1','execute_job_id'=>$id,'plan'=>$plan,'actor_context'=>$actor,
                'explicit_execution_consent'=>true,'requested_at'=>gmdate('Y-m-d\TH:i:s\Z',$now),'expires_at'=>gmdate('Y-m-d\TH:i:s\Z',$now+300)];
            $audit=$this->audit('hub1_direct_execute_request',self::scope($caseId,$pid),$uid,'Подтверждено одно точное изменение минус-фраз выбранной кампании.',$entry);
            $payload['execution_request_audit_id']=$audit;
            $this->write("UPDATE hub_agent_jobs SET payload_json=? WHERE id=? AND created_by=? AND job_type='hub1_direct_execute' AND status='pending'",[self::json($payload),$id,$uid],'sii');
            if(!$this->db->commit())throw new RuntimeException('Execution consent commit failed');
            return$this->current($case,$project,$approval,$jobId);
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw$e;}
    }
    /** Explicit read-only follow-up: never clears an ambiguous write fence. */
    public function reconcile(int $uid,array $actor,int $jobId,int $caseId,string $pid,string $hash,int $revision,int $executeJobId,int $previous):array{
        self::actor($uid,$actor);if($executeJobId<1||$previous<0)throw new FeliceHub1ProposalError('Неверное задание сверки.',400);
        if(!$this->db->begin_transaction())throw new RuntimeException('Reconcile transaction unavailable');
        try{
            $this->lockCase($uid,$caseId);
            [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal($this->db))->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
            $view=$this->current($case,$project,$approval,$jobId);
            if($view['execute_job_id']!==$executeJobId)throw new FeliceHub1ProposalError('Исходное изменение не найдено.',409);
            $latest=$this->latest('hub1_direct_reconcile_request','hub1_reconcile:'.$executeJobId);$latestId=(int)($latest['id']??0);
            if($latest){
                $e=self::decode($latest['payload_json']);$job=$this->job((int)$e['reconcile_job_id'],$uid,'hub1_direct_reconcile');
                if($previous!==$latestId||(in_array($job['status'],['pending','running'],true)&&strtotime((string)$e['expires_at'])>=time())){
                    if(!$this->db->commit())throw new RuntimeException('Reconcile duplicate commit failed');return$view;
                }
            }
            if(!$view['can_reconcile']||$previous!==$latestId)throw new FeliceHub1ProposalError('Сверка сейчас недоступна. Обновите статус.',409);
            $request=$this->latest('hub1_direct_execute_request',self::scope($caseId,$pid));$entry=$this->entry($request,$uid);
            $payload=['schema'=>'felice.hub1.direct_reconcile.job.v1','reconcile_request_audit_id'=>0,'execute_job_id'=>$executeJobId];
            $id=$this->insertJob('hub1_direct_reconcile',$uid,$payload);$now=time();
            $e=['schema'=>'felice.hub1.direct_reconcile.request.v1','reconcile_job_id'=>$id,'execute_job_id'=>$executeJobId,
                'execution_request_audit_id'=>(int)$request['id'],'operation_sha256'=>$entry['plan']['operation_sha256'],
                'actor_context'=>$actor,'explicit_read_consent'=>true,'requested_at'=>gmdate('Y-m-d\TH:i:s\Z',$now),'expires_at'=>gmdate('Y-m-d\TH:i:s\Z',$now+300)];
            $audit=$this->audit('hub1_direct_reconcile_request','hub1_reconcile:'.$executeJobId,$uid,'Разрешено только чтение текущего результата без повторного применения.',$e);
            $payload['reconcile_request_audit_id']=$audit;
            $this->write("UPDATE hub_agent_jobs SET payload_json=? WHERE id=? AND created_by=? AND job_type='hub1_direct_reconcile' AND status='pending'",[self::json($payload),$id,$uid],'sii');
            if(!$this->db->commit())throw new RuntimeException('Reconcile commit failed');return$this->current($case,$project,$approval,$jobId);
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw$e;}
    }
}
