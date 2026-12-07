<?php
require_once('plugins/felice_catalog/includes/catalog.php');
if (empty($app_user['id']) || (int)$app_user['group_id'] !== 0) { http_response_code(403); echo 'Только администратор.'; exit; }
if (empty($_SESSION['felice_catalog_setup_token'])) $_SESSION['felice_catalog_setup_token'] = bin2hex(random_bytes(32));
if (empty($_SESSION['felice_catalog_token'])) $_SESSION['felice_catalog_token'] = bin2hex(random_bytes(32));
$felice_catalog_setup_error='';
$felice_catalog_setup_success='';
$felice_catalog_migration_stats=null;
try {
    if (($_SERVER['REQUEST_METHOD']??'') === 'POST') {
        $token = isset($_POST['token']) ? $_POST['token'] : '';
        if (!is_string($token) || !hash_equals($_SESSION['felice_catalog_setup_token'],$token)) throw new RuntimeException('Неверный токен формы. Обновите страницу.');
        $action = isset($_POST['setup_action']) ? (string)$_POST['setup_action'] : '';
        if ($action === 'install') {
            $felice_catalog_migration_stats=felice_catalog::install();
            $felice_catalog_setup_success='Felice Catalog 0.10.37: структура проверена. Новые товары подгруппы автоматически переходят в «Не посчитано» при подтверждении; исходные результаты не изменяются.';
        } elseif ($action === 'save') {
            felice_catalog::save_config(isset($_POST['cfg'])?$_POST['cfg']:array());
            $felice_catalog_setup_success='Настройки полей, названий колонок и меню сохранены.';
        } elseif ($action === 'save_access') {
            felice_catalog::save_access_matrix(isset($_POST['access'])?$_POST['access']:array());
            $felice_catalog_setup_success='Права Felice Catalog сохранены.';
        } elseif ($action === 'install_site_endpoint') {
            felice_catalog::install_site_sync_endpoint();
            $felice_catalog_setup_success='Публичный endpoint установлен в корень CRM. Каталог /plugins можно и нужно оставлять закрытым для прямого HTTP-доступа.';
        } elseif ($action === 'save_site_sync') {
            felice_catalog::save_config(array('site_sync_enabled'=>!empty($_POST['site_sync_enabled'])?1:0));
            $felice_catalog_setup_success='Настройки синхронизации сайта сохранены.';
        } elseif ($action === 'regenerate_site_token') {
            felice_catalog::regenerate_site_sync_token();
            $felice_catalog_setup_success='Создан новый токен синхронизации. Старый токен сразу перестал действовать — обновите его в OpenCart.';
        } elseif ($action === 'import_legacy') {
            // Compatibility with a bookmarked/form-cached 0.3 setup page. 0.5 does
            // not import categories: it reads 25/26 and 27/233/237 live.
            felice_catalog::import_legacy();
            $felice_catalog_setup_success='Импорт больше не требуется: дерево уже использует штатные категории CRM напрямую.';
        } else throw new InvalidArgumentException('Неизвестное действие настройки.');
    }
} catch (Throwable $e) {
    error_log('Felice Catalog setup: '.$e->getMessage());
    $felice_catalog_setup_error=$e->getMessage();
}
$felice_catalog_setup_installed=felice_catalog::installed()&&felice_catalog::inv_installed();
$felice_catalog_setup_cfg=felice_catalog::config();
$felice_catalog_setup_fields=felice_catalog::fields(27);
$felice_catalog_setup_customer_fields=felice_catalog::fields(33);
$felice_catalog_setup_order_fields=felice_catalog::fields(36);
$felice_catalog_setup_order_line_fields=felice_catalog::fields(37);
$felice_catalog_setup_category_image_fields=felice_catalog::image_fields((int)$felice_catalog_setup_cfg['legacy_category_entity']);
$felice_catalog_setup_subcategory_image_fields=felice_catalog::image_fields((int)$felice_catalog_setup_cfg['legacy_subcategory_entity']);
$felice_catalog_setup_tabs=felice_catalog::form_tabs(27);
$felice_catalog_setup_groups=felice_catalog::access_groups();
$felice_catalog_setup_permissions=felice_catalog::permission_keys();
$felice_catalog_setup_access=array();
foreach($felice_catalog_setup_groups as $gid=>$name)$felice_catalog_setup_access[$gid]=felice_catalog::rights($gid);

$felice_catalog_site_sync_endpoint=felice_catalog::site_sync_endpoint_url();

$felice_catalog_site_sync_status=felice_catalog::site_sync_endpoint_status();
