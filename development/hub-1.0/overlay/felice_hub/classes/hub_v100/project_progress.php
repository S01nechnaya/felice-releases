<?php
declare(strict_types=1);
/**
 * FELICE HUB 1.0 — separate, append-only records of preparation and saved-state observations.
 * These are NOT authorization to execute anything on Avito, Direct or CRM.
 * All data stays in existing hub_agent_action_log; no shadow tables.
 */
require_once __DIR__.'/proposal_review.php';

final class FeliceHub1ProgressJournal {
    private $db;
    private bool $ownsDb;
    public function __construct($db=null) {
        $this->ownsDb=$db===null;
        if($db===null) {
            require_once dirname(__DIR__).'/hub_v080/db.php';
            $db=FeliceHub080Db::connect();
        }
        $this->db=$db;
    }
    public function __destruct(){if($this->ownsDb&&$this->db)try{$this->db->close();}catch(Throwable $e){}}
    private static function fail(string $message,int $code=409):void {
        throw new FeliceHub1ProposalError($message,$code);
    }
    private static function key(int $caseId,array $project):string {
        $pid=$project['proposal_id']??null;
        if($caseId<1||!is_string($pid)||!preg_match('/^h(?:p|s)1_[a-f0-9]{20}$/D',$pid))self::fail('Некорректный ID проекта.',400);
        return 'hub1_proposal:'.$caseId.':'.$pid;
    }
    private function rows(string $sql,array $args,string $types):array {
        $st=$this->db->prepare($sql);
        if(!$st)throw new RuntimeException('HUB1 progress SELECT prepare failed');
        try {
            if($args&&!$st->bind_param($types,...$args))throw new RuntimeException('HUB1 progress SELECT bind failed');
            if(!$st->execute())throw new RuntimeException('HUB1 progress SELECT failed');
            $rs=$st->get_result();if(!$rs)throw new RuntimeException('HUB1 progress result missing');
            $rows=[];while(($row=$rs->fetch_assoc())!==null)$rows[]=$row;
            $rs->free();return $rows;
        }finally{$st->close();}
    }
    private function insert(string $type,string $domain,string $key,int $uid,array $evidence,array $payload,array $outcome):int {
        if(!in_array($type,['hub1_proposal_prepared','hub1_proposal_observed'],true))self::fail('Недопустимый тип записи.',400);
        $sql='INSERT INTO hub_agent_action_log '
            .'(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) '
            .'VALUES(?,?,?,?,0,\'recorded\',?,?,?,?,NULL)';
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('HUB1 progress INSERT prepare failed');
        $why=$type==='hub1_proposal_prepared'?'Администратор отметил подготовку проекта.':'Прочитано сохранённое состояние объекта; внешних действий нет.';
        $params=[$type,$domain,$key,$uid,$why,felice_hub1_proposal_json($evidence),
            felice_hub1_proposal_json($payload),felice_hub1_proposal_json($outcome)];
        try {
            if(!$st->bind_param('sssissss',...$params)||!$st->execute()||(int)$st->affected_rows!==1)
                throw new RuntimeException('HUB1 progress INSERT failed');
            return(int)$st->insert_id;
        }finally{$st->close();}
    }
    private function event(string $type,int $caseId,array $project,int $jobId,int $approvalAuditId):?array {
        $row=$this->rows('SELECT id,actor_user_id,payload_json,result_json FROM hub_agent_action_log '
            .'WHERE action_type=? AND scope_key=? ORDER BY id DESC LIMIT 1',
            [$type,self::key($caseId,$project)],'ss')[0]??null;
        if(!$row)return null;
        try {
            $p=json_decode((string)($row['payload_json']??''),true,30,JSON_THROW_ON_ERROR);
            $r=json_decode((string)($row['result_json']??''),true,30,JSON_THROW_ON_ERROR);
        }catch(Throwable $e){return null;}
        if(!is_array($p)||!is_array($r)||($p['schema']??null)!=='felice.hub1.project.progress.v1'||
            ($p['kind']??null)!==$type||(int)($p['case_id']??0)!==$caseId||
            (int)($p['job_id']??0)!==$jobId||
            ($p['proposal_id']??null)!==$project['proposal_id']||
            ($p['payload_hash']??null)!==$project['payload_hash']||
            (int)($p['approval_audit_id']??0)!==$approvalAuditId)return null;
        return ['audit_id'=>(int)$row['id'],'actor_user_id'=>(int)$row['actor_user_id'],
            'payload'=>$p,'result'=>$r];
    }
    private function decision(int $caseId,array $project,int $jobId):array {
        return (new FeliceHub1ProposalJournal($this->db))->current($caseId,$project,$jobId);
    }
    public function state(int $caseId,array $project,int $jobId):array {
        $approval=$this->decision($caseId,$project,$jobId);
        $state=['approved'=>$approval['status']==='approved_for_preparation',
            'approval_revision'=>$approval['revision'],'approval_audit_id'=>$approval['audit_id'],
            'preparation'=>null,'observation'=>null];
        if(!$state['approved']||!felice_hub1_positive_id($approval['audit_id']))return $state;
        $prepared=$this->event('hub1_proposal_prepared',$caseId,$project,$jobId,(int)$approval['audit_id']);
        if($prepared&&($prepared['result']['status']??null)==='reported_prepared') {
            $state['preparation']=['status'=>'reported_prepared','summary'=>(string)($prepared['payload']['summary']??''),
                'audit_id'=>$prepared['audit_id'],'actor_user_id'=>$prepared['actor_user_id']];
            $observation=$this->event('hub1_proposal_observed',$caseId,$project,$jobId,(int)$approval['audit_id']);
            if($observation&&in_array($observation['result']['status']??null,
                ['matches_proposed_state','matches_original_state','differs_from_both','no_rows','unavailable','manual_review_required'],true)){
                $state['observation']=['status'=>$observation['result']['status'],
                    'observed'=>$observation['result']['observed']??null,
                    'source_table'=>$observation['result']['source_table']??null,
                    'observed_at'=>$observation['payload']['observed_at']??null,
                    'audit_id'=>$observation['audit_id']];
            }
        }
        return $state;
    }
    /**
     * Before every write, lock the original case and re-read exact approval.
     * Caller MUST already have authenticated question ownership via byIds/forJobs.
     */
    private function lockedApproved(int $uid,array $case,int $jobId,array $project,string $hash,int $expectedRevision):array {
        $caseId=(int)($case['id']??0);
        if($uid<1||$jobId<1||$caseId<1||empty($case['can_manage'])||
            (int)($case['baseline']['owner_id']??$uid)!==$uid)self::fail('Недостаточно прав для проекта.',403);
        if(!is_string($hash)||!preg_match('/^[a-f0-9]{64}$/D',$hash)||
            !hash_equals((string)($project['payload_hash']??''),$hash))self::fail('Версия проекта изменилась.',409);
        if($expectedRevision<1||$expectedRevision>1000000)self::fail('Неверная версия согласования.',400);
        $rows=$this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",
            [$caseId,$uid],'ii');
        if(count($rows)!==1)self::fail('Исходная карточка недоступна.',404);
        $d=$this->decision($caseId,$project,$jobId);
        if($d['status']!=='approved_for_preparation'||$d['revision']!==$expectedRevision||
            !felice_hub1_positive_id($d['audit_id']))self::fail('Проект не согласован для подготовки или версия изменилась.',409);
        return $d;
    }
    public function reportPrepared(int $uid,array $case,int $jobId,array $project,string $hash,int $expectedRevision,string $summary):array {
        if(!is_string($summary)||preg_match_all('/./us',trim($summary))<8||strlen($summary)>1500)
            self::fail('Опишите, что именно подготовлено (8–1500 символов).',400);
        $summary=trim($summary);$caseId=(int)($case['id']??0);
        if(!$this->db->begin_transaction())throw new RuntimeException('Progress transaction unavailable');
        try {
            $d=$this->lockedApproved($uid,$case,$jobId,$project,$hash,$expectedRevision);
            $prior=$this->event('hub1_proposal_prepared',$caseId,$project,$jobId,(int)$d['audit_id']);
            if($prior){
                if(($prior['payload']['summary']??null)===$summary&&($prior['result']['status']??null)==='reported_prepared'){
                    if(!$this->db->commit())throw new RuntimeException('Progress commit failed');
                    return ['status'=>'reported_prepared','audit_id'=>$prior['audit_id'],'idempotent'=>true];
                }
                self::fail('Подготовка уже отмечена; для изменения нужен новый проект.',409);
            }
            $p=['schema'=>'felice.hub1.project.progress.v1','kind'=>'hub1_proposal_prepared',
                'job_id'=>$jobId,'case_id'=>$caseId,'proposal_id'=>$project['proposal_id'],
                'payload_hash'=>$hash,'approval_audit_id'=>(int)$d['audit_id'],
                'summary'=>$summary,'reported_at'=>gmdate('c')];
            $outcome=['status'=>'reported_prepared','preparation_only'=>true,'executed_externally'=>null,
                'external_write_performed'=>false,'effect_measured'=>false];
            $id=$this->insert('hub1_proposal_prepared',(string)$case['scope']['domain'],
                self::key($caseId,$project),$uid, ['evidence_refs'=>$project['evidence_refs']],$p,$outcome);
            if(!$this->db->commit())throw new RuntimeException('Progress commit failed');
            return ['status'=>'reported_prepared','audit_id'=>$id,'idempotent'=>false];
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw $e;}
    }
    /** Read ONLY saved current state. Matches do not prove who performed an external change. */
    public function observe(int $uid,array $case,int $jobId,array $project,string $hash,int $expectedRevision):array {
        $caseId=(int)($case['id']??0);
        if(!$this->db->begin_transaction())throw new RuntimeException('Observation transaction unavailable');
        try {
            $d=$this->lockedApproved($uid,$case,$jobId,$project,$hash,$expectedRevision);
            $prepared=$this->event('hub1_proposal_prepared',$caseId,$project,$jobId,(int)$d['audit_id']);
            if(!$prepared||($prepared['result']['status']??null)!=='reported_prepared')
                self::fail('Сначала отметьте выполненную подготовку.',409);
            $result=FeliceHub1SavedReadback::inspect($this->db,$project);
            $previous=$this->event('hub1_proposal_observed',$caseId,$project,$jobId,(int)$d['audit_id']);
            if($previous&&($previous['result']['status']??null)===$result['status']&&
                ($previous['result']['observed']??null)===$result['observed']){
                if(!$this->db->commit())throw new RuntimeException('Observation commit failed');
                return $result+['audit_id'=>$previous['audit_id'],'idempotent'=>true];
            }
            $payload=['schema'=>'felice.hub1.project.progress.v1','kind'=>'hub1_proposal_observed',
                'job_id'=>$jobId,'case_id'=>$caseId,'proposal_id'=>$project['proposal_id'],
                'payload_hash'=>$hash,'approval_audit_id'=>(int)$d['audit_id'],
                'observed_at'=>gmdate('c')];
            $id=$this->insert('hub1_proposal_observed',(string)$case['scope']['domain'],
                self::key($caseId,$project),$uid,['evidence_refs'=>$project['evidence_refs']],$payload,$result);
            if(!$this->db->commit())throw new RuntimeException('Observation commit failed');
            return $result+['audit_id'=>$id,'idempotent'=>false];
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw $e;}
    }
}

final class FeliceHub1SavedReadback {
    /** SQL is parameterized and source tables hardcoded; only exact requested object is read. */
    public static function inspect($db,array $project):array {
        $source=(string)($project['source']??'');$payload=$project['payload']??[];
        $before=$project['before']??[];$after=$project['after']??[];
        $out=['schema'=>'felice.hub1.project.observation.v1','status'=>'unavailable','observed'=>null,
            'source_table'=>null,'external_write_performed'=>false,'causal_effect_established'=>false,
            'lesson_status'=>'observation_only'];
        if($source==='inventory'){
            $out['status']='manual_review_required';
            return $out;
        }
        if(!in_array($source,['avito','yandex_direct'],true)||!is_int($payload['account_id']??null)||
            ($payload['account_id']??0)<1||!is_string($project['object_id']??null)||
            !preg_match('/^[A-Za-z0-9._:-]{1,120}$/D',$project['object_id']))return $out;
        $accountId=$payload['account_id'];$objectId=$project['object_id'];
        if($source==='avito'){
            if(!is_string($after['title']??null)||!is_string($before['title']??null))return $out;
            $sql='SELECT title FROM hub_avito_items WHERE account_id=? AND item_id=? LIMIT 2';
            $table='hub_avito_items';$field='title';
        }else{
            if(!is_array($after['negative_keywords']??null)||!is_array($before['negative_keywords']??null))return $out;
            $sql='SELECT negative_keywords_json FROM hub_yandex_campaign_settings WHERE account_id=? AND campaign_external_id=? LIMIT 2';
            $table='hub_yandex_campaign_settings';$field='negative_keywords_json';
        }
        $out['source_table']=$table;
        try {
            $st=$db->prepare($sql);if(!$st)return $out;
            try {
                if(!$st->bind_param('is',$accountId,$objectId)||!$st->execute())return $out;
                $rs=$st->get_result();if(!$rs)return $out;
                $rows=[];while(($row=$rs->fetch_assoc())!==null)$rows[]=$row;$rs->free();
            }finally{$st->close();}
        }catch(Throwable $e){return $out;}
        if(!$rows){$out['status']='no_rows';return $out;}
        if(count($rows)!==1)return $out;
        $observed=$rows[0][$field]??null;
        if($source==='avito'){
            if(!is_string($observed))return $out;
            $beforeValue=$before['title'];$afterValue=$after['title'];
        }else{
            try{
                $decoded=json_decode((string)$observed,true,32,JSON_THROW_ON_ERROR);
                if(is_array($decoded)&&isset($decoded['negative_keywords']))$decoded=$decoded['negative_keywords'];
                if(!is_array($decoded)||!array_is_list($decoded))return $out;
                if(count($decoded)>400)return $out;
                $normal=static function(array $v):?array {
                    if(!array_is_list($v))return null;
                    $w=[];foreach($v as $phrase){if(!is_string($phrase)||!trim($phrase)||strlen($phrase)>200)return null;
                        $w[]=function_exists('mb_strtolower')?mb_strtolower(trim($phrase),'UTF-8'):strtolower(trim($phrase));}
                    sort($w,SORT_STRING);return $w;
                };
                $observed=$normal($decoded);$beforeValue=$normal($before['negative_keywords']);
                $afterValue=$normal($after['negative_keywords']);
                if($observed===null||$beforeValue===null||$afterValue===null)return $out;
            }catch(Throwable $e){return $out;}
        }
        $out['observed']=$observed;
        if($observed===$afterValue)$out['status']='matches_proposed_state';
        elseif($observed===$beforeValue)$out['status']='matches_original_state';
        else $out['status']='differs_from_both';
        return $out;
    }
}