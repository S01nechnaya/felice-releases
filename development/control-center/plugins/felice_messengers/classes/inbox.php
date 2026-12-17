<?php
declare(strict_types=1);

/** CRM navigation only. No chat content, phone numbers, tokens, sync or delivery. */
final class FeliceMessengersInbox
{
    private static function enabled(string $plugin): bool
    {
        return defined('AVAILABLE_PLUGINS') && is_string(AVAILABLE_PLUGINS)
            && in_array($plugin, explode(',', AVAILABLE_PLUGINS), true);
    }

    private static function number($value, bool $zero = false): ?int
    {
        if (!is_string($value) && !is_int($value)) return null;
        $text = (string) $value;
        $id = (int) $text;
        return (string) $id === $text && ($zero ? $id >= 0 : $id > 0) ? $id : null;
    }

    public static function signedIn(): bool
    {
        global $app_user, $two_step_verification_info;
        if (!self::enabled('felice_messengers') || !defined('DIR_FS_CATALOG')
            || !function_exists('url_for') || !is_array($app_user) || !isset($_SESSION)
            || !is_array($_SESSION)) return false;
        $uid = self::number($app_user['id'] ?? null);
        if ($uid === null || $uid !== self::number($_SESSION['app_logged_users_id'] ?? null)
            || self::number($app_user['group_id'] ?? null, true) === null) return false;
        if (defined('CFG_ENABLE_GUEST_LOGIN') && CFG_ENABLE_GUEST_LOGIN == 1
            && defined('CFG_GUEST_LOGIN_USER') && $uid === (int) CFG_GUEST_LOGIN_USER) return false;
        if (defined('CFG_2STEP_VERIFICATION_ENABLED') && CFG_2STEP_VERIFICATION_ENABLED == 1) {
            $check = $_SESSION['two_step_verification_info'] ?? $two_step_verification_info ?? null;
            if (!is_array($check) || !in_array($check['is_checked'] ?? null, [true, 1, '1'], true)) return false;
        }
        return true;
    }

    /** All paths are constants from this plugin, never request parameters. */
    private static function file(string $plugin, string $relative): ?string
    {
        if (!self::enabled($plugin)) return null;
        $path = dirname(__DIR__, 2);
        foreach (explode('/', $plugin . '/' . $relative) as $component) {
            $path .= '/' . $component;
            if (is_link($path)) return null;
        }
        return is_file($path) && is_readable($path) ? $path : null;
    }

    private static function route(string $plugin, string $module, array $params = []): ?string
    {
        foreach (['actions', 'views'] as $folder) {
            if (self::file($plugin, "modules/$module/$folder/index.php") === null) return null;
        }
        return url_for("$plugin/$module/index", http_build_query($params, '', '&', PHP_QUERY_RFC3986), true);
    }

    /**
     * V086 and V092 constructors run DDL and seed rights. Avoid them. Only project
     * account labels under the reviewed V086 policy, leaving all actions to HUB.
     * A user-level denial must take precedence over a group-level grant.
     */
    private static function allowed($db, int $user, int $group): bool
    {
        if ($group === 0) return true;
        $statement = $db->prepare(
            "SELECT scope_type, permission_code, allowed FROM hub_acl
               WHERE ((scope_type='user' AND scope_id=?) OR (scope_type='group' AND scope_id=?))
                 AND permission_code IN ('layer_avito','avito_view_messenger')
                 AND EXISTS (SELECT 1 FROM hub_access_settings
                              WHERE setting_key='acl_enabled' AND BINARY setting_value='1')"
        );
        if (!$statement) return false;
        try {
            if (!$statement->bind_param('ii', $user, $group) || !$statement->execute()) return false;
            $result = $statement->get_result();
            if (!$result) return false;
            $permissions = [];
            while ($row = $result->fetch_assoc()) {
                $permissions[$row['scope_type']][$row['permission_code']] = (string) $row['allowed'];
            }
            foreach (['layer_avito', 'avito_view_messenger'] as $key) {
                if (($permissions['user'][$key] ?? $permissions['group'][$key] ?? '0') !== '1') return false;
            }
            return true;
        } finally {
            $statement->close();
        }
    }

    /**
     * Only local account IDs and enumerated business labels leave the database.
     * Do not retrieve a raw name, customer record, credential or connection JSON.
     */
    private static function avito(): array
    {
        global $app_user;
        $acl = self::file('felice_hub', 'classes/hub_v086/access.php');
        $config = self::file('felice_hub', 'classes/hub_v080/db.php');
        if (!$acl || !$config || !self::route('felice_hub', 'marketing_center')) return [];
        // If HUB changes its permissions, hide account shortcuts pending review.
        if (hash_file('sha256', $acl) !== '516e14481488a5779ca6712387dd1f2f7ac41c7f2898f5b7a1a939fc3926a02e') return [];
        $db = null;
        $driver = null;
        $mode = null;
        try {
            require_once $config;
            if (class_exists('mysqli_driver', false)) {
                $driver = new mysqli_driver();
                $mode = $driver->report_mode;
            }
            $db = FeliceHub080Db::connect();
            if (!self::allowed($db, (int) $app_user['id'], (int) $app_user['group_id'])) return [];
            $rows = $db->query(
                "SELECT a.id,
                        CASE WHEN p.account_role='sandbox' THEN 'sandbox'
                             WHEN LOWER(TRIM(a.name))='фабрика мебели' THEN 'factory'
                             WHEN LOWER(TRIM(a.name)) IN ('феличепро','феличе про') THEN 'pro'
                             ELSE 'account' END AS label
                   FROM hub_accounts a
                   JOIN hub_source_connections c ON c.account_id=a.id AND c.source_code='avito'
                        AND c.connector_type='avito_live_api'
                   LEFT JOIN hub_avito_account_policy p ON p.account_id=a.id
                  WHERE a.source_code='avito' AND a.enabled=1
                    AND CASE WHEN JSON_VALID(c.settings_json)
                          THEN JSON_UNQUOTE(JSON_EXTRACT(c.settings_json,'$.avito_user_id'))
                          ELSE '' END REGEXP '^[1-9][0-9]*$'
                  ORDER BY a.id"
            );
            if (!$rows) return [];
            $accounts = [];
            $labels = ['sandbox'=>'Тестовый аккаунт', 'factory'=>'Фабрика мебели', 'pro'=>'ФеличеПРО'];
            while ($row = $rows->fetch_assoc()) {
                $id = self::number($row['id'] ?? null);
                if (!$id) continue;
                $link = self::route('felice_hub', 'marketing_center', [
                    'tab'=>'avito', 'avito_view'=>'messages', 'avito_queue'=>'all',
                    'messenger_screen'=>'list', 'avito_account'=>$id,
                ]);
                if (!$link) continue;
                $accounts[$id] = [
                    'title'=>($labels[$row['label'] ?? ''] ?? 'Аккаунт') . ' · №' . $id,
                    'url'=>$link,
                ];
            }
            return array_values($accounts);
        } catch (Throwable $error) {
            return [];
        } finally {
            if ($db) $db->close();
            if ($driver && $mode !== null) $driver->report_mode = $mode;
        }
    }

    /** The CRM loads each registered plugin before running this action. */
    public static function sections(): array
    {
        if (!self::signedIn()) return [];
        $notifications = $chat = $wamm = $settings = null;
        try {
            if (self::enabled('felice_notifications') && class_exists('FeliceNotifications', false)
                && FeliceNotifications::fullAuth()) {
                $notifications = self::route('felice_notifications', 'profile');
                if (class_exists('FeliceNotificationsSettings', false)
                    && FeliceNotificationsSettings::bool_value('chat_button_enabled', true)) {
                    $chat = self::route('felice_notifications', 'chat');
                }
            }
        } catch (Throwable $error) { /* A missing optional integration cannot block another. */ }
        try {
            if (self::enabled('felice_wamm') && class_exists('FeliceWamm', false)
                && FeliceWamm::fullAuth()) {
                $wamm = self::route('felice_wamm', 'profile');
                if (FeliceWamm::isAdmin()) $settings = self::route('felice_wamm', 'admin');
            }
        } catch (Throwable $error) { /* No fallback admin links. */ }
        return ['accounts'=>self::avito(), 'chat'=>$chat, 'notifications'=>$notifications,
                'wamm'=>$wamm, 'settings'=>$settings];
    }
}
