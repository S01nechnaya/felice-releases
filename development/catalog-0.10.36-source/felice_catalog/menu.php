<?php
require_once('plugins/felice_catalog/includes/catalog.php');

if (!empty($app_user['id']) && felice_catalog::can_view()) {
    $fc_cfg = felice_catalog::config();
    // In native mode the standard entity-27 menu item is rewritten by layout_bottom.php,
    // so a duplicate Felice item is deliberately not added.
    if (($fc_cfg['menu_mode'] ?? 'native') !== 'native') {
        $app_plugin_menu['menu'][] = array(
            'title' => trim((string)($fc_cfg['menu_title'] ?? 'Номенклатура Felice')) ?: 'Номенклатура Felice',
            'url' => url_for('felice_catalog/catalog/index'),
            'class' => 'fa-folder-open'
        );
    }
}

if (!empty($app_user['id']) && (int)$app_user['group_id'] === 0) {
    $app_plugin_menu['menu'][] = array(
        'title' => 'Felice Catalog — настройка',
        'url' => url_for('felice_catalog/catalog/setup'),
        'class' => 'fa-cogs'
    );
}
