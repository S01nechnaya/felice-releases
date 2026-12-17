<?php
/** FELICE HUB 1.0: same-origin read-only continuation. Authenticated by CRM. */
require_once __DIR__.'/hub1_stock_page_lib.php';
try {
    if(($_SERVER['REQUEST_METHOD']??'')!=='POST' || ($_POST['agent_action']??'')!=='hub1_history_page')throw new DomainException('Недопустимый запрос.');
    $access=new FeliceHubAccessV086();
    $access->require('layer_agent','Нет доступа к FELICE Agent.');
    if(!$access->can('layer_sales') || !$access->can('agent_manual_request'))throw new DomainException('Нет права просматривать складскую историю.');
    $uid=(int)($app_user['id']??0);
    if($uid<=0 || !isset($_SESSION) || !is_array($_SESSION))throw new DomainException('Недоступна сессия CRM.');
    $csrf=$_SESSION['felice_agent086_csrf']??null;
    if(!is_string($csrf)||$csrf===''||!is_string($_POST['felice_agent086_csrf']??null)
       || !hash_equals($csrf,$_POST['felice_agent086_csrf']))throw new DomainException('Сеанс формы истёк. Обновите страницу.');
    $rawJob=$_POST['job_id']??null;
    $rawCursor=$_POST['hub1_after_id']??null;
    if(!is_string($rawJob)||!preg_match('/^[1-9][0-9]{0,15}$/D',$rawJob)
       || !is_string($rawCursor)||!preg_match('/^[1-9][0-9]{0,18}$/D',$rawCursor))throw new DomainException('Некорректная страница истории.');
    $job=(int)$rawJob;$after=(int)$rawCursor;
    if($after<=0 || $job<=0)throw new DomainException('Некорректная страница истории.');
    $proof=$_POST['hub1_proof']??null;
    if(!is_string($proof))throw new DomainException('Подпись страницы отсутствует.');
    // Existing question history authorizes by logged-in USER, not by arbitrary job id.
    $history=new FeliceHub09661QuestionHistory();
    $questions=$history->byIds($uid,[$job]);
    if(!is_array($questions)||count($questions)!==1||(int)($questions[0]['id']??0)!==$job)
        throw new DomainException('История вопроса недоступна.');
    $management=new FeliceHubManagementV0979($uid,$access->permissionSnapshot());
    $cases=$management->forJobs($questions);
    $case=$cases[$job]??null;
    if(!is_array($case))throw new DomainException('Не найдено исходное управленческое поручение.');
    $secret=$_SESSION['felice_hub1_stock_paging_key']??null;
    if(!is_string($secret)||!preg_match('/^[a-f0-9]{64}$/D',$secret))throw new DomainException('Сессия просмотра истории завершилась. Обновите страницу.');
    $scope=felice_hub1_history_scope($case,$uid,$job,$after,$proof,$secret);
    if(!function_exists('db_query')||!function_exists('db_fetch_array'))
        throw new RuntimeException('Источник CRM недоступен.');
    $query=static function(string $sql):array {
        if(!preg_match('/^SELECT\s/i',$sql)||strpos($sql,';')!==false)
            throw new RuntimeException('Неверный запрос складского источника.');
        $cursor=db_query($sql);$rows=[];
        while(($r=db_fetch_array($cursor))!==false && $r!==null){
            $rows[]=$r;
            if(count($rows)>600)throw new RuntimeException('Превышен лимит выдачи.');
        }
        return $rows;
    };
    $result=felice_hub1_stock_source($scope,$after,$query,50);
    $result['job_id']=$job;
    if($result['has_more']&&is_int($result['next_after_id'])){
        $result['next_proof']=felice_hub1_history_signature($uid,$job,$scope['scope_hash'],$result['next_after_id'],$secret);
    }else{$result['next_proof']=null;}
    if(!headers_sent()){header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');header('X-Content-Type-Options: nosniff');}
    echo json_encode($result,JSON_THROW_ON_ERROR|JSON_UNESCAPED_UNICODE|JSON_INVALID_UTF8_SUBSTITUTE);
}catch(DomainException $e){
    if(!headers_sent()){http_response_code(403);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    echo json_encode(['schema'=>'felice.hub1.stock_history_error.v1','error'=>$e->getMessage()],JSON_UNESCAPED_UNICODE);
}catch(Throwable $e){
    if(!headers_sent()){http_response_code(503);header('Content-Type: application/json; charset=UTF-8');header('Cache-Control: no-store, private');}
    error_log('FELICE HUB1 stock page read failed: '.get_class($e));
    echo '{"schema":"felice.hub1.stock_history_error.v1","error":"Не удалось получить следующую порцию движений CRM."}';
}
exit;