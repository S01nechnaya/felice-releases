<?php
declare(strict_types=1);

require_once __DIR__.'/registry.php';
require_once __DIR__.'/storage.php';
require_once __DIR__.'/transport.php';
require_once __DIR__.'/generic.php';
require_once __DIR__.'/hub_adapter.php';
require_once __DIR__.'/health.php';

const FCC_VERSION = '1.0.0-dev.1';
const FCC_GITHUB = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/';
const FCC_ROUTE = 'felice_control/control_center/index';

function fcc_enabled(string $plugin): bool
{
    return defined('AVAILABLE_PLUGINS') && in_array($plugin, explode(',', AVAILABLE_PLUGINS), true);
}

function fcc_work(bool $create = false): string
{
    $dir = fcc_store_private_root();
    foreach (['', '/.felice_updater', '/control'] as $name) {
        $dir .= $name;
        fcc_store_assert(!is_link($dir) && (!file_exists($dir) || is_dir($dir)), 'Проверьте закрытый каталог обновлений');
        if ($create) fcc_store_make_dir($dir);
    }
    return $dir;
}

function fcc_json(string $root, string $relative): ?array
{
    $text = fcc_inventory_read($root, $relative);
    $row = $text === null ? null : json_decode($text, true);
    return is_array($row) ? $row : null;
}

function fcc_generic_modules(): array
{
    return ['finance','mail','messengers','catalog'];
}

function fcc_defaults(): array
{
    $urls = [];
    foreach (['hub', ...fcc_generic_modules()] as $key) {
        $urls[$key] = $key === 'messengers' ? '' : FCC_GITHUB.'main/latest-'.$key.'.json';
    }
    return $urls;
}

function fcc_feeds(): array
{
    $urls = fcc_defaults();
    $legacy = fcc_json(fcc_work(), 'feed.json')['url'] ?? null;
    $saved = fcc_json(fcc_work(), 'feeds_v2.json') ?? [];
    foreach ($urls as $key => $unused) {
        if (is_string($legacy) && str_ends_with($legacy, '/latest-'.$key.'.json')) $urls[$key] = $legacy;
        if (is_string($saved[$key] ?? null)) $urls[$key] = $saved[$key];
    }
    return $urls;
}

/** All redirects, feeds and downloads stay in this repository. No arbitrary direct downloads. */
function fcc_github_url(string $url, ?string $channel = null): void
{
    $path = $channel === null ? '(?:releases/[A-Za-z0-9_-][A-Za-z0-9_.-]*\.tar\.gz|latest-[A-Za-z0-9_.-]+\.json)'
        : 'latest-'.preg_quote($channel, '~').'(?:-[A-Za-z0-9_-]+)?\.json';
    fcc_store_assert(strlen($url) <= 1024 && !str_contains($url,'..')
        && preg_match('~\A'.preg_quote(FCC_GITHUB,'~').'(?:main|[a-f0-9]{40})/'.$path.'\z~D', $url),
        'Нужен адрес файла выбранного модуля в репозитории FELICE на GitHub');
}

function fcc_history(string $channel): array
{
    $index = fcc_json(dirname(__DIR__), 'history/versions.json');
    if (($index['schema'] ?? '') !== 'felice.control.history.v1') return [];
    $result = [];
    foreach ($index['channels'][$channel] ?? [] as $row) {
        if (!is_array($row) || !is_string($row['url'] ?? null)
            || !is_string($row['sha256'] ?? null) || !preg_match('/\A[a-f0-9]{64}\z/', $row['sha256'])
            || !fcc_inventory_version($row['release'] ?? null) || !fcc_inventory_version($row['base_release'] ?? null)
            || !is_string($row['archive'] ?? null) || basename($row['url']) !== $row['archive']
            || !str_ends_with($row['url'], '.tar.gz') || str_starts_with($row['url'], FCC_GITHUB.'main/')) continue;
        try { fcc_github_url($row['url']); } catch (RuntimeException $e) { continue; }
        $result[] = $row;
    }
    return $result;
}

function fcc_source(string $key): array
{
    $url = fcc_feeds()[$key] ?? '';
    fcc_store_assert($url !== '', 'Канал пока не опубликован');
    fcc_github_url($url, $key);
    $tmp = fcc_work(true).'/feed-'.bin2hex(random_bytes(12)).'.json';
    try {
        fcc_download($url, $tmp, 131072);
        $data = fcc_json(dirname($tmp), basename($tmp));
        fcc_store_assert(($data['schema'] ?? null) === 'felice.control.feed.v1' && ($data['module'] ?? null) === $key,
            'Список обновлений не соответствует модулю');
        fcc_store_assert(($data['status'] ?? '') !== 'unpublished', 'Релиз ещё не опубликован');
        fcc_store_assert(is_string($data['download_url'] ?? null) && str_ends_with($data['download_url'], '.tar.gz')
            && is_string($data['sha256'] ?? null) && preg_match('~\A[0-9a-f]{64}\z~D', $data['sha256'])
            && fcc_inventory_version($data['release'] ?? null), 'В GitHub отсутствует версия, архив или SHA-256');
        fcc_github_url($data['download_url']);
        $data['_feed'] = $url; return $data;
    } finally { @unlink($tmp); }
}

function fcc_inspect(string $path, string $key, string $release, string $digest): array
{
    fcc_store_assert(!is_link($path) && is_file($path) && hash_file('sha256', $path) === $digest,
        'Контрольная сумма пакета изменилась');
    if ($key === 'hub') {
        [$meta] = fcc_hub_archive_contents($path);
        fcc_hub_assert_not_downgrade($meta, fcc_store_private_root());
    } else {
        [$meta] = fcc_read_generic_archive($path);
        fcc_store_assert($meta['module'] === $key, 'Пакет относится к другому модулю');
        fcc_generic_base($meta);
    }
    fcc_store_assert($meta['release'] === $release, 'Версия пакета отличается от списка обновлений');
    return $meta;
}

function fcc_candidate_path(string $id): string
{
    fcc_store_assert(preg_match('/\A[a-f0-9]{24}\z/', $id), 'Неверный код проверки');
    return fcc_work().'/'.$id.'.tar.gz';
}

function fcc_prepare(string $key): array
{
    $feed = fcc_source($key);
    $id = bin2hex(random_bytes(12));
    $path = fcc_candidate_path($id);
    try {
        fcc_download($feed['download_url'], $path);
        fcc_store_assert(chmod($path, 0600), 'Не удалось закрыть доступ к архиву');
        $meta = fcc_inspect($path, $key, $feed['release'], $feed['sha256']);
        return ['id' => $id, 'module' => $key, 'release' => $meta['release'], 'base' => $meta['base_release'],
            'count' => count($meta['files']), 'sha256' => $feed['sha256'], 'feed' => $feed['_feed'], 'at' => time()];
    } catch (Throwable $e) {
        @unlink($path);
        throw $e;
    }
}

function fcc_last(string $key): ?array
{
    if ($key === 'hub') {
        $row = fcc_hub_last();
        return is_string($row['id'] ?? null) && preg_match('/\A\d{8}-\d{6}-[a-f0-9]{8}\z/', $row['id'])
            && fcc_inventory_version($row['release'] ?? null) ? $row : null;
    }
    if (!in_array($key, fcc_generic_modules(), true)) return null;
    $name = 'last_'.$key.'.json';
    $work = fcc_work();
    $row = file_exists($work.'/'.$name) || is_link($work.'/'.$name)
        ? fcc_json($work, $name) : fcc_json($work, 'last_generic.json');
    return ($row['module'] ?? null) === $key && is_string($row['id'] ?? null)
        && preg_match('/\A\d{8}-\d{6}-[a-f0-9]{10}\z/', $row['id'])
        && fcc_inventory_version($row['release'] ?? null) ? $row : null;
}

function fcc_discard(array &$state, string $key): void
{
    $old = $state['packages'][$key] ?? null;
    if ($old) @unlink(fcc_candidate_path($old['id']));
    unset($state['packages'][$key]);
}

function fcc_command(string $key, array $post, array &$state): string
{
    fcc_store_assert(is_string($post['csrf'] ?? null) && hash_equals($state['csrf'], $post['csrf']),
        'Сеанс формы истёк. Обновите страницу.');
    fcc_store_assert(isset(fcc_defaults()[$key]) && ($post['channel'] ?? null) === $key, 'Проверьте выбранный модуль');
    $action = $post['operation'] ?? null;
    if (in_array($action, ['check','install'], true)) {
        $row = fcc_registry()[$key];
        fcc_store_assert($row['installed'] && fcc_enabled($row['plugin']), 'Сначала включите модуль в CRM');
    }
    if ($action === 'save_feed') {
        $url = is_string($post['feed'] ?? null) ? trim($post['feed']) : '';
        if ($url === '') $url = fcc_defaults()[$key];
        if ($url !== '') fcc_github_url($url, $key);
        fcc_work(true);
        fcc_store_with_lock(fcc_store_private_root(), static function () use ($key,$url) {
            $saved = fcc_json(fcc_work(), 'feeds_v2.json') ?? [];
            $saved[$key] = $url;
            fcc_store_write_json(fcc_work().'/feeds_v2.json', $saved);
        });
        fcc_discard($state, $key);
        return 'Источник обновлений сохранён.';
    }
    if ($action === 'check') {
        fcc_discard($state, $key);
        $state['packages'][$key] = fcc_prepare($key);
        return 'Архив и манифест проверены. Установка требует подтверждения.';
    }
    if ($action === 'rollback') {
        $id = $post['receipt'] ?? null;
        fcc_store_assert(is_string($id) && $id !== '' && ($post['confirm'] ?? null) === 'yes', 'Подтвердите откат');
        $result = $key === 'hub' ? fcc_hub_rollback($id) : fcc_rollback_generic($key, $id);
        fcc_discard($state, $key);
        return 'Откат завершён. Восстановлено файлов — '.(int)$result['restored'].'.';
    }
    $item = $state['packages'][$key] ?? null;
    fcc_store_assert(($item['module'] ?? null) === $key && $item['id'] === ($post['candidate'] ?? null),
        'Сначала проверьте пакет этого модуля');
    if ($action === 'cancel') {
        fcc_discard($state, $key);
        return 'Подготовка отменена.';
    }
    fcc_store_assert($action === 'install' && ($post['confirm'] ?? null) === 'yes', 'Подтвердите установку');
    fcc_store_assert($item['at'] > time() - 3600 && $item['feed'] === fcc_feeds()[$key],
        'Срок проверки истёк или изменился источник. Повторите проверку.');
    $path = fcc_candidate_path($item['id']);
    $meta = fcc_inspect($path, $key, $item['release'], $item['sha256']);
    if ($key === 'hub' && (isset($meta['files']['felice_hub/classes/updater.php']) || $meta['release'] === '1.0.0')) {
        // This experiment has only been authorized on a detached, single-writer fixture.
        fcc_store_assert(PHP_SAPI === 'cli' && defined('FCC_ISOLATED_C6') && FCC_ISOLATED_C6 === true,
            'Переход ХАБа на 1.0 разрешён только на изолированном стенде');
        require_once __DIR__.'/c6.php';
        $result = fcc_c6_native($path, $item);
    } else {
        $result = $key === 'hub' ? fcc_hub_install($path) : fcc_install_generic($path);
    }
    fcc_discard($state, $key);
    return 'Версия '.$item['release'].'. Изменено файлов — '.(int)$result['changed'].'.';
}
