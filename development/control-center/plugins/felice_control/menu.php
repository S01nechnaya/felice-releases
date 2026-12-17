<?php
/** Rukovoditel registers this plugin independently, also when the HUB is absent. */
require_once __DIR__ . '/classes/registry.php';
if (!fcc_admin($app_user ?? null)) return;
$fccMenu = [];
foreach (fcc_sections() as $fccKey => $fccSection) {
    $fccMenu[] = [
        'title' => $fccSection[0],
        'url' => url_for('felice_control/control_center/index', 'section=' . $fccKey),
        'class' => $fccSection[3],
    ];
}
$app_plugin_menu['menu'][] = [
    'title' => 'FELICE Control',
    'url' => url_for('felice_control/control_center/index'),
    'class' => 'fa-cogs',
    'submenu' => $fccMenu,
];
unset($fccMenu, $fccKey, $fccSection);
