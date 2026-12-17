<?php
declare(strict_types=1);

/** Navigation is static. A discovered directory never grants an update channel or a route. */
function fcc_sections(): array
{
    return [
        'hub'        => ['ХАБ', 'felice_hub', 'dashboard', 'fa-cubes'],
        'finance'    => ['Финансы', 'felice_finance', 'dashboard', 'fa-money'],
        'mail'       => ['Почта', 'felice_mail', 'mail', 'fa-envelope'],
        'messengers' => ['Мессенджеры', 'felice_messengers', 'inbox', 'fa-comments'],
        'catalog'    => ['Каталог', 'felice_catalog', 'catalog', 'fa-folder-open'],
        'other'      => ['Другие плагины', null, null, 'fa-puzzle-piece'],
    ];
}

/** Check each component, including intermediate directories. Never follow plugin links. */
function fcc_inventory_path(string $root, string $relative, bool $directory = false): ?string
{
    if (is_link($root) || !is_dir($root)) return null;
    $parts = explode('/', $relative);
    $last = count($parts) - 1;
    foreach ($parts as $index => $part) {
        if (!preg_match('/\A[A-Za-z0-9_][A-Za-z0-9_.-]*\z/D', $part)) return null;
        $root .= '/' . $part;
        if (is_link($root)) return null;
        if ($index < $last || $directory) {
            if (!is_dir($root)) return null;
        } elseif (!is_file($root)) return null;
    }
    return $root;
}

function fcc_inventory_read(string $root, string $relative): ?string
{
    $path = fcc_inventory_path($root, $relative);
    if ($path === null) return null;
    $limit = 4 * 1024 * 1024;
    $size = @filesize($path);
    if ($size === false || $size < 1 || $size > $limit) return null;
    $text = @file_get_contents($path, false, null, 0, $limit + 1);
    return is_string($text) && strlen($text) === $size ? $text : null;
}

function fcc_inventory_version($version): ?string
{
    return is_string($version) && preg_match('~\A[0-9][0-9A-Za-z._-]{0,89}\z~D', $version)
        ? $version : null;
}

function fcc_manifest_version(string $root, string $relative): ?string
{
    $json = fcc_inventory_read($root, $relative);
    if ($json === null) return null;
    $manifest = json_decode($json, true, 64);
    if (!is_array($manifest)) return null;
    return fcc_inventory_version($manifest['release'] ?? $manifest['version'] ?? null);
}

/** Extract only literal version strings. No require, include, eval or plugin database call. */
function fcc_inventory_plugin_version(string $plugin): ?string
{
    $plugins = dirname(__DIR__, 2);
    if (fcc_inventory_path($plugins, $plugin, true) === null) return null;
    if ($plugin === 'felice_hub') {
        return fcc_manifest_version(dirname(__DIR__, 4), 'felice_private/module_manifest.json');
    }
    if ($plugin === 'felice_catalog') {
        $text = fcc_inventory_read($plugins, $plugin . '/includes/catalog.php');
        $pattern = '~^\h*(?:public\h+)?const\h+VERSION\h*=\h*([\'"])([^\'"\r\n]+)\1\h*;~m';
        return is_string($text) && preg_match($pattern, $text, $match)
            ? fcc_inventory_version($match[2]) : null;
    }
    $version = fcc_manifest_version($plugins, $plugin . '/module_manifest.json')
        ?? fcc_manifest_version($plugins, $plugin . '/plugin.json');
    if ($version !== null) return $version;
    if (preg_match('~\Afelice_[a-z0-9_]+\z~D', $plugin)) {
        $text = fcc_inventory_read($plugins, $plugin . '/bootstrap.php');
        $constant = strtoupper($plugin) . '_VERSION';
        $declaration = '~^\h*(?:if\h*\(\h*!defined\h*\(\h*[\'"]%1$s[\'"]\h*\)\h*\)\h*)?'
            . 'define\h*\(\h*[\'"]%1$s[\'"]\h*,\h*([\'"])([^\'"\r\n]+)\1\h*\)\h*;~m';
        if (is_string($text) && preg_match(sprintf($declaration, $constant), $text, $match)) {
            return fcc_inventory_version($match[2]);
        }
    }
    $text = fcc_inventory_read($plugins, $plugin . '/VERSION');
    return is_string($text) ? fcc_inventory_version(trim($text)) : null;
}

/** Extra CRM folders are visible only as names and local versions. */
function fcc_other_plugins(): array
{
    $plugins = dirname(__DIR__, 2);
    if (is_link($plugins) || !is_dir($plugins)) return [];
    $skip = array_column(fcc_sections(), 1);
    $skip[] = 'felice_control';
    $skip[] = 'felice_transition';
    $rows = [];
    foreach (@scandir($plugins) ?: [] as $name) {
        if (!preg_match('/\A[A-Za-z0-9_][A-Za-z0-9_-]{0,127}\z/D', $name)
            || in_array($name, $skip, true)
            || fcc_inventory_path($plugins, $name, true) === null) continue;
        foreach (['modules', 'includes', 'menu.php', 'application_top.php', 'bootstrap.php',
                  'module_manifest.json', 'plugin.php', 'plugin.json'] as $marker) {
            $directory = $marker === 'modules' || $marker === 'includes';
            if (fcc_inventory_path($plugins, $name . '/' . $marker, $directory) === null) continue;
            $rows[] = ['plugin' => $name, 'version' => fcc_inventory_plugin_version($name)];
            break;
        }
    }
    return $rows;
}

/** installed indicates a local entry point, not runtime health, credentials or user permissions. */
function fcc_registry(): array
{
    $plugins = dirname(__DIR__, 2);
    $rows = [];
    foreach (fcc_sections() as $key => [$label, $plugin, $module]) {
        $route = $plugin !== null ? "$plugin/$module/index" : null;
        if ($plugin === null) {
            $installed = count(fcc_other_plugins()) > 0;
        } else {
            $base = "$plugin/modules/$module";
            $installed = fcc_inventory_path($plugins, $base . '/actions/index.php') !== null
                || ($key !== 'messengers' && fcc_inventory_path($plugins, $base . '/views/index.php') !== null);
        }
        $rows[$key] = [
            'label' => $label,
            'installed' => $installed,
            'version' => $plugin !== null && $installed ? fcc_inventory_plugin_version($plugin) : null,
            'route' => $route,
            'params' => '',
            'plugin' => $plugin,
            'channel' => $plugin !== null ? $key : null,
        ];
    }
    return $rows;
}

function fcc_admin($user): bool
{
    global $two_step_verification_info;
    if (!is_array($user) || !in_array($user['group_id'] ?? null, [0,'0'], true)
        || !defined('AVAILABLE_PLUGINS') || !in_array('felice_control', explode(',',AVAILABLE_PLUGINS), true)
        || !isset($_SESSION) || !is_array($_SESSION) || !function_exists('url_for')) return false;
    $uid = $user['id'] ?? null;
    $logged = $_SESSION['app_logged_users_id'] ?? null;
    if ((!is_int($uid) && !is_string($uid)) || !preg_match('/\A[1-9]\d*\z/', (string)$uid)
        || (!is_int($logged) && !is_string($logged)) || (string)$uid !== (string)$logged) return false;
    if (defined('CFG_ENABLE_GUEST_LOGIN') && CFG_ENABLE_GUEST_LOGIN == 1 && defined('CFG_GUEST_LOGIN_USER')
        && (string)$uid === (string)CFG_GUEST_LOGIN_USER) return false;
    if (defined('CFG_2STEP_VERIFICATION_ENABLED') && CFG_2STEP_VERIFICATION_ENABLED == 1) {
        $info = $_SESSION['two_step_verification_info'] ?? $two_step_verification_info ?? null;
        if (!is_array($info) || !in_array($info['is_checked'] ?? null, [1,'1',true], true)) return false;
    }
    return true;
}

/** Friendly names and vetted destinations. Unknown folders remain read-only. */
function fcc_extra_info(string $plugin): array
{
    $map = [
        'felice_1c_center'=>['Обмен с 1С','center'],
        'felice_notifications'=>['Оповещения','dashboard'],
        'felice_reports'=>['Отчёты','reports'],
        'felice_wamm'=>['WAMM','admin'],
        'felice_reverse_login'=>['Reverse Login','dashboard'],
        'felice_menu_manager'=>['Управление меню','menu'],
        'felice_db_admin'=>['Администрирование БД','db'],
        'stock_transform'=>['Сборка и расформирование','stock_transform'],
        'zakup'=>['Закупки',null],
    ];
    [$label,$module] = $map[$plugin] ?? [$plugin,null];
    if (!$module || !fcc_enabled($plugin)) return [$label,null];
    $path = "$plugin/modules/$module";
    $found = fcc_inventory_path(dirname(__DIR__,2), $path.'/actions/index.php')
        ?? fcc_inventory_path(dirname(__DIR__,2), $path.'/views/index.php');
    return [$label, $found === null ? null : "$plugin/$module/index"];
}
