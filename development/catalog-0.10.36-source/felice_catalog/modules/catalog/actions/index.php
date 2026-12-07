<?php
require_once('plugins/felice_catalog/includes/catalog.php');
require_once('plugins/felice_catalog/includes/pricelist.php');
if (empty($app_user['id'])) { http_response_code(403); echo 'Требуется вход в систему.'; exit; }
if (!felice_catalog::can_view()) { http_response_code(403); echo 'Нет доступа к Felice Catalog.'; exit; }
$felice_catalog_installed = felice_catalog::installed();
$felice_catalog_config = felice_catalog::config();
$felice_catalog_rights = felice_catalog::rights();
$felice_catalog_rights['edit_location'] = felice_catalog::inv_can_change_location();
$felice_catalog_is_admin = ((int)($app_user['group_id']??-1)===0);
$felice_catalog_labels = felice_catalog::column_labels();
$felice_catalog_native_url = url_for('items/items','path=27&fc_native=1');
if (empty($_SESSION['felice_catalog_token'])) $_SESSION['felice_catalog_token'] = bin2hex(random_bytes(32));
$felice_catalog_token = $_SESSION['felice_catalog_token'];

$felice_catalog_available_columns = felice_catalog::available_columns();
$felice_catalog_user_columns = felice_catalog::user_columns($felice_catalog_available_columns);
$felice_catalog_tree_state = felice_catalog::tree_state();
$felice_catalog_user_preferences = felice_catalog::user_preferences();
$felice_catalog_manufacturers = felice_catalog::manufacturer_filter_options();
$felice_catalog_invoice_add = felice_catalog::can_add_to_invoice();
$felice_catalog_basket = array('enabled'=>false,'endpoint'=>'','token'=>'');
if (felice_catalog::avk_basket_available()) {
    try {
        require_once('plugins/avk/includes/basket_checkout.php');
        if (class_exists('avk_basket_checkout') && is_callable(array('avk_basket_checkout','token'))) {
            $felice_catalog_basket = array(
                'enabled'=>true,
                'endpoint'=>url_for('avk/avk/index'),
                'token'=>avk_basket_checkout::token(),
            );
        }
    } catch (Throwable $e) {
        error_log('Felice Catalog basket integration: '.$e->getMessage());
    }
}

$felice_catalog_can_export_price = felice_catalog_pricelist::can_export();
