<?php
declare(strict_types=1);
/** Saved observations and explicit approval of bounded experience; no provider IO. */
require_once __DIR__.'/direct_execution.php';

final class FeliceHub1DirectEffectJournal
{
    public const VIEW_SCHEMA='felice.hub1.direct_effect.view.v1';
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
        if(strlen($raw)>262144)throw new RuntimeException('Effect record too large');return$raw;
    }
    public static function hash(array $value,?string $omit=null):string{
        if($omit!==null)unset($value[$omit]);
        $sort=static function($v)use(&$sort){
            if(!is_array($v))return$v;
            if(!array_is_list($v))ksort($v,SORT_STRING);
            foreach($v as &$item)$item=$sort($item);unset($item);return$v;
        };
        return hash('sha256',self::json($sort($value)));
    }
    private static function decode($raw):array{
        if(!is_string($raw)||strlen($raw)>262144)throw new RuntimeException('Effect record invalid');
        $v=json_decode($raw,true,64,JSON_THROW_ON_ERROR);
        if(!is_array($v))throw new RuntimeException('Effect record invalid');return$v;
    }
    private function rows(string $sql,array $args,string $types):array{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Effect query preparation failed');
        try{
            if($args&&!$st->bind_param($types,...$args))throw new RuntimeException('Effect binding failed');
            if(!$st->execute())throw new RuntimeException('Effect query failed');
            $rs=$st->get_result();if(!$rs)throw new RuntimeException('Effect result unavailable');
            $out=[];while(($row=$rs->fetch_assoc())!==null)$out[]=$row;$rs->free();return$out;
        }finally{$st->close();}
    }
    private function write(string $sql,array $args,string $types):int{
        $st=$this->db->prepare($sql);if(!$st)throw new RuntimeException('Effect write preparation failed');
        try{
            if(!$st->bind_param($types,...$args)||!$st->execute()||(int)$st->affected_rows!==1)
                throw new RuntimeException('Effect write not saved');return(int)$st->insert_id;
        }finally{$st->close();}
    }
    private function latest(string $type,string $scope):?array{
        return$this->rows('SELECT id,actor_user_id,status,payload_json,result_json FROM hub_agent_action_log WHERE action_type=? AND scope_key=? ORDER BY id DESC LIMIT 1',[$type,$scope],'ss')[0]??null;
    }
    private function event(int $id,string $type):?array{
        return$this->rows('SELECT id,actor_user_id,status,payload_json,result_json FROM hub_agent_action_log WHERE id=? AND action_type=? LIMIT 1',[$id,$type],'is')[0]??null;
    }
    private function job(int $id,int $uid):array{
        $row=$this->rows('SELECT id,job_type,status,created_by,payload_json FROM hub_agent_jobs WHERE id=? AND created_by=? AND job_type=? LIMIT 1',[$id,$uid,'hub1_direct_effect'],'iis')[0]??null;
        if(!$row)throw new RuntimeException('Effect job unavailable');return$row;
    }
    private static function actor(int $uid,array $actor):void{
        if($uid<1||($actor['user_id']??null)!==$uid||($actor['is_admin']??null)!==true||($actor['group_id']??null)!==0)
            throw new FeliceHub1ProposalError('Оценка и память доступны действующему администратору.',403);
        foreach(['layer_agent','agent_manual_request','layer_direct'] as $key)
            if(($actor['permissions'][$key]??null)!==true)throw new FeliceHub1ProposalError('Нет права анализировать этот аккаунт.',403);
    }
    private function lockCase(int $uid,int $caseId):void{
        if(count($this->rows("SELECT id FROM hub_agent_strategy_memory WHERE id=? AND created_by=? AND memory_type='management_case' FOR UPDATE",[$caseId,$uid],'ii'))!==1)
            throw new FeliceHub1ProposalError('Исходная карточка недоступна.',404);
    }
    private static function experienceScope(array $basis):string{
        return'hub1_experience:'.$basis['descriptor']['account_id'].':'.$basis['execute_job_id'];
    }
    private function requestEntry(array $row,array $basis):array{
        $e=self::decode($row['payload_json']);$d=$basis['descriptor'];
        if($row['status']!=='recorded'||(int)$row['actor_user_id']!==$d['owner_id']||
           ($e['schema']??null)!=='felice.hub1.direct_effect.request.v1'||($e['explicit_saved_read_consent']??null)!==true||
           !is_int($e['effect_job_id']??null)||$e['effect_job_id']<1||($e['window_days']??null)!==7)
            throw new RuntimeException('Effect request invalid');
        foreach(['execute_job_id','execution_request_audit_id','execution_result_audit_id','operation_sha256'] as $key)
            if(($e[$key]??null)!==$basis[$key])throw new RuntimeException('Effect request scope invalid');
        return$e;
    }
    private static function numeric($v):bool{
        return(is_int($v)&&$v>=0)||(is_string($v)&&strlen($v)<=40&&preg_match('/^(0|[1-9][0-9]*)(\.[0-9]{1,8})?$/D',$v)===1);
    }
    private static function metricValue(string $code,$v):bool{
        if($v===null)return true;
        if(in_array($code,['impressions','clicks'],true))return is_int($v)&&$v>=0&&$v<=9007199254740991;
        $scale=$code==='spend'?2:4;
        if(!is_string($v)||!preg_match('/^(0|[1-9][0-9]{0,15})\.([0-9]{'.$scale.'})$/D',$v,$m))return false;
        $whole=(int)$m[1];return$whole<9007199254740991||($whole===9007199254740991&&trim($m[2],'0')==='');
    }
    public static function memoryEligible(array $out):bool{
        if(!in_array($out['status']??null,['unverified','partial'],true)||!is_array($out['periods']??null)||!is_string($out['timezone']??null))return false;
        $before=false;$after=false;
        foreach($out['metrics']??[] as $metric){$before=$before||self::numeric($metric['before']['value']??null);$after=$after||self::numeric($metric['after']['value']??null);}
        return$before&&$after;
    }
    private static function timestamp($value):DateTimeImmutable{
        if(!is_string($value)||strlen($value)>40||!preg_match('/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})$/D',$value))
            throw new RuntimeException('Effect timestamp invalid');
        $time=new DateTimeImmutable($value);$errors=DateTimeImmutable::getLastErrors();
        if($errors&&($errors['warning_count']||$errors['error_count']))throw new RuntimeException('Effect timestamp invalid');return$time;
    }
    private static function periods(array $out,array $basis):array{
        $attempt=self::timestamp($out['execution_attempt_started_at']??null);$observed=self::timestamp($out['execution_observed_at']??null);
        $evaluated=self::timestamp($out['evaluated_at']??null);
        if($attempt->getTimestamp()!==self::timestamp($basis['execution_attempt_started_at'])->getTimestamp()||
           $observed->getTimestamp()!==self::timestamp($basis['execution_observed_at'])->getTimestamp()||$attempt>$observed||$observed>$evaluated)
            throw new RuntimeException('Effect chronology invalid');
        if(($out['timezone']??null)===null){
            if(($out['periods']??null)!==null||($out['available_after']??null)!==null||$out['status']!=='unavailable')
                throw new RuntimeException('Effect timezone missing');return[];
        }
        if(!is_string($out['timezone'])||!in_array($out['timezone'],DateTimeZone::listIdentifiers(DateTimeZone::ALL_WITH_BC),true))
            throw new RuntimeException('Effect timezone invalid');
        $tz=new DateTimeZone($out['timezone']);$first=$attempt->setTimezone($tz)->setTime(0,0);$last=$observed->setTimezone($tz)->setTime(0,0);
        $expected=['before'=>['from'=>$first->modify('-7 days')->format('Y-m-d'),'to'=>$first->modify('-1 day')->format('Y-m-d')],
            'after'=>['from'=>$last->modify('+1 day')->format('Y-m-d'),'to'=>$last->modify('+7 days')->format('Y-m-d')],
            'excluded_from'=>$first->format('Y-m-d'),'excluded_to'=>$last->format('Y-m-d')];
        if(!is_array($out['periods']??null)||self::hash($out['periods'])!==self::hash($expected)||
           self::timestamp($out['available_after']??null)->getTimestamp()!==$last->modify('+8 days')->getTimestamp())
            throw new RuntimeException('Effect periods invalid');
        $waiting=$evaluated<$last->modify('+8 days');
        if(($out['status']==='waiting_window'&&!$waiting)||(in_array($out['status'],['unverified','partial'],true)&&$waiting))
            throw new RuntimeException('Effect observation window incomplete');
        $days=[];foreach(['before','after'] as $side){
            $date=new DateTimeImmutable($expected[$side]['from'],$tz);$days[$side]=[];
            for($i=0;$i<7;$i++)$days[$side][]=$date->modify('+'.$i.' days')->format('Y-m-d');
        }return$days;
    }
    private function assessment(array $row,array $basis,?array $request=null):array{
        $id=self::decode($row['payload_json']);$out=self::decode($row['result_json']);$d=$basis['descriptor'];
        if($row['status']!=='recorded'||(int)$row['actor_user_id']!==$d['owner_id']||
           ($id['schema']??null)!=='felice.hub1.direct_effect.result.v1'||
           !is_int($id['effect_job_id']??null)||$id['effect_job_id']<1||!is_int($id['effect_request_audit_id']??null)||$id['effect_request_audit_id']<1||
           ($out['schema']??null)!=='felice.hub1.direct_effect.outcome.v1'||
           !in_array($out['status']??null,['waiting_window','unverified','partial','unavailable','blocked'],true)||
           ($out['source']??null)!=='yandex_direct'||($out['external_reads_performed']??null)!==false||
           ($out['external_writes_performed']??null)!==false||($out['business_effect_measured']??null)!==false||
           ($out['causal_effect_established']??null)!==false||!array_key_exists('confirmed_contacts',$out)||$out['confirmed_contacts']!==null||
           ($out['quality']['metric_coverage_confirmed']??null)!==false||($out['quality']['import_completeness_proven']??null)!==false||
           !is_bool($out['quality']['day_rows_complete']??null)||($out['quality']['source_table']??null)!=='hub_metrics_daily'||
           !is_bool($out['quality']['truncated']??null)||!is_int($out['quality']['rows_read']??null)||
           $out['quality']['rows_read']<0||$out['quality']['rows_read']>65||
           !array_key_exists('source_snapshot_sha256',$out['quality'])||
           ($out['quality']['source_snapshot_sha256']!==null&&(!is_string($out['quality']['source_snapshot_sha256'])||
               !preg_match('/^[a-f0-9]{64}$/D',$out['quality']['source_snapshot_sha256'])))||
           !is_array($out['quality']['limitations']??null)||
           !in_array('saved_import_completeness_unproven',$out['quality']['limitations'],true)||
           !in_array('report_date_timezone_unproven',$out['quality']['limitations'],true)||
           !is_array($out['metrics']??null)||count($out['metrics'])!==4||
           array_column($out['metrics'],'code')!==['impressions','clicks','spend','conversions']||
           !is_string($out['evaluated_at']??null)||strtotime($out['evaluated_at'])===false||
           ($out['assessment_sha256']??null)!==self::hash($out,'assessment_sha256'))throw new RuntimeException('Effect result invalid');
        foreach(['execute_job_id','execution_result_audit_id','operation_sha256'] as $key)
            if(($id[$key]??null)!==$basis[$key]||($out[$key]??null)!==$basis[$key])throw new RuntimeException('Effect result execution mismatch');
        if(($out['execution_request_audit_id']??null)!==$basis['execution_request_audit_id']||
           ($out['effect_job_id']??null)!==$id['effect_job_id']||($out['window_days']??null)!==7)
            throw new RuntimeException('Effect result identity invalid');
        foreach(['owner_id','account_id','account_external_id','object_id','case_id','job_id','proposal_id','payload_hash'] as $key)
            if(($out[$key]??null)!==$d[$key])throw new RuntimeException('Effect result ownership mismatch');
        if($request&&(($id['effect_job_id']??null)!==$request['effect_job_id']||($id['effect_request_audit_id']??null)!==$request['audit_id']))
            throw new RuntimeException('Effect result request mismatch');
        $grantRow=$this->event($id['effect_request_audit_id'],'hub1_direct_effect_request');
        if(!$grantRow)throw new RuntimeException('Effect result grant unavailable');
        $grant=$this->requestEntry($grantRow,$basis);
        if($grant['effect_job_id']!==$id['effect_job_id'])throw new RuntimeException('Effect result grant mismatch');
        $job=$this->job($id['effect_job_id'],$d['owner_id']);$jobPayload=self::decode($job['payload_json']);
        if($job['status']!=='done'||($jobPayload['schema']??null)!=='felice.hub1.direct_effect.job.v1'||
           ($jobPayload['effect_request_audit_id']??null)!==$id['effect_request_audit_id']||
           ($jobPayload['execute_job_id']??null)!==$basis['execute_job_id']||
           !is_array($jobPayload['effect_result']??null)||self::hash($jobPayload['effect_result'])!==self::hash($out))
            throw new RuntimeException('Effect completed job mismatch');
        $days=self::periods($out,$basis);$seen=[];
        $labels=['impressions'=>'Показы','clicks'=>'Клики','spend'=>'Расходы','conversions'=>'Рекламные конверсии'];
        foreach($out['metrics'] as $metric){
            $code=$metric['code']??null;
            if(!in_array($code,['impressions','clicks','spend','conversions'],true)||isset($seen[$code])||
               !array_key_exists('delta',$metric)||$metric['delta']!==null||!is_string($metric['label']??null)||
               $metric['label']!==$labels[$code]||($metric['unit']??null)!==($code==='spend'?'RUB':'count'))
                throw new RuntimeException('Effect metric invalid');
            $seen[$code]=true;
            foreach(['before','after'] as $side){
                $m=$metric[$side]??null;
                if(!is_array($m)||!array_key_exists('value',$m)||!self::metricValue($code,$m['value'])||
                   !is_int($m['observed_days']??null)||$m['observed_days']<0||$m['observed_days']>7||($m['expected_days']??null)!==7||
                   !is_array($m['missing_dates']??null)||count($m['missing_dates'])>7||
                   (($m['observed_days']===0)!==($m['value']===null)))
                    throw new RuntimeException('Effect metric coverage invalid');
                if($m['value']!==null&&(!in_array($out['status'],['unverified','partial'],true)||
                   (in_array($code,['impressions','clicks'],true)?!is_int($m['value']):!is_string($m['value']))))
                    throw new RuntimeException('Effect metric precision invalid');
                if(in_array($out['status'],['unverified','partial'],true)&&
                   (count($m['missing_dates'])+$m['observed_days']!==7||count(array_unique($m['missing_dates'],SORT_REGULAR))!==count($m['missing_dates'])||
                    array_diff($m['missing_dates'],$days[$side]??[])))throw new RuntimeException('Effect missing dates invalid');
            }
        }
        if(($out['memory_eligible']??null)!==self::memoryEligible($out))throw new RuntimeException('Effect memory eligibility invalid');
        return$out;
    }
    private static function summary(array $basis,array $out):string{
        $p=$out['periods'];
        $names=['impressions'=>'показы','clicks'=>'клики','spend'=>'расходы, ₽','conversions'=>'рекламные конверсии'];$values=[];
        foreach($out['metrics'] as $metric)$values[]=$names[$metric['code']].' '.
            ($metric['before']['value']===null?'нет данных':(string)$metric['before']['value']).' / '.
            ($metric['after']['value']===null?'нет данных':(string)$metric['after']['value']);
        return'Кампания '.$basis['descriptor']['object_id'].': добавление минус-фразы «'.$basis['descriptor']['single_added_phrase'].'» подтверждено повторным чтением. '.
            'Сохранены наблюдения за '.$p['before']['from'].'–'.$p['before']['to'].' и '.$p['after']['from'].'–'.$p['after']['to'].'.'.
            ' Сохранённые показатели (до / после): '.implode('; ',$values).'.'.
            ' Полнота статистики не доказана. Часовой пояс взят из настроек аккаунта; соответствие датам отчёта не доказано.'.
            ' Конверсии не равны подтверждённым обращениям. Эффект изменения и причинная связь не установлены; повторное применение не разрешается этой записью.';
    }
    private static function experience(array $basis,array $out):array{
        $d=$basis['descriptor'];
        return['schema'=>'felice.hub1.direct_experience.v1','kind'=>'approved_observation',
            'scope'=>['owner_id'=>$d['owner_id'],'account_id'=>$d['account_id'],'account_external_id'=>$d['account_external_id'],'object_id'=>$d['object_id']],
            'execution'=>['execute_job_id'=>$basis['execute_job_id'],'execution_result_audit_id'=>$basis['execution_result_audit_id'],
                'operation_sha256'=>$basis['operation_sha256'],'added_phrase'=>$d['single_added_phrase']],
            'assessment'=>$out,'summary'=>self::summary($basis,$out),'causal_effect_established'=>false,
            'automatic_application_allowed'=>false,'behavioral_rule'=>false];
    }
    private function decision(?array $row,array $basis):?array{
        if(!$row)return null;$e=self::decode($row['payload_json']);$d=$basis['descriptor'];
        if($row['status']!=='recorded'||(int)$row['actor_user_id']!==$d['owner_id']||
           ($e['schema']??null)!=='felice.hub1.direct_experience.decision.v1'||!in_array($e['decision']??null,['approved','rejected','revoked'],true)||
           !is_int($e['revision']??null)||$e['revision']<1||!is_int($e['assessment_result_audit_id']??null)||
           !is_int($e['assessment_job_id']??null)||!is_array($e['experience']??null)||
           ($e['experience_hash']??null)!==self::hash($e['experience']))throw new RuntimeException('Experience decision invalid');
        foreach(['owner_id','account_id','account_external_id','object_id','case_id','job_id','proposal_id','payload_hash'] as $key)
            if(($e[$key]??null)!==$d[$key])throw new RuntimeException('Experience decision ownership mismatch');
        foreach(['execute_job_id','execution_request_audit_id','execution_result_audit_id','operation_sha256'] as $key)
            if(($e[$key]??null)!==$basis[$key])throw new RuntimeException('Experience decision execution mismatch');
        $assessment=$this->event($e['assessment_result_audit_id'],'hub1_direct_effect_result');
        if(!$assessment)throw new RuntimeException('Experience assessment unavailable');
        $out=$this->assessment($assessment,$basis);$identity=self::decode($assessment['payload_json']);
        if(!$out['memory_eligible']||($identity['effect_job_id']??null)!==$e['assessment_job_id']||$out['assessment_sha256']!==($e['assessment_sha256']??null)||
           self::hash(self::experience($basis,$out))!==$e['experience_hash'])throw new RuntimeException('Experience snapshot changed');
        $e['audit_id']=(int)$row['id'];return$e;
    }
    private function experienceView(array $basis,?array $out,?int $resultId):array{
        $e=$this->decision($this->latest('hub1_direct_experience_decision',self::experienceScope($basis)),$basis);
        $candidate=$out&&$out['memory_eligible']?self::experience($basis,$out):null;$hash=$candidate?self::hash($candidate):null;
        $approved=$e&&$e['decision']==='approved';$same=$e&&$hash!==null&&$e['experience_hash']===$hash&&$e['assessment_result_audit_id']===$resultId;
        return['revision'=>$e['revision']??0,'status'=>$e?($same||$approved||$hash===null?$e['decision']:'not_reviewed'):'not_reviewed',
            'decision_audit_id'=>$e['audit_id']??0,'candidate_hash'=>$hash,'approved_hash'=>$approved?$e['experience_hash']:null,
            'summary'=>$candidate['summary']??'','current_summary'=>$approved?$e['experience']['summary']:'','reviewed_at'=>$e['reviewed_at']??null,
            'is_current'=>(bool)$same,'can_approve'=>$candidate!==null&&(!$approved||!$same),
            'can_reject'=>$candidate!==null&&!$approved&&(!$same||$e['decision']!=='rejected'),'can_revoke'=>(bool)$approved,
            'message'=>$approved?($same?'Это наблюдение одобрено для памяти выбранного аккаунта.':'Ранее одобренное наблюдение сохранено. Новая оценка требует отдельного решения.'):
                ($candidate?'Можно сохранить это ограниченное наблюдение в памяти аккаунта. Оно не станет правилом действий.':'Пока недостаточно наблюдений для сохранения опыта.')];
    }
    public function current(array $case,array $project,array $approval,int $jobId):array{
        $v=['schema'=>self::VIEW_SCHEMA,'job_id'=>$jobId,'case_id'=>(int)$case['id'],'proposal_id'=>$project['proposal_id'],
            'payload_hash'=>$project['payload_hash'],'approval_revision'=>(int)$approval['revision'],
            'account_id'=>(int)($case['scope']['account_id']??0),'account_name'=>(string)($case['account_name']??$case['scope']['account_name']??$case['scope']['account_external_id']??''),
            'object_id'=>$project['object_id'],'execute_job_id'=>null,'execution_result_audit_id'=>null,'operation_sha256'=>null,
            'state'=>'not_ready','message'=>'Оценка доступна после подтверждённого применения изменения.','can_request'=>false,
            'effect_job_id'=>null,'last_request_audit_id'=>0,'assessment_result_audit_id'=>null,'assessment'=>null,
            'experience'=>['revision'=>0,'status'=>'not_reviewed','decision_audit_id'=>0,'candidate_hash'=>null,'approved_hash'=>null,
                'summary'=>'','current_summary'=>'','reviewed_at'=>null,'is_current'=>false,'can_approve'=>false,'can_reject'=>false,'can_revoke'=>false,'message'=>'']];
        $basis=null;
        try{
            $basis=(new FeliceHub1DirectExecutionJournal($this->db))->appliedBasis($case,$project,$approval,$jobId);
            if(!$basis)return$v;
            foreach(['execute_job_id','execution_result_audit_id','operation_sha256'] as $key)$v[$key]=$basis[$key];
            $v['state']='idle';$v['message']='Оцените сохранённые показатели за равные периоды до и после изменения.';$v['can_request']=true;
            $latest=$this->latest('hub1_direct_effect_request','hub1_effect:'.$basis['execute_job_id']);
            if($latest){
                $entry=$this->requestEntry($latest,$basis);$entry['audit_id']=(int)$latest['id'];
                $v['effect_job_id']=$entry['effect_job_id'];$v['last_request_audit_id']=$entry['audit_id'];
                $job=$this->job($entry['effect_job_id'],$basis['descriptor']['owner_id']);$payload=self::decode($job['payload_json']);
                if(($payload['schema']??null)!=='felice.hub1.direct_effect.job.v1'||($payload['effect_request_audit_id']??null)!==$entry['audit_id']||
                   ($payload['execute_job_id']??null)!==$basis['execute_job_id'])throw new RuntimeException('Effect job binding invalid');
                if(in_array($job['status'],['pending','running'],true)&&strtotime((string)($entry['expires_at']??''))>=time()){
                    $v['state']=$job['status'];$v['message']='Проверяем сохранённые показатели и сопоставимость периодов.';$v['can_request']=false;
                }else{
                    $row=$this->latest('hub1_direct_effect_result','hub1_effect_result:'.$entry['effect_job_id']);
                    if(!$row||$job['status']!=='done'){$v['state']='unavailable';$v['message']='Оценка не завершена. Можно запросить новую проверку сохранённых данных.';}
                    else{
                        $out=$this->assessment($row,$basis,$entry);$v['assessment']=$out;$v['assessment_result_audit_id']=(int)$row['id'];$v['state']=$out['status'];
                        $messages=['waiting_window'=>'Полный период после изменения ещё не завершился. Оценка эффекта пока недоступна.',
                            'unverified'=>'Показаны сохранённые наблюдения. Полнота загрузки не доказана; эффект и причинность не установлены.',
                            'partial'=>'В сохранённых данных есть пропуски. Полного сравнения и вывода об эффекте нет.',
                            'unavailable'=>'Данных или явно заданного часового пояса аккаунта недостаточно для оценки.',
                            'blocked'=>'Доступ или связь оценки с подтверждённым изменением не прошли проверку.'];
                        $v['message']=$messages[$v['state']];
                        if($v['state']==='waiting_window'&&is_string($out['available_after']??null)&&strtotime($out['available_after'])>time())$v['can_request']=false;
                    }
                }
            }
            $v['experience']=$this->experienceView($basis,$v['assessment'],$v['assessment_result_audit_id']);return$v;
        }catch(Throwable $e){
            $v['state']='unavailable';$v['can_request']=false;$v['assessment']=null;$v['assessment_result_audit_id']=null;
            foreach(['can_approve','can_reject','can_revoke'] as $key)$v['experience'][$key]=false;
            $v['experience']['status']='unavailable';$v['message']='Не удалось проверить сохранённую оценку или историю памяти. Обновите карточку.';
            // A broken newer assessment cannot hide a valid earlier approval
            // or prevent its explicit revocation. No new candidate is issued.
            if($basis!==null)try{
                $v['experience']=$this->experienceView($basis,null,null);
                $v['experience']['can_approve']=false;$v['experience']['can_reject']=false;
            }catch(Throwable $ignored){}
            return$v;
        }
    }
    private function audit(string $type,string $scope,int $uid,string $reason,array $payload):int{
        $id=$this->write("INSERT INTO hub_agent_action_log(action_type,domain,scope_key,actor_user_id,autonomy_level,status,reason_text,evidence_json,payload_json,result_json,executed_at) VALUES(?,'direct',?,?,0,'recorded',?,'{}',?,'{}',NULL)",[$type,$scope,$uid,$reason,self::json($payload)],'ssiss');
        if($id<1)throw new RuntimeException('Effect audit id unavailable');return$id;
    }
    public function request(int $uid,array $actor,int $jobId,int $caseId,string $pid,string $hash,int $revision,int $executeJobId,int $previous):array{
        self::actor($uid,$actor);if($executeJobId<1||$previous<0)throw new FeliceHub1ProposalError('Неверные данные оценки.',400);
        if(!$this->db->begin_transaction())throw new RuntimeException('Effect transaction unavailable');
        try{
            $this->lockCase($uid,$caseId);
            [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal($this->db))->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
            $basis=(new FeliceHub1DirectExecutionJournal($this->db))->appliedBasis($case,$project,$approval,$jobId);
            if(!$basis||$basis['execute_job_id']!==$executeJobId)throw new FeliceHub1ProposalError('Применение этого изменения не подтверждено.',409);
            $view=$this->current($case,$project,$approval,$jobId);
            if($previous!==$view['last_request_audit_id']||in_array($view['state'],['pending','running'],true)){
                if(!$this->db->commit())throw new RuntimeException('Effect duplicate commit failed');return$view;
            }
            if(!$view['can_request'])throw new FeliceHub1ProposalError('Оценка сейчас недоступна. Обновите статус.',409);
            $payload=['schema'=>'felice.hub1.direct_effect.job.v1','effect_request_audit_id'=>0,'execute_job_id'=>$executeJobId];
            $id=$this->write("INSERT INTO hub_agent_jobs(job_type,status,payload_json,created_by,created_at) VALUES(?,'pending',?,?,NOW())",['hub1_direct_effect',self::json($payload),$uid],'ssi');
            if($id<1)throw new RuntimeException('Effect job id unavailable');$now=time();
            $entry=['schema'=>'felice.hub1.direct_effect.request.v1','effect_job_id'=>$id,'execute_job_id'=>$executeJobId,
                'execution_request_audit_id'=>$basis['execution_request_audit_id'],'execution_result_audit_id'=>$basis['execution_result_audit_id'],
                'operation_sha256'=>$basis['operation_sha256'],'actor_context'=>$actor,'explicit_saved_read_consent'=>true,'window_days'=>7,
                'requested_at'=>gmdate('Y-m-d\TH:i:s\Z',$now),'expires_at'=>gmdate('Y-m-d\TH:i:s\Z',$now+900)];
            $audit=$this->audit('hub1_direct_effect_request','hub1_effect:'.$executeJobId,$uid,'Запрошена оценка сохранённых показателей без внешних запросов.',$entry);
            $payload['effect_request_audit_id']=$audit;
            $this->write("UPDATE hub_agent_jobs SET payload_json=? WHERE id=? AND created_by=? AND job_type='hub1_direct_effect' AND status='pending'",[self::json($payload),$id,$uid],'sii');
            if(!$this->db->commit())throw new RuntimeException('Effect request commit failed');return$this->current($case,$project,$approval,$jobId);
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw$e;}
    }
    public function decide(int $uid,array $actor,int $jobId,int $caseId,string $pid,string $hash,int $revision,int $experienceRevision,string $decision,string $experienceHash):array{
        self::actor($uid,$actor);
        if($experienceRevision<0||!in_array($decision,['approved','rejected','revoked'],true)||!preg_match('/^[a-f0-9]{64}$/D',$experienceHash))
            throw new FeliceHub1ProposalError('Неверное решение об опыте.',400);
        if(!$this->db->begin_transaction())throw new RuntimeException('Experience transaction unavailable');
        try{
            $this->lockCase($uid,$caseId);
            [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal($this->db))->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
            $basis=(new FeliceHub1DirectExecutionJournal($this->db))->appliedBasis($case,$project,$approval,$jobId);
            if(!$basis)throw new FeliceHub1ProposalError('История подтверждённого изменения недоступна.',409);
            $previous=$this->decision($this->latest('hub1_direct_experience_decision',self::experienceScope($basis)),$basis);
            if($previous&&$previous['revision']===$experienceRevision+1&&$previous['decision']===$decision&&$previous['experience_hash']===$experienceHash){
                if(!$this->db->commit())throw new RuntimeException('Experience duplicate commit failed');return$this->current($case,$project,$approval,$jobId);
            }
            if(($previous['revision']??0)!==$experienceRevision)throw new FeliceHub1ProposalError('Решение о памяти уже изменилось. Обновите статус.',409);
            $view=$this->current($case,$project,$approval,$jobId);$permission=['approved'=>'can_approve','rejected'=>'can_reject','revoked'=>'can_revoke'][$decision];
            $expected=$decision==='revoked'?$view['experience']['approved_hash']:$view['experience']['candidate_hash'];
            if(!$view['experience'][$permission]||$experienceHash!==$expected)throw new FeliceHub1ProposalError('Показанная версия опыта устарела или недоступна.',409);
            if($decision==='revoked')$entry=$previous;
            else{
                $out=$view['assessment'];$snapshot=self::experience($basis,$out);$d=$basis['descriptor'];
                $entry=['schema'=>'felice.hub1.direct_experience.decision.v1','owner_id'=>$uid,'account_id'=>$d['account_id'],
                    'account_external_id'=>$d['account_external_id'],'object_id'=>$d['object_id'],'case_id'=>$caseId,'job_id'=>$jobId,
                    'proposal_id'=>$pid,'payload_hash'=>$hash,'execute_job_id'=>$basis['execute_job_id'],
                    'execution_request_audit_id'=>$basis['execution_request_audit_id'],'execution_result_audit_id'=>$basis['execution_result_audit_id'],
                    'operation_sha256'=>$basis['operation_sha256'],'assessment_job_id'=>$view['effect_job_id'],
                    'assessment_result_audit_id'=>$view['assessment_result_audit_id'],'assessment_sha256'=>$out['assessment_sha256'],
                    'experience_hash'=>self::hash($snapshot),'experience'=>$snapshot];
            }
            unset($entry['audit_id']);$entry['revision']=$experienceRevision+1;$entry['decision']=$decision;$entry['reviewed_at']=gmdate('Y-m-d\TH:i:s\Z');
            $this->audit('hub1_direct_experience_decision',self::experienceScope($basis),$uid,'Сохранено решение руководителя об ограниченном наблюдении.',$entry);
            if(!$this->db->commit())throw new RuntimeException('Experience decision commit failed');return$this->current($case,$project,$approval,$jobId);
        }catch(Throwable $e){try{$this->db->rollback();}catch(Throwable $ignored){}throw$e;}
    }
}
