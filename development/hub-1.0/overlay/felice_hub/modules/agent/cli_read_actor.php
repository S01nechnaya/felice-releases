<?php
declare(strict_types=1);

/** Current CRM administrator check for one separately authorized read job. */
if(PHP_SAPI!=='cli'){http_response_code(404);exit;}
ini_set('display_errors','0');ini_set('log_errors','0');ini_set('html_errors','0');

/** Native mysqli values are integers or canonical decimal strings, never bools. */
function felice_hub1_read_actor_is_active_admin(int $uid,$row):bool {
    if($uid<1||!is_array($row))return false;
    $id=$row['id']??null;
    $same=(is_int($id)&&$id===$uid)||(is_string($id)&&$id===(string)$uid);
    return $same&&in_array($row['active']??null,[1,'1'],true)
        &&in_array($row['group_id']??null,[0,'0'],true);
}

$result=['schema'=>'felice.hub1.read_actor.v1','user_id'=>0,'allowed'=>false,'reason'=>'invalid_arguments'];
$exitCode=2;$level=ob_get_level();
// Even unexpected output from installed configuration/runtime is discarded.
ob_start(static function(string $output):string{return '';},8192);
try {
    if(count($argv)!==3||$argv[1]!=='--user-id'||
       !is_string($argv[2])||preg_match('/^[1-9][0-9]{0,15}$/D',$argv[2])!==1)
        throw new InvalidArgumentException('invalid_arguments');
    $uid=(int)$argv[2];
    if($uid<1||(string)$uid!==$argv[2])throw new InvalidArgumentException('invalid_arguments');
    $result['user_id']=$uid;$result['reason']='crm_unavailable';
    // Reuse the installed CRM connector. No copied credentials, guessed database,
    // HTTP callback, sales import, schema probes or writes are involved.
    require_once dirname(__DIR__).'/sales/cli_runtime.php';
    FeliceHubSalesCliRuntime::connectCrm(dirname(__DIR__,4));
    $rows=FeliceHubSalesCliRuntime::query(
        'SELECT id,field_5 active,field_6 group_id FROM app_entity_1 WHERE id='.$uid.' LIMIT 1');
    $row=FeliceHubSalesCliRuntime::fetch($rows);
    $result['allowed']=felice_hub1_read_actor_is_active_admin($uid,$row);
    $result['reason']=$result['allowed']?'current_admin_confirmed':'actor_not_active_admin';
    $exitCode=$result['allowed']?0:2;
} catch(InvalidArgumentException $e) {
    $result['reason']='invalid_arguments';
} catch(Throwable $e) {
    // No original exception, user data, path, SQL or credential is published.
    $result['reason']='crm_unavailable';
} finally {
    if(class_exists('FeliceHubSalesCliRuntime',false)){
        try{FeliceHubSalesCliRuntime::close();}catch(Throwable $ignored){}
    }
    while(ob_get_level()>$level)ob_end_clean();
}
echo json_encode($result,JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR).PHP_EOL;
exit($exitCode);
