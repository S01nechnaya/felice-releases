<?php
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_execution.php';
try{
    $action=$_POST['agent_action']??null;
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||!in_array($action,[
        'hub1_direct_execute_confirm','hub1_direct_execute_status','hub1_direct_execute_reconcile','hub1_direct_execute_review'],true))
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();$actor=$access->permissionSnapshot();$uid=(int)($app_user['id']??0);
    if($uid<1||($actor['user_id']??null)!==$uid||($actor['is_admin']??null)!==true||
       !$access->can('layer_agent')||!$access->can('agent_manual_request')||!$access->can('layer_direct')||!$access->can('marketing_manage_direct'))
        throw new FeliceHub1ProposalError('Нет права применять или проверять это изменение.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)||!hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите карточку.',403);
    $number=static function(string $key,bool $zero=false):int{
        $raw=$_POST[$key]??null;
        if(!is_string($raw)||!preg_match($zero?'/^(0|[1-9][0-9]{0,15})$/D':'/^[1-9][0-9]{0,15}$/D',$raw))
            throw new FeliceHub1ProposalError('Неверные данные подтверждения.',400);
        return(int)$raw;
    };
    $jobId=$number('job_id');$caseId=$number('case_id');$revision=$number('hub1_revision',true);
    $pid=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    if(!is_string($pid)||!is_string($hash))throw new FeliceHub1ProposalError('Неверное предложение.',400);
    $journal=new FeliceHub1DirectExecutionJournal();
    if($action==='hub1_direct_execute_confirm'){
        $confirmation=$_POST['hub1_confirmation_hash']??null;
        if(($_POST['hub1_execution_consent']??null)!=='1'||!is_string($confirmation))
            throw new FeliceHub1ProposalError('Требуется подтверждение точного изменения.',400);
        $view=$journal->confirm($uid,$actor,$jobId,$caseId,$pid,$hash,$revision,$confirmation,$number('hub1_last_execution_request_audit_id',true));
    }elseif($action==='hub1_direct_execute_reconcile'){
        if(($_POST['hub1_read_consent']??null)!=='1')throw new FeliceHub1ProposalError('Требуется команда на сверку результата.',400);
        $view=$journal->reconcile($uid,$actor,$jobId,$caseId,$pid,$hash,$revision,$number('execute_job_id'),$number('hub1_last_reconcile_request_audit_id',true));
    }elseif($action==='hub1_direct_execute_review'){
        $receiptHash=$_POST['hub1_unknown_review_result_hash']??null;
        if(($_POST['hub1_unknown_review_consent']??null)!=='1'||!is_string($receiptHash))
            throw new FeliceHub1ProposalError('Требуется явное решение по проверенной неопределённой попытке.',400);
        $view=$journal->reviewUnknown($uid,$actor,$jobId,$caseId,$pid,$hash,$revision,$number('execute_job_id'),
            $number('hub1_unknown_review_result_id'),$receiptHash);
    }else{
        [$case,$project,$approval]=(new FeliceHub1ProviderReadJournal())->context($uid,$actor,$jobId,$caseId,$pid,$hash,$revision);
        $view=$journal->current($case,$project,$approval,$jobId);
    }
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');header('X-Content-Type-Options: nosniff');
    }
    // No rotation: a lost confirmation response is recovered via saved status.
    echo json_encode(['schema'=>'felice.hub1.direct_execute.response.v1','ok'=>true,'provider_execution'=>$view,'csrf'=>$csrf],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    echo json_encode(['schema'=>'felice.hub1.direct_execute.response.v1','ok'=>false,'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 execution state failed: '.get_class($e));
    echo '{"schema":"felice.hub1.direct_execute.response.v1","ok":false,"error":"Сохранение не подтверждено. Обновите статус перед повторным действием."}';
}
exit;
