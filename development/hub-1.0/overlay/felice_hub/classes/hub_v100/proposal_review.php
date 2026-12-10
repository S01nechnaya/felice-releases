<?php
declare(strict_types=1);
/**
 * FELICE HUB 1.0 — separate decision journal for exact Agent proposals.
 * Uses existing hub_agent_action_log; never touches CRM goods/ads or legacy
 * memory_type='management_case' decision state. Approval grants preparation ONLY.
 */

final class FeliceHub1ProposalError extends RuntimeException {}

function felice_hub1_proposal_json(array $payload):string {
    $raw=json_encode($payload,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR);
    if(!is_string($raw)||strlen($raw)>65000)throw new FeliceHub1ProposalError('Слишком большой проект.',400);
    return $raw;
}

/** Already owner-scoped case from FeliceHubManagementV0979::forJobs. */
function felice_hub1_case_projects(array $case):array {
    $scope=$case['scope']??null;
    if(!is_array($scope)||!in_array($scope['domain']??'',['avito','direct','inventory'],true))return [];
    $review=$case['action']['proposal']['strategy_review']??null;
    if(!is_array($review)||($review['schema']??'')!=='felice.management.priorities.v1')return [];
    $out=[];
    foreach(array_slice((array)($review['priorities']??[]),0,3) as $p) {
        if(!is_array($p)||!is_array($p['hub1_proposal']??null))continue;
        $d=$p['hub1_proposal'];$source=(string)($d['source']??'');
        $expected=['avito'=>'avito','direct'=>'yandex_direct','inventory'=>'inventory'][$scope['domain']];
        if($source!==$expected||($d['can_execute']??null)!==false)continue;
        $id=(string)($d['object_id']??'');
        if(!preg_match('/^[A-Za-z0-9._:-]{1,120}$/D',$id))continue;
        $title=trim((string)($p['action']??''));
        if($title===''||strlen($title)>3000)continue;
        $refs=[];$before=[];$after=[];$warehouse='';$kpi='';
        if($scope['domain']==='inventory') {
            if(($d['schema']??'')!=='felice.hub.stock_advisory.v2')continue;
            $warehouse=trim((string)($d['warehouse']??''));
            $movementIds=$d['source_movement_ids']??[];
            if($warehouse===''||strlen($warehouse)>120||!is_array($movementIds)||!$movementIds)continue;
            foreach($movementIds as $mid){if(felice_hub1_positive_id($mid))$refs[]='30:'.(string)$mid;}
            if(!$refs)continue;
            foreach((array)($d['purchase_document_ids']??[]) as $doc){if(felice_hub1_positive_id($doc))$refs[]='52:'.(string)$doc;}
            $before=['warehouse'=>$warehouse,'stock_quantity'=>$d['stock_quantity']??null,
                'critical_stock'=>$d['critical_stock']??null,'existing_purchase_ids'=>$d['purchase_document_ids']??[]];
            $after=['proposal_to_prepare'=>$title,'purchase_quantity'=>null];
            $kpi='stock_coverage';
        }else{
            if(($d['schema']??'')!=='felice.hub.proposal_draft.v1')continue;
            if((int)($d['account_id']??0)!==(int)($scope['account_id']??0)
               ||(string)($d['account_external_id']??'')!==(string)($scope['account_external_id']??''))continue;
            if(!is_array($d['before']??null)||!is_array($d['after']??null)||$d['before']===$d['after']||!$d['before']||!$d['after'])continue;
            $before=$d['before'];$after=$d['after'];
            $refs=array_values(array_filter((array)($d['evidence_refs']??[]),'is_string'));
            if(!$refs)continue;
            $kpi=(string)($d['expected_kpi']??'');
        }
        $payload=['schema'=>'felice.hub1.project.payload.v1','source'=>$source,
            'account_id'=>$scope['account_id']??null,'account_external_id'=>$scope['account_external_id']??null,
            'object_id'=>$id,'warehouse'=>$warehouse,'before'=>$before,'after'=>$after,
            'evidence_refs'=>array_values(array_unique(array_slice($refs,0,50))),
            'expected_kpi'=>$kpi,'execution_allowed'=>false];
        try{$hash=hash('sha256',felice_hub1_proposal_json($payload));}catch(Throwable $e){continue;}
        if($scope['domain']==='inventory')$pid='hs1_'.substr($hash,0,20);
        else{
            $pid=(string)($d['proposal_id']??'');
            if(!preg_match('/^hp1_[a-f0-9]{20}$/D',$pid))continue;
        }
        if(isset($out[$pid]))continue;
        $out[$pid]=['proposal_id'=>$pid,'payload_hash'=>$hash,'payload'=>$payload,
            'title'=>$title,'rationale'=>(string)($p['rationale']??$p['reason']??''),
            'before'=>$before,'after'=>$after,'source'=>$source,'object_id'=>$id,
            'warehouse'=>$warehouse,'evidence_refs'=>$payload['evidence_refs'],
            'expected_kpi'=>$kpi,'can_execute'=>false,'approval_scope'=>'preparation_only'];
    }
    return $out;
}

function felice_hub1_positive_id($value):bool {
    return (is_int($value)&&$value>0)||(is_string($value)&&preg_match('/^[1-9][0-9]{0,15}$/D',$value)===1);
}

/** No new table. Append-only decisions in the existing HUB action journal. */
final class FeliceHub1ProposalJournal {
    private $db;
    private bool $ownsDb;
    public function __construct($db=null){
        $this->ownsDb=$db===null;
        if($db===null){
            require_once dirname(__DIR__).'/hub_v080/db.php';
            $db=FeliceHub080Db::connect();
        }
        $this->db=$db;
    }
    public function __destruct(){if($this->ownsDb&&$this->db)try{$this->db->close();}catch(Throwable $e){}}
    private function rows(string $sql,array $args,string $types):array{
        $st=$this->db->prepare($sql);
        if(!$st)throw new RuntimeException('Proposal read preparation failed');
        try{
            if($args&&!$st->bind_param($types,...$args))throw new RuntimeException('Proposal read binding failed');
            if(!$st->execute())throw new RuntimeException('Proposal read failed');
            $res=$st->get_result();if(!$res)throw new RuntimeException('Proposal result unavailable');
            $out=[];while(($row=$res->fetch_assoc())!==null)$out[]=$row;
            $res->free();return $out;
        }finally{$st->close();}
    }
    private function write(string $sql,array $args,string $types):int{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Proposal audit preparation failed');
        try{
            if(!$st->bind_param($types,...$args)||!$st->execute())throw new RuntimeException('Proposal audit write failed');
            if((int)$st->affected_rows!==1)throw new RuntimeException('Proposal audit not saved');
            return(int)$st->insert_id;
        }finally{$st->close();}
    }
    private static function key(int $caseId,string $proposalId):string {
        if($caseId<1||!preg_match('/^h(?:p|s)1_[a-f0-9]{20}$/D',$proposalId))
            throw new FeliceHub1ProposalError('Неверный ID проекта.',400);
        return 'hub1_proposal:'.$caseId.':'.$proposalId;
    }
    private function latestRaw(int $caseId,string $proposalId):?array {
        $rows=$this->rows("SELECT id,actor_user_id,payload_json FROM hub_agent_action_log " .
            "WHERE action_type='hub1_proposal_decision' AND scope_key=? ORDER BY id DESC LIMIT 1",
            [self::key($caseId,$proposalId)],'s');
        return $rows[0]??null;
    }
    private static function verifiedEvent(?array $row,array $project,int $jobId,int $caseId):?array {
        if(!$row||!is_string($row['payload_json']??null))return null;
        try{$v=json_decode($row['payload_json'],true,32,JSON_THROW_ON_ERROR);}catch(Throwable $e){return null;}
        if(!is_array($v)||($v['schema']??'')!=='felice.hub1.proposal.decision.v1'||
           (int)($v['job_id']??0)!==$jobId||(int)($v['case_id']??0)!==$caseId||
           ($v['proposal_id']??null)!==$project['proposal_id']||
           ($v['payload_hash']??null)!==$project['payload_hash'])return null;
        if(!in_array($v['status']??'',['approved_for_preparation','rejected','deferred','revision_requested'],true))return null;
        $rev=$v['revision']??null;if(felice_hub1_positive_id($rev)===false)return null;
        return ['revision'=>(int)$rev,'status'=>$v['status'],'comment'=>(string)($v['comment']??''),
            'actor_user_id'=>(int)($row['actor_user_id']??0),'audit_id'=>(int)($row['id']??0)];
    }
    public function current(int $caseId,array $project,int $jobId):array {
        $p=self::verifiedEvent($this->latestRaw($caseId,$project['proposal_id']),$project,$jobId,$caseId);
        return $p??['revision'=>0,'status'=>'not_requested','comment'=>'','audit_id'=>null,'actor_user_id'=>null];
    }
    /** Must be called only after owner-scoped case and admin rights are confirmed. */
    public function decide(int $uid,array $case,int $jobId,array $project,string $hash,int $expectedRevision,
                           string $decision,string $comment=''):array {
        if($uid<1||$jobId<1||(int)($case['id']??0)<1||empty($case['can_manage']))
            throw new FeliceHub1ProposalError('Нет права согласовывать этот проект.',403);
        if(!in_array($decision,['approved_for_preparation','rejected','deferred','revision_requested'],true))
            throw new FeliceHub1ProposalError('Недопустимое решение.',400);
        if(!preg_match('/^[a-f0-9]{64}$/D',$hash)||!hash_equals($project['payload_hash'],$hash))
            throw new FeliceHub1ProposalError('Исходные данные проекта изменились. Обновите карточку.',409);
        if($expectedRevision<0||$expectedRevision>1000000||!is_string($comment)||strlen($comment)>2000)
            throw new FeliceHub1ProposalError('Некорректный комментарий или версия.',400);
        $caseId=(int)$case['id'];$scope=$case['scope']??[];
        if(!is_array($scope)||($scope['domain']??'')!==(['avito'=>'avito','yandex_direct'=>'direct','inventory'=>'inventory'][$project['source']]??''))
            throw new FeliceHub1ProposalError('Проект не относится к выбранному разделу.',409);
        $comment=trim($comment);
        if(!$this->db->begin_transaction())throw new RuntimeException('No proposal transaction');
        try{
            $locked=$this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",
                [$caseId,$uid],'ii');
            if(count($locked)!==1)throw new FeliceHub1ProposalError('Исходная карточка недоступна.',404);
            $latest=$this->current($caseId,$project,$jobId);
            if($latest['revision']!==$expectedRevision){
                // Duplicate click for the very same stored decision is idempotent.
                if($latest['status']===$decision && $latest['comment']===$comment && $latest['revision']===$expectedRevision+1){
                    $this->db->commit();return $latest;
                }
                throw new FeliceHub1ProposalError('Решение уже изменилось. Обновите карточку.',409);
            }
            $revision=$latest['revision']+1;
            $entry=['schema'=>'felice.hub1.proposal.decision.v1','case_id'=>$caseId,'job_id'=>$jobId,
                'proposal_id'=>$project['proposal_id'],'payload_hash'=>$hash,'revision'=>$revision,
                'status'=>$decision,'comment'=>$comment,'execution_allowed'=>false,'external_writes_performed'=>false];
            $evidence=['schema'=>'felice.hub1.proposal.evidence.v1','source'=>$project['source'],
                'object_id'=>$project['object_id'],'evidence_refs'=>$project['evidence_refs'],
                'payload_hash'=>$hash];
            $outcome=['schema'=>'felice.hub1.proposal.outcome.v1','execution_status'=>'not_started',
                'external_write_performed'=>false,'approval_scope'=>'preparation_only'];
            $reason=['approved_for_preparation'=>'Согласована подготовка проекта, без исполнения.',
                'rejected'=>'Предложение отклонено.','deferred'=>'Предложение отложено.',
                'revision_requested'=>'Требуется доработка предложения.'][$decision];
            $id=$this->write("INSERT INTO hub_agent_action_log " .
                "(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) " .
                "VALUES('hub1_proposal_decision',?,?,?,0,'recorded',?,?,?,?,NULL)",
                [$scope['domain'],self::key($caseId,$project['proposal_id']),$uid,$reason,
                 felice_hub1_proposal_json($evidence),felice_hub1_proposal_json($entry),felice_hub1_proposal_json($outcome)],
                'ssissss');
            if(!$this->db->commit())throw new RuntimeException('Proposal commit failed');
            return ['revision'=>$revision,'status'=>$decision,'comment'=>$comment,'audit_id'=>$id,'actor_user_id'=>$uid];
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw $e;}
    }
}