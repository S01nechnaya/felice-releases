<?php
/** Test-only real PHP/Twig/Response boundary. Never installed on the shop. */
if (PHP_SAPI !== 'cli-server' || !isset($_SERVER['REMOTE_ADDR'])
    || !in_array($_SERVER['REMOTE_ADDR'], array('127.0.0.1', '::1'), true)) {
    http_response_code(403);
    exit;
}
if (parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH) === '/health') {
    header('Content-Type: application/json');
    echo '{"ok":true}';
    return;
}
$fixtureRoot = getenv('HPL_FRAGMENT_FIXTURE_ROOT');
$autoload = getenv('HPL_TWIG_AUTOLOAD');
$twigSource = getenv('HPL_TWIG_SRC');
if (!$fixtureRoot || !is_dir($fixtureRoot) || !$autoload || !is_file($autoload)
    || !$twigSource || !is_file($twigSource.'/Environment.php')) {
    http_response_code(500);
    exit('Missing isolated site or genuine Twig runtime');
}
$vendorRoot = rtrim(realpath($twigSource), DIRECTORY_SEPARATOR).DIRECTORY_SEPARATOR;
$vendorDeprecations = 0;
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) use ($vendorRoot, &$vendorDeprecations) {
    if (!(error_reporting() & $severity)) return false;
    // The pinned OpenCart runtime ships Twig 2.13.0. Its PHP 8.3 interface
    // deprecations are vendor-only: application warnings/errors still fail.
    $path = realpath($file);
    if (($severity === E_DEPRECATED || $severity === E_USER_DEPRECATED)
        && $path !== false && strpos($path, $vendorRoot) === 0) {
        $vendorDeprecations++;
        return true;
    }
    throw new ErrorException($message, 0, $severity, $file, $line);
});
require_once $autoload;
define('DIR_SYSTEM', dirname(__DIR__).'/upload/system/');
define('DIR_IMAGE', $fixtureRoot.'/image/');
define('DIR_STORAGE', $fixtureRoot.'/storage/');
define('DIR_CACHE', DIR_STORAGE.'cache/');
define('DIR_TEMPLATE', dirname(__DIR__).'/upload/catalog/view/theme/default/template/');
define('DB_PREFIX', 'oc_');
require_once __DIR__.'/fixtures/occlub3/http-response.php';
require_once __DIR__.'/fixtures/occlub3/http-twig.php';

class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry = $registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class FragmentHttpRegistry {
    public $data = array();
    public function get($key) {
        if (!array_key_exists($key, $this->data)) throw new RuntimeException('Unexpected fixture dependency: '.$key);
        return $this->data[$key];
    }
    public function set($key, $value) { $this->data[$key] = $value; }
    public function has($key) { return array_key_exists($key, $this->data); }
}
class FragmentHttpConfig {
    public $data;
    public function __construct($base) {
        $this->data = array('config_store_id'=>0, 'config_language_id'=>1, 'config_currency'=>'RUB',
            'config_tax'=>false, 'config_customer_price'=>false, 'config_url'=>$base.'/', 'config_ssl'=>$base.'/',
            'config_theme'=>'default', 'theme_default_image_product_width'=>430, 'theme_default_image_product_height'=>300,
            'config_name'=>'FELICE HTTP TEST', 'config_telephone'=>'+7 (000) 000-00-00', 'config_logo'=>'catalog/test-logo.svg',
            'module_felice_countertop_status'=>1, 'module_felice_countertop_category_id'=>87);
    }
    public function get($key) { return isset($this->data[$key]) ? $this->data[$key] : null; }
}
class FragmentHttpProducts {
    public $products;
    public function __construct() {
        $common = array('status'=>1, 'minimum'=>1, 'special'=>false, 'tax_class_id'=>0);
        $this->products = array(
            501=>$common + array('product_id'=>501,'name'=>'Компакт HPL Arcobaleno Дуб "Тест" & светлый 3050x650x12 мм','quantity'=>2,'stock_status'=>'В наличии','price'=>10000,'image'=>'catalog/Декор 1.jpg'),
            502=>$common + array('product_id'=>502,'name'=>'Компакт HPL Arcobaleno Дуб Тест 4200x650x12 мм','quantity'=>0,'stock_status'=>'Ожидается поступление','price'=>15000,'image'=>'catalog/Исходник (2).jpg'),
            503=>$common + array('product_id'=>503,'name'=>'Компакт HPL Этерно Камень Тест 3050x1320x12 мм','quantity'=>3,'stock_status'=>'В наличии','price'=>20000,'image'=>'catalog/Отсутствует.jpg'),
            504=>$common + array('product_id'=>504,'name'=>'Компакт HPL Arcobaleno Камень Тест 3050x650x12 мм','quantity'=>1,'stock_status'=>'В наличии','price'=>11000,'image'=>'../private.jpg')
        );
    }
    public function getProduct($id) { return isset($this->products[$id]) ? $this->products[$id] : false; }
    public function getProductAttributes($id) { return array(); }
    public function getProductOptions($id) { return array(); }
}
class FragmentHttpDb {
    private $products;
    public function __construct($products) { $this->products = $products; }
    public function query($sql) {
        if (strpos($sql, 'SELECT ') !== 0 || strpos($sql, 'FROM oc_product p ') === false) throw new RuntimeException('Unexpected SQL boundary');
        $rows = array();
        foreach ($this->products->products as $id=>$product) $rows[] = array('product_id'=>$id,'quantity'=>$product['quantity'],'manufacturer'=>$id === 503 ? 'Этерно' : 'Arcobaleno');
        return (object)array('rows'=>$rows);
    }
}
class FragmentHttpImageTrap {
    public $calls = 0;
    public function resize($image, $width, $height) {
        $this->calls++;
        file_put_contents(getenv('HPL_FRAGMENT_FIXTURE_ROOT').'/resize-called', '1');
        // An exit models the uncapturable GD memory failure without allocating
        // a giant bitmap. catalogData() cannot disguise this as an empty list.
        http_response_code(500);
        exit('FORBIDDEN_IMAGE_RESIZE: native thumbnail generation entered the catalog request');
    }
}
class FragmentHttpUrl {
    private $base;
    public function __construct($base) { $this->base = $base; }
    public function link($route, $args = '', $secure = false) { return $this->base.'/index.php?route='.$route.($args !== '' ? '&amp;'.$args : ''); }
}
class FragmentHttpTax { public function calculate($price, $class, $enabled) { return $price; } }
class FragmentHttpLog {
    public $messages = array();
    public function write($message) { $this->messages[] = $message; }
}
class FragmentHttpLoad {
    public $models = array();
    public $views = 0;
    public function model($route) {
        if (!in_array($route, array('catalog/product','tool/image'), true)) throw new RuntimeException('Unexpected model '.$route);
        $this->models[] = $route;
    }
    public function view($route, $data) {
        if ($route !== 'extension/module/felice_countertop') throw new RuntimeException('Unexpected view '.$route);
        $this->views++;
        $renderer = new \Template\Twig();
        foreach ($data as $key=>$value) $renderer->set($key, $value);
        return $renderer->render($route);
    }
}

require_once dirname(__DIR__).'/upload/catalog/controller/extension/module/felice_countertop.php';
$base = 'http://'.$_SERVER['HTTP_HOST'];
$registry = new FragmentHttpRegistry();
$registry->data['config'] = new FragmentHttpConfig($base);
$registry->data['request'] = (object)array('get'=>$_GET, 'server'=>$_SERVER);
$registry->data['model_catalog_product'] = new FragmentHttpProducts();
$registry->data['model_tool_image'] = new FragmentHttpImageTrap();
$registry->data['db'] = new FragmentHttpDb($registry->data['model_catalog_product']);
$registry->data['customer'] = null;
$registry->data['currency'] = null;
$registry->data['tax'] = new FragmentHttpTax();
$registry->data['url'] = new FragmentHttpUrl($base);
$registry->data['log'] = new FragmentHttpLog();
$registry->data['load'] = new FragmentHttpLoad();
$registry->data['response'] = new Response();
$registry->data['felice_hpl_category_placement'] = array('id'=>87,'name'=>'Компакт плита HPL','source'=>'isolated-fixture');
$route = isset($_GET['route']) ? $_GET['route'] : '';
$method = $route === 'extension/module/felice_countertop/fragment' ? 'fragment'
    : ($route === 'extension/module/felice_countertop/catalog' ? 'catalog' : '');
if ($method === '') { http_response_code(404); exit; }
$controller = new ControllerExtensionModuleFeliceCountertop($registry);
$controller->$method();
$response = $registry->data['response'];
$response->addHeader('X-Fixture-Resize-Calls: '.$registry->data['model_tool_image']->calls);
$response->addHeader('X-Fixture-Image-Model-Loads: '.count(array_keys($registry->data['load']->models, 'tool/image', true)));
$response->addHeader('X-Fixture-Catalog-Errors: '.count($registry->data['log']->messages));
$response->addHeader('X-Fixture-Memory-Limit: '.ini_get('memory_limit'));
$response->addHeader('X-Fixture-Native-Twig-Views: '.$registry->data['load']->views);
$response->addHeader('X-Fixture-Vendor-Deprecations: '.$vendorDeprecations);
$response->setCompression(isset($_GET['gzip']) ? 6 : 0);
$response->output();
