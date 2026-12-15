<?php
/** Test-only HTTP boundary for genuine PHP multipart uploads; never packaged. */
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
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
define('DIR_SYSTEM', dirname(__DIR__).'/upload/system/');
define('DIR_APPLICATION', dirname(__DIR__).'/upload/admin/');
require_once DIR_SYSTEM.'library/felice_countertop/config.php';
session_start();
if (!isset($_SESSION['price_http_settings'])) {
    $initial = FeliceCountertopConfig::defaults();
    $initial['rates']['rough'] = 777;
    $initial['rates']['chamfer'] = 888;
    $initial['rates']['sinkGlue'] = 4444;
    $initial['rates']['tiePack'] = 715.50;
    $initial['overrides'][101] = array('length'=>3050,'width'=>650,'directional'=>false,'enabled'=>true);
    $_SESSION['price_http_settings'] = array(
        FeliceCountertopConfig::SETTINGS_KEY=>$initial,
        'module_felice_countertop_status'=>0,
        'module_felice_countertop_category_id'=>87,
        'module_felice_countertop_data'=>array('legacy'=>array('preserve'=>'unchanged')),
        'module_felice_countertop_extra'=>'preserve this setting'
    );
    $_SESSION['price_http_admin'] = array('user_token'=>'price-http-session-token');
    $_SESSION['price_http_writes'] = 0;
}

class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry = $registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class PriceHttpRegistry {
    public $data = array();
    public function get($key) {
        if (!array_key_exists($key, $this->data)) throw new RuntimeException('Unexpected fixture dependency: '.$key);
        return $this->data[$key];
    }
}
class PriceHttpSession {
    public $data;
    public function __construct() { $this->data =& $_SESSION['price_http_admin']; }
}
class PriceHttpSettings {
    public function getSetting($code, $store = 0) {
        if ($code !== 'module_felice_countertop' || $store !== 0) throw new RuntimeException('Wrong settings scope');
        return $_SESSION['price_http_settings'];
    }
    public function editSetting($code, $data, $store = 0) {
        if ($code !== 'module_felice_countertop' || $store !== 0) throw new RuntimeException('Wrong settings write scope');
        $_SESSION['price_http_settings'] = $data;
        $_SESSION['price_http_writes']++;
    }
}
class PriceHttpLoad {
    public function model($route) {
        if ($route !== 'setting/setting') throw new RuntimeException('Unexpected model: '.$route);
    }
}
class PriceHttpUser {
    public function hasPermission($permission, $route) {
        return $route === 'extension/module/felice_countertop'
            && ($permission === 'access' || ($permission === 'modify' && empty($_GET['readonly'])));
    }
}
class PriceHttpUrl {
    public function link($route, $args = '', $secure = false) { return '/index.php?route='.$route.($args !== '' ? '&'.$args : ''); }
}
class PriceHttpResponse {
    public $location = '';
    public $headers = array();
    public $output = '';
    public function redirect($url) { $this->location = $url; }
    public function addHeader($header) { $this->headers[] = $header; }
    public function setOutput($output) { $this->output = $output; }
}

header('Content-Type: application/json; charset=utf-8');
try {
    require_once dirname(__DIR__).'/upload/admin/controller/extension/module/felice_countertop.php';
    $registry = new PriceHttpRegistry();
    $registry->data['request'] = (object)array('get'=>$_GET,'post'=>$_POST,'files'=>$_FILES,'server'=>$_SERVER);
    $registry->data['session'] = new PriceHttpSession();
    $registry->data['model_setting_setting'] = new PriceHttpSettings();
    $registry->data['load'] = new PriceHttpLoad();
    $registry->data['user'] = new PriceHttpUser();
    $registry->data['url'] = new PriceHttpUrl();
    $registry->data['response'] = new PriceHttpResponse();
    $action = isset($_GET['action']) ? $_GET['action'] : 'state';
    if ($action !== 'state') {
        if (!in_array($action, array('previewPriceList','applyPriceList','cancelPriceList'), true)) throw new RuntimeException('Unsupported fixture action');
        // Simulate the flash messages consumed by the ordinary redirected GET;
        // keep the actual preview nonce and all persisted settings untouched.
        unset($_SESSION['price_http_admin']['felice_hpl_error'], $_SESSION['price_http_admin']['felice_hpl_success']);
        $controller = new ControllerExtensionModuleFeliceCountertop($registry);
        $controller->$action();
    }
    $session = $_SESSION['price_http_admin'];
    echo json_encode(array(
        'settings'=>$_SESSION['price_http_settings'], 'writes'=>$_SESSION['price_http_writes'],
        'preview'=>isset($session['felice_hpl_price_preview']) ? $session['felice_hpl_price_preview'] : null,
        'error'=>isset($session['felice_hpl_error']) ? $session['felice_hpl_error'] : '',
        'success'=>isset($session['felice_hpl_success']) ? $session['felice_hpl_success'] : '',
        'redirect'=>$registry->data['response']->location,
        'received_upload'=>isset($_FILES['price_file']['tmp_name']) && is_uploaded_file($_FILES['price_file']['tmp_name'])
    ), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
} catch (Throwable $e) {
    http_response_code(500);
    echo json_encode(array('fixture_error'=>$e->getMessage().' @ '.$e->getFile().':'.$e->getLine()));
}
session_write_close();
