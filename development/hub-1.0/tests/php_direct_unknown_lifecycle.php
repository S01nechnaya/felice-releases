<?php
declare(strict_types=1);
/** Disposable loopback browser shell for the real staged project card and endpoints. */
if(PHP_SAPI!=='cli-server'||getenv('HUB1_BROWSER_FIXTURE')!=='1'||($_SERVER['REMOTE_ADDR']??'')!=='127.0.0.1'){http_response_code(403);exit;}
$root=(string)getenv('HUB1_BROWSER_FIXTURE_ROOT');
if(!str_contains($root,'hub1-cross-review-')||!extension_loaded('mysqli')){http_response_code(403);exit;}
if(parse_url($_SERVER['REQUEST_URI']??'',PHP_URL_PATH)!=='/'){http_response_code(404);exit;}
session_start();
if(!isset($_SESSION['felice_agent086_csrf']))$_SESSION['felice_agent086_csrf']=bin2hex(random_bytes(24));
$csrf=$_SESSION['felice_agent086_csrf'];
$app_user=['id'=>3];
final class FeliceHubAccessV086 {
    public function can(string $code):bool{return in_array($code,['layer_agent','agent_manual_request','layer_direct','marketing_manage_direct'],true);}
    public function require(string $code,string $message=''):void{if(!$this->can($code))throw new RuntimeException($message);}
    public function permissionSnapshot():array{return ['user_id'=>3,'is_admin'=>true,'group_id'=>0,'permissions'=>[
        'layer_agent'=>true,'agent_manual_request'=>true,'layer_direct'=>true,'marketing_manage_direct'=>true]];}
}
function url_for(string $route,string $query=''):string{return '/';}
require_once $root.'/classes/hub_v09661/question_history.php';
require_once $root.'/classes/hub_v0979/management.php';
if(($_SERVER['REQUEST_METHOD']??'')==='POST'){
    $action=$_POST['agent_action']??'';
    $file=match($action){
        'hub1_proposal_decision'=>'hub1_proposal_decision',
        'hub1_provider_read_request','hub1_provider_read_status'=>'hub1_provider_read',
        'hub1_direct_execute_confirm','hub1_direct_execute_status','hub1_direct_execute_reconcile','hub1_direct_execute_review'=>'hub1_direct_execution',
        'hub1_direct_effect_request','hub1_direct_effect_status','hub1_direct_experience_decide'=>'hub1_direct_effect',
        default=>null};
    if($file===null){http_response_code(400);exit;}
    require $root.'/modules/agent/actions/'.$file.'.php';exit;
}
if(($_SERVER['REQUEST_METHOD']??'')!=='GET'){http_response_code(405);exit;}
$jobId=(int)($_GET['job']??0);
if(!in_array($jobId,[910001,910002,910003],true)){http_response_code(404);exit;}
$history=new FeliceHub09661QuestionHistory();
$questions=$history->byIds(3,[$jobId]);
$access=new FeliceHubAccessV086();
$mc=(new FeliceHubManagementV0979(3,$access->permissionSnapshot()))->forJobs($questions)[$jobId]??null;
if(!$mc){http_response_code(404);exit;}
if(!function_exists('felice080_e')){function felice080_e($s):string{return htmlspecialchars((string)$s,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');}}
$tabUrl=static fn($tab)=>'/';
header('Content-Type: text/html; charset=UTF-8');header('Cache-Control: no-store');
echo '<!doctype html><html lang="ru"><meta charset="utf-8"><body>';
require $root.'/modules/agent/views/hub1_project_cards.php';
foreach(['hub1_proposal_actions','hub1_provider_read_actions','hub1_direct_execution_actions','hub1_direct_effect_actions'] as $view)require $root.'/modules/agent/views/'.$view.'.php';
echo '</body></html>';
