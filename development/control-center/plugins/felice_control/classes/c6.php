<?php
declare(strict_types=1);

/**
 * Isolated CLI exercise ONLY. The tree must be detached, with all competing
 * Control writers using control.lock. The native installer takes its own lock.
 * Neither advisory lock excludes a shell, a legacy entry point or another writer
 * ignoring the protocol. Do not activate this experiment on an online server.
 */
function fcc_c6_native(string $archive, array $approved): array
{
    fcc_store_assert(PHP_SAPI === 'cli' && defined('FCC_ISOLATED_C6') && FCC_ISOLATED_C6 === true,
        'Требуется изолированная проверка C6');
    $private = fcc_store_private_root();
    $plugin = fcc_hub_plugin_root();
    return fcc_store_exclusive($private, static function ($work) use ($archive, $approved, $private, $plugin) {
        $meta = fcc_inspect($archive, 'hub', $approved['release'], $approved['sha256']);
        $rel = 'felice_hub/classes/updater.php';
        $source = $plugin.'/classes/updater.php';
        $bridge = isset($meta['files'][$rel]);
        fcc_store_assert($bridge || $meta['release'] === '1.0.0', 'Неизвестный шаг перехода');
        fcc_store_assert(!function_exists('felice_hub_updater_sites_root') && !function_exists('felice_hub_updater_install'),
            'Нужен новый процесс без предварительно загруженного установщика');
        fcc_store_parents_safe($source, $plugin);
        fcc_store_parents_safe($work.'/lock', $private);
        fcc_store_parents_safe($work.'/last.json', $private);
        fcc_store_parents_safe($private.'/backups/updates/receipt.json', $private);
        if (fcc_hub_preflight_base($meta, $private, $plugin)) {
            return ['release'=>$meta['release'], 'changed'=>0];
        }
        fcc_hub_preparation_predecessor($meta,$private,$plugin);
        $expected = $bridge ? FCC_HUB_NATIVE_084 : FCC_HUB_PREPARED_084;
        fcc_store_assert(hash_file('sha256',$source) === $expected, 'Изменён штатный установщик');
        // Load the exact original on the first step, the exact prepared version on the second.
        require $source;
        fcc_store_assert((new ReflectionFunction('felice_hub_updater_install'))->getFileName() === $source
            && felice_hub_updater_private_root() === $private && felice_hub_updater_plugin_root() === $plugin,
            'Не совпадает расположение штатного установщика');
        fcc_store_assert(hash_file('sha256',$archive) === $approved['sha256']
            && !fcc_hub_preflight_base($meta,$private,$plugin), 'Изменения после проверки исходной версии');
        $result = felice_hub_updater_install($archive);
        $last = fcc_hub_last();
        fcc_store_assert(($last['id'] ?? null) === $result['id'] && $result['changed'] > 0
            && fcc_hub_preflight_base($meta,$private,$plugin), 'Не подтверждён результат установки C6');
        return $result;
    });
}
