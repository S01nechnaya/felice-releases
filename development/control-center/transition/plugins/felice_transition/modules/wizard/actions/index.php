<?php
declare(strict_types=1);
// Rukovoditel routes this through index.php before the wizard is registered.
$fctAllowed = static function () use (&$app_user,&$two_step_verification_info): bool {
    if (!defined('DIR_FS_CATALOG') || realpath(DIR_FS_CATALOG)!==dirname(__DIR__,5)
        || !defined('AVAILABLE_PLUGINS') || !is_string(AVAILABLE_PLUGINS)
        || !in_array('felice_hub',explode(',',AVAILABLE_PLUGINS),true)
        || !function_exists('url_for') || !is_array($app_user) || !in_array($app_user['group_id'] ?? null,[0,'0'],true)
        || !isset($_SESSION) || !is_array($_SESSION)) return false;
    $uid=$app_user['id'] ?? null;
    $sessionId=$_SESSION['app_logged_users_id'] ?? null;
    if ((!is_string($uid) && !is_int($uid)) || !preg_match('~\A[1-9][0-9]*\z~D',(string)$uid)
        || (!is_string($sessionId) && !is_int($sessionId)) || (string)$uid!==(string)$sessionId) return false;
    if (defined('CFG_ENABLE_GUEST_LOGIN') && CFG_ENABLE_GUEST_LOGIN==1 && defined('CFG_GUEST_LOGIN_USER')
        && (string)$uid===(string)CFG_GUEST_LOGIN_USER) return false;
    if (defined('CFG_2STEP_VERIFICATION_ENABLED') && CFG_2STEP_VERIFICATION_ENABLED==1) {
        $two=$_SESSION['two_step_verification_info'] ?? $two_step_verification_info ?? null;
        if (!is_array($two) || !in_array($two['is_checked'] ?? null,[1,'1',true],true)) return false;
    }
    return true;
};
$fctRoute='felice_transition/wizard/index';
if (!$fctAllowed() || ($_GET['module'] ?? null)!==$fctRoute || !empty($app_module_action)
    || isset($_GET['action']) || isset($_POST['action'])) {
    http_response_code(403);
    exit('Нет доступа к мастеру перехода.');
}
$fctVerb=$_SERVER['REQUEST_METHOD'] ?? '';
if (!in_array($fctVerb,['GET','POST'],true)) {
    header('Allow: GET, POST'); http_response_code(405); exit;
}
header('Cache-Control: no-store');
header('Referrer-Policy: same-origin');
header('X-Frame-Options: SAMEORIGIN');
require_once dirname(__DIR__,3).'/classes/engine.php';
$fctEngine = new FctTransition();
$fctState = &$_SESSION['felice_transition_v1'];
if (!is_array($fctState) || ($fctState['uid'] ?? null)!==(string)$app_user['id']) {
    $fctState=['uid'=>(string)$app_user['id']];
}
if ($fctVerb==='POST') {
    $fctForm=$fctState['form'] ?? [];
    $fctOp=$_POST['operation'] ?? null;
    if (!is_string($_POST['csrf'] ?? null) || !isset($fctForm['csrf'],$fctForm['ticket'])
        || !hash_equals($fctForm['csrf'],$_POST['csrf']) || !is_string($_POST['ticket'] ?? null)
        || !hash_equals($fctForm['ticket'],$_POST['ticket']) || $fctForm['expiry']<time()
        || !in_array($fctOp,['apply','restore'],true) || $fctOp!==$fctForm['operation']
        || ($fctOp==='restore' && ($_POST['confirm'] ?? null)!=='yes')) {
        http_response_code(403); exit('Подтверждение недействительно. Откройте мастер заново.');
    }
    unset($fctState['form']);
    ignore_user_abort(true);
    try {
        $fctEngine->execute($fctOp,$fctForm['seal'],$fctForm['retry']);
        $fctState['flash']=['ok'=>true,'message'=>$fctOp==='apply'
            ? 'Подключены два плагина. Файлы и настройки проверены.' : 'Проверены файлы из резервной копии.'];
        // Do not carry pre-transition update forms into the new control path.
        unset($_SESSION['felice_control_standalone'],$_SESSION['felice_control_csrf'],
            $_SESSION['felice_hub_update_csrf'],$_SESSION['felice_control_candidates'],$_SESSION['felice_control_candidate']);
    } catch (Throwable $fctFailure) {
        $fctState['flash']=['ok'=>false,'message'=>FctTransition::explain($fctFailure)];
    }
    header('Location: index.php?module='.$fctRoute,true,303);
    exit;
}
$fctRetry=($_GET['retry'] ?? '')==='1';
$fctPage=$fctEngine->preview($fctRetry);
$fctPage['csrf']=bin2hex(random_bytes(32));
$fctPage['ticket']=bin2hex(random_bytes(24));
$fctPage['url']=url_for($fctRoute,'',true);
$fctPage['open']=url_for('felice_control/control_center/index','',true);
$fctPage['flash']=$fctState['flash'] ?? null;
unset($fctState['flash'],$fctState['form']);
if (in_array($fctPage['status'],['ready','applied','interrupted'],true)) {
    $fctState['form']=['csrf'=>$fctPage['csrf'],'ticket'=>$fctPage['ticket'],'expiry'=>time()+900,
        'operation'=>$fctPage['status']==='ready' ? 'apply' : 'restore',
        'seal'=>$fctPage['seal'],'retry'=>$fctRetry];
}
unset($fctPage['seal']);
