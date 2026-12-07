<?php
/**
 * Felice Catalog 0.10.0 - protected server-to-server Felice Integration API.
 * Direct endpoint; intentionally does not start a user session. Write operations require the same protected API token.
 */
// A server-to-server endpoint must never mix PHP warnings/notices with JSON or image bytes.
// Keep diagnostics in the PHP/server log while guaranteeing a clean HTTP payload.
@ini_set('display_errors', '0');
$felice_api_parent_buffer_level = ob_get_level();
ob_start();

$root = dirname(__DIR__, 2);
chdir($root);
if (!defined('IS_CRON')) define('IS_CRON', true);
require 'includes/application_core.php';
@ini_set('display_errors', '0');
require_once 'plugins/felice_catalog/includes/catalog.php';
require_once 'plugins/felice_catalog/includes/integration.php';

$clean_output = static function() use ($felice_api_parent_buffer_level) {
    while (ob_get_level() > $felice_api_parent_buffer_level) {
        @ob_end_clean();
    }
};

$reply = static function($status, $payload) use ($clean_output) {
    $clean_output();
    http_response_code((int)$status);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store, no-cache, must-revalidate, max-age=0');
    header('Pragma: no-cache');
    header('X-Content-Type-Options: nosniff');
    echo json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
};

try {
    $cfg = felice_catalog::config();
    if (empty($cfg['site_sync_enabled'])) $reply(403, array('error'=>'Синхронизация сайта отключена в Felice Catalog.'));

    $token = '';
    foreach (array('HTTP_X_FELICE_CATALOG_TOKEN','HTTP_AUTHORIZATION','REDIRECT_HTTP_AUTHORIZATION') as $k) {
        if (empty($_SERVER[$k])) continue;
        $v = trim((string)$_SERVER[$k]);
        if ($k !== 'HTTP_X_FELICE_CATALOG_TOKEN' && preg_match('/^Bearer\s+(.+)$/i', $v, $m)) $v = trim($m[1]);
        $token = $v;
        if ($token !== '') break;
    }
    if (!felice_catalog::site_sync_authorized($token)) $reply(403, array('error'=>'Доступ запрещён.'));

    $action = isset($_GET['action']) ? (string)$_GET['action'] : 'ping';
    if ($action === 'product_image') {
        $img = felice_integration_api::product_image(isset($_GET['id'])?(int)$_GET['id']:0, isset($_GET['field'])?(int)$_GET['field']:0, isset($_GET['index'])?(int)$_GET['index']:0);
        if (!$img) $reply(404, array('error'=>'Изображение товара не найдено.'));
        $clean_output(); http_response_code(200); header('Content-Type: '.(string)$img['mime']); header('Content-Length: '.(int)$img['bytes']); header('Cache-Control: private, max-age=300'); header('X-Content-Type-Options: nosniff'); header('ETag: "'.(string)$img['hash'].'"'); readfile($img['file_path']); exit;
    }
    if ($action === 'catalog_export') $reply(200, felice_integration_api::catalog_export());
    if ($action === 'customers_export') $reply(200, felice_integration_api::customers_export());
    if ($action === 'order_upsert') {
        if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') $reply(405,array('error'=>'Для order_upsert требуется POST.'));
        $raw=file_get_contents('php://input'); if($raw===false || strlen($raw)>2097152) $reply(413,array('error'=>'Слишком большой запрос.'));
        $body=json_decode((string)$raw,true); if(!is_array($body)) $reply(400,array('error'=>'Некорректный JSON.'));
        $reply(200,array_merge(array('api'=>'felice_integration','api_version'=>3),felice_integration_api::order_upsert($body)));
    }
    if ($action === 'group_image') {
        $gid = isset($_GET['group_id']) ? (string)$_GET['group_id'] : '';
        if (!ctype_digit($gid) || (int)$gid < 1) $reply(400, array('error'=>'Некорректная группа.'));
        $img = felice_catalog::site_sync_group_image((int)$gid, true);
        if (empty($img['present']) || empty($img['file_path']) || !is_file($img['file_path'])) $reply(404, array('error'=>'Изображение группы не найдено.'));
        $clean_output();
        http_response_code(200);
        header('Content-Type: '.(string)$img['mime']);
        header('Content-Length: '.(int)$img['bytes']);
        header('Cache-Control: private, max-age=300');
        header('X-Content-Type-Options: nosniff');
        header('ETag: "'.(string)$img['hash'].'"');
        header("Content-Disposition: inline; filename*=UTF-8''".rawurlencode((string)$img['filename']));
        readfile($img['file_path']);
        exit;
    }
    if ($action === 'ping') {
        $schema = felice_catalog::site_sync_schema();
        $reply(200, array(
            'ok'=>true,
            'api'=>'felice_catalog_native_features',
            'api_version'=>1,
            'catalog_version'=>felice_catalog::VERSION,
            'schema_hash'=>$schema['schema_hash'],
            'groups'=>count($schema['groups']),
            'fields'=>count($schema['fields']),
            'generated_at'=>time(),
        ));
    }
    if ($action === 'schema') $reply(200, felice_catalog::site_sync_schema());
    if ($action === 'products') {
        if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') $reply(405, array('error'=>'Для products требуется POST.'));
        $raw = file_get_contents('php://input');
        if ($raw === false || strlen($raw) > 131072) $reply(413, array('error'=>'Слишком большой запрос.'));
        $body = json_decode((string)$raw, true);
        $ids = is_array($body) && isset($body['ids']) && is_array($body['ids']) ? $body['ids'] : array();
        $reply(200, felice_catalog::site_sync_products($ids));
    }
    $reply(400, array('error'=>'Неизвестная операция.'));
} catch (InvalidArgumentException $e) {
    $reply(400, array('error'=>$e->getMessage()));
} catch (Throwable $e) {
    error_log('Felice Catalog public sync: '.$e->getMessage());
    $reply(500, array('error'=>'Внутренняя ошибка Felice Catalog.'));
}
