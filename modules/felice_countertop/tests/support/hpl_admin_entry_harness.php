<?php
/** Shared boundaries for the real CE controller, OCMOD compiler and module bridge. */
function entryAssert($condition, $message) {
    if (!$condition) throw new RuntimeException($message);
}
function entryEqual($actual, $expected, $message) {
    entryAssert($actual === $expected, $message.' expected '.var_export($expected, true).', got '.var_export($actual, true));
}
function entryWrite($path, $bytes) {
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0700, true);
    entryAssert(file_put_contents($path, $bytes) === strlen($bytes), 'Cannot write isolated fixture '.$path);
    clearstatcache(true, $path);
}
function entryRemove($path) {
    if (is_file($path) || is_link($path)) { unlink($path); return; }
    if (!is_dir($path)) return;
    foreach (scandir($path) as $entry) if ($entry !== '.' && $entry !== '..') entryRemove($path.'/'.$entry);
    rmdir($path);
}
function entryBlobSha($path) {
    $bytes = file_get_contents($path);
    return sha1('blob '.strlen($bytes)."\0".$bytes);
}
function entryFixtureRoot() { return dirname(__DIR__).'/fixtures/occlub3/'; }
function entryNativeHtml() { return file_get_contents(entryFixtureRoot().'installer.twig'); }
function entrySnapshot($directory) {
    $files = array();
    $iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($directory, FilesystemIterator::SKIP_DOTS));
    foreach ($iterator as $item) $files[substr($item->getPathname(), strlen($directory))] = hash_file('sha256', $item->getPathname());
    ksort($files);
    return $files;
}
function entryPrepare() {
    $root = dirname(__DIR__, 2);
    $base = sys_get_temp_dir().'/felice-hpl-admin-entry-'.bin2hex(random_bytes(6));
    entryAssert(mkdir($base, 0700), 'Cannot create isolated admin entry site');
    register_shutdown_function(function() use ($base) { entryRemove($base); });
    define('DIR_APPLICATION', $base.'/site/secret-backoffice/');
    define('DIR_CATALOG', $base.'/site/catalog/');
    define('DIR_SYSTEM', $base.'/site/system/');
    define('DIR_STORAGE', $base.'/storage/');
    define('DIR_LOGS', DIR_STORAGE.'logs/');
    define('DIR_MODIFICATION', DIR_STORAGE.'modification/');
    define('DB_PREFIX', 'oc_');
    define('VERSION', '3.0.3.8-ce.1.1');
    foreach (array(DIR_APPLICATION, DIR_CATALOG, DIR_SYSTEM, DIR_STORAGE, DIR_LOGS, DIR_MODIFICATION) as $directory) {
        if (!is_dir($directory)) mkdir($directory, 0700, true);
    }
    foreach (array('admin_entry.php', 'site_admin.php', 'site_updater.php', 'placement.php', 'config.php', 'catalog.php', 'updater.php') as $file) {
        entryWrite(DIR_SYSTEM.'library/felice_countertop/'.$file, file_get_contents($root.'/upload/system/library/felice_countertop/'.$file));
    }
    foreach (array('controller/extension/module/felice_countertop.php', 'view/template/extension/module/felice_countertop.twig') as $file) {
        entryWrite(DIR_APPLICATION.$file, file_get_contents($root.'/upload/admin/'.$file));
    }
    entryWrite(DIR_APPLICATION.'controller/marketplace/installer.php', file_get_contents(entryFixtureRoot().'installer.php'));
    entryWrite(DIR_APPLICATION.'view/template/marketplace/installer.twig', entryNativeHtml());
    // The test supplies one extension XML; no unrelated core modifications run.
    entryWrite(DIR_SYSTEM.'modification.xml', '');
    require_once DIR_SYSTEM.'library/felice_countertop/admin_entry.php';
    require_once DIR_SYSTEM.'library/felice_countertop/placement.php';
    require_once DIR_APPLICATION.'controller/extension/module/felice_countertop.php';
    return $base;
}
class HplEntryRegistry {
    public $data = array();
    public function get($key) { return isset($this->data[$key]) ? $this->data[$key] : null; }
    public function set($key, $value) { $this->data[$key] = $value; }
    public function has($key) { return array_key_exists($key, $this->data); }
}
class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry = $registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class HplEntryUser {
    public $permissions;
    public $checks = array();
    public function __construct() {
        $this->permissions = array(
            'access:marketplace/installer' => true,
            'modify:marketplace/installer' => true,
            'access:extension/module/felice_countertop' => true,
            'modify:marketplace/modification' => true
        );
    }
    public function hasPermission($permission, $route) {
        $this->checks[] = array($permission, $route);
        return !empty($this->permissions[$permission.':'.$route]);
    }
}
class HplEntryUrl {
    public $prefix;
    public $calls = array();
    public function __construct($prefix) { $this->prefix = $prefix; }
    public function link($route, $args = '', $secure = false) {
        $this->calls[] = array($route, $args, $secure);
        return $this->prefix.'index.php?route='.$route.($args !== '' ? '&amp;'.str_replace('&', '&amp;', $args) : '');
    }
}
class HplEntryExtensions {
    public $installed = array('felice_countertop');
    public $reads = array();
    public $mutations = array();
    public $fail = false;
    public function getInstalled($type) {
        $this->reads[] = $type;
        if ($this->fail) throw new RuntimeException('Deliberate extension lookup failure');
        entryEqual($type, 'module', 'Unexpected extension type');
        return $this->installed;
    }
    public function __call($method, $args) {
        $this->mutations[] = array($method, $args);
        throw new RuntimeException('Rendering tried to change native extension state');
    }
}
class HplEntryMutationTrap {
    public $mutations = array();
    public function __call($method, $args) {
        $this->mutations[] = array($method, $args);
        throw new RuntimeException('Rendering attempted '.$method);
    }
}
class HplEntrySettings extends HplEntryMutationTrap {
    public $saved = array(
        'module_felice_countertop_status' => 0,
        'module_felice_countertop_category_id' => 87,
        'module_felice_countertop_hpl' => array('rates' => array('rough' => 477)),
        'module_felice_countertop_data' => array('legacy' => 'keep')
    );
    public $allowNativeMaintenance = false;
    public function editSettingValue($code, $key, $value) {
        $this->mutations[] = array($code, $key, $value);
        entryAssert($this->allowNativeMaintenance && $code === 'config' && $key === 'config_maintenance', 'Unexpected settings mutation');
    }
}
class HplEntryConfig {
    public $data = array('config_maintenance' => 0, 'module_felice_countertop_status' => 0);
    public function get($key) { return isset($this->data[$key]) ? $this->data[$key] : null; }
}
class HplEntryDocument { public $title; public function setTitle($title) { $this->title = $title; } }
class HplEntryLanguage { public function get($key) { return $key; } }
class HplEntryRedirect extends RuntimeException {}
class HplEntryResponse {
    public $output = '';
    public $location = '';
    public $headers = array();
    public function setOutput($output) { $this->output = $output; }
    public function addHeader($header) { $this->headers[] = $header; }
    public function redirect($url) {
        $this->location = $url;
        // Native Response::redirect terminates the request after sending Location.
        throw new HplEntryRedirect($url);
    }
}
class HplEntryModifications {
    public $xml;
    public function getModifications() { return array(array('status' => 1, 'xml' => $this->xml)); }
}
class HplEntryLoad {
    private $registry;
    public $models = array();
    public $controllers = array();
    public $views = array();
    public $languages = array();
    public $afterEvent = false;
    public function __construct($registry) { $this->registry = $registry; }
    public function language($route) { $this->languages[] = $route; }
    public function model($route) { $this->models[] = $route; }
    public function controller($route) {
        $this->controllers[] = $route;
        entryAssert(in_array($route, array('common/header', 'common/column_left', 'common/footer'), true), 'Rendering invoked an unexpected controller');
        return '<!-- native '.$route.' -->';
    }
    public function view($route, $data) {
        entryEqual($route, 'marketplace/installer', 'Unexpected native view');
        $this->views[] = array('route' => $route, 'data' => $data);
        // Template rendering is a boundary only: browser tests render this exact Twig.
        $output = entryNativeHtml();
        if ($this->afterEvent) {
            $controller = new ControllerExtensionModuleFeliceCountertop($this->registry);
            $controller->installerEntry($route, $data, $output);
        }
        return $output;
    }
}
class Log {
    private $path;
    public function __construct($filename) { $this->path = DIR_LOGS.$filename; }
    public function write($message) { file_put_contents($this->path, $message."\n", FILE_APPEND); }
}
function entryRegistry($options = array()) {
    $r = new HplEntryRegistry();
    $token = isset($options['token']) ? $options['token'] : 'entry-test-token';
    $r->data['request'] = (object)array('get' => array('route' => 'marketplace/installer', 'user_token' => $token), 'post' => array(), 'server' => array('REQUEST_METHOD' => 'GET'));
    $r->data['session'] = (object)array('data' => array('user_token' => $token, 'unrelated_session' => 'preserve'));
    $r->data['user'] = new HplEntryUser();
    $r->data['url'] = new HplEntryUrl(isset($options['prefix']) ? $options['prefix'] : 'https://felice.test/renamed-secret-admin/');
    $r->data['load'] = new HplEntryLoad($r);
    $r->data['model_setting_extension'] = new HplEntryExtensions();
    $r->data['model_setting_setting'] = new HplEntrySettings();
    $r->data['model_setting_event'] = new HplEntryMutationTrap();
    $r->data['model_user_user_group'] = new HplEntryMutationTrap();
    $r->data['db'] = new HplEntryMutationTrap();
    $r->data['document'] = new HplEntryDocument();
    $r->data['language'] = new HplEntryLanguage();
    $r->data['response'] = new HplEntryResponse();
    $r->data['config'] = new HplEntryConfig();
    if (array_key_exists('installed', $options) && !$options['installed']) $r->data['model_setting_extension']->installed = array('other_module');
    if (array_key_exists('moduleAccess', $options)) $r->data['user']->permissions['access:extension/module/felice_countertop'] = $options['moduleAccess'];
    if (array_key_exists('installerAccess', $options)) $r->data['user']->permissions['access:marketplace/installer'] = $options['installerAccess'];
    if (array_key_exists('installerModify', $options)) $r->data['user']->permissions['modify:marketplace/installer'] = $options['installerModify'];
    return $r;
}
function entryAssertReadOnly($r, $beforeSession, $beforeSettings, $beforePermissions) {
    foreach (array('model_setting_extension', 'model_setting_setting', 'model_setting_event', 'model_user_user_group', 'db') as $key) {
        entryEqual($r->data[$key]->mutations, array(), 'Entry rendering mutated '.$key);
    }
    entryEqual($r->data['session']->data, $beforeSession, 'Entry rendering changed session state');
    entryEqual($r->data['model_setting_setting']->saved, $beforeSettings, 'Entry rendering changed tariffs, activation or category settings');
    entryEqual($r->data['user']->permissions, $beforePermissions, 'Entry rendering changed permissions');
}
function entryRender($r, $output = null) {
    $session = $r->data['session']->data;
    $settings = $r->data['model_setting_setting']->saved;
    $permissions = $r->data['user']->permissions;
    $rendered = FeliceCountertopAdminEntry::inject($r, $output === null ? entryNativeHtml() : $output);
    entryAssertReadOnly($r, $session, $settings, $permissions);
    return $rendered;
}
