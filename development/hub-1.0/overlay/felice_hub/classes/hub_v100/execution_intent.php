<?php
declare(strict_types=1);
/**
 * FELICE HUB 1.0 D2 — exact execution-intent preparation only.
 *
 * This component deliberately DOES NOT contain any executor, API transport,
 * platform token, CRM write, provider callback or installation. An intent is
 * NOT a grant to invoke a provider later; that requires a NEW fresh, exact,
 * separately confirmed and live-validated grant at the time of execution.
 * Uses only the pre-existing hub_agent_action_log for the request audit.
 */
require_once __DIR__.'/project_progress.php';

final class FeliceHub1ExecutionIntent
{
    public const SCHEMA='felice.hub1.execution.intent.v1';
    public const STATUS='awaiting_separate_live_execution_approval';
    private $db;
    private bool $ownsDb;
    public function __construct($db=null) {
        $this->ownsDb=$db===null;
        if($db===null){
            require_once dirname(__DIR__).'/hub_v080/db.php';
            $db=FeliceHub080Db::connect();
        }
        $this->db=$db;
    }
    public function __destruct(){if($this->ownsDb&&$this->db)try{$this->db->close();}catch(Throwable $e){}}
    private static function fail(string $why,int $code=409):void {
        throw new FeliceHub1ProposalError($why,$code);
    }
    private static function key(int $caseId,string $projectId):string {
        if($caseId<1||!preg_match('/^h(?:p|s)1_[a-f0-9]{20}$/D',$projectId))
            self::fail('Некорректный ID проекта.',400);
        return 'hub1_execution:'.$caseId.':'.$projectId;
    }
    private function rows(string $sql,array $args,string $types):array {
        $stmt=$this->db->prepare($sql);
        if(!$stmt)throw new RuntimeException('HUB1 intent SELECT prepare failed');
        try {
            if($args&&!$stmt->bind_param($types,...$args))throw new RuntimeException('HUB1 intent SELECT bind failed');
            if(!$stmt->execute())throw new RuntimeException('HUB1 intent SELECT failed');
            $rs=$stmt->get_result();if(!$rs)throw new RuntimeException('HUB1 intent SELECT result missing');
            $out=[];while(($row=$rs->fetch_assoc())!==null)$out[]=$row;
            $rs->free();return $out;
        }finally{$stmt->close();}
    }
    private function append(int $uid,array $case,array $project,array $data):int {
        $query='INSERT INTO hub_agent_action_log '
            .'(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) '
            ."VALUES('hub1_execution_intent',?,?,?,0,'recorded',?,?,?,?,NULL)";
        $stmt=$this->db->prepare($query);
        if(!$stmt)throw new RuntimeException('HUB1 intent INSERT prepare failed');
        $reason='Сохранена заявка на точное исполнение; внешние действия не разрешены и не выполнялись.';
        $evidence=['schema'=>'felice.hub1.execution.intent.evidence.v1',
            'proposal_id'=>$project['proposal_id'],'payload_hash'=>$project['payload_hash'],
            'evidence_refs'=>array_slice((array)($project['evidence_refs']??[]),0,30)];
        $result=['schema'=>'felice.hub1.execution.intent.result.v1','status'=>self::STATUS,
            'external_writes_performed'=>false,'provider_adapter_connected'=>false,
            'live_preflight_performed'=>false,'execution_authorization_issued'=>false,
            'intent_not_an_execution_approval'=>true];
        $args=[(string)$case['scope']['domain'],self::key((int)$case['id'],$project['proposal_id']),$uid,$reason,
            felice_hub1_proposal_json($evidence),felice_hub1_proposal_json($data),felice_hub1_proposal_json($result)];
        try{
            if(!$stmt->bind_param('ssissss',...$args)||!$stmt->execute()||(int)$stmt->affected_rows!==1)
                throw new RuntimeException('HUB1 execution intent was not stored');
            return (int)$stmt->insert_id;
        }finally{$stmt->close();}
    }
    private function currentRaw(int $caseId,string $proposalId):?array {
        $a=$this->rows('SELECT id,actor_user_id,payload_json,result_json FROM hub_agent_action_log '
            ."WHERE action_type='hub1_execution_intent' AND scope_key=? ORDER BY id DESC LIMIT 1",
            [self::key($caseId,$proposalId)],'s');
        return $a[0]??null;
    }
    private static function normalizePhrase(string $v):string {
        $v=trim($v);
        return function_exists('mb_strtolower')?mb_strtolower($v,'UTF-8'):strtolower($v);
    }
    /**
     * Only two narrow, demonstrable change families. A stock restock quantity is
     * NOT a valid API change; it is a separate manual procurement project.
     * Even when ready, this only builds an inert execution-intent descriptor.
     */
    public static function change(array $project):?array {
        $source=(string)($project['source']??'');$p=$project['payload']??null;
        $before=$project['before']??null;$after=$project['after']??null;
        if(!is_array($p)||!is_array($before)||!is_array($after)||
           ($project['can_execute']??null)!==false||($p['execution_allowed']??null)!==false||
           !preg_match('/^[a-f0-9]{64}$/D',(string)($project['payload_hash']??'')))return null;
        try{if(!hash_equals($project['payload_hash'],hash('sha256',felice_hub1_proposal_json($p))))return null;}
        catch(Throwable $e){return null;}
        if($source!=='inventory'&&(($p['before']??null)!==$before||($p['after']??null)!==$after))return null;
        $oid=$project['object_id']??null;
        if(!is_string($oid)||!preg_match('/^[A-Za-z0-9._:-]{1,120}$/D',$oid)||
           ($p['object_id']??null)!==$oid||($p['source']??null)!==$source)return null;
        if($source==='inventory')return null;
        if(!in_array($source,['avito','yandex_direct'],true)||!is_int($p['account_id']??null)||
           $p['account_id']<1||!is_string($p['account_external_id']??null)||
           trim($p['account_external_id'])==='')return null;
        if($source==='avito'){
            if(array_keys($before)!==['title']||array_keys($after)!==['title']||
               !is_string($before['title'])||!is_string($after['title'])||
               trim($before['title'])===''||trim($after['title'])===''||
               $before['title']===$after['title']||
               preg_match('/[\r\n\x00-\x1F<>]/u',$after['title'])||
               preg_match_all('/./us',$after['title'])>190)return null;
            return ['operation'=>'avito.listing_title_replace_exact',
                'before'=>['title'=>$before['title']],'after'=>['title'=>$after['title']]];
        }
        if(array_keys($before)!==['negative_keywords']||array_keys($after)!==['negative_keywords']||
           !is_array($before['negative_keywords'])||!is_array($after['negative_keywords'])||
           !array_is_list($before['negative_keywords'])||!array_is_list($after['negative_keywords'])||
           count($after['negative_keywords'])>400)return null;
        $normalize=static function(array $terms):?array {
            $names=[];
            foreach($terms as $term){
                if(!is_string($term)||trim($term)===''||strlen($term)>200||
                   preg_match('/[\r\n\x00-\x1F<>]/u',$term))return null;
                $name=FeliceHub1ExecutionIntent::normalizePhrase($term);
                if(isset($names[$name]))return null;
                $names[$name]=trim($term);
            }
            return $names;
        };
        $old=$normalize($before['negative_keywords']);$new=$normalize($after['negative_keywords']);
        if($old===null||$new===null||count($new)!==count($old)+1||
           array_diff_key($old,$new)||count(array_diff_key($new,$old))!==1)return null;
        $added=array_values(array_diff_key($new,$old))[0];
        return ['operation'=>'yandex_direct.add_exact_negative_phrase',
            'before'=>['negative_keywords'=>$before['negative_keywords']],
            'after'=>['negative_keywords'=>$after['negative_keywords']],
            'single_added_phrase'=>$added];
    }
    /** Display-safe plan. This is NEVER an API execution authorization. */
    public static function preview(array $case,array $project,array $approval,array $progress,int $jobId):array {
        $reason='readiness_unavailable';$ready=false;
        $delta=self::change($project);
        $caseId=(int)($case['id']??0);
        $expectedDomain=['avito'=>'avito','yandex_direct'=>'direct','inventory'=>'inventory'][$project['source']??'']??null;
        if($caseId<1||$jobId<1||empty($case['can_manage'])||
           ($case['scope']['domain']??null)!==$expectedDomain||
           ($project['source']??null)!=='inventory' && (
              (int)($case['scope']['account_id']??0)!==(int)($project['payload']['account_id']??0)||
              (string)($case['scope']['account_external_id']??'')!==
              (string)($project['payload']['account_external_id']??''))||
           (int)($case['baseline']['owner_id']??0)<1||
           !is_array($approval)||!is_array($progress))$reason='scope_or_owner_unavailable';
        elseif($delta===null)$reason='operation_not_allowlisted';
        elseif(($approval['status']??null)!=='approved_for_preparation'||
               !felice_hub1_positive_id($approval['audit_id']??null))$reason='new_preparation_approval_required';
        elseif(!is_array($progress['preparation']??null)||($progress['preparation']['status']??null)!=='reported_prepared')
            $reason='preparation_not_recorded';
        elseif(($progress['approval_audit_id']??null)!==$approval['audit_id'])$reason='approval_revision_changed';
        elseif(!is_array($progress['observation']??null))$reason='saved_state_not_read';
        elseif(($progress['observation']['status']??null)==='matches_proposed_state')$reason='already_observed_proposed';
        elseif(($progress['observation']['status']??null)!=='matches_original_state')$reason='saved_state_drift';
        else{$ready=true;$reason='saved_state_eligible_for_request';}
        $plan=null;$hash=null;
        if($delta!==null&&$caseId>0&&$jobId>0){
            $plan=['schema'=>self::SCHEMA,'case_id'=>$caseId,'job_id'=>$jobId,
                'proposal_id'=>$project['proposal_id'],'payload_hash'=>$project['payload_hash'],
                'source'=>$project['source'],'account_id'=>$project['payload']['account_id'],
                'account_external_id'=>$project['payload']['account_external_id'],
                'object_id'=>$project['object_id'],'operation'=>$delta['operation'],
                'before'=>$delta['before'],'after'=>$delta['after'],
                'single_added_phrase'=>$delta['single_added_phrase']??null,
                'approval_audit_id'=>$approval['audit_id']??null,
                'approval_revision'=>$approval['revision']??null,
                'preparation_audit_id'=>$progress['preparation']['audit_id']??null,
                'observation_audit_id'=>$progress['observation']['audit_id']??null,
                'provider_preflight_required'=>true,'live_version_required'=>true,
                'execution_enabled'=>false,'external_writes_performed'=>false];
            try{$hash=hash('sha256',felice_hub1_proposal_json($plan));}catch(Throwable $e){$plan=null;}
        }
        return ['schema'=>'felice.hub1.execution.preview.v1','reason'=>$reason,
            'ready_to_request'=>$ready&&$plan!==null,'plan'=>$plan,'intent_hash'=>$hash,
            'execution_enabled'=>false,'provider_adapter_connected'=>false,
            'live_preflight_performed'=>false,'final_live_execution_approval_required'=>true,
            'external_writes_performed'=>false];
    }
    /** Current saved request; must be checked against the exact current plan before showing. */
    public function current(array $project,int $caseId,int $jobId):?array {
        $row=$this->currentRaw($caseId,$project['proposal_id']);
        if(!$row)return null;
        try{$p=json_decode((string)($row['payload_json']??''),true,30,JSON_THROW_ON_ERROR);
            $r=json_decode((string)($row['result_json']??''),true,30,JSON_THROW_ON_ERROR);}
        catch(Throwable $e){return null;}
        if(!is_array($p)||!is_array($r)||($p['schema']??null)!==self::SCHEMA||
           ($p['case_id']??null)!==$caseId||($p['job_id']??null)!==$jobId||
           ($p['proposal_id']??null)!==$project['proposal_id']||
           ($p['payload_hash']??null)!==$project['payload_hash']||
           ($r['status']??null)!==self::STATUS||($r['external_writes_performed']??null)!==false)return null;
        return ['audit_id'=>(int)$row['id'],'status'=>self::STATUS,'intent_hash'=>$p['intent_hash']??null,
            'approval_audit_id'=>$p['approval_audit_id']??null];
    }
    /**
     * Explicit second-stage admin intent; NEVER invokes a provider.
     * The final provider-side authorization is NOT represented by this event.
     */
    public function request(int $uid,array $case,int $jobId,array $project,string $expectedHash,string $expectedIntentHash,
                            int $approvalRevision):array {
        if($uid<1||$jobId<1||empty($case['can_manage'])||
           (int)($case['baseline']['owner_id']??0)!==$uid)
            self::fail('Нет прав на создание заявки.',403);
        if(!is_string($expectedHash)||!preg_match('/^[a-f0-9]{64}$/D',$expectedHash)||
           !hash_equals((string)($project['payload_hash']??''),$expectedHash)||
           !is_string($expectedIntentHash)||!preg_match('/^[a-f0-9]{64}$/D',$expectedIntentHash)||
           $approvalRevision<1||$approvalRevision>1000000)self::fail('Версия проекта или заявки изменилась.',409);
        $caseId=(int)($case['id']??0);self::key($caseId,$project['proposal_id']);
        if(!$this->db->begin_transaction())throw new RuntimeException('Intent transaction unavailable');
        try {
            $rows=$this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",
                [$caseId,$uid],'ii');
            if(count($rows)!==1)self::fail('Исходная карточка недоступна.',404);
            $approval=(new FeliceHub1ProposalJournal($this->db))->current($caseId,$project,$jobId);
            $progress=(new FeliceHub1ProgressJournal($this->db))->state($caseId,$project,$jobId);
            if($approval['revision']!==$approvalRevision)self::fail('Согласование изменилось.',409);
            $preview=self::preview($case,$project,$approval,$progress,$jobId);
            if(!$preview['ready_to_request']||!is_array($preview['plan']))
                self::fail('Заявка не готова: проверьте подготовку и исходное состояние.',409);
            if(!hash_equals((string)$preview['intent_hash'],$expectedIntentHash))
                self::fail('Описание точного действия изменилось. Обновите карточку.',409);
            // Re-read stored state inside the transaction. This is NOT a live provider preflight.
            $observed=FeliceHub1SavedReadback::inspect($this->db,$project);
            if(($observed['status']??null)!=='matches_original_state')
                self::fail('Исходное состояние изменилось. Повторите анализ проекта.',409);
            $prior=$this->current($project,$caseId,$jobId);
            if($prior){
                if($prior['intent_hash']!==$expectedIntentHash||
                   $prior['approval_audit_id']!==$approval['audit_id'])
                    self::fail('Для новой версии требуется отдельная новая заявка.',409);
                if(!$this->db->commit())throw new RuntimeException('Intent commit failed');
                return ['status'=>self::STATUS,'audit_id'=>$prior['audit_id'],
                    'idempotent'=>true,'external_writes_performed'=>false];
            }
            $event=$preview['plan'];$event['intent_hash']=$expectedIntentHash;
            $event['requested_by']=$uid;$event['requested_at']=gmdate('c');
            $event['requested_status']='intent_only_not_approval';
            $id=$this->append($uid,$case,$project,$event);
            if(!$this->db->commit())throw new RuntimeException('Intent commit failed');
            return ['status'=>self::STATUS,'audit_id'=>$id,'idempotent'=>false,
                'external_writes_performed'=>false];
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw $e;}
    }
}