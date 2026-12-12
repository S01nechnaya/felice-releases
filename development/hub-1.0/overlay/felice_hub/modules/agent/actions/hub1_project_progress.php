<?php
/** FELICE HUB 1.0 — separate progress of one already approved preparation; no executor. */
require_once dirname(__DIR__,3).'/classes/hub_v100/project_progress.php';
try {
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||($_POST['agent_action']??'')!=='hub1_project_progress')
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();
    $access->require('layer_agent','Нет доступа к FELICE Agent.');
    $actor=$access->permissionSnapshot();$uid=(int)($app_user['id']??0);
    if(!in_array($actor['is_admin']??null,[true,1,'1'],true)||$uid<1||
       (int)($actor['user_id']??0)!==$uid||!$access->can('agent_manual_request'))
        throw new FeliceHub1ProposalError('Нет права отмечать подготовку.',403);
    if(!isset($_SESSION)||!is_array($_SESSION))throw new FeliceHub1ProposalError('Нет сессии CRM.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)||
       !hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите страницу.',403);
    $jobRaw=$_POST['job_id']??null;$caseRaw=$_POST['case_id']??null;$revRaw=$_POST['hub1_approval_revision']??null;
    if(!is_string($jobRaw)||!preg_match('/^[1-9][0-9]{0,15}$/D',$jobRaw)||
       !is_string($caseRaw)||!preg_match('/^[1-9][0-9]{0,15}$/D',$caseRaw)||
       !is_string($revRaw)||!preg_match('/^[1-9][0-9]{0,6}$/D',$revRaw))
        throw new FeliceHub1ProposalError('Некорректная версия исходного проекта.',400);
    $jobId=(int)$jobRaw;$caseId=(int)$caseRaw;
    $pid=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    $operation=$_POST['hub1_progress_action']??null;$summary=$_POST['hub1_preparation_summary']??'';
    if(!is_string($pid)||!is_string($hash)||!is_string($operation)||!is_string($summary)||
       !in_array($operation,['prepared','observe'],true))
        throw new FeliceHub1ProposalError('Некорректная операция.',400);
    $history=new FeliceHub09661QuestionHistory();$jobs=$history->byIds($uid,[$jobId]);
    if(!is_array($jobs)||count($jobs)!==1||(int)($jobs[0]['id']??0)!==$jobId||
       ($jobs[0]['status']??'')!=='done')throw new FeliceHub1ProposalError('Исходный вопрос недоступен.',404);
    $manager=new FeliceHubManagementV0979($uid,$actor);
    $case=$manager->forJobs($jobs)[$jobId]??null;
    if(!is_array($case)||(int)($case['id']??0)!==$caseId||empty($case['can_manage']))
        throw new FeliceHub1ProposalError('У вас нет доступа к проекту.',403);
    $project=felice_hub1_case_projects($case)[$pid]??null;
    if(!is_array($project))throw new FeliceHub1ProposalError('Проект не найден.',404);
    $progress=new FeliceHub1ProgressJournal();
    if($operation==='prepared')$out=$progress->reportPrepared($uid,$case,$jobId,$project,$hash,(int)$revRaw,$summary);
    else $out=$progress->observe($uid,$case,$jobId,$project,$hash,(int)$revRaw);
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');
        header('X-Content-Type-Options: nosniff');
    }
    $_SESSION['felice_agent086_csrf']=bin2hex(random_bytes(24));
    echo json_encode(['schema'=>'felice.hub1.project.progress_response.v1','ok'=>true,
        'proposal_id'=>$pid,'operation'=>$operation,'status'=>$out['status'],
        'audit_id'=>$out['audit_id']??null,'idempotent'=>$out['idempotent']??false,
        'external_writes_performed'=>false,'effect_measured'=>false,
        'csrf'=>$_SESSION['felice_agent086_csrf']],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    echo json_encode(['schema'=>'felice.hub1.project.progress_response.v1','ok'=>false,'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE|JSON_INVALID_UTF8_SUBSTITUTE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 progress failed: '.get_class($e));
    echo '{"schema":"felice.hub1.project.progress_response.v1","ok":false,"error":"Не удалось сохранить результат. Проверьте карточку перед повтором."}';
}
exit;