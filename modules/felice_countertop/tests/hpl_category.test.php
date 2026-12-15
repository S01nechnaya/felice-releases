<?php
/** Read-only OpenCart category-event integration: php tests/hpl_category.test.php */
error_reporting(E_ALL);
set_error_handler(function($severity,$message,$file,$line) {
    if(error_reporting() & $severity) throw new ErrorException($message,0,$severity,$file,$line);
    return false;
});
$root=dirname(__DIR__);
$storage=sys_get_temp_dir().'/felice-hpl-category-'.bin2hex(random_bytes(6));
mkdir($storage,0700);
define('DIR_SYSTEM',$root.'/upload/system/');
define('DIR_STORAGE',$storage.'/');
define('DB_PREFIX','oc_');
require_once DIR_SYSTEM.'library/felice_countertop/placement.php';
$passed=0;$failed=array();
function categoryAssert($ok,$message='Assertion failed') { if(!$ok) throw new RuntimeException($message); }
function categoryEqual($actual,$expected,$message='') { categoryAssert($actual===$expected,$message.' expected '.var_export($expected,true).', got '.var_export($actual,true)); }
function categoryTest($name,$callback) {
    global $passed,$failed;
    try { $callback();$passed++;echo 'PASS '.$name."\n"; }
    catch(Throwable $e) { $failed[]=array('test'=>$name,'error'=>$e->getMessage());echo 'FAIL '.$name.': '.$e->getMessage()."\n"; }
}
class HplCategoryDb {
    public $responses=array();public $queries=array();public $productReads=0;public $failProductReads=false;
    public function query($sql) {
        $this->queries[]=$sql;
        if(strpos($sql,'FROM oc_product p ')!==false) { $this->productReads++;if($this->failProductReads) throw new RuntimeException('Product source unavailable');return (object)array('rows'=>array()); }
        return (object)array('rows'=>$this->responses ? array_shift($this->responses) : array());
    }
}
class HplCategoryRegistry {
    public $data=array();
    public function get($key) { return isset($this->data[$key])?$this->data[$key]:null; }
    public function set($key,$value) { $this->data[$key]=$value; }
    public function has($key) { return array_key_exists($key,$this->data); }
}
class HplCategoryConfig { public $data=array();public function get($key) { return isset($this->data[$key])?$this->data[$key]:null; } }
class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry=$registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class HplCategoryLoad {
    public $models=array();public $views=array();public $controllers=array();
    public function model($name) { $this->models[]=$name; }
    public function controller($name) { $this->controllers[]=$name;return ''; }
    public function view($name,$data) {
        $this->views[]=array('name'=>$name,'data'=>$data);
        // Only a view-engine marker for controller idempotence; browser tests render the actual Twig.
        return !empty($data['category_entry']) ? '<section id="felice-hpl-category">TEST VIEW</section>' : 'TEST EMBEDDED VIEW';
    }
}
class HplCategoryDocument {
    public $styles=array();public $scripts=array();
    public function addStyle($url,$rel='stylesheet',$media='screen') { $this->styles[]=array('href'=>$url,'rel'=>$rel,'media'=>$media); }
    public function addScript($url) { $this->scripts[]=$url; }
    public function setTitle($title) {}
    public function setDescription($description) {}
}
class HplCategoryResponse {
    public $headers=array();public $output='';
    public function addHeader($header) { $this->headers[]=$header; }
    public function setOutput($output) { $this->output=$output; }
}
class HplCategoryUrl { public function link($route,$args='',$secure=false) { return 'https://felice.test/index.php?route='.$route.($args!==''?'&amp;'.$args:''); } }
class HplCategoryLog { public $messages=array();public function write($message) { $this->messages[]=$message; } }
require_once $root.'/upload/catalog/controller/extension/module/felice_countertop.php';
function categoryController($path='87',$enabled=1) {
    $r=new HplCategoryRegistry();$r->data['db']=new HplCategoryDb();
    $r->data['db']->responses=array(array(array('category_id'=>87,'name'=>'Компакт плита HPL')));
    $r->data['config']=new HplCategoryConfig();
    $r->data['config']->data=array('config_store_id'=>2,'config_language_id'=>1,'config_currency'=>'RUB','module_felice_countertop_status'=>$enabled);
    $r->data['request']=(object)array('get'=>array('path'=>$path,'category_id'=>'87'));
    $r->data['load']=new HplCategoryLoad();$r->data['document']=new HplCategoryDocument();
    $r->data['response']=new HplCategoryResponse();$r->data['url']=new HplCategoryUrl();$r->data['log']=new HplCategoryLog();
    return array(new ControllerExtensionModuleFeliceCountertop($r),$r);
}
categoryTest('Category identifiers reject malformed and overflowing values',function() {
    categoryEqual(FeliceCountertopPlacement::categoryId('87'),87);
    categoryEqual(FeliceCountertopPlacement::categoryId(0),0);
    foreach(array(-1,'-1','1.5','1e2','01','87/88','2147483648',array(87),true,null) as $value) {
        $rejected=false;try { FeliceCountertopPlacement::categoryId($value); } catch(InvalidArgumentException $e) { $rejected=true; }
        categoryAssert($rejected,'Invalid category ID was accepted');
    }
    categoryEqual(FeliceCountertopPlacement::currentCategoryId('12_87'),87);
    categoryEqual(FeliceCountertopPlacement::currentCategoryId('87_88'),88);
    foreach(array('',87,array('87'),'87_','_87','0_87','87/88','2147483648') as $path) categoryEqual(FeliceCountertopPlacement::currentCategoryId($path),0);
});
categoryTest('Unique exact slug resolves only active categories in the current store',function() {
    $db=new HplCategoryDb();$db->responses=array(array(array('category_id'=>87,'name'=>'Компакт плита HPL')));
    $result=FeliceCountertopPlacement::resolve($db,2,3);
    categoryEqual($result['id'],87);categoryEqual($result['source'],'slug');categoryEqual(count($db->queries),1);
    $sql=$db->queries[0];
    foreach(array('c.status=1','cts.store_id=2','su.store_id=2',"su.keyword='kompakt-plita-hpl'",'(cd.language_id=3)') as $condition) categoryAssert(strpos($sql,$condition)!==false,'Missing category filter: '.$condition);
    categoryAssert(strpos($sql,' LIKE ')===false,'Automatic placement must not use a partial name/slug match');
});
categoryTest('Exact name fallback is used only when SEO keyword has no matches',function() {
    $db=new HplCategoryDb();$db->responses=array(array(),array(array('category_id'=>87,'name'=>'Компакт плита HPL')));
    $result=FeliceCountertopPlacement::resolve($db,0,1);
    categoryEqual($result['source'],'name');categoryEqual($result['id'],87);categoryEqual(count($db->queries),2);
    categoryAssert(strpos($db->queries[1],"TRIM(cd_match.name)='Компакт плита HPL'")!==false);
});
categoryTest('Ambiguous automatic matches never select an arbitrary category',function() {
    $rows=array(array('category_id'=>87,'name'=>'Компакт плита HPL'),array('category_id'=>88,'name'=>'Компакт плита HPL'));
    foreach(array(array($rows),array(array(),$rows)) as $responses) {
        $db=new HplCategoryDb();$db->responses=$responses;$result=FeliceCountertopPlacement::resolve($db,0,1);
        categoryEqual($result['id'],0);categoryEqual($result['source'],'ambiguous');categoryEqual(count($db->queries),count($responses));
    }
});
categoryTest('Configured category ID takes priority and never silently falls back',function() {
    $db=new HplCategoryDb();$db->responses=array(array(array('category_id'=>55,'name'=>'HPL category')));
    $result=FeliceCountertopPlacement::resolve($db,2,1,'55');categoryEqual($result['id'],55);categoryEqual($result['source'],'configured');
    categoryAssert(strpos($db->queries[0],'AND c.category_id=55')!==false);categoryEqual(count($db->queries),1);
    $db=new HplCategoryDb();$result=FeliceCountertopPlacement::resolve($db,2,1,55);
    categoryEqual($result['id'],0);categoryEqual($result['source'],'missing');categoryEqual(count($db->queries),1);
});
categoryTest('Category opening loads one shared printable stylesheet and only the category script',function() {
    list($controller,$r)=categoryController('12_87');$route='product/category';$args=array();$controller->categoryBefore($route,$args);
    categoryEqual(count($r->data['document']->styles),1);categoryEqual(count($r->data['document']->scripts),1);
    categoryEqual($r->data['document']->styles[0],array('href'=>'catalog/view/javascript/felice_countertop/style.css?v='.FeliceCountertopConfig::VERSION,'rel'=>'stylesheet','media'=>'all'));
    categoryAssert(strpos($r->data['document']->scripts[0],'/category.js?v=')!==false);
    categoryEqual($r->data['db']->productReads,0);categoryEqual($r->data['load']->models,array());
    categoryEqual($route,'product/category');categoryEqual($args,array());
});
categoryTest('Standalone editor shares the exact stylesheet URL and enables print media',function() {
    list($controller,$r)=categoryController();$controller->index();
    categoryEqual($r->data['document']->styles,array(array('href'=>'catalog/view/javascript/felice_countertop/style.css?v='.FeliceCountertopConfig::VERSION,'rel'=>'stylesheet','media'=>'all')));
    categoryEqual(count($r->data['document']->scripts),2);
    categoryEqual($r->data['db']->productReads,1);
});
categoryTest('Standalone, embedded and refreshed catalogs share current branding',function() {
    $expected=array('name'=>'ФЕЛИЧЕ ПРО', 'logo'=>'https://felice.test/image/catalog/Logo/felice.svg',
        'telephone'=>'+7 (347) 292-78-80', 'website'=>'https://felice.test/');
    foreach(array('index','fragment','catalog') as $method) {
        list($controller,$r)=categoryController();
        $r->data['config']->data+=array('config_name'=>'ФЕЛИЧЕ ПРО', 'config_ssl'=>'https://felice.test/',
            'config_logo'=>'catalog/Logo/felice.svg', 'config_telephone'=>'+7 (347) 292-78-80');
        $controller->$method();
        if($method==='catalog') {
            $catalog=json_decode($r->data['response']->output,true);
        } else {
            $boot=json_decode($r->data['load']->views[0]['data']['bootstrap_json'],true);
            $catalog=$boot['catalog'];
            categoryEqual($boot['branding'],$expected);
        }
        categoryEqual($catalog['branding'],$expected);
        categoryEqual($r->data['db']->productReads,1,'Branding must not fetch a second catalog');
        categoryEqual($r->data['log']->messages,array());
    }
});
categoryTest('Catalog failure keeps printable store branding without presenting stale stock',function() {
    list($controller,$r)=categoryController();$r->data['db']->failProductReads=true;
    $controller->catalog();$catalog=json_decode($r->data['response']->output,true);
    categoryEqual($catalog['products'],array());
    categoryEqual($catalog['branding']['telephone'],'+7 (347) 292-78-80');
    categoryEqual($catalog['branding']['logo'],'https://felice.ru/image/catalog/Logo/logo_felice_pro_white_site.svg');
    categoryEqual(count($catalog['warnings']),1);categoryEqual(count($r->data['log']->messages),1);
});
categoryTest('View event preserves native template, products, filter and existing modules',function() {
    list($controller,$r)=categoryController();$route='prostore/template/product/category';$code='native template source';
    $data=array('heading_title'=>'Компакт плита HPL','content_top'=>'<aside>Existing module</aside>','products'=>array(101,102),'column_left'=>'Native filter','filter'=>'matte');$before=$data;
    $controller->categoryView($route,$data,$code);
    categoryAssert(strpos($data['content_top'],'id="felice-hpl-category"')!==false);
    categoryAssert(substr($data['content_top'],-strlen($before['content_top']))===$before['content_top']);
    foreach(array('heading_title','products','column_left','filter') as $key) categoryEqual($data[$key],$before[$key]);
    categoryEqual($code,'native template source');categoryEqual($r->data['db']->productReads,0);
    $entry=$r->data['load']->views[0]['data'];categoryEqual($entry['category_entry'],true);categoryEqual($entry['embedded'],false);
    categoryAssert(!isset($entry['bootstrap_json']),'Category entry should not contain a catalog bootstrap');
    categoryAssert(strpos($entry['fragment_url'],'category_id=87')!==false);
    $once=$data;$controller->categoryView($route,$data,$code);categoryEqual($data,$once);categoryEqual(count($r->data['load']->views),1);
});
categoryTest('Unrelated routes, other categories and child categories remain unchanged',function() {
    foreach(array(array('product/category','87_88'),array('product/category','88'),array('product/category','bad'),array('product/product','87')) as $case) {
        list($controller,$r)=categoryController($case[1]);$route=$case[0];$args=array();$data=array('content_top'=>'native');$code='native';
        $controller->categoryBefore($route,$args);$controller->categoryView($route,$data,$code);
        categoryEqual($r->data['document']->scripts,array());categoryEqual($data,array('content_top'=>'native'));categoryEqual($code,'native');
        categoryEqual($r->data['db']->productReads,0);
    }
});
categoryTest('Disabled or updating calculator does not alter category and blocks its fragment',function() {
    foreach(array('disabled','busy','site-busy') as $reason) {
        list($controller,$r)=categoryController('87',$reason==='disabled'?0:1);
        $busyDirectory=DIR_STORAGE.($reason==='site-busy'?'felice_site_updates':'felice_countertop_updates');
        if($reason!=='disabled') { mkdir($busyDirectory,0700);file_put_contents($busyDirectory.'/busy.json','{}'); }
        try {
            $route='product/category';$args=array();$data=array('content_top'=>'native');$code='native';
            $controller->categoryBefore($route,$args);$controller->categoryView($route,$data,$code);$controller->fragment();
            categoryEqual($data,array('content_top'=>'native'));categoryEqual($r->data['document']->scripts,array());
            categoryEqual($r->data['db']->queries,array());categoryEqual($r->data['load']->models,array());
            categoryAssert(in_array('HTTP/1.1 503 Service Unavailable',$r->data['response']->headers,true));
        } finally { if($reason!=='disabled') { unlink($busyDirectory.'/busy.json');rmdir($busyDirectory); } }
    }
});
categoryTest('Fragment rejects unrelated category before fetching any catalog',function() {
    foreach(array('88','087',array('87'),'') as $id) {
        list($controller,$r)=categoryController();$r->data['request']->get['category_id']=$id;$controller->fragment();
        categoryAssert(in_array('HTTP/1.1 404 Not Found',$r->data['response']->headers,true));
        categoryEqual($r->data['db']->productReads,0);categoryEqual($r->data['load']->models,array());
    }
});
categoryTest('Requested fragment builds the catalog once and returns the actual embedded view contract',function() {
    list($controller,$r)=categoryController();$controller->fragment();
    categoryEqual($r->data['db']->productReads,1);
    $data=$r->data['load']->views[0]['data'];categoryEqual($data['category_entry'],false);categoryEqual($data['embedded'],true);
    $boot=json_decode($data['bootstrap_json'],true);categoryAssert(isset($boot['catalog']['products'],$boot['catalog_url']));
    $result=json_decode($r->data['response']->output,true);categoryEqual($result['html'],'TEST EMBEDDED VIEW');
    categoryEqual(count($result['assets']['scripts']),2);categoryEqual(count($result['assets']['styles']),1);
    categoryEqual($result['assets']['styles'],array('catalog/view/javascript/felice_countertop/style.css?v='.FeliceCountertopConfig::VERSION));
    categoryAssert(strpos($result['assets']['scripts'][0],'/core.js?v=')!==false);
    categoryAssert(strpos($result['assets']['scripts'][1],'/editor.js?v=')!==false);
    categoryEqual($r->data['load']->controllers,array(),'Fragment must not render a second page header/footer');
    categoryAssert(in_array('Cache-Control: private, no-store',$r->data['response']->headers,true));
    categoryEqual($r->data['log']->messages,array());
});
rmdir($storage);
echo json_encode(array('passed'=>$passed,'failed'=>count($failed),'failures'=>$failed),JSON_UNESCAPED_UNICODE|JSON_PRETTY_PRINT)."\n";
exit(count($failed)?1:0);
