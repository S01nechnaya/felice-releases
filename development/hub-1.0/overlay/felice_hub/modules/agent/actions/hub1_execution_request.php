<?php
/** FELICE HUB 1.0 D2 — save inert exact execution intent. No live API/writer. */
require_once dirname(__DIR__,3).'/classes/hub_v100/execution_intent.php';
try {
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||($_POST['agent_action']??'')!=='hub1_execution_request')
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();
    $access->require('layer_agent','Нет доступа к FELICE Agent.');
    $actor=$access->permissionSnapshot();$uid=(int)($app_user['id']??0);
    if(!in_array($actor['is_admin']??null,[true,1,'1'],true)||$uid<1||
       (int)($actor['user_id']??0)!==$uid||!$access->can('agent_manual_request'))
        throw new FeliceHub1ProposalError('Нет права формировать заявку на исполнение.',403);
    if(!isset($_SESSION)||!is_array($_SESSION))throw new FeliceHub1ProposalError('Нет сессии CRM.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)||
       !hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите карточку.',403);
    $job=$_POST['job_id']??null;$case=$_POST['case_id']??null;$rev=$_POST['hub1_execution_approval_revision']??null;
    if(!is_string($job)||!preg_match('/^[1-9][0-9]{0,15}$/D',$job)||
       !is_string($case)||!preg_match('/^[1-9][0-9]{0,15}$/D',$case)||
       !is_string($rev)||!preg_match('/^[1-9][0-9]{0,6}$/D',$rev))
        throw new FeliceHub1ProposalError('Некорректный ID или версия проекта.',400);
    $jobId=(int)$job;$caseId=(int)$case;
    $proposalId=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    $intentHash=$_POST['hub1_intent_hash']??null;
    if(!is_string($proposalId)||!preg_match('/^h(?:p|s)1_[a-f0-9]{20}$/D',$proposalId)||
       !is_string($hash)||!preg_match('/^[a-f0-9]{64}$/D',$hash)||
       !is_string($intentHash)||!preg_match('/^[a-f0-9]{64}$/D',$intentHash))
        throw new FeliceHub1ProposalError('Неверные данные точного действия.',400);
    // Ownership and case permissions always come from CRM. POST cannot define scope.
    $history=new FeliceHub09661QuestionHistory();$jobs=$history->byIds($uid,[$jobId]);
    if(!is_array($jobs)||count($jobs)!==1||(int)($jobs[0]['id']??0)!==$jobId||
       ($jobs[0]['status']??'')!=='done')
        throw new FeliceHub1ProposalError('Исходный вопрос недоступен.',404);
    $manager=new FeliceHubManagementV0979($uid,$actor);
    $ownCase=$manager->forJobs($jobs)[$jobId]??null;
    if(!is_array($ownCase)||(int)($ownCase['id']??0)!==$caseId||empty($ownCase['can_manage']))
        throw new FeliceHub1ProposalError('Проект недоступен для этого пользователя.',403);
    $project=felice_hub1_case_projects($ownCase)[$proposalId]??null;
    if(!is_array($project))throw new FeliceHub1ProposalError('Проект не найден.',404);
    $journal=new FeliceHub1ExecutionIntent();
    $result=$journal->request($uid,$ownCase,$jobId,$project,$hash,$intentHash,(int)$rev);
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');
        header('Cache-Control: no-store, private');header('X-Content-Type-Options: nosniff');
    }
    $_SESSION['felice_agent086_csrf']=bin2hex(random_bytes(24));
    echo json_encode(['schema'=>'felice.hub1.execution.intent_response.v1','ok'=>true,
       'proposal_id'=>$proposalId,'intent_hash'=>$intentHash,'status'=>$result['status'],
       'audit_id'=>$result['audit_id']??null,'idempotent'=>$result['idempotent']??false,
       'external_writes_performed'=>false,'execution_enabled'=>false,
       'live_preflight_performed'=>false,'execution_authorization_issued'=>false,
       'csrf'=>$_SESSION['felice_agent086_csrf']],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){
        http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');
    }
    echo json_encode(['schema'=>'felice.hub1.execution.intent_response.v1','ok'=>false,
        'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE|JSON_INVALID_UTF8_SUBSTITUTE);
}catch(Throwable $e){
    if(!headers_sent()){
        http_response_code(503);header('Content-Type: application/json; charset=UTF-8');
        header('Cache-Control: no-store, private');
    }
    error_log('FELICE HUB1 execution intent failed: '.get_class($e));
    echo '{"schema":"felice.hub1.execution.intent_response.v1","ok":false,"error":"Не удалось сохранить заявку. Проверьте карточку перед повтором."}';
}
exit;