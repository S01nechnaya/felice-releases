<?php
/** Site-wide file update gate: real ZIPs and isolated shop roots, no network or production writes. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
require_once __DIR__.'/../upload/system/library/felice_countertop/site_updater.php';
$passed = 0; $failures = array();
function siteAssert($ok, $message = 'Assertion failed') { if (!$ok) throw new RuntimeException($message); }
function siteEqual($actual, $expected, $message = '') { siteAssert($actual === $expected, $message.' expected '.var_export($expected, true).', got '.var_export($actual, true)); }
function siteThrows($callable) { try { $callable(); } catch (Throwable $e) { return $e; } throw new RuntimeException('Expected an exception'); }
function siteTest($name, $callable) {
    global $passed, $failures;
    try { $callable(); $passed++; echo 'PASS '.$name."\n"; }
    catch (Throwable $e) { $failures[] = array('test' => $name, 'error' => $e->getMessage()); echo 'FAIL '.$name.': '.$e->getMessage()."\n"; }
}
function siteWrite($file, $bytes) { if (!is_dir(dirname($file))) mkdir(dirname($file), 0755, true); siteAssert(file_put_contents($file, $bytes) === strlen($bytes)); clearstatcache(true, $file); }
function siteRemove($path) {
    if (is_file($path) || is_link($path)) { unlink($path); return; }
    if (!is_dir($path)) return;
    foreach (scandir($path) as $entry) if ($entry !== '.' && $entry !== '..') siteRemove($path.'/'.$entry);
    rmdir($path);
}
function siteRelease($component = 'felice_theme', $version = '1.0.0', $schema = FeliceSiteUpdater::PACKAGE_SCHEMA) {
    return array('component' => $component, 'name' => 'Оформление сайта', 'version' => $version, 'package_schema' => $schema,
        'package_url' => 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/TEST_SITE_'.str_replace('.', '_', $version).'.ocmod.zip',
        'sha256' => str_repeat('a', 64), 'min_opencart' => '3.0.0.0', 'max_opencart_exclusive' => '4.0.0.0', 'min_php' => '7.3.0', 'notes' => 'Isolated fixture');
}
function siteZip($path, $files, $release = null, $extra = array(), $mutate = null) {
    if ($release === null) $release = siteRelease();
    $legacy = $release['package_schema'] === FeliceSiteUpdater::LEGACY_SCHEMA;
    $manifest = array('schema' => $release['package_schema'], $legacy ? 'module' : 'component' => $release['component'], 'version' => $release['version'], 'files' => array());
    foreach ($files as $file => $bytes) $manifest['files'][] = array('path' => $file, 'sha256' => hash('sha256', $bytes));
    if ($mutate) $manifest = $mutate($manifest);
    $zip = new ZipArchive(); siteAssert($zip->open($path, ZipArchive::CREATE | ZipArchive::OVERWRITE) === true);
    $zip->addFromString($legacy ? 'felice-countertop-package.json' : 'felice-site-package.json', json_encode($manifest));
    foreach ($files as $file => $bytes) $zip->addFromString('upload/'.$file, $bytes);
    foreach ($extra as $file => $bytes) $zip->addFromString($file, $bytes);
    $zip->close(); clearstatcache(true, $path); $release['sha256'] = hash_file('sha256', $path);
    return $release;
}
function siteRoots($base) {
    $roots = array('admin' => $base.'/renamed-admin', 'catalog' => $base.'/catalog', 'system' => $base.'/system');
    foreach ($roots as $path) mkdir($path, 0755, true);
    mkdir($base.'/storage', 0700);
    siteWrite($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css', '/* old site theme */');
    siteWrite($base.'/config.php', 'private database settings');
    siteWrite($base.'/image/catalog/customer.txt', 'customer image unchanged');
    return $roots;
}
class SiteFixtureUpdater extends FeliceSiteUpdater {
    public $feed;
    public $archive;
    public $requests = array();
    public $failPath = '';
    public $failCount = 0;
    protected function fetch($url, $limit, $file = null) {
        $this->requests[] = $url;
        if ($url === self::FEED) return json_encode($this->feed);
        siteAssert(self::allowedPackageUrl($url), 'Fixture download outside fixed origin');
        $bytes = file_get_contents($this->archive); siteAssert(strlen($bytes) <= $limit);
        if ($file !== null) { siteWrite($file, $bytes); return ''; }
        return $bytes;
    }
    protected function writeFile($path, $data, $mode = 0644) {
        if ($this->failCount > 0 && $path === $this->failPath) { $this->failCount--; throw new RuntimeException('Injected write failure'); }
        parent::writeFile($path, $data, $mode);
    }
}
$temp = sys_get_temp_dir().'/felice-site-updater-'.bin2hex(random_bytes(6)); mkdir($temp, 0700);
register_shutdown_function(function() use ($temp) { siteRemove($temp); });
$payload = array('catalog/view/theme/default/stylesheet/felice_site.css' => '/* next site theme */',
    'admin/controller/extension/module/felice_banner.php' => '<?php // new independent component',
    'system/library/felice_marketing/rules.php' => '<?php // not part of the HPL calculator');

siteTest('Generic site code paths include theme and unrelated modules while rejecting private/config/upload paths', function() use ($payload) {
    foreach (array_keys($payload) as $path) siteAssert(FeliceSiteUpdater::allowedPath($path), $path);
    foreach (array('admin/view/template/extension/module/another.twig', 'catalog/language/ru-ru/extension/module/banner.php',
        'system/engine/action.php', 'system/library/felice_countertop/config.php', 'catalog/view/theme/default/image/icon.svg') as $path) siteAssert(FeliceSiteUpdater::allowedPath($path), $path);
    foreach (array('config.php', 'admin/config.php', 'system/config/default.php', 'system/storage/cache/example.php', 'image/catalog/logo.svg',
        'catalog/upload/test.php', 'catalog/controller/../config.php', '/system/library/test.php', 'system//library/test.php',
        'system/library/.secret.php', 'system/library/vendor/tool.php', 'system/library/foo/install.php', 'system/library/foo/install_update.php',
        'system/library/foo/credentials.php', 'system/library/cache/thing.php', 'system\\library\\test.php', "system/library/test.php\0.txt") as $path) siteAssert(!FeliceSiteUpdater::allowedPath($path), $path);
});

siteTest('Fixed source, schema, compatibility, component uniqueness and per-component versions are validated', function() {
    $release = siteRelease(); $feed = array('schema' => FeliceSiteUpdater::FEED_SCHEMA, 'releases' => array($release));
    $checked = FeliceSiteUpdater::validateFeed($feed, array('felice_countertop' => '0.2.5'), '3.0.3.8-ce.1.1', '7.3.33');
    siteEqual($checked['releases'][0]['current_version'], '0.0.0'); siteEqual($checked['releases'][0]['available'], true);
    $checked = FeliceSiteUpdater::validateFeed($feed, array('felice_theme' => '1.0.0'), '3.0.3.8', '8.3.0'); siteEqual($checked['releases'][0]['available'], false);
    foreach (array('file:///tmp/site.zip', 'https://evil.test/release.ocmod.zip', $release['package_url'].'?redirect=1') as $url) {
        $bad = $release; $bad['package_url'] = $url;
        siteThrows(function() use ($bad) { FeliceSiteUpdater::validateRelease($bad, '0.0.0', '3.0.3.8', '7.3.33'); });
    }
    foreach (array(array('4.0.0.0', '8.3.0'), array('3.0.3.8', '7.2.34')) as $env) siteThrows(function() use ($release, $env) { FeliceSiteUpdater::validateRelease($release, '0.0.0', $env[0], $env[1]); });
    siteThrows(function() use ($release) { FeliceSiteUpdater::validateRelease($release, '1.0.0', '3.0.3.8', '7.3.33'); });
    $feed['releases'][] = $release; siteThrows(function() use ($feed) { FeliceSiteUpdater::validateFeed($feed, array(), '3.0.3.8', '7.3.33'); });
    $release['package_schema'] = FeliceSiteUpdater::LEGACY_SCHEMA; siteThrows(function() use ($release) { FeliceSiteUpdater::validateRelease($release, '0.0.0', '3.0.3.8', '7.3.33'); });
});

siteTest('Native or old updater HPL installation is discovered without calculator settings or database access', function() use ($temp) {
    $base = $temp.'/versions'; $roots = siteRoots($base); $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33');
    siteEqual($updater->versions(), array('felice_site_updater' => '1.0.1'));
    siteWrite($roots['system'].'/library/felice_countertop/config.php', "<?php const VERSION = '0.2.5';");
    siteEqual($updater->currentVersion('felice_countertop'), '0.2.5'); siteEqual($updater->currentVersion('felice_theme'), '0.0.0');
    siteAssert(!is_dir($base.'/storage/felice_site_updates'), 'Read-only version lookup created storage');
});

siteTest('Real ZIP support is available', function() { siteAssert(class_exists('ZipArchive')); });
if (class_exists('ZipArchive')) {
    siteTest('A generic theme/module ZIP is accepted without calculator paths or version files', function() use ($temp, $payload) {
        $file = $temp.'/generic.zip'; $release = siteZip($file, $payload);
        siteEqual(FeliceSiteUpdater::inspectArchive($file, $release)['files'], $payload);
    });
    siteTest('ZIP traversal, unlisted, case-duplicate, protected paths and generic installer instructions are rejected', function() use ($temp, $payload) {
        foreach (array('upload/../../outside.php', 'upload/admin/config.php', 'upload/system/library/new.php',
            'upload/CATALOG/view/theme/default/stylesheet/felice_site.css', 'install.xml') as $i => $extra) {
            $file = $temp.'/bad-'.$i.'.zip'; $release = siteZip($file, $payload, null, array($extra => 'bad'));
            siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
        }
        foreach (array('system/library/foo/install.php', 'image/catalog/test.svg', 'admin/config.php') as $i => $path) {
            $file = $temp.'/private-'.$i.'.zip'; $release = siteZip($file, array($path => 'private'));
            siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
        }
    });
    siteTest('Whole archive digest, payload digests, component and version match the reviewed release', function() use ($temp, $payload) {
        $file = $temp.'/hash.zip'; $release = siteZip($file, $payload); $bad = $release; $bad['sha256'] = str_repeat('0', 64);
        siteThrows(function() use ($file, $bad) { FeliceSiteUpdater::inspectArchive($file, $bad); });
        foreach (array('sha', 'component', 'version') as $kind) {
            $release = siteZip($file, $payload, null, array(), function($manifest) use ($kind) {
                if ($kind === 'sha') $manifest['files'][0]['sha256'] = str_repeat('0', 64);
                elseif ($kind === 'component') $manifest['component'] = 'another_component';
                else $manifest['version'] = '9.0.0';
                return $manifest;
            });
            siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
        }
    });
    siteTest('ZIP symlinks and excessive decompression are rejected before writes', function() use ($temp, $payload) {
        $file = $temp.'/zip-attack.zip'; $release = siteZip($file, $payload); $zip = new ZipArchive(); $zip->open($file);
        $zip->setExternalAttributesName('upload/catalog/view/theme/default/stylesheet/felice_site.css', ZipArchive::OPSYS_UNIX, 0120777 << 16); $zip->close();
        $release['sha256'] = hash_file('sha256', $file); siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
        $release = siteZip($file, array('catalog/view/javascript/massive.js' => str_repeat('A', 1048576)));
        siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
    });
    siteTest('Download only stages a verified package; install requires its receipt and rechecks the feed', function() use ($temp, $payload) {
        $base = $temp.'/download'; $roots = siteRoots($base); $file = $temp.'/download.zip'; $release = siteZip($file, $payload);
        $updater = new SiteFixtureUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $updater->feed = array('schema' => FeliceSiteUpdater::FEED_SCHEMA, 'releases' => array($release)); $updater->archive = $file;
        siteThrows(function() use ($updater, $release) { $updater->install($release['component'], $release['version'], $release['sha256'], 'missing'); });
        $stage = $updater->download($release['component'], $release['version'], $release['sha256']);
        siteEqual($stage['files_count'], 3); siteEqual($updater->staged()['id'], $stage['id']);
        siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), '/* old site theme */');
        siteAssert(!is_file($roots['admin'].'/controller/extension/module/felice_banner.php'));
        siteThrows(function() use ($updater, $release) { $updater->install($release['component'], $release['version'], $release['sha256'], 'wrong'); });
        $record = $updater->install($release['component'], $release['version'], $release['sha256'], $stage['id']);
        siteEqual($record['component'], 'felice_theme'); siteEqual($record['state'], 'installed'); siteEqual($updater->currentVersion('felice_theme'), '1.0.0'); siteEqual($updater->staged(), null);
        foreach ($payload as $path => $data) { $parts = explode('/', $path, 2); siteEqual(file_get_contents($roots[$parts[0]].'/'.$parts[1]), $data); }
        siteEqual(file_get_contents($base.'/config.php'), 'private database settings'); siteEqual(file_get_contents($base.'/image/catalog/customer.txt'), 'customer image unchanged');
        siteAssert(count(array_filter($updater->requests, function($url) { return $url === FeliceSiteUpdater::FEED; })) >= 4, 'Installation did not fetch the current feed');
        $updater->rollback($record['id']); siteEqual($updater->currentVersion('felice_theme'), '0.0.0');
        siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), '/* old site theme */');
        siteAssert(!is_file($roots['admin'].'/controller/extension/module/felice_banner.php'));
    });
    siteTest('Replaced feed or tampered staged archive cannot install a previously displayed release', function() use ($temp, $payload) {
        foreach (array('feed', 'archive') as $kind) {
            $base = $temp.'/stale-'.$kind; $roots = siteRoots($base); $file = $temp.'/stale-'.$kind.'.zip'; $release = siteZip($file, $payload);
            $updater = new SiteFixtureUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $updater->feed = array('schema' => FeliceSiteUpdater::FEED_SCHEMA, 'releases' => array($release)); $updater->archive = $file;
            $stage = $updater->download($release['component'], $release['version'], $release['sha256']);
            if ($kind === 'feed') $updater->feed['releases'][0]['sha256'] = str_repeat('b', 64);
            else file_put_contents($base.'/storage/felice_site_updates/'.$stage['id'].'.zip', 'tampered ZIP');
            siteThrows(function() use ($updater, $release, $stage) { $updater->install($release['component'], $release['version'], $release['sha256'], $stage['id']); });
            siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), '/* old site theme */'); siteEqual($updater->currentVersion('felice_theme'), '0.0.0');
        }
    });
    siteTest('Partial write failure restores files and component versions together', function() use ($temp, $payload) {
        $base = $temp.'/failed-install'; $roots = siteRoots($base); $file = $temp.'/failed-install.zip'; $release = siteZip($file, $payload);
        $updater = new SiteFixtureUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $updater->failPath = $roots['admin'].'/controller/extension/module/felice_banner.php'; $updater->failCount = 1;
        siteThrows(function() use ($updater, $file, $release) { $updater->installArchive($file, $release); });
        siteEqual($updater->status()['state'], 'rolled_back'); siteEqual($updater->currentVersion('felice_theme'), '0.0.0');
        siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), '/* old site theme */'); siteAssert(!is_file($updater->failPath));
    });
    siteTest('Rollback rejects manual edits before changing any other file', function() use ($temp, $payload) {
        $base = $temp.'/manual'; $roots = siteRoots($base); $file = $temp.'/manual.zip'; $release = siteZip($file, $payload);
        $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $record = $updater->installArchive($file, $release);
        $target = $roots['admin'].'/controller/extension/module/felice_banner.php'; file_put_contents($target, 'manual edit');
        siteThrows(function() use ($updater, $record) { $updater->rollback($record['id']); });
        siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), $payload['catalog/view/theme/default/stylesheet/felice_site.css']);
        siteEqual(file_get_contents($target), 'manual edit'); siteEqual($updater->currentVersion('felice_theme'), '1.0.0'); siteEqual($updater->status()['state'], 'installed');
    });
    siteTest('Interrupted rollback can resume while preserving an unfinished-update marker', function() use ($temp, $payload) {
        $base = $temp.'/retry'; $roots = siteRoots($base); $file = $temp.'/retry.zip'; $release = siteZip($file, $payload);
        $updater = new SiteFixtureUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $record = $updater->installArchive($file, $release);
        $updater->failPath = $base.'/storage/felice_site_updates/versions.json'; $updater->failCount = 1;
        siteThrows(function() use ($updater, $record) { $updater->rollback($record['id']); });
        siteEqual($updater->status()['state'], 'failed'); siteAssert(is_file($base.'/storage/felice_site_updates/busy.json'));
        $updater->rollback($record['id']); siteEqual($updater->status()['state'], 'rolled_back'); siteEqual($updater->currentVersion('felice_theme'), '0.0.0');
        siteAssert(!is_file($base.'/storage/felice_site_updates/busy.json'));
    });
    siteTest('Lock and destination symlink cannot write outside the isolated shop', function() use ($temp, $payload) {
        foreach (array('lock', 'symlink') as $kind) {
            $base = $temp.'/'.$kind; $roots = siteRoots($base); $file = $temp.'/'.$kind.'.zip'; $release = siteZip($file, $payload);
            $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33'); $lock = null;
            if ($kind === 'lock') { mkdir($base.'/storage/felice_site_updates', 0700); $lock = fopen($base.'/storage/felice_site_updates/update.lock', 'c+'); flock($lock, LOCK_EX); }
            else { unlink($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'); symlink($base.'/config.php', $roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'); }
            try { siteThrows(function() use ($updater, $file, $release) { $updater->installArchive($file, $release); }); }
            finally { if ($lock) { flock($lock, LOCK_UN); fclose($lock); } }
            siteEqual(file_get_contents($base.'/config.php'), 'private database settings'); siteAssert(!is_file($roots['admin'].'/controller/extension/module/felice_banner.php'));
        }
    });
    siteTest('Downloaded code is copied without evaluating installer scripts or PHP payloads', function() use ($temp, $payload) {
        $base = $temp.'/no-eval'; $roots = siteRoots($base); $marker = $base.'/executed'; $files = $payload;
        $files['system/library/feature/probe.php'] = '<?php file_put_contents('.var_export($marker, true).', "executed");';
        $file = $temp.'/no-eval.zip'; $release = siteZip($file, $files); $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33');
        $updater->installArchive($file, $release); siteAssert(!file_exists($marker));
    });
    siteTest('Legacy updater lock and unfinished legacy update prevent competing site writes', function() use ($temp, $payload) {
        foreach (array('lock', 'busy') as $kind) {
            $base = $temp.'/legacy-'.$kind; $roots = siteRoots($base); $file = $temp.'/legacy-'.$kind.'.zip'; $release = siteZip($file, $payload);
            $legacy = $base.'/storage/felice_countertop_updates'; mkdir($legacy, 0700); $lock = null;
            if ($kind === 'lock') { $lock = fopen($legacy.'/update.lock', 'c+'); flock($lock, LOCK_EX); }
            else siteWrite($legacy.'/busy.json', '{"unfinished":true}');
            $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33');
            try { siteThrows(function() use ($updater, $file, $release) { $updater->installArchive($file, $release); }); }
            finally { if ($lock) { flock($lock, LOCK_UN); fclose($lock); } }
            siteEqual(file_get_contents($roots['catalog'].'/view/theme/default/stylesheet/felice_site.css'), '/* old site theme */');
        }
        $base = $temp.'/legacy-shared'; $roots = siteRoots($base); $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33');
        mkdir($base.'/storage/felice_site_updates', 0700); $lock = fopen($base.'/storage/felice_site_updates/update.lock', 'c+'); flock($lock, LOCK_EX); $called = false;
        try { siteThrows(function() use ($updater, &$called) { $updater->withLegacyRollback(function() use (&$called) { $called = true; }); }); }
        finally { flock($lock, LOCK_UN); fclose($lock); }
        siteEqual($called, false, 'Legacy rollback bypassed the site-wide lock');
    });
    siteTest('Existing OCMOD copies are reported before and after install without deleting or rewriting modifications', function() use ($temp, $payload) {
        $base = $temp.'/ocmod'; $roots = siteRoots($base); $file = $temp.'/ocmod.zip'; $release = siteZip($file, $payload);
        $modification = $base.'/storage/modification'; $path = 'catalog/view/theme/default/stylesheet/felice_site.css';
        siteWrite($modification.'/'.$path, 'third-party modified copy');
        $updater = new SiteFixtureUpdater($roots, $base.'/storage', '3.0.3.8', '7.3.33', $modification);
        $updater->feed = array('schema' => FeliceSiteUpdater::FEED_SCHEMA, 'releases' => array($release)); $updater->archive = $file;
        $stage = $updater->download($release['component'], $release['version'], $release['sha256']); siteEqual($stage['modification_files'], array($path));
        $record = $updater->install($release['component'], $release['version'], $release['sha256'], $stage['id']); siteEqual($record['modification_files'], array($path));
        siteEqual(file_get_contents($modification.'/'.$path), 'third-party modified copy');
        $record = $updater->rollback($record['id']); siteEqual($record['modification_files'], array($path));
        siteEqual(file_get_contents($modification.'/'.$path), 'third-party modified copy');
    });
    siteTest('Legacy HPL package compatibility does not grant legacy manifests unrelated site paths', function() use ($temp, $payload) {
        $release = siteRelease('felice_countertop', '0.2.5', FeliceSiteUpdater::LEGACY_SCHEMA); $file = $temp.'/bad-legacy.zip';
        $files = $payload; $files['system/library/felice_countertop/config.php'] = "<?php const VERSION = '0.2.5';";
        $release = siteZip($file, $files, $release); siteThrows(function() use ($file, $release) { FeliceSiteUpdater::inspectArchive($file, $release); });
    });
    siteTest('The actual built calculator release is accepted by the independent site channel unchanged', function() {
        $dist = getenv('HPL_PACKAGE_DIR'); if (!$dist) $dist = __DIR__.'/../dist';
        $old = json_decode(file_get_contents($dist.'/latest-countertop-v2.json'), true);
        $release = $old; unset($release['module'], $release['schema']); $release['component'] = 'felice_countertop';
        $release['name'] = 'Калькулятор столешниц'; $release['package_schema'] = FeliceSiteUpdater::LEGACY_SCHEMA;
        $release = FeliceSiteUpdater::validateRelease($release, '0.2.4', '3.0.3.8-ce.1.1', PHP_VERSION, true);
        $file = $dist.'/'.basename(parse_url($release['package_url'], PHP_URL_PATH)); $checked = FeliceSiteUpdater::inspectArchive($file, $release);
        siteAssert(isset($checked['files']['system/library/felice_countertop/site_updater.php'])); siteAssert(count($checked['files']) > 19);
    });
}
echo json_encode(array('passed' => $passed, 'failed' => count($failures), 'failures' => $failures), JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE)."\n";
exit(count($failures) ? 1 : 0);
