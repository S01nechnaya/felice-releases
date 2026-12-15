<?php
/** Real ZIP -> real updater -> admin rollback event cleanup, isolated from source. */
error_reporting(E_ALL);
set_error_handler(function($severity,$message,$file,$line) {
    if(error_reporting() & $severity) throw new ErrorException($message,0,$severity,$file,$line);
    return false;
});
$root=dirname(__DIR__);
$base=sys_get_temp_dir().'/felice-hpl-rollback-events-'.bin2hex(random_bytes(6));
function rollbackWrite($path,$contents) { if(!is_dir(dirname($path))) mkdir(dirname($path),0700,true);file_put_contents($path,$contents); }
function rollbackRemove($path) {
    if(is_file($path)||is_link($path)) { unlink($path);return; }
    if(!is_dir($path)) return;
    foreach(scandir($path) as $entry) if($entry!=='.'&&$entry!=='..') rollbackRemove($path.'/'.$entry);
    rmdir($path);
}
function rollbackAssert($condition,$message) { if(!$condition) throw new RuntimeException($message); }
define('DIR_APPLICATION',$base.'/admin/');
define('DIR_CATALOG',$base.'/catalog/');
define('DIR_SYSTEM',$base.'/system/');
define('DIR_STORAGE',$base.'/storage/');
define('VERSION','3.0.3.8-ce.1.1');
foreach(array(DIR_APPLICATION,DIR_CATALOG,DIR_SYSTEM,DIR_STORAGE) as $dir) mkdir($dir,0700,true);
try {
    // Load the current runtime from an isolated site; the source tree is never updated.
    foreach(array('config.php','catalog.php','updater.php') as $file) rollbackWrite(DIR_SYSTEM.'library/felice_countertop/'.$file,file_get_contents($root.'/upload/system/library/felice_countertop/'.$file));
    require_once DIR_SYSTEM.'library/felice_countertop/updater.php';
    rollbackAssert(class_exists('ZipArchive'),'ZipArchive is required for the rollback integration gate');
    $configPath=DIR_SYSTEM.'library/felice_countertop/config.php';
    $newConfig=file_get_contents($configPath);
    $oldConfig=preg_replace("/const VERSION = '[0-9.]+';/","const VERSION = '0.2.0';",$newConfig,1);
    rollbackWrite($configPath,$oldConfig);
    $adminPath=DIR_APPLICATION.'controller/extension/module/felice_countertop.php';
    $oldAdmin="<?php // Isolated old controller without category hooks.\n";
    rollbackWrite($adminPath,$oldAdmin);
    $payload=array(
        'system/library/felice_countertop/config.php'=>$newConfig,
        'system/library/felice_countertop/placement.php'=>file_get_contents($root.'/upload/system/library/felice_countertop/placement.php'),
        'system/library/felice_countertop/admin_entry.php'=>file_get_contents($root.'/upload/system/library/felice_countertop/admin_entry.php'),
        'admin/controller/extension/module/felice_countertop.php'=>file_get_contents($root.'/upload/admin/controller/extension/module/felice_countertop.php')
    );
    $manifest=array('schema'=>FeliceCountertopUpdater::PACKAGE_SCHEMA,'module'=>'felice_countertop','version'=>FeliceCountertopConfig::VERSION,'files'=>array());
    foreach($payload as $path=>$bytes) $manifest['files'][]=array('path'=>$path,'sha256'=>hash('sha256',$bytes));
    $archive=$base.'/update.zip';$zip=new ZipArchive();
    rollbackAssert($zip->open($archive,ZipArchive::CREATE|ZipArchive::OVERWRITE)===true,'Cannot build isolated archive');
    foreach($payload as $path=>$bytes) $zip->addFromString('upload/'.$path,$bytes);
    $zip->addFromString('felice-countertop-package.json',json_encode($manifest));$zip->close();
    $feed=array('schema'=>FeliceCountertopUpdater::FEED_SCHEMA,'module'=>'felice_countertop','version'=>FeliceCountertopConfig::VERSION,
        'package_url'=>'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/FELICE_COUNTERTOP_v'.str_replace('.','_',FeliceCountertopConfig::VERSION).'.ocmod.zip',
        'sha256'=>hash_file('sha256',$archive),'min_opencart'=>'3.0.0.0','max_opencart_exclusive'=>'4.0.0.0','min_php'=>'7.3.0');
    $updater=new FeliceCountertopUpdater(array('admin'=>DIR_APPLICATION,'catalog'=>DIR_CATALOG,'system'=>DIR_SYSTEM),DIR_STORAGE,'0.2.0',VERSION,PHP_VERSION);
    $record=$updater->installArchive($archive,$feed);
    rollbackAssert($record['state']==='installed'&&$record['from']==='0.2.0','Real updater did not create the expected legacy backup');

    class HplRollbackRegistry { public $data=array();public function get($key) { return isset($this->data[$key])?$this->data[$key]:null; } }
    class Controller { protected $registry;public function __construct($registry) { $this->registry=$registry; }public function __get($key) { return $this->registry->get($key); } }
    class HplRollbackLoad { public function model($name) {} }
    class HplRollbackUser { public function hasPermission($permission,$route) { return true; } }
    class HplRollbackUrl { public function link($route,$args='',$secure=false) { return 'https://felice.test/admin/index.php?route='.$route.'&'.$args; } }
    class HplRollbackResponse { public $location='';public function redirect($url) { $this->location=$url; } }
    class HplRollbackEvents {
        public $events=array();public $deleted=array();
        public function deleteEventByCode($code) { $this->deleted[]=$code;unset($this->events[$code]); }
    }
    require_once $adminPath;
    require_once DIR_SYSTEM.'library/felice_countertop/placement.php';
    $r=new HplRollbackRegistry();
    $r->data['request']=(object)array('get'=>array('user_token'=>'test-token'),'post'=>array('backup_id'=>'wrong-id'),'server'=>array('REQUEST_METHOD'=>'POST'));
    $r->data['session']=(object)array('data'=>array('user_token'=>'test-token'));
    $r->data['load']=new HplRollbackLoad();$r->data['user']=new HplRollbackUser();$r->data['url']=new HplRollbackUrl();$r->data['response']=new HplRollbackResponse();
    $events=new HplRollbackEvents();$r->data['model_setting_event']=$events;
    foreach(FeliceCountertopPlacement::events() as $event) $events->events[$event['code']]=$event;
    $moduleCodes=array_column(FeliceCountertopPlacement::events(),'code');
    rollbackAssert(count($moduleCodes)===3&&in_array('felice_hpl_installer_entry',$moduleCodes,true),'Rollback setup must include both category events and the admin entry event');
    $events->events['other_extension']=array('code'=>'other_extension');
    $beforeEvents=$events->events;
    $settings=array('module_felice_countertop_hpl'=>array('rates'=>array('rough'=>477)),'module_felice_countertop_category_id'=>87,'module_felice_countertop_data'=>array('legacy'=>'keep'));
    $r->data['model_setting_setting']=(object)array('saved'=>$settings);
    $controller=new ControllerExtensionModuleFeliceCountertop($r);
    $controller->rollbackUpdate();
    rollbackAssert($events->events===$beforeEvents&&$events->deleted===array(),'Failed rollback deleted active category or admin events');
    rollbackAssert(!empty($r->data['session']->data['felice_hpl_error']),'Wrong backup ID was not reported');
    rollbackAssert($r->data['model_setting_setting']->saved===$settings,'Failed rollback changed saved settings');
    echo "PASS failed admin rollback keeps all three active hooks and settings\n";

    // A changed file must block rollback before any event removal.
    $r->data['request']->post['backup_id']=$record['id'];
    $newAdmin=file_get_contents($adminPath);file_put_contents($adminPath,$newAdmin."\n// Independent later edit.\n");
    unset($r->data['session']->data['felice_hpl_error']);$controller->rollbackUpdate();
    rollbackAssert(!empty($r->data['session']->data['felice_hpl_error']),'Modified module file did not block rollback');
    rollbackAssert($events->events===$beforeEvents&&$events->deleted===array(),'Rejected file rollback removed category or admin hooks');
    rollbackAssert($r->data['model_setting_setting']->saved===$settings,'Conflicting file rollback changed saved settings');
    echo "PASS conflicting file edit prevents rollback and retains all three hooks and settings\n";

    file_put_contents($adminPath,$newAdmin);unset($r->data['session']->data['felice_hpl_error']);
    $controller->rollbackUpdate();
    rollbackAssert(empty($r->data['session']->data['felice_hpl_error']),'Successful legacy rollback returned an error');
    rollbackAssert(file_get_contents($adminPath)===$oldAdmin&&file_get_contents($configPath)===$oldConfig,'Legacy module files were not restored');
    rollbackAssert(!is_file(DIR_SYSTEM.'library/felice_countertop/placement.php'),'New placement helper was not removed on rollback');
    rollbackAssert(!is_file(DIR_SYSTEM.'library/felice_countertop/admin_entry.php'),'New admin entry helper was not removed on rollback');
    rollbackAssert($events->events===array('other_extension'=>$beforeEvents['other_extension']),'Legacy rollback did not remove exactly module-owned hooks or changed an unrelated event');
    rollbackAssert($events->deleted===$moduleCodes,'Legacy rollback did not delete exactly all three event codes');
    rollbackAssert($r->data['model_setting_setting']->saved===$settings,'Rollback changed saved tariffs or category settings');
    rollbackAssert(!is_file(DIR_STORAGE.'felice_countertop_updates/busy.json'),'Successful rollback left calculator unavailable');
    rollbackAssert($updater->status()['state']==='rolled_back','Rollback journal not completed');
    echo "PASS real ZIP/admin rollback to 0.2.0 restores files, removes all three hooks and preserves tariffs/settings/unrelated events\n";

    // Both releases already support category hooks, but have no admin entry handler.
    // Reuse the same isolated site and real archive; loaded PHP classes stay current
    // while each backup records the previous release's exact files and version.
    foreach(array('0.2.1','0.2.2') as $fromVersion) {
        $categoryConfig=preg_replace("/const VERSION = '[0-9.]+';/","const VERSION = '".$fromVersion."';",$newConfig,1);
        $categoryAdmin="<?php // Isolated ".$fromVersion." controller with category hooks and no admin entry hook.\n";
        $categoryPlacement="<?php // Existing category placement helper for ".$fromVersion.".\n";
        rollbackWrite($configPath,$categoryConfig);
        rollbackWrite($adminPath,$categoryAdmin);
        rollbackWrite(DIR_SYSTEM.'library/felice_countertop/placement.php',$categoryPlacement);
        rollbackAssert(!is_file(DIR_SYSTEM.'library/felice_countertop/admin_entry.php'),'Previous rollback left the new admin helper behind');
        $updater=new FeliceCountertopUpdater(array('admin'=>DIR_APPLICATION,'catalog'=>DIR_CATALOG,'system'=>DIR_SYSTEM),DIR_STORAGE,$fromVersion,VERSION,PHP_VERSION);
        $record=$updater->installArchive($archive,$feed);
        rollbackAssert($record['state']==='installed'&&$record['from']===$fromVersion,'Real updater did not create the expected '.$fromVersion.' backup');
        $events->events=$beforeEvents;$events->deleted=array();
        $r->data['request']->post['backup_id']=$record['id'];
        unset($r->data['session']->data['felice_hpl_error']);
        $controller->rollbackUpdate();
        rollbackAssert(empty($r->data['session']->data['felice_hpl_error']),'Rollback to '.$fromVersion.' returned an error');
        $expectedEvents=$beforeEvents;unset($expectedEvents['felice_hpl_installer_entry']);
        rollbackAssert($events->events===$expectedEvents,'Rollback to '.$fromVersion.' changed category hooks or unrelated events');
        rollbackAssert($events->deleted===array('felice_hpl_installer_entry'),'Rollback to '.$fromVersion.' did not delete only the admin event');
        rollbackAssert(file_get_contents($adminPath)===$categoryAdmin&&file_get_contents($configPath)===$categoryConfig,'Rollback to '.$fromVersion.' did not restore the previous module files');
        rollbackAssert(file_get_contents(DIR_SYSTEM.'library/felice_countertop/placement.php')===$categoryPlacement,'Rollback to '.$fromVersion.' did not restore its category helper');
        rollbackAssert(!is_file(DIR_SYSTEM.'library/felice_countertop/admin_entry.php'),'Rollback to '.$fromVersion.' left the new admin helper behind');
        rollbackAssert($r->data['model_setting_setting']->saved===$settings,'Rollback to '.$fromVersion.' changed tariffs or saved settings');
        rollbackAssert(!is_file(DIR_STORAGE.'felice_countertop_updates/busy.json'),'Rollback to '.$fromVersion.' left the calculator unavailable');
        rollbackAssert($updater->status()['state']==='rolled_back','Rollback to '.$fromVersion.' did not complete its journal');
        echo 'PASS real ZIP/admin rollback to '.$fromVersion.": only admin hook removed; category hooks, tariffs/settings and unrelated events preserved\n";
    }
} finally { rollbackRemove($base); }
