<?php
/** FELICE HUB 1.0 separate project review; never a legacy case decision. */
require_once dirname(__DIR__,3).'/classes/hub_v100/proposal_review.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/provider_preflight.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/provider_read.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_execution.php';
try {
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST'||($_POST['agent_action']??'')!=='hub1_proposal_decision')
        throw new FeliceHub1ProposalError('Недопустимый запрос.',400);
    $access=new FeliceHubAccessV086();
    $access->require('layer_agent','Нет доступа к FELICE Agent.');
    $actor=$access->permissionSnapshot();
    $admin=in_array($actor['is_admin']??null,[true,1,'1'],true);
    $uid=(int)($app_user['id']??0);
    if(!$admin||$uid<1||(int)($actor['user_id']??0)!==$uid||!$access->can('agent_manual_request'))
        throw new FeliceHub1ProposalError('Нет права согласовывать проекты.',403);
    if(!isset($_SESSION)||!is_array($_SESSION))throw new FeliceHub1ProposalError('Нет сессии CRM.',403);
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)
       ||!hash_equals($csrf,$_POST['felice_agent086_csrf']))
        throw new FeliceHub1ProposalError('Сеанс формы истёк. Обновите страницу.',403);
    $rawJob=$_POST['job_id']??null;$rawCase=$_POST['case_id']??null;$rawRevision=$_POST['hub1_revision']??null;
    if(!is_string($rawJob)||!preg_match('/^[1-9][0-9]{0,15}$/D',$rawJob)
       ||!is_string($rawCase)||!preg_match('/^[1-9][0-9]{0,15}$/D',$rawCase)
       ||!is_string($rawRevision)||!preg_match('/^(0|[1-9][0-9]{0,6})$/D',$rawRevision))
        throw new FeliceHub1ProposalError('Неверные ID вопроса, карточки или версия решения.',400);
    $jobId=(int)$rawJob;$caseId=(int)$rawCase;
    $proposalId=$_POST['hub1_proposal_id']??null;$hash=$_POST['hub1_payload_hash']??null;
    $decision=$_POST['hub1_decision']??null;$comment=$_POST['hub1_comment']??'';
    if(!is_string($proposalId)||!is_string($hash)||!is_string($decision)||!is_string($comment))
        throw new FeliceHub1ProposalError('Некорректная форма проекта.',400);
    $history=new FeliceHub09661QuestionHistory();
    $jobs=$history->byIds($uid,[$jobId]);
    if(!is_array($jobs)||count($jobs)!==1||(int)($jobs[0]['id']??0)!==$jobId||
       ($jobs[0]['status']??'')!=='done')throw new FeliceHub1ProposalError('Исходный вопрос недоступен.',404);
    $origin=$_POST['hub1_origin']??'case';
    if($origin==='cross_job'){
        $case=felice_hub1_cross_case($jobs[0],$actor);
    }elseif($origin==='case'){
        $manager=new FeliceHubManagementV0979($uid,$actor);
        $cases=$manager->forJobs($jobs);$case=$cases[$jobId]??null;
    }else throw new FeliceHub1ProposalError('Неверный источник проекта.',400);
    if(!is_array($case)||(int)($case['id']??0)!==$caseId||empty($case['can_manage']))
        throw new FeliceHub1ProposalError('Проект недоступен в вашей карточке.',403);
    $projects=felice_hub1_case_projects($case);
    $project=$projects[$proposalId]??null;
    if(!is_array($project))throw new FeliceHub1ProposalError('Проект с таким ID не найден.',404);
    $journal=new FeliceHub1ProposalJournal();
    $saved=$journal->decide($uid,$case,$jobId,$project,$hash,(int)$rawRevision,$decision,$comment);
    // Prepare the narrow read contract directly from the durable decision. This
    // does not queue or perform live IO and never widens the original read policy.
    $readCheck=null;
    if($origin==='case'&&$saved['status']==='approved_for_preparation'&&$project['source']==='yandex_direct'){
        $read=FeliceHub1ProviderPreflight::approvedProjectRequest($case,$project,$saved,$jobId);
        $readCheck=['state'=>$read['state'],'reason'=>$read['reason'],'live_read_performed'=>false];
    }
    $readView=null;$executionView=null;
    if($origin==='case'&&$project['source']==='yandex_direct'){
        try{$readView=(new FeliceHub1ProviderReadJournal())->current($case,$project,$saved,$jobId);}
        catch(Throwable $ignored){/* The decision is durable even if its read view is unavailable. */}
        try{$executionView=(new FeliceHub1DirectExecutionJournal())->current($case,$project,$saved,$jobId);}
        catch(Throwable $ignored){/* Historical execution is never inferred from a proposal decision. */}
    }
    if(!headers_sent()){
        header('Content-Type: application/json; charset=UTF-8');
        header('Cache-Control: no-store, private');header('X-Content-Type-Options: nosniff');
    }
    // Rotate CSRF only after the durable write. Clients refresh every form token.
    $_SESSION['felice_agent086_csrf']=bin2hex(random_bytes(24));
    echo json_encode(['schema'=>'felice.hub1.proposal.review_response.v1','ok'=>true,
        'proposal_id'=>$proposalId,'revision'=>$saved['revision'],'status'=>$saved['status'],
        'provider_read_check'=>$readCheck,
        'provider_read'=>$readView,
        'provider_execution'=>$executionView,
        'external_writes_performed'=>false,'execution_status'=>'not_started',
        'csrf'=>$_SESSION['felice_agent086_csrf']],JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
}catch(FeliceHub1ProposalError $e){
    if(!headers_sent()){http_response_code(in_array($e->getCode(),[400,403,404,409],true)?$e->getCode():409);
        header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    echo json_encode(['schema'=>'felice.hub1.proposal.review_response.v1','ok'=>false,'error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 proposal review failed: '.get_class($e));
    echo '{"schema":"felice.hub1.proposal.review_response.v1","ok":false,"error":"Не удалось сохранить решение. Проверьте карточку перед повтором."}';
}
exit;
