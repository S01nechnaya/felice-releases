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
    if(($case['origin']??null)==='cross_job')return $case['projects']??[];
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
            if($warehouse===''||strlen($warehouse)>120||!is_array($movementIds))continue;
            $idle=null;
            foreach($movementIds as $mid){if(felice_hub1_positive_id($mid))$refs[]='30:'.(string)$mid;}
            if(!$refs&&$movementIds===[]){
                // Absence of dated movements is supported by a separate
                // catalog snapshot and complete scoped period, not a fake 30 ID.
                $idle=$d['catalog_idle_evidence']??null;
                if(!is_array($idle)||($p['code']??'')!=='hub1_crm27_idle_stock_review'||
                    (string)($idle['product_id']??'')!==$id||!felice_hub1_positive_id($id)||
                    !felice_hub1_positive_id($idle['warehouse_id']??null)||($idle['warehouse']??null)!==$warehouse||
                    !in_array($idle['stock_field']??null,['field_718','field_965'],true)||
                    ($idle['dated_movement_count']??null)!==0||($idle['dated_movement_read_complete']??null)!==true||
                    ($idle['current_snapshot_not_period_balance']??null)!==true||
                    !is_array($idle['period']??null)||!in_array($idle['period'],(array)($scope['periods']??[]),true)||
                    !preg_match('/^\d{4}-\d{2}-\d{2}$/D',(string)($idle['period']['from']??''))||
                    !preg_match('/^\d{4}-\d{2}-\d{2}$/D',(string)($idle['period']['to']??''))||
                    empty($p['evidence_refs'])||($d['purchase_quantity']??null)!==null)continue;
                // A no-movement product can have actual current purchase
                // documents. Only IDs in the accompanying canonical plan
                // are eligible, never a fabricated movement reference.
                $idlePurchaseIds=[];
                foreach((array)($d['purchase_plan']['lines']??[]) as $line){
                    if(!is_array($line)||!felice_hub1_positive_id($line['line_id']??null)||
                        !felice_hub1_positive_id($line['purchase_id']??null))continue;
                    $idlePurchaseIds[]=(string)$line['purchase_id'];
                }
                $idlePurchaseIds=array_values(array_unique($idlePurchaseIds));sort($idlePurchaseIds,SORT_STRING);
                $givenPurchaseIds=array_values(array_unique(array_map('strval',(array)($d['purchase_document_ids']??[]))));
                sort($givenPurchaseIds,SORT_STRING);
                if($givenPurchaseIds!==$idlePurchaseIds)continue;
                $stockFields=['ЮГ'=>'field_718','юг'=>'field_718','yug'=>'field_718',
                    'Радуга'=>'field_965','радуга'=>'field_965','raduga'=>'field_965'];
                if(($stockFields[$warehouse]??null)!==$idle['stock_field'])continue;
                $warehouseMatches=false;
                foreach((array)($scope['warehouses']??[]) as $selected){
                    if((string)$selected===(string)$idle['warehouse_id']||
                       ($stockFields[(string)$selected]??null)===$idle['stock_field'])$warehouseMatches=true;
                }
                if(!$warehouseMatches)continue;
                if(!empty($scope['objects'])&&!in_array($id,array_map('strval',(array)$scope['objects']),true))continue;
                $refs[]='27:'.$id.':'.$idle['warehouse_id'].':'.$idle['stock_field'].':'.$idle['period']['from'].':'.$idle['period']['to'];
            }
            if(!$refs)continue;
            foreach((array)($d['purchase_document_ids']??[]) as $doc){if(felice_hub1_positive_id($doc))$refs[]='52:'.(string)$doc;}
            $before=['warehouse'=>$warehouse,'stock_quantity'=>$d['stock_quantity']??null,
                'critical_stock'=>$d['critical_stock']??null,'existing_purchase_ids'=>$d['purchase_document_ids']??[]];
            if($idle!==null)$before['catalog_idle_evidence']=$idle;
            $after=['proposal_to_prepare'=>$title,'purchase_quantity'=>null];
            $scenario=$d['replenishment_scenario']??null;
            $quantity=$d['purchase_quantity']??null;
            if($quantity!==null){
                if($idle!==null||!is_array($scenario)||!is_string($quantity)||
                    !preg_match('/^(?:[0-9]+)(?:\.[0-9]{1,2})?$/D',$quantity)||(float)$quantity<=0||
                    ($scenario['purchase_quantity']??null)!==$quantity||
                    ($scenario['purchase_method']??null)!=='current_stock_threshold_30d_zero_open_plans'||
                    ($scenario['supplier_lead_time_source']??null)!=='explicit_user_input_not_supplier_confirmation'||
                    ($scenario['can_execute']??null)!==false||($scenario['reasons']??null)!==[]||
                    ($scope['purchase_lead_time_days']??null)!==($scenario['supplier_lead_time_days']??null)||
                    !is_int($scope['purchase_lead_time_days']??null)||
                    $scope['purchase_lead_time_days']<1||$scope['purchase_lead_time_days']>30||
                    array_map('strval',(array)($scope['objects']??[]))!==[$id]||
                    count((array)($scope['warehouses']??[]))!==1||count((array)($scope['periods']??[]))!==1||
                    ($d['purchase_plan']['quantities_complete']??null)!==true)continue;
                $planned=$d['purchase_plan']['planned_quantities']??[];
                if(!is_array($planned)||count($planned)!==3||array_diff(['draft','sent','confirmed'],array_keys($planned)))continue;
                foreach($planned as $amount){if(!is_string($amount)||!preg_match('/^0+(?:\.0+)?$/D',$amount))continue 2;}
                foreach(['calculation_date','order_date','expected_receipt_date'] as $key){
                    if(!is_string($scenario[$key]??null)||!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$scenario[$key]))continue 2;
                }
                $after=['proposal_to_prepare'=>$title,'purchase_quantity'=>$quantity,'unit'=>$d['unit']??null,
                    'calculation_date'=>$scenario['calculation_date'],'order_date'=>$scenario['order_date'],
                    'expected_receipt_date'=>$scenario['expected_receipt_date'],
                    'supplier_lead_time_days'=>$scenario['supplier_lead_time_days'],
                    'supplier_lead_time_source'=>$scenario['supplier_lead_time_source'],
                    'purchase_horizon_days'=>30,'threshold_breach_before_receipt'=>$scenario['threshold_breach_before_receipt']??null,
                    'manual_review_only'=>true];
            }elseif(is_array($scenario)&&is_int($scenario['supplier_lead_time_days']??null)&&
                ($scope['purchase_lead_time_days']??null)===$scenario['supplier_lead_time_days']&&
                array_map('strval',(array)($scope['objects']??[]))===[$id]&&
                count((array)($scope['warehouses']??[]))===1&&count((array)($scope['periods']??[]))===1&&
                ($scenario['can_execute']??null)===false&&($scenario['purchase_quantity']??null)===null&&
                !empty($scenario['reasons'])&&is_array($scenario['reasons'])){
                $allowedReasons=['supplier_lead_time_nonpositive','supplier_lead_time_outside_horizon',
                    'purchase_context_incomplete','open_purchase_plan_needs_reconciliation',
                    'complete_valid_forecast_required','stock_or_threshold_unknown_or_invalid',
                    'negative_customer_demand','purchase_snapshot_date_or_completed_history_required',
                    'no_projected_30d_shortage'];
                $blockedReasons=$scenario['reasons'];
                if(array_filter($blockedReasons,static function($reason)use($allowedReasons){
                    return !is_string($reason)||!in_array($reason,$allowedReasons,true);
                }))continue;
                $after['supplier_lead_time_days']=$scenario['supplier_lead_time_days'];
                $after['purchase_block_reasons']=array_values($blockedReasons);
                $after['manual_review_only']=true;
            }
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

/**
 * Project the already validated, owner-scoped saved cross answer into the
 * existing proposal cards. This is NOT a management_case row and cannot grant
 * the legacy case/executor permissions. Only the administrator review path
 * is enabled here; the source answer remains in the normal question history.
 */
function felice_hub1_cross_case(array $job,array $actor):array {
    $uid=(int)($actor['user_id']??0);$jid=(int)($job['id']??0);
    if($uid<1||$jid<1||(int)($job['created_by']??0)!==$uid||
       ($job['job_type']??'')!=='user_request'||($job['status']??'')!=='done'||
       !in_array($actor['is_admin']??null,[true,1,'1'],true))return [];
    $u=$job['understanding']??[];$v=$job['answer_validation']??[];$m=$job['answer_meta']??[];
    if(!is_array($u)||!is_array($v)||!is_array($m)||($u['skill']??'')!=='business_cross'||
       ($v['publishable']??null)!==true||!in_array('cross_proposals_evidence_and_scopes',(array)($v['checks']??[]),true)||
       ($m['handler']??'')!=='management_cross_source'||($m['cross_source_verified']??null)!==true)return [];
    $cross=$m['cross_source_review']??null;$pin=$u['cross_pin']??null;
    if(!is_array($cross)||!is_array($pin)||($cross['schema']??'')!=='felice.business.cross.v1'||
       ($cross['scope']??null)!==$pin||($v['answer_meta']['cross_source_review']??null)!==$cross||
       ($cross['policy']??'')!=='saved_only'||($cross['new_api_requests']??null)!==0||
       ($cross['external_writes']??null)!==false||!preg_match('/^[a-f0-9]{64}$/D',(string)($cross['sha256']??'')))return [];
    foreach(['external_write_performed','crm_write_performed','business_write_performed','internal_write_performed','new_api_requests'] as $flag)
        if(($m[$flag]??null)!==false)return [];
    $priorities=$cross['proposals']??null;$cards=$cross['results']??null;
    if(!is_array($priorities)||!array_is_list($priorities)||count($priorities)>3||
       !is_array($cards)||($m['management_proposal']['priorities']??null)!==$priorities||
       ($v['answer_meta']['management_proposal']['priorities']??null)!==$priorities)return [];
    $projects=[];$sources=['avito'=>'avito','direct'=>'yandex_direct','sales'=>'inventory'];
    foreach($priorities as $i=>$p){
        if(!is_array($p)||($p['priority']??null)!==$i+1||
           ($p['ranking_status']??'')!=='evidence_priority_v1'||($p['mode']??'')!=='draft_only'||
           ($p['execution_state']??'')!=='not_executed'||($p['external_writes_enabled']??null)!==false)return [];
        $d=$p['hub1_proposal']??null;
        if($d===null)continue; // diagnostic-only priorities do not become object approvals
        $domain=$p['domain']??'';$source=is_string($domain)?($sources[$domain]??null):null;
        if($source===null)return [];
        $scope=$p['scope']??null;$account=$pin['accounts'][$domain]??null;
        if(!is_array($d)||!is_array($scope)||!is_array($account)||
           !in_array($domain,(array)($pin['domains']??[]),true)||
           ($d['source']??null)!==$source||($d['approval_status']??'')!=='not_requested'||
           ($d['execution_status']??'')!=='not_started'||($d['can_execute']??null)!==false||
           ($scope['periods']??null)!==($pin['periods']??null)||
           !is_array($p['source_evidence_refs']??null)||!$p['source_evidence_refs']||
           count($p['source_evidence_refs'])>12||count(array_filter($p['source_evidence_refs'],'is_string'))!==count($p['source_evidence_refs'])||
           !preg_match('/^[a-f0-9]{64}$/D',(string)($p['evidence_digest']??'')))return [];
        $matching=array_values(array_filter($cards,static fn($c)=>is_array($c)&&($c['domain']??null)===$domain));
        if(count($matching)!==1||($matching[0]['source']??null)!==$source||
           ($matching[0]['scope']??null)!==$scope||
           ($matching[0]['evidence_digest']??null)!==$p['evidence_digest'])return [];
        if($domain==='sales'){
            $aliases=['ЮГ'=>'yug','юг'=>'yug','yug'=>'yug','Радуга'=>'raduga','радуга'=>'raduga','raduga'=>'raduga'];
            if(!is_string($d['warehouse']??null)||($scope['dataset']??null)!=='crm_hardware_materials'||
               ($scope['dataset']??null)!==($account['dataset']??null)||
               ($scope['warehouses']??null)!==($account['warehouses']??null)||
               !in_array($aliases[$d['warehouse']]??null,(array)($scope['warehouses']??[]),true))return [];
        }else{
            if(!is_int($scope['account_id']??null)||$scope['account_id']<1||
               !is_string($scope['account_external_id']??null)||$scope['account_external_id']===''||
               ($scope['account_id']??null)!==($account['account_id']??null)||
               ($scope['account_external_id']??null)!==($account['account_external_id']??null)||
               ($d['account_id']??null)!==$scope['account_id']||
               ($d['account_external_id']??null)!==$scope['account_external_id'])return [];
        }
        // Reuse the same descriptor parser/diff as the single-source card.
        $scope['domain']=$domain==='sales'?'inventory':$domain;$scope['source']=$source;
        // The guard-verified cross answer uses source_evidence_refs. Supply
        // the same canonical refs to the existing single-card parser without
        // changing the original cross candidate/hash.
        $singlePriority=$p;$singlePriority['evidence_refs']=$p['source_evidence_refs'];
        $single=['scope'=>$scope,'action'=>['proposal'=>['strategy_review'=>[
            'schema'=>'felice.management.priorities.v1','priorities'=>[$singlePriority]]]]];
        $found=felice_hub1_case_projects($single);
        if(count($found)!==1)return [];
        $project=reset($found);$id=$project['proposal_id'];
        // Bind the ENTIRE original candidate, including forecast, rank, source
        // refs and child digest, not only the displayed before/after fragment.
        // Keep the full candidate in the saved job rather than duplicating it
        // in the bounded decision payload; long movement lists still hash fully.
        try{
            $candidateHash=hash('sha256',json_encode($p,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR));
            $project['payload']['cross_origin']=['job_id'=>$jid,'review_sha256'=>$cross['sha256'],'candidate_sha256'=>$candidateHash];
            $project['payload_hash']=hash('sha256',felice_hub1_proposal_json($project['payload']));
        }catch(Throwable $e){return [];}
        $project['origin']='cross_job';$project['cross_scope']=$scope;$project['cross_candidate']=$p;
        $project['priority']=$i+1;$project['ranking_basis']=$p['ranking_basis']??[];
        $project['account_name']=(string)($account['account_name']??'');
        if(isset($projects[$id]))return [];
        $projects[$id]=$project;
    }
    return $projects?['id'=>$jid,'origin'=>'cross_job','can_manage'=>true,'projects'=>$projects]:[];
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
    private static function key(int $caseId,string $proposalId,string $origin='case'):string {
        if($caseId<1||!preg_match('/^h(?:p|s)1_[a-f0-9]{20}$/D',$proposalId))
            throw new FeliceHub1ProposalError('Неверный ID проекта.',400);
        return ($origin==='cross_job'?'hub1_cross_proposal:':'hub1_proposal:').$caseId.':'.$proposalId;
    }
    private function latestRaw(int $caseId,string $proposalId,string $origin='case'):?array {
        $rows=$this->rows("SELECT id,actor_user_id,payload_json FROM hub_agent_action_log " .
            "WHERE action_type='hub1_proposal_decision' AND scope_key=? ORDER BY id DESC LIMIT 1",
            [self::key($caseId,$proposalId,$origin)],'s');
        return $rows[0]??null;
    }
    private static function verifiedEvent(?array $row,array $project,int $jobId,int $caseId):?array {
        if(!$row||!is_string($row['payload_json']??null))return null;
        try{$v=json_decode($row['payload_json'],true,32,JSON_THROW_ON_ERROR);}catch(Throwable $e){return null;}
        if(!is_array($v)||($v['schema']??'')!=='felice.hub1.proposal.decision.v1'||
           (int)($v['job_id']??0)!==$jobId||(int)($v['case_id']??0)!==$caseId||
           ($v['origin']??'case')!==($project['origin']??'case')||
           ($v['proposal_id']??null)!==$project['proposal_id']||
           ($v['payload_hash']??null)!==$project['payload_hash'])return null;
        if(!in_array($v['status']??'',['approved_for_preparation','rejected','deferred','revision_requested'],true))return null;
        $rev=$v['revision']??null;if(felice_hub1_positive_id($rev)===false)return null;
        return ['revision'=>(int)$rev,'status'=>$v['status'],'comment'=>(string)($v['comment']??''),
            'actor_user_id'=>(int)($row['actor_user_id']??0),'audit_id'=>(int)($row['id']??0)];
    }
    public function current(int $caseId,array $project,int $jobId):array {
        $p=self::verifiedEvent($this->latestRaw($caseId,$project['proposal_id'],$project['origin']??'case'),$project,$jobId,$caseId);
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
        $caseId=(int)$case['id'];$origin=$case['origin']??'case';
        if($origin!==($project['origin']??'case')||!in_array($origin,['case','cross_job'],true)||($origin==='cross_job'&&$caseId!==$jobId))
            throw new FeliceHub1ProposalError('Проект не относится к исходному вопросу.',409);
        $scope=$origin==='cross_job'?($project['cross_scope']??[]):($case['scope']??[]);
        if(!is_array($scope)||($scope['domain']??'')!==(['avito'=>'avito','yandex_direct'=>'direct','inventory'=>'inventory'][$project['source']]??''))
            throw new FeliceHub1ProposalError('Проект не относится к выбранному разделу.',409);
        $comment=trim($comment);
        if(!$this->db->begin_transaction())throw new RuntimeException('No proposal transaction');
        try{
            if($origin==='cross_job'){
                // The immutable completed user question is the authority for a
                // cross proposal. Lock and rederive it before every decision.
                $locked=$this->rows("SELECT id,created_by,job_type,status,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type='user_request' AND status='done' FOR UPDATE",[$jobId,$uid],'ii');
                if(count($locked)!==1)throw new FeliceHub1ProposalError('Исходный вопрос недоступен.',404);
                try{$savedPayload=json_decode($locked[0]['payload_json']??'',true,512,JSON_THROW_ON_ERROR);}catch(Throwable $e){$savedPayload=[];}
                $row=$locked[0];foreach(['understanding','answer_meta','answer_validation'] as $k)$row[$k]=$savedPayload[$k]??[];
                $fresh=felice_hub1_cross_case($row,['user_id'=>$uid,'is_admin'=>true]);
                $freshProject=$fresh['projects'][$project['proposal_id']]??null;
                if(!is_array($freshProject)||!hash_equals($freshProject['payload_hash'],$hash)||
                   $freshProject!==$project)throw new FeliceHub1ProposalError('Исходный проект изменился. Обновите карточку.',409);
            }else{
                $locked=$this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",
                    [$caseId,$uid],'ii');
                if(count($locked)!==1)throw new FeliceHub1ProposalError('Исходная карточка недоступна.',404);
            }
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
            if($origin==='cross_job')$entry['origin']=$origin;
            $evidence=['schema'=>'felice.hub1.proposal.evidence.v1','source'=>$project['source'],
                'object_id'=>$project['object_id'],'evidence_refs'=>$project['evidence_refs'],
                'payload_hash'=>$hash];
            if($origin==='cross_job')$evidence['cross_origin']=['job_id'=>$jobId,
                'review_sha256'=>$project['payload']['cross_origin']['review_sha256'],
                'candidate_sha256'=>$project['payload']['cross_origin']['candidate_sha256'],
                'source_evidence_refs'=>$project['cross_candidate']['source_evidence_refs']];
            $outcome=['schema'=>'felice.hub1.proposal.outcome.v1','execution_status'=>'not_started',
                'external_write_performed'=>false,'approval_scope'=>'preparation_only'];
            $reason=['approved_for_preparation'=>'Согласована подготовка проекта, без исполнения.',
                'rejected'=>'Предложение отклонено.','deferred'=>'Предложение отложено.',
                'revision_requested'=>'Требуется доработка предложения.'][$decision];
            $id=$this->write("INSERT INTO hub_agent_action_log " .
                "(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) " .
                "VALUES('hub1_proposal_decision',?,?,?,0,'recorded',?,?,?,?,NULL)",
                [$scope['domain'],self::key($caseId,$project['proposal_id'],$origin),$uid,$reason,
                 felice_hub1_proposal_json($evidence),felice_hub1_proposal_json($entry),felice_hub1_proposal_json($outcome)],
                'ssissss');
            if(!$this->db->commit())throw new RuntimeException('Proposal commit failed');
            // Keep the projection identical to verifiedEvent(), including key order.
            // Read and execution journals use strict array equality to reject stale approval.
            return ['revision'=>$revision,'status'=>$decision,'comment'=>$comment,'actor_user_id'=>$uid,'audit_id'=>$id];
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw $e;}
    }
}