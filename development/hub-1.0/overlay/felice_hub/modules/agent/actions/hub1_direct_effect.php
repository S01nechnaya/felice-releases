<?php
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_effect.php';
try{
    $action=$_POST['agent_action']??null;
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||!in_array($action,[
        'hub1_direct_effect_request','hub1_direct_effect_status','hub1_direct_experience_decide'],true))
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();$actor=$access->permissionSnapshot();$uid=(int)($app_user['id']??0);
    if($uid<1||($actor['user_id']??null)!==$uid||($actor['is_admin']??null)!==true||($actor['group_id']??null)!==0||
       !$access->can('layer_agent')||!$access->can('agent_manual_request')||!$access->can('layer_direct'))
        throw new FeliceHub1ProposalError('Нет права анализировать этот аккаунт или изменять его память.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)||!hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите карточку.',403);
    $number=static function(string $key,bool $zero=false):int{
        $raw=$_POST[$key]??null;
        if(!is_string($raw)||!preg_match($zero?'/^(0|[1-9][0-9]{0,15})$/D':'/^[1-9][0-9]{0,15}$/D',$raw))
            throw new FeliceHub1ProposalError('Неверные данные оценки.',400);return(int)$raw;
    };
    $jobId=$number('job_id');$caseId=$number('case_id');$revision=$number('hub1_revision',true);
    $pid=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    if(!is_string($pid)||!is_string($hash))throw new FeliceHub1ProposalError('Неверное предложение.',400);
    $journal=new FeliceHub1DirectEffectJournal();
    if($action==='hub1_direct_effect_request'){
        if(($_POST['hub1_saved_read_consent']??null)!=='1')throw new FeliceHub1ProposalError('Требуется команда на оценку сохранённых данных.',400);
        $view=$journal->request($uid,$actor,$jobId,$caseId,$pid,$hash,$revision,$number('execute_job_id'),$number('hub1_last_effect_request_audit_id',true));
    }elseif($action==='hub1_direct_experience_decide'){
        $decision=$_POST['hub1_experience_decision']??null;$experienceHash=$_POST['hub1_experience_hash']??null;
        if(!is_string($decision)||!is_string($experienceHash))throw new FeliceHub1ProposalError('Неверное решение об опыте.',400);
        $view=$journal->decide($uid,$actor,$jobId,$caseId,$pid,$hash,$revision,$number('hub1_experience_revision',true),$decision,$experienceHash);
    }else{
        [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal())->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
        $view=$journal->current($case,$project,$approval,$jobId);
    }
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');header('X-Content-Type-Options: nosniff');
    }
    echo json_encode(['schema'=>'felice.hub1.direct_effect.response.v1','ok'=>true,'provider_effect'=>$view,'csrf'=>$csrf],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    echo json_encode(['schema'=>'felice.hub1.direct_effect.response.v1','ok'=>false,'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 effect state failed: '.get_class($e));
    echo '{"schema":"felice.hub1.direct_effect.response.v1","ok":false,"error":"Сохранение не подтверждено. Обновите статус перед повторным решением."}';
}
exit;
