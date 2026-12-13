<?php
declare(strict_types=1);
/** Isolated integration harness. Real staged question history, renderer,
 * proposal POST and MariaDB journal; only the CRM session/actor is replaced.
 * CLI tests retain explicit actor/CSRF inputs. The loopback-only browser
 * fixture uses PHP's native multipart parsing and a real disposable session.
 */
$browser=PHP_SAPI==='cli-server';
if($browser){
    if(getenv('HUB1_BROWSER_FIXTURE')!=='1'||($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1'){
        http_response_code(403);exit;
    }
    $root=(string)getenv('HUB1_BROWSER_FIXTURE_ROOT');
    $path=parse_url($_SERVER['REQUEST_URI']??'',PHP_URL_PATH);
    if(!in_array($path,['/','/index.php'],true)){http_response_code(404);exit;}
    $method=$_SERVER['REQUEST_METHOD']??'';
    if(!in_array($method,['GET','POST'],true)){http_response_code(405);exit;}
    $mode=$method==='POST'?'decision':'render';
    session_start();
    if(!isset($_SESSION['felice_agent086_csrf']))$_SESSION['felice_agent086_csrf']=bin2hex(random_bytes(24));
    $input=['uid'=>1,'admin'=>true,'job_id'=>(int)getenv('HUB1_BROWSER_FIXTURE_JOB'),
            'csrf'=>$_SESSION['felice_agent086_csrf'],'post'=>$_POST];
}else{
    if(PHP_SAPI!=='cli'||$argc!==3)exit(2);
    $root=$argv[1];$mode=$argv[2];
    $input=json_decode(stream_get_contents(STDIN),true,64,JSON_THROW_ON_ERROR);
}
if(!str_contains($root,'hub1-cross-review-')||!extension_loaded('mysqli'))exit(2);
$app_user=['id'=>(int)$input['uid']];
$GLOBALS['hub1FixtureActor']=['user_id'=>$app_user['id'],'is_admin'=>$input['admin']===true,
    'permissions'=>['layer_agent'=>true,'agent_manual_request'=>true]];
final class FeliceHubAccessV086 {
    public function can(string $code):bool {return in_array($code,['layer_agent','agent_manual_request'],true);}
    public function require(string $code,string $message=''):void{if(!$this->can($code))throw new RuntimeException($message);}
    public function permissionSnapshot():array{return $GLOBALS['hub1FixtureActor'];}
}
function url_for(string $route,string $query=''):string{return '/index.php?module='.rawurlencode($route).($query!==''?'&'.$query:'');}
if(!$browser)$_SESSION=['felice_agent086_csrf'=>$input['csrf']];
$access=new FeliceHubAccessV086();
require_once $root.'/classes/hub_v09661/question_history.php';
require_once $root.'/classes/hub_v0979/management.php';
if($mode==='decision'){
    $_SERVER['REQUEST_METHOD']='POST';
    $_POST=$input['post'];
    require $root.'/modules/agent/actions/hub1_proposal_decision.php';
    exit(3);
}
if(!in_array($mode,['render','render_native'],true))exit(2);
$history=new FeliceHub09661QuestionHistory();
$felice_agent_questions=$history->byIds($app_user['id'],[(int)$input['job_id']]);
$felice_agent_management_cases=$mode==='render_native'?(new FeliceHubManagementV0979($app_user['id'],$GLOBALS['hub1FixtureActor']))->forJobs($felice_agent_questions):[];
require $root.'/modules/agent/views/question_renderer.php';
if($browser){
    header('Content-Type: text/html; charset=UTF-8');
    header('Cache-Control: no-store');
    echo '<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Изолированная карточка HUB</title></head><body>';
}
foreach($felice_agent_questions as $q)$renderQuestion($q,true);
if($browser){
    // Same staged event delegate included by the native Agent index.
    require $root.'/modules/agent/views/hub1_proposal_actions.php';
    echo '</body></html>';
}
