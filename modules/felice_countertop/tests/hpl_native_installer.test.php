<?php
/** Run the unchanged OpenCart 3.0.3.8 native move() against the actual release ZIP. */
error_reporting(E_ALL);
set_error_handler(function($severity,$message,$file,$line) {
    if (error_reporting() & $severity) throw new ErrorException($message,0,$severity,$file,$line);
    return false;
});
function nativeAssert($ok,$message) { if (!$ok) throw new RuntimeException($message); }
function nativeBlobSha($file) {
    $bytes=file_get_contents($file);
    return sha1('blob '.strlen($bytes)."\0".$bytes);
}
$fixture=__DIR__.'/fixtures/opencart3/';
nativeAssert(nativeBlobSha($fixture.'install.php')==='d397ea5d1411e497aa971ad547da3b9920f0ecd0','Upstream OpenCart installer fixture changed');
nativeAssert(nativeBlobSha($fixture.'license.txt')==='3e946e616c65d0d05a3b8549029583d8b8faa71a','Upstream OpenCart license is missing or changed');
nativeAssert(class_exists('ZipArchive'),'Native installer regression requires ext-zip');

class HplNativeRegistry {
    public $data=array();
    public function get($key) { return isset($this->data[$key])?$this->data[$key]:null; }
}
class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry=$registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class HplNativeLoad {
    public $models=array();
    public function language($route) { nativeAssert($route==='marketplace/install','Unexpected native language route'); }
    public function model($route) {
        nativeAssert($route==='setting/extension','Unexpected native model route');
        $this->models[]=$route;
    }
}
class HplNativeUser {
    public function hasPermission($action,$route) {
        nativeAssert($action==='modify' && $route==='marketplace/install','Unexpected native permission request');
        return true;
    }
}
class HplNativeLanguage {
    public function get($key) {
        $messages=array('error_allowed'=>'FORBIDDEN_PATH: %s','error_directory'=>'MISSING_STAGING_DIRECTORY',
            'error_permission'=>'NO_PERMISSION','text_xml'=>'Installing XML');
        nativeAssert(isset($messages[$key]),'Unexpected native translation key: '.$key);
        return $messages[$key];
    }
}
class HplNativeResponse {
    public $headers=array();public $output='';
    public function addHeader($header) { $this->headers[]=$header; }
    public function setOutput($output) { $this->output=$output; }
}
class HplNativeUrl {
    public function link($route,$args,$secure) {
        nativeAssert($route==='marketplace/install/xml' && $secure===true,'Unexpected native next step');
        return 'https://installer.invalid/index.php?route='.$route.'&amp;'.str_replace('&','&amp;',$args);
    }
}
class HplNativeExtension {
    public $paths=array();
    public function addExtensionPath($id,$path) {
        nativeAssert($id===17,'Native installer lost its extension installation ID');
        $this->paths[]=$path;
    }
}
require_once $fixture.'install.php';

function nativeMove($token) {
    $r=new HplNativeRegistry();
    $r->data=array('load'=>new HplNativeLoad(),'user'=>new HplNativeUser(),
        'language'=>new HplNativeLanguage(),'response'=>new HplNativeResponse(),
        'url'=>new HplNativeUrl(),'model_setting_extension'=>new HplNativeExtension(),
        'request'=>(object)array('get'=>array('extension_install_id'=>17)),
        'session'=>(object)array('data'=>array('install'=>$token,'user_token'=>'test-token')));
    $controller=new ControllerMarketplaceInstall($r);
    $controller->move();
    $json=json_decode($r->data['response']->output,true);
    nativeAssert(is_array($json),'Native installer did not return JSON');
    nativeAssert(in_array('Content-Type: application/json',$r->data['response']->headers,true),'Native JSON content type is missing');
    return array($json,$r);
}
function nativeStage($archive,$token) {
    $zip=new ZipArchive();
    nativeAssert($zip->open($archive)===true,'Cannot open release ZIP');
    try {
        // Extraction safety only. Directory acceptance is decided by upstream move().
        for($i=0;$i<$zip->numFiles;$i++) {
            $name=$zip->getNameIndex($i);
            nativeAssert(is_string($name) && $name!=='' && $name[0]!=='/' && strpos($name,'\\')===false
                && !preg_match('~(^|/)\.\.?(/|$)|^[A-Za-z]:~',$name),'Unsafe test ZIP entry');
        }
        $directory=DIR_UPLOAD.'tmp-'.$token.'/';
        nativeAssert(mkdir($directory,0700,true),'Cannot create native staging directory');
        nativeAssert($zip->extractTo($directory),'Cannot extract release ZIP');
        return $directory;
    } finally { $zip->close(); }
}
function nativeSnapshot($directory) {
    $snapshot=array();
    $iterator=new RecursiveIteratorIterator(new RecursiveDirectoryIterator($directory,FilesystemIterator::SKIP_DOTS),RecursiveIteratorIterator::SELF_FIRST);
    foreach($iterator as $item) {
        $relative=substr($item->getPathname(),strlen($directory));
        $snapshot[$relative]=$item->isDir()?'directory':hash_file('sha256',$item->getPathname());
    }
    ksort($snapshot);
    return $snapshot;
}
function nativeRemove($directory) {
    if(is_link($directory) || is_file($directory)) { unlink($directory);return; }
    if(!is_dir($directory)) return;
    foreach(array_diff(scandir($directory),array('.','..')) as $name) nativeRemove($directory.'/'.$name);
    rmdir($directory);
}
function nativeDestination($relative) {
    $roots=array('admin'=>DIR_APPLICATION,'catalog'=>DIR_CATALOG,'system'=>DIR_SYSTEM,'image'=>DIR_IMAGE);
    $parts=explode('/',$relative,2);
    nativeAssert(count($parts)===2 && isset($roots[$parts[0]]),'Unknown package destination: '.$relative);
    return $roots[$parts[0]].$parts[1];
}

$dist=getenv('HPL_PACKAGE_DIR');
if(!$dist) $dist=__DIR__.'/../dist';
nativeAssert(is_file($dist.'/latest-countertop-v2.json'),'Build the actual release ZIP before running native installer regression');
$feed=json_decode(file_get_contents($dist.'/latest-countertop-v2.json'),true);
nativeAssert(is_array($feed) && isset($feed['package_url'],$feed['sha256']),'Invalid release feed');
$archive=$dist.'/'.basename(parse_url($feed['package_url'],PHP_URL_PATH));
nativeAssert(is_file($archive) && hash_file('sha256',$archive)===$feed['sha256'],'Actual release ZIP digest mismatch');
$zip=new ZipArchive();nativeAssert($zip->open($archive)===true,'Cannot open actual release ZIP');
$manifest=json_decode($zip->getFromName('felice-countertop-package.json'),true);$zip->close();
nativeAssert(is_array($manifest) && isset($manifest['files']) && count($manifest['files'])>=10,'Actual release manifest is incomplete');

$temp=sys_get_temp_dir().'/felice-hpl-native-'.bin2hex(random_bytes(6));
nativeAssert(mkdir($temp,0700),'Cannot create isolated native installer test');
define('DIR_APPLICATION',$temp.'/shop/renamed-admin/');
define('DIR_CATALOG',$temp.'/shop/catalog/');
define('DIR_SYSTEM',$temp.'/shop/system/');
define('DIR_IMAGE',$temp.'/shop/image/');
define('DIR_UPLOAD',$temp.'/staging/');
try {
    foreach(array(DIR_APPLICATION,DIR_CATALOG,DIR_SYSTEM,DIR_IMAGE,DIR_UPLOAD) as $directory) mkdir($directory,0700,true);
    $style=DIR_CATALOG.'view/javascript/felice_countertop/style.css';
    mkdir(dirname($style),0700,true);
    file_put_contents($style,'old module stylesheet');
    file_put_contents(DIR_CATALOG.'unrelated.txt','unrelated shop content');
    $before=nativeSnapshot($temp.'/shop/');

    // Reproduce the reported failure in writable directories using the same real ZIP.
    $bad=$temp.'/forbidden-path.ocmod.zip';copy($archive,$bad);
    $zip=new ZipArchive();nativeAssert($zip->open($bad)===true,'Cannot create negative control ZIP');
    nativeAssert($zip->addFromString('upload/catalog/view/stylesheet/felice_countertop/editor.css','control stylesheet'),'Cannot add the original forbidden path');
    $zip->close();
    $badStage=nativeStage($bad,'bad');
    $stagedBefore=nativeSnapshot($badStage);
    list($badResult,$badRegistry)=nativeMove('bad');
    nativeAssert(isset($badResult['error']) && $badResult['error']==='FORBIDDEN_PATH: catalog/view/stylesheet','Native installer did not reject the original stylesheet directory');
    nativeAssert(!isset($badResult['next']),'Rejected native install advanced to the XML step');
    nativeAssert($badRegistry->data['model_setting_extension']->paths===array() && $badRegistry->data['load']->models===array(),'Rejected native install registered destination writes');
    nativeAssert(nativeSnapshot($temp.'/shop/')===$before,'Native installer changed destination files or directories before rejecting the forbidden path');
    nativeAssert(nativeSnapshot($badStage)===$stagedBefore,'Native installer moved staging files before rejecting the forbidden path');
    echo "PASS unchanged OpenCart 3.0.3.8 move(): forbidden catalog/view/stylesheet rejected before every file move\n";

    // The release archive itself must pass upstream validation and copy every payload byte.
    $goodStage=nativeStage($archive,'good');
    list($result,$registry)=nativeMove('good');
    nativeAssert(!isset($result['error']),'Native installer rejected the actual release: '.json_encode($result));
    nativeAssert(isset($result['next']) && strpos($result['next'],'route=marketplace/install/xml&user_token=test-token&extension_install_id=17')!==false,'Successful native install did not advance to XML');
    nativeAssert($registry->data['load']->models===array('setting/extension'),'Native installer did not load the extension recorder');
    foreach($manifest['files'] as $entry) {
        nativeAssert(isset($entry['path'],$entry['sha256']),'Incomplete manifest entry');
        $target=nativeDestination($entry['path']);
        nativeAssert(is_file($target) && hash_file('sha256',$target)===$entry['sha256'],'Native installed payload hash mismatch: '.$entry['path']);
        nativeAssert(!file_exists($goodStage.'upload/'.$entry['path']),'Native installer failed to move a source payload: '.$entry['path']);
        nativeAssert(in_array($entry['path'],$registry->data['model_setting_extension']->paths,true),'Native installer did not record a payload: '.$entry['path']);
    }
    nativeAssert(is_file($style) && file_get_contents($style)!=='old module stylesheet','Native installer did not replace the old module stylesheet');
    nativeAssert(file_get_contents(DIR_CATALOG.'unrelated.txt')==='unrelated shop content','Native installer changed unrelated shop content');
    nativeAssert(!file_exists(DIR_CATALOG.'view/stylesheet'),'Actual release recreated the forbidden stylesheet directory');
    echo 'PASS actual release ZIP through native move(): '.count($manifest['files'])." payload hashes match, old stylesheet replaced, unrelated shop content preserved\n";
} finally { nativeRemove($temp); }
