<?php
declare(strict_types=1);
/** Explicit, one-campaign observations in the existing jobs and action journal. */
require_once __DIR__.'/provider_preflight.php';

final class FeliceHub1ProviderReadJournal
{
    public const JOB_SCHEMA='felice.hub1.provider_read.job.v1';
    public const REQUEST_SCHEMA='felice.hub1.provider_read.request.v1';
    public const RESULT_SCHEMA='felice.hub1.provider_read.result.v1';
    public const VIEW_SCHEMA='felice.hub1.provider_read.view.v1';
    public const CONSENT_SECONDS=900;
    public const OBSERVATION_SECONDS=300;
    private $db;
    private bool $ownsDb;

    public function __construct($db=null){
        $this->ownsDb=$db===null;
        if($db===null){require_once dirname(__DIR__).'/hub_v080/db.php';$db=FeliceHub080Db::connect();}
        $this->db=$db;
    }
    public function __destruct(){if($this->ownsDb&&$this->db)try{$this->db->close();}catch(Throwable $e){}}
    private function rows(string $sql,array $args,string $types):array{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Read journal prepare failed');
        try{
            if($args&&!$st->bind_param($types,...$args))throw new RuntimeException('Read journal binding failed');
            if(!$st->execute())throw new RuntimeException('Read journal query failed');
            $res=$st->get_result();if(!$res)throw new RuntimeException('Read journal result unavailable');
            $out=[];while(($row=$res->fetch_assoc())!==null)$out[]=$row;$res->free();return$out;
        }finally{$st->close();}
    }
    private function write(string $sql,array $args,string $types):int{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Read journal prepare failed');
        try{
            if(!$st->bind_param($types,...$args)||!$st->execute()||(int)$st->affected_rows!==1)
                throw new RuntimeException('Read journal write failed');
            return(int)$st->insert_id;
        }finally{$st->close();}
    }
    private static function decode($raw,int $limit=1048576):array{
        if(!is_string($raw)||strlen($raw)>$limit)throw new FeliceHub1ProposalError('Сохранённые данные проверки недоступны.',409);
        try{$value=json_decode($raw,true,64,JSON_THROW_ON_ERROR);}catch(Throwable $e){$value=null;}
        if(!is_array($value))throw new FeliceHub1ProposalError('Сохранённые данные проверки недоступны.',409);
        return$value;
    }
    private static function key(int $caseId,string $proposalId):string{
        if($caseId<1||!preg_match('/^hp1_[a-f0-9]{20}$/D',$proposalId))
            throw new FeliceHub1ProposalError('Неверный проект проверки.',400);
        return'hub1_read:'.$caseId.':'.$proposalId;
    }
    /** Same explicit key order as the existing Python reader's descriptor. */
    public static function descriptorHash(array $descriptor):string{
        $ordered=[];
        foreach(['schema','source','operation','account_id','account_external_id','object_id',
            'case_id','job_id','owner_id','proposal_id','payload_hash','approval_audit_id',
            'approval_revision','before','after','single_added_phrase','execution_enabled',
            'external_writes_performed','live_version_required','provider_preflight_required'] as $key){
            if(!array_key_exists($key,$descriptor))throw new FeliceHub1ProposalError('Описание проверки неполное.',409);
            $ordered[$key]=$descriptor[$key];
        }
        return hash('sha256',felice_hub1_proposal_json($ordered));
    }
    private static function actor(int $uid,array $actor):void{
        if($uid<1||($actor['user_id']??null)!==$uid||!in_array($actor['is_admin']??null,[true,1,'1'],true))
            throw new FeliceHub1ProposalError('Проверка доступна администратору — владельцу предложения.',403);
        foreach(['layer_agent','agent_manual_request','layer_direct'] as $permission)
            if(!in_array($actor['permissions'][$permission]??null,[true,1,'1'],true))
                throw new FeliceHub1ProposalError('Нет права проверять данные Директа.',403);
    }
    /** Reload the owner-scoped case; enqueue calls this AFTER taking its row lock. */
    public function context(int $uid,array $actor,int $jobId,int $caseId,string $proposalId,string $hash,int $revision):array{
        self::actor($uid,$actor);
        if($jobId<1||$caseId<1||$revision<0||!preg_match('/^[a-f0-9]{64}$/D',$hash))
            throw new FeliceHub1ProposalError('Неверные данные проверки.',400);
        self::key($caseId,$proposalId);
        $job=$this->rows("SELECT id,job_type,status,created_by,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type='user_request' LIMIT 1",[$jobId,$uid],'ii')[0]??null;
        if(!$job||($job['status']??'')!=='done')throw new FeliceHub1ProposalError('Исходный вопрос недоступен.',404);
        $payload=self::decode($job['payload_json']??null,16777216);
        foreach(['understanding','answer_meta','answer_validation'] as $key)$job[$key]=is_array($payload[$key]??null)?$payload[$key]:[];
        if(!class_exists('FeliceHubManagementV0979',false))require_once dirname(__DIR__).'/hub_v0979/management.php';
        $manager=new FeliceHubManagementV0979($uid,$actor,$this->db);
        $case=$manager->forJobs([$job])[$jobId]??null;
        if(!is_array($case)||(int)$case['id']!==$caseId||empty($case['can_manage']))
            throw new FeliceHub1ProposalError('Предложение недоступно в вашей карточке.',403);
        $project=felice_hub1_case_projects($case)[$proposalId]??null;
        if(!is_array($project)||$project['source']!=='yandex_direct'||!hash_equals($project['payload_hash'],$hash))
            throw new FeliceHub1ProposalError('Предложение изменилось. Обновите карточку.',409);
        $approval=(new FeliceHub1ProposalJournal($this->db))->current($caseId,$project,$jobId);
        if($approval['revision']!==$revision)throw new FeliceHub1ProposalError('Решение изменилось. Обновите карточку.',409);
        return[$case,$project,$approval];
    }
    private function latest(int $caseId,string $proposalId):?array{
        return$this->rows("SELECT id,actor_user_id,status,payload_json FROM hub_agent_action_log WHERE action_type='hub1_provider_read_request' AND scope_key=? ORDER BY id DESC LIMIT 1",[self::key($caseId,$proposalId)],'s')[0]??null;
    }
    private static function requestEntry(array $row):array{
        $event=self::decode($row['payload_json']??null);
        if(($event['schema']??null)!==self::REQUEST_SCHEMA||($row['status']??null)!=='recorded'||
           !is_int($event['read_job_id']??null)||$event['read_job_id']<1||!is_array($event['descriptor']??null)||
           ($event['explicit_read_consent']??null)!==true||
           (int)($row['actor_user_id']??0)!==($event['descriptor']['owner_id']??null))
            throw new FeliceHub1ProposalError('Запись разрешения на чтение не прошла проверку.',409);
        return$event;
    }
    /** The new command is independent of the completed saved-only analysis. */
    public function request(int $uid,array $actor,int $jobId,int $caseId,string $proposalId,string $hash,int $revision,int $previousRequest):array{
        self::actor($uid,$actor);
        if($previousRequest<0)throw new FeliceHub1ProposalError('Неверная версия проверки.',400);
        if(!$this->db->begin_transaction())throw new RuntimeException('Read queue transaction unavailable');
        try{
            $locked=$this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",[$caseId,$uid],'ii');
            if(count($locked)!==1)throw new FeliceHub1ProposalError('Исходная карточка недоступна.',404);
            [$case,$project,$approval]=$this->context($uid,$actor,$jobId,$caseId,$proposalId,$hash,$revision);
            $check=FeliceHub1ProviderPreflight::approvedProjectRequest($case,$project,$approval,$jobId);
            if(($check['state']??'')!=='read_request_prepared')
                throw new FeliceHub1ProposalError('Согласуйте актуальное предложение для этой проверки.',409);
            $descriptor=$check['read_descriptor'];$latest=$this->latest($caseId,$proposalId);
            $latestId=(int)($latest['id']??0);
            if($latest){
                $entry=self::requestEntry($latest);
                $same=$entry['descriptor']===$descriptor;
                $active=$this->rows("SELECT id,status,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type='hub1_direct_read' LIMIT 1",[$entry['read_job_id'],$uid],'ii')[0]??null;
                // A stale repeated POST only observes the already-created job.
                // Refreshing a terminal read needs the current request audit ID.
                $expires=strtotime((string)($entry['expires_at']??''));
                $stillActive=in_array($active['status']??'',['pending','running'],true)&&$expires!==false&&$expires>=time();
                if($same&&($previousRequest!==$latestId||$stillActive)){
                    if(!$this->db->commit())throw new RuntimeException('Read duplicate commit failed');
                    return$this->current($case,$project,$approval,$jobId);
                }
            }
            if($previousRequest!==$latestId)throw new FeliceHub1ProposalError('Проверка уже обновилась. Получите её текущий статус.',409);
            $jobPayload=['schema'=>self::JOB_SCHEMA,'read_request_audit_id'=>0,'descriptor'=>$descriptor];
            $readJob=$this->write("INSERT INTO hub_agent_jobs(job_type,status,payload_json,created_by,created_at) VALUES('hub1_direct_read','pending',?,?,NOW())",[felice_hub1_proposal_json($jobPayload),$uid],'si');
            if($readJob<1)throw new RuntimeException('Read job ID unavailable');
            $now=time();
            $policy=['schema'=>'felice.execution_policy.v1','mode'=>'allow_api_reads',
                'allowed_sources'=>['yandex_direct'],'allowed_accounts'=>['yandex_direct'=>[
                    ['account_id'=>$descriptor['account_id'],'account_external_id'=>$descriptor['account_external_id']]]],
                'max_external_requests'=>1,'external_writes_allowed'=>false,'job_id'=>$readJob];
            $entry=['schema'=>self::REQUEST_SCHEMA,'read_job_id'=>$readJob,'descriptor'=>$descriptor,
                'execution_policy'=>$policy,'actor_context'=>$actor,'explicit_read_consent'=>true,
                'requested_at'=>gmdate('Y-m-d\TH:i:s\Z',$now),
                'expires_at'=>gmdate('Y-m-d\TH:i:s\Z',$now+self::CONSENT_SECONDS)];
            $audit=$this->write("INSERT INTO hub_agent_action_log(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES('hub1_provider_read_request','direct',?,?,0,'recorded',?,?,?,?,NULL)",
                [self::key($caseId,$proposalId),$uid,'Разрешено однократное чтение текущих минус-фраз выбранной кампании.',
                 felice_hub1_proposal_json(['descriptor_sha256'=>self::descriptorHash($descriptor)]),
                 felice_hub1_proposal_json($entry),felice_hub1_proposal_json(['read_job_id'=>$readJob,'external_writes_performed'=>false])],'sissss');
            if($audit<1)throw new RuntimeException('Read request audit unavailable');
            $jobPayload['read_request_audit_id']=$audit;
            $this->write("UPDATE hub_agent_jobs SET payload_json=? WHERE id=? AND created_by=? AND job_type='hub1_direct_read' AND status='pending'",[felice_hub1_proposal_json($jobPayload),$readJob,$uid],'sii');
            if(!$this->db->commit())throw new RuntimeException('Read queue commit failed');
            return$this->current($case,$project,$approval,$jobId);
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw$e;}
    }
    private static function view(array $case,array $project,array $approval,int $jobId):array{
        return['schema'=>self::VIEW_SCHEMA,'job_id'=>$jobId,'case_id'=>(int)$case['id'],
            'proposal_id'=>$project['proposal_id'],'payload_hash'=>$project['payload_hash'],
            'approval_revision'=>(int)($approval['revision']??0),'state'=>'idle','reason'=>'not_requested',
            'message'=>'Проверьте текущие минус-фразы кампании перед дальнейшим решением.',
            'can_request'=>false,'last_request_audit_id'=>0,'read_job_id'=>null,'observed_at'=>null,
            'current_terms'=>null,'proposed_terms'=>null,'added_phrase'=>null,
            'can_execute'=>false,'external_writes_performed'=>false];
    }
    private static function state(array $view,string $state,string $reason,string $message):array{
        $view['state']=$state;$view['reason']=$reason;$view['message']=$message;return$view;
    }
    /** SELECT only; never enqueues, calls an API, or certifies advertising execution. */
    public function current(array $case,array $project,array $approval,int $jobId):array{
        $view=self::view($case,$project,$approval,$jobId);
        try{
            $latest=$this->latest((int)$case['id'],$project['proposal_id']);
            $view['last_request_audit_id']=(int)($latest['id']??0);
            $freshApproval=(new FeliceHub1ProposalJournal($this->db))->current((int)$case['id'],$project,$jobId);
            if($freshApproval!==$approval)return self::state($view,'stale','approval_changed','Решение уже изменилось. Обновите карточку.');
            $check=FeliceHub1ProviderPreflight::approvedProjectRequest($case,$project,$approval,$jobId);
            if(($check['state']??'')!=='read_request_prepared')
                return self::state($view,'not_approved','current_approval_required','Проверка доступна после согласования актуального предложения.');
            $view['can_request']=true;$descriptor=$check['read_descriptor'];
            $view['added_phrase']=$descriptor['single_added_phrase'];
            if(!$latest)return$view;
            $entry=self::requestEntry($latest);
            if($entry['descriptor']!==$descriptor)
                return self::state($view,'stale','request_for_previous_approval','Предыдущая проверка относится к другому решению. Получите актуальные данные.');
            $view['read_job_id']=$entry['read_job_id'];
            $job=$this->rows("SELECT id,status,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type='hub1_direct_read' LIMIT 1",[$entry['read_job_id'],$descriptor['owner_id']],'ii')[0]??null;
            if(!$job)throw new RuntimeException('Read job unavailable');
            $jobPayload=self::decode($job['payload_json']??null);
            if(($jobPayload['schema']??null)!==self::JOB_SCHEMA||($jobPayload['read_request_audit_id']??null)!==$view['last_request_audit_id']||($jobPayload['descriptor']??null)!==$descriptor)
                throw new RuntimeException('Read job binding changed');
            if(in_array($job['status'],['pending','running'],true)){
                $expires=strtotime((string)($entry['expires_at']??''));
                if($expires===false||$expires<time())
                    return self::state($view,'stale','read_request_expired','Время разрешённой проверки истекло. Обновите статус; реклама не изменялась.');
                $view['can_request']=false;
                return self::state($view,$job['status'],'read_in_progress',$job['status']==='pending'?'Проверка ожидает обработки.':'Получаем текущие данные кампании.');
            }
            if($job['status']!=='done')return self::state($view,'unavailable','read_job_failed','Проверка не завершена. Можно запросить актуальные данные повторно.');
            // Each read has its own result scope. A late old worker must never
            // mask the result of a newer explicitly requested observation.
            $resultRow=$this->rows("SELECT id,actor_user_id,status,payload_json,result_json FROM hub_agent_action_log WHERE action_type='hub1_provider_read_result' AND scope_key=? ORDER BY id DESC LIMIT 1",['hub1_read_result:'.$view['read_job_id']],'s')[0]??null;
            if(!$resultRow||($resultRow['status']??'')!=='recorded'||(int)($resultRow['actor_user_id']??0)!==$descriptor['owner_id'])
                throw new RuntimeException('Read result audit missing');
            $identity=self::decode($resultRow['payload_json']??null);$descriptorHash=self::descriptorHash($descriptor);
            if(($identity['schema']??null)!==self::RESULT_SCHEMA||($identity['read_job_id']??null)!==$view['read_job_id']||
               ($identity['read_request_audit_id']??null)!==$view['last_request_audit_id']||
               ($identity['descriptor_sha256']??null)!==$descriptorHash)throw new RuntimeException('Read result binding invalid');
            $result=self::decode($resultRow['result_json']??null);
            if(($result['schema']??null)!=='felice.hub1.direct_live_read.v1'||($result['external_writes_performed']??null)!==false)
                throw new RuntimeException('Read result invalid');
            if(($result['status']??'')!=='read'){
                $reason=(string)($result['reason']??'read_unavailable');
                $safeReasons=['saved_only','source_outside_scope','account_outside_scope','external_request_budget',
                    'approval_or_context_changed_during_read','approval_not_current','request_expired',
                    'read_request_expired','actor_no_longer_authorized','actor_not_authorized','actor_unavailable',
                    'read_consent_expired','read_actor_not_current','read_actor_probe_unavailable'];
                if(!in_array($reason,$safeReasons,true))$reason='read_unavailable';
                return self::state($view,($result['status']??'')==='blocked'?'blocked':'unavailable',$reason,
                    'Не удалось подтвердить актуальные данные. Реклама не изменялась; можно повторить проверку.');
            }
            $evidence=$result['read_evidence']??null;$response=$result['provider_response']??null;
            if(!is_array($evidence)||!is_array($response)||($result['request_count']??null)!==1||
               ($evidence['schema']??null)!=='felice.hub1.provider_read.observation.v1'||
               ($evidence['purpose']??null)!=='observation_only'||($evidence['source']??null)!=='yandex_direct'||
               ($evidence['transport']??null)!=='existing_unified_agent_client'||
               ($evidence['descriptor_sha256']??null)!==$descriptorHash||
               ($evidence['response_sha256']??null)!==hash('sha256',felice_hub1_proposal_json($response)))
                throw new RuntimeException('Read observation invalid');
            foreach(['case_id','job_id','owner_id','proposal_id','payload_hash','approval_audit_id','approval_revision','account_id','account_external_id','object_id'] as $key)
                if(($evidence[$key]??null)!==$descriptor[$key])throw new RuntimeException('Read observation scope invalid');
            $observed=$evidence['observed_at']??null;$at=is_string($observed)?strtotime($observed):false;
            if($at===false||$at>time()+5)throw new RuntimeException('Read observation time invalid');
            $view['observed_at']=$observed;
            $inspection=FeliceHub1ProviderPreflight::inspectGetResponse($descriptor,$response);
            $field=$response['result']['Campaigns'][0]['NegativeKeywords']??null;
            if(in_array($inspection['state'],['candidate','already_applied'],true)||
               ($inspection['reason']??'')==='current_campaign_differs_from_approved_before')
                $view['current_terms']=$field===null?[]:$field['Items'];
            if(time()-$at>self::OBSERVATION_SECONDS)
                return self::state($view,'stale','observation_expired','Сохранённая проверка устарела. Получите текущие данные кампании.');
            if($inspection['state']==='already_applied')
                return self::state($view,'already_applied','target_already_matches','Нужная минус-фраза уже есть в кампании. Эта проверка не вносила изменений.');
            if(($inspection['reason']??'')==='current_campaign_differs_from_approved_before')
                return self::state($view,'stale','current_campaign_differs_from_approved_before','Настройки кампании изменились после анализа. Предложение нужно пересмотреть.');
            if($inspection['state']!=='candidate')
                return self::state($view,'blocked','comparison_not_supported','Текущие настройки не позволяют подтвердить это изменение. Предложение нужно пересмотреть.');
            $view['proposed_terms']=$inspection['update_payload_preview']['params']['Campaigns'][0]['NegativeKeywords']['Items'];
            return self::state($view,'read','current_campaign_read','Текущие данные получены. Показано сравнение; изменение рекламы ещё не выполнялось.');
        }catch(Throwable $e){
            $view['current_terms']=null;$view['proposed_terms']=null;$view['can_request']=false;
            return self::state($view,'unavailable','read_state_unavailable','История проверки временно недоступна. Обновите карточку.');
        }
    }
}
