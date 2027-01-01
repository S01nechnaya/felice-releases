<?php
/** One explicit live read or a local-only status lookup. No provider writes. */
require_once dirname(__DIR__,3).'/classes/hub_v100/provider_read.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_execution.php';
try{
    $action=$_POST['agent_action']??null;
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||!in_array($action,['hub1_provider_read_request','hub1_provider_read_status'],true))
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();$actor=$access->permissionSnapshot();$uid=(int)($app_user['id']??0);
    if($uid<1||($actor['user_id']??null)!==$uid||!in_array($actor['is_admin']??null,[true,1,'1'],true)||
       !$access->can('layer_agent')||!$access->can('agent_manual_request')||!$access->can('layer_direct'))
        throw new FeliceHub1ProposalError('Нет права проверять данные этого предложения.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)||
       !hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите карточку.',403);
    $number=static function(string $key,bool $zero=false):int{
        $raw=$_POST[$key]??null;
        if(!is_string($raw)||!preg_match($zero?'/^(0|[1-9][0-9]{0,15})$/D':'/^[1-9][0-9]{0,15}$/D',$raw))
            throw new FeliceHub1ProposalError('Неверные данные проверки.',400);
        return(int)$raw;
    };
    $jobId=$number('job_id');$caseId=$number('case_id');$revision=$number('hub1_revision',true);
    $proposalId=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    if(!is_string($proposalId)||!is_string($hash))throw new FeliceHub1ProposalError('Неверное предложение.',400);
    $journal=new FeliceHub1ProviderReadJournal();
    if($action==='hub1_provider_read_request'){
        if(($_POST['hub1_read_consent']??null)!=='1')
            throw new FeliceHub1ProposalError('Требуется команда на получение текущих данных кампании.',400);
        $view=$journal->request($uid,$actor,$jobId,$caseId,$proposalId,$hash,$revision,$number('hub1_last_request_audit_id',true));
    }else{
        [$case,$project,$approval]=$journal->context($uid,$actor,$jobId,$caseId,$proposalId,$hash,$revision);
        $view=$journal->current($case,$project,$approval,$jobId);
    }
    $executionView=null;
    try{
        [$case,$project,$approval]=$journal->context($uid,$actor,$jobId,$caseId,$proposalId,$hash,$revision);
        $executionView=(new FeliceHub1DirectExecutionJournal())->current($case,$project,$approval,$jobId);
    }catch(Throwable $ignored){/* Read queue result remains valid if projection is unavailable. */}
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');
        header('X-Content-Type-Options: nosniff');
    }
    // Keep this token valid so a lost queue response can be recovered by a
    // local status lookup; status never repeats the provider request.
    echo json_encode(['schema'=>'felice.hub1.provider_read.response.v1','ok'=>true,
        'provider_read'=>$view,'provider_execution'=>$executionView,'csrf'=>$csrf],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){
        http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');
    }
    echo json_encode(['schema'=>'felice.hub1.provider_read.response.v1','ok'=>false,'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 provider read failed: '.get_class($e));
    echo '{"schema":"felice.hub1.provider_read.response.v1","ok":false,"error":"Не удалось проверить состояние. Обновите карточку перед повтором."}';
}
exit;
