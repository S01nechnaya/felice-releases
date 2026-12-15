<?php
/** Migration regression: old calculator URLs now lead to the independent installer. */
error_reporting(E_ALL);
set_error_handler(function($s,$m,$f,$l) { if(error_reporting() & $s) throw new ErrorException($m,0,$s,$f,$l);return false; });
$root=dirname(__DIR__);
define('DIR_SYSTEM',$root.'/upload/system/');
define('DIR_APPLICATION',$root.'/upload/admin/');
class Controller { protected $registry;public function __construct($r) { $this->registry=$r; }public function __get($k) { return $this->registry->get($k); } }
class MigrationRegistry { public $data=array();public function get($k) { if(!isset($this->data[$k])) throw new RuntimeException('Unexpected dependency '.$k);return $this->data[$k]; } }
class MigrationUser {
    public $installer=true;
    public function hasPermission($permission,$route) { return $permission==='access' && $route==='marketplace/installer' && $this->installer; }
}
class MigrationUrl { public function link($r,$a='',$s=false) { return 'https://felice.test/backoffice/index.php?route='.$r.'&amp;'.$a; } }
class MigrationResponse {
    public $location='';public $output='';public $headers=array();
    public function redirect($u) { $this->location=$u; }
    public function setOutput($o) { $this->output=$o; }
    public function addHeader($h) { $this->headers[]=$h; }
}
function migrationAssert($v,$m) { if(!$v) throw new RuntimeException($m); }
require $root.'/upload/admin/controller/extension/module/felice_countertop.php';
function migrationSetup() {
    $r=new MigrationRegistry();
    $r->data['request']=(object)array('get'=>array('user_token'=>'session-token'),'post'=>array('expected_version'=>'0.2.5','backup_id'=>'old-backup'),'server'=>array('REQUEST_METHOD'=>'POST'));
    $r->data['session']=(object)array('data'=>array('user_token'=>'session-token','felice_hpl_update_feedback'=>true,
        'felice_hpl_success'=>'Установлена версия 0.2.5.','felice_hpl_update'=>array('version'=>'0.2.5')));
    $r->data['user']=new MigrationUser();$r->data['url']=new MigrationUrl();$r->data['response']=new MigrationResponse();
    return array(new ControllerExtensionModuleFeliceCountertop($r),$r);
}
foreach(array('index','checkUpdate','installUpdate','rollbackUpdate') as $action) {
    list($controller,$r)=migrationSetup();$controller->$action();
    migrationAssert(strpos($r->data['response']->location,'marketplace/installer')!==false,'Missing native redirect '.$action);
    migrationAssert(strpos($r->data['response']->location,'#felice-site-updates')!==false,'Missing central anchor');
    migrationAssert($r->data['session']->data['felice_site_flash']['success']==='Установлена версия 0.2.5.','Update result lost');
    migrationAssert(!isset($r->data['session']->data['felice_hpl_update_feedback']),'Migration redirect would repeat');
    // No load, DB, filesystem updater or module access dependencies were supplied.
    echo 'PASS legacy '.$action." moves to installer without HPL access or mutation dependencies\n";
}
foreach(array('expired','denied') as $case) {
    list($controller,$r)=migrationSetup();
    if($case==='expired') $r->data['request']->get['user_token']='wrong';
    else $r->data['user']->installer=false;
    $controller->installUpdate();
    migrationAssert($r->data['response']->location==='','Unauthorised redirect');
    migrationAssert(in_array('HTTP/1.1 403 Forbidden',$r->data['response']->headers,true),'Missing 403');
    migrationAssert($r->data['response']->output!=='','Missing explanatory error');
    echo 'PASS '.$case." session cannot use migration routes\n";
}
