<?php
declare(strict_types=1);
/** CLI-only integration harness. Real staged question history, renderer,
 * proposal POST and MariaDB journal; only the CRM session/actor is replaced.
 * The caller gives a disposable copy of the native code/DB configuration.
 */
if(PHP_SAPI!=='cli'||$argc!==3)exit(2);
$root=$argv[1];$mode=$argv[2];
if(!str_contains($root,'hub1-cross-review-')||!extension_loaded('mysqli'))exit(2);
$input=json_decode(stream_get_contents(STDIN),true,64,JSON_THROW_ON_ERROR);
$app_user=['id'=>(int)$input['uid']];
$GLOBALS['hub1FixtureActor']=['user_id'=>$app_user['id'],'is_admin'=>$input['admin']===true,
    'permissions'=>['layer_agent'=>true,'agent_manual_request'=>true]];
final class FeliceHubAccessV086 {
    public function can(string $code):bool {return in_array($code,['layer_agent','agent_manual_request'],true);}
    public function require(string $code,string $message=''):void{if(!$this->can($code))throw new RuntimeException($message);}
    public function permissionSnapshot():array{return $GLOBALS['hub1FixtureActor'];}
}
function url_for(string $route,string $query=''):string{return '/index.php?module='.rawurlencode($route).($query!==''?'&'.$query:'');}
$_SESSION=['felice_agent086_csrf'=>$input['csrf']];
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
foreach($felice_agent_questions as $q)$renderQuestion($q,true);
