<?php
declare(strict_types=1);

define('AVAILABLE_PLUGINS', 'felice_control');

function registry_check(bool $ok, string $test): void
{
    if (!$ok) throw new RuntimeException($test);
}

function registry_fixture(string $path, string $content): void
{
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0700, true);
    registry_check(file_put_contents($path, $content) === strlen($content), "Fixture $path");
}

function url_for(string $route, string $params = ''): string
{
    return $route . ($params !== '' ? '?' . $params : '');
}

function registry_menu(string $source, $app_user): array
{
    $app_plugin_menu = ['menu' => [['title' => 'CRM']]];
    $_SESSION['app_logged_users_id'] = $app_user['id'] ?? null;
    require $source . '/menu.php';
    registry_check($app_plugin_menu['menu'][0] === ['title' => 'CRM'], 'Preserve the existing menu');
    return array_slice($app_plugin_menu['menu'], 1);
}

$site = sys_get_temp_dir() . '/fcc-registry-' . bin2hex(random_bytes(8));
$plugins = $site . '/crm/plugins';
$control = $plugins . '/felice_control';
registry_check(mkdir($site, 0700), 'Isolated directory');
try {
    mkdir($control . '/classes', 0700, true);
    foreach (['classes/registry.php', 'menu.php'] as $file) {
        registry_check(copy(dirname(__DIR__) . '/plugins/felice_control/' . $file, "$control/$file"), $file);
    }

    foreach ([null, [], ['id' => 1], ['group_id' => 0], ['id' => 1, 'group_id' => 3],
              ['id' => 0, 'group_id' => 0], ['id' => '1x', 'group_id' => 0],
              ['id' => 1, 'group_id' => false], ['id' => 1, 'group_id' => '00']] as $user) {
        registry_check(registry_menu($control, $user) === [], 'Hide menu unless explicitly admin');
    }
    $sections = [
        'hub' => ['ХАБ', 'felice_hub/dashboard/index', '0.9.81'],
        'finance' => ['Финансы', 'felice_finance/dashboard/index', '0.6.6.2'],
        'mail' => ['Почта', 'felice_mail/mail/index', '0.2.50.3'],
        'messengers' => ['Мессенджеры', 'felice_messengers/inbox/index', '0.1.0'],
        'catalog' => ['Каталог', 'felice_catalog/catalog/index', '0.10.38'],
        'other' => ['Другие плагины', null, null],
    ];
    $route = 'felice_control/control_center/index';
    foreach ([['id' => 1, 'group_id' => 0], ['id' => '42', 'group_id' => '0']] as $user) {
        $menu = registry_menu($control, $user);
        registry_check(count($menu) === 1 && $menu[0]['title'] === 'FELICE Control'
            && $menu[0]['url'] === $route, 'Standalone admin menu without HUB');
        registry_check(array_column($menu[0]['submenu'], 'title') === array_column($sections, 0), 'Labels');
        registry_check(array_column($menu[0]['submenu'], 'url') === array_map(
            static fn($key) => "$route?section=$key", array_keys($sections)
        ), 'Links to independent Control sections');
    }
    $empty = fcc_registry();
    registry_check(array_keys($empty) === array_keys($sections), 'Stable registry keys');
    foreach ($empty as $key => $row) {
        registry_check(!$row['installed'] && $row['version'] === null, "Absent $key");
    }
    registry_check(fcc_other_plugins() === [], 'Control must not discover itself');

    $trap = "<?php\nthrow new RuntimeException('Executed plugin code');\n";
    registry_fixture("$plugins/felice_mail/modules/mail/actions/index.php", $trap);
    registry_fixture("$plugins/felice_mail/bootstrap.php",
        $trap . "if(!defined('FELICE_MAIL_VERSION')) define('FELICE_MAIL_VERSION','0.2.50.3');");
    registry_fixture("$plugins/felice_messengers/modules/inbox/views/index.php", $trap);
    $partial = fcc_registry();
    registry_check($partial['mail']['installed'] && !$partial['hub']['installed'], 'Mail without HUB');
    registry_check(!$partial['messengers']['installed'], 'Inbox requires the action');

    registry_fixture("$site/felice_private/module_manifest.json", '{"release":"0.9.81"}');
    registry_fixture("$plugins/felice_hub/modules/dashboard/actions/index.php", $trap);
    registry_fixture("$plugins/felice_finance/modules/dashboard/views/index.php", $trap);
    registry_fixture("$plugins/felice_finance/module_manifest.json", '{"version":"0.6.6.2"}');
    registry_fixture("$plugins/felice_messengers/modules/inbox/actions/index.php", $trap);
    registry_fixture("$plugins/felice_messengers/module_manifest.json", '{"version":"0.1.0"}');
    registry_fixture("$plugins/felice_catalog/modules/catalog/actions/index.php", $trap);
    registry_fixture("$plugins/felice_catalog/includes/catalog.php",
        $trap . "class Catalog {\n    const VERSION = '0.10.38';\n}");
    registry_fixture("$plugins/felice_notifications/modules/dashboard/actions/index.php", $trap);
    registry_fixture("$plugins/felice_notifications/bootstrap.php",
        $trap . "if (!defined('FELICE_NOTIFICATIONS_VERSION')) define('FELICE_NOTIFICATIONS_VERSION','0.5.8');");
    registry_fixture("$plugins/felice_reports/VERSION", "0.1.0\n");
    registry_fixture("$plugins/felice_reports/menu.php", $trap);
    registry_fixture("$plugins/other-1/plugin.json", '{"version":"1.0.0-beta.2","route":"not/allowed"}');
    registry_fixture("$plugins/other-2/module_manifest.json", '{"version":"1<script>"}');
    registry_fixture("$plugins/other-3/plugin.json", '{');
    registry_fixture("$plugins/other-4/menu.php", $trap);
    registry_fixture("$plugins/.hidden/menu.php", $trap);
    registry_fixture("$plugins/bad name/menu.php", $trap);
    registry_fixture("$plugins/assets/index.php", $trap);
    symlink("$plugins/felice_mail", "$plugins/linked");
    symlink("$site/felice_private/module_manifest.json", "$plugins/other-4/module_manifest.json");
    registry_check(fcc_other_plugins() === [
        ['plugin' => 'felice_notifications', 'version' => '0.5.8'],
        ['plugin' => 'felice_reports', 'version' => '0.1.0'],
        ['plugin' => 'other-1', 'version' => '1.0.0-beta.2'],
        ['plugin' => 'other-2', 'version' => null],
        ['plugin' => 'other-3', 'version' => null],
        ['plugin' => 'other-4', 'version' => null],
    ], 'Read-only inventory of local plugin metadata');
    $registry = fcc_registry();
    foreach ($sections as $key => [$label, $module, $version]) {
        $plugin = $module === null ? null : explode('/', $module)[0];
        registry_check($registry[$key] === [
            'label' => $label, 'installed' => true, 'version' => $version, 'route' => $module,
            'params' => '', 'plugin' => $plugin, 'channel' => $module === null ? null : $key,
        ], "Installed $key");
    }
    rename("$plugins/felice_messengers/modules", "$site/linked_modules");
    symlink("$site/linked_modules", "$plugins/felice_messengers/modules");
    registry_check(!fcc_registry()['messengers']['installed'], 'Reject intermediate symlink');
    registry_check(fcc_inventory_path($plugins, '../plugins/felice_mail', true) === null, 'Traversal');
    echo "OK registry and admin menu\n";
} finally {
    $files = new RecursiveDirectoryIterator($site, FilesystemIterator::SKIP_DOTS);
    foreach (new RecursiveIteratorIterator($files, RecursiveIteratorIterator::CHILD_FIRST) as $item) {
        if ($item->isLink() || !$item->isDir()) unlink($item->getPathname());
        else rmdir($item->getPathname());
    }
    rmdir($site);
}
