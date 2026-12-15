<?php
/**
 * Real GitHub recovery packages, unchanged published readers, isolated shops.
 * First reproduce the old full-package failure at the reported 256 MiB limit.
 * Then install each two-file bridge and the complete release in fresh processes
 * with 64 MiB. No subclass overrides, disabled guards, HTTP requests or ini edits.
 */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});

function recoveryAssert($condition, $message) {
    if (!$condition) throw new RuntimeException($message);
}
function recoveryJson($path) {
    recoveryAssert(is_file($path) && !is_link($path), 'Missing JSON fixture: '.$path);
    $value = json_decode(file_get_contents($path), true);
    recoveryAssert(is_array($value) && json_last_error() === JSON_ERROR_NONE, 'Invalid JSON: '.$path);
    return $value;
}
function recoveryWrite($path, $bytes) {
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0755, true);
    recoveryAssert(file_put_contents($path, $bytes) === strlen($bytes), 'Cannot write '.$path);
    clearstatcache(true, $path);
}
function recoveryRemove($path) {
    if (is_file($path) || is_link($path)) { unlink($path); return; }
    if (!is_dir($path)) return;
    foreach (scandir($path) as $entry) if ($entry !== '.' && $entry !== '..') recoveryRemove($path.'/'.$entry);
    rmdir($path);
}
function recoveryPins() {
    return array(
        // 1d7cea386c3d70eea7df1bfa3cc019411f492975, modules/felice_countertop/upload/system/library/felice_countertop/
        'config-0.2.4.php' => '79a8fd6b377c608f8c33092b4bd69b633a2b29e21c4dae0ac4336b04726fb39e',
        'updater-0.2.4.php' => 'c8e2722c616fe6e9e2a2b936ebc34763e80953613e778c33b1d3aef2313c7225',
        // 11c7093f6f6b553a80a59a01359aae6d188800bc, same source directory.
        'config-0.2.5.php' => 'b50b28f064b8544b8697bff516333fb08f5f1e13c00fd97a4aeda9f32753e1cf',
        'site-updater-0.2.5.php' => '51106807f6d16e867cb97826e6312e446917aefd4b507c2d5ffafccb9be5dd53',
    );
}
function recoveryFixture($name) {
    $pins = recoveryPins();
    recoveryAssert(isset($pins[$name]), 'Unknown pinned source');
    $path = __DIR__.'/fixtures/recovery/'.$name;
    recoveryAssert(is_file($path) && hash_file('sha256', $path) === $pins[$name], 'Published source fixture changed: '.$name);
    return file_get_contents($path);
}
function recoveryRoots($base) {
    return array('admin' => $base.'/renamed-admin', 'catalog' => $base.'/catalog', 'system' => $base.'/system');
}
function recoveryTarget($roots, $path) {
    $parts = explode('/', $path, 2);
    recoveryAssert(count($parts) === 2 && isset($roots[$parts[0]]), 'Unexpected package root');
    return $roots[$parts[0]].'/'.$parts[1];
}
function recoveryRelease($dist, $kind, $full) {
    if ($kind === 'legacy') return recoveryJson($dist.'/latest-countertop'.($full ? '-v2' : '').'.json');
    $feed = recoveryJson($dist.'/latest-site'.($full ? '-v2' : '').'.json');
    recoveryAssert($feed['schema'] === 'felice.site.feed.v1' && count($feed['releases']) === 1, 'Expected one safe site-channel release');
    return $feed['releases'][0];
}
function recoveryArchive($dist, $release) {
    $name = basename(parse_url($release['package_url'], PHP_URL_PATH));
    recoveryAssert((bool)preg_match('/\A[A-Za-z0-9_.-]+\.ocmod\.zip\z/D', $name), 'Unsafe archive filename');
    $archive = $dist.'/'.$name;
    recoveryAssert(is_file($archive) && hash_file('sha256', $archive) === $release['sha256'], 'Release ZIP digest mismatch');
    return $archive;
}
function recoveryManifest($archive, $generic) {
    $zip = new ZipArchive();
    recoveryAssert($zip->open($archive, ZipArchive::CHECKCONS) === true, 'Cannot open recovery ZIP');
    try {
        $bytes = $zip->getFromName($generic ? 'felice-site-package.json' : 'felice-countertop-package.json');
        recoveryAssert(is_string($bytes), 'Missing package manifest');
        $manifest = json_decode($bytes, true);
        recoveryAssert(is_array($manifest) && isset($manifest['files']), 'Invalid package manifest');
        return $manifest;
    } finally { $zip->close(); }
}
function recoveryVerifyInstalled($roots, $manifest, $full) {
    foreach ($manifest['files'] as $entry) {
        $target = recoveryTarget($roots, $entry['path']);
        recoveryAssert(is_file($target) && !is_link($target) && hash_file('sha256', $target) === $entry['sha256'], 'Installed bytes differ: '.$entry['path']);
        if ($full) recoveryAssert(hash_file('sha256', __DIR__.'/../upload/'.$entry['path']) === $entry['sha256'], 'Complete package differs from current source: '.$entry['path']);
    }
}
function recoveryAssertSentinels($base) {
    foreach (recoveryJson($base.'/sentinels.json') as $path => $digest) {
        recoveryAssert(is_file($base.'/'.$path) && hash_file('sha256', $base.'/'.$path) === $digest, 'Customer file changed: '.$path);
    }
    recoveryAssert(!is_dir($base.'/admin'), 'Updater ignored the renamed admin root');
    $versions = recoveryJson($base.'/storage/felice_site_updates/versions.json');
    recoveryAssert(isset($versions['felice_theme']) && $versions['felice_theme'] === '2.7.3', 'Unrelated component version changed');
}
function recoveryCodeSnapshot($base) {
    $result = array();
    foreach (recoveryRoots($base) as $kind => $root) {
        $iterator = new RecursiveIteratorIterator(new RecursiveDirectoryIterator($root, FilesystemIterator::SKIP_DOTS));
        foreach ($iterator as $file) {
            recoveryAssert(!$file->isLink(), 'Unexpected test-site symlink');
            if ($file->isFile()) $result[$kind.'/'.substr($file->getPathname(), strlen($root) + 1)] = hash_file('sha256', $file->getPathname());
        }
    }
    ksort($result);
    return $result;
}
function recoverySeed($base, $kind) {
    $roots = recoveryRoots($base);
    foreach ($roots as $root) mkdir($root, 0755, true);
    $library = $roots['system'].'/library/felice_countertop/';
    recoveryWrite($library.'config.php', recoveryFixture($kind === 'legacy' ? 'config-0.2.4.php' : 'config-0.2.5.php'));
    recoveryWrite($library.'updater.php', recoveryFixture('updater-0.2.4.php'));
    if ($kind === 'site') recoveryWrite($library.'site_updater.php', recoveryFixture('site-updater-0.2.5.php'));
    recoveryWrite($roots['admin'].'/controller/extension/module/felice_countertop.php', '<?php // pre-recovery admin controller');
    $sentinels = array(
        'config.php' => '<?php // isolated shop database configuration',
        'renamed-admin/config.php' => '<?php // isolated admin configuration',
        'catalog/view/theme/custom/stylesheet/customer.css' => '/* customer theme */',
        'system/library/customer_feature.php' => '<?php // unrelated customer feature',
        'image/catalog/company-logo.svg' => '<svg xmlns="http://www.w3.org/2000/svg"/>',
        'storage/module_felice_countertop_hpl.json' => json_encode(array('status' => true, 'category_id' => 74,
            'rough_cut' => 310, 'finish_cut' => 520, 'bevel' => 250, 'custom_price_file' => 'original.pdf')),
        'storage/download/original.pdf' => '%PDF-1.4 retained customer price sentinel',
    );
    $hashes = array();
    foreach ($sentinels as $path => $bytes) { recoveryWrite($base.'/'.$path, $bytes); $hashes[$path] = hash('sha256', $bytes); }
    recoveryWrite($base.'/sentinels.json', json_encode($hashes));
    recoveryWrite($base.'/storage/felice_site_updates/versions.json', json_encode(array('felice_theme' => '2.7.3')));
}
function recoveryRejectUnsafeArchive($updater, $archive, $release, $base) {
    $bad = $base.'/forbidden-path.ocmod.zip';
    recoveryAssert(copy($archive, $bad), 'Cannot prepare rejected-path fixture');
    $zip = new ZipArchive(); recoveryAssert($zip->open($bad) === true, 'Cannot open rejected-path fixture');
    $zip->addFromString('upload/admin/config.php', '<?php // forbidden replacement');
    recoveryAssert($zip->close(), 'Cannot close rejected-path fixture');
    clearstatcache(true, $bad);
    $badRelease = $release; $badRelease['sha256'] = hash_file('sha256', $bad);
    $before = recoveryCodeSnapshot($base); $rejected = false;
    try { $updater->installArchive($bad, $badRelease); } catch (RuntimeException $error) { $rejected = true; }
    recoveryAssert($rejected, 'The unchanged reader accepted a forbidden destination');
    recoveryAssert(recoveryCodeSnapshot($base) === $before && $updater->status() === null, 'Rejected package modified code or created an install journal');
    recoveryAssertSentinels($base);
    unlink($bad);
}
function recoveryWorker($stage, $base, $dist) {
    $kind = strpos($stage, 'legacy') !== false ? 'legacy' : 'site';
    $negative = strpos($stage, 'fail-full-') === 0;
    $full = $negative || strpos($stage, 'fixed-') === 0;
    $old = $negative || strpos($stage, 'old-') === 0;
    recoveryAssert(in_array($stage, array('fail-full-legacy', 'fail-full-site', 'old-legacy', 'old-site', 'fixed-legacy', 'fixed-site'), true), 'Unknown worker stage');
    recoveryAssert(ini_get('memory_limit') === ($negative ? '256M' : '64M'), 'Worker memory limit must be explicit');
    $roots = recoveryRoots($base); $library = $roots['system'].'/library/felice_countertop/';
    $reader = $library.($kind === 'legacy' ? 'updater.php' : 'site_updater.php');
    $expectedReader = $old ? recoveryFixture($kind === 'legacy' ? 'updater-0.2.4.php' : 'site-updater-0.2.5.php')
        : file_get_contents(__DIR__.'/../upload/system/library/felice_countertop/'.($kind === 'legacy' ? 'updater.php' : 'site_updater.php'));
    recoveryAssert(hash_file('sha256', $reader) === hash('sha256', $expectedReader), 'Worker is not using the intended unchanged/installed reader');
    unset($expectedReader);
    require $reader;
    if ($kind === 'legacy') {
        recoveryAssert(FeliceCountertopConfig::VERSION === ($old ? '0.2.4' : '0.2.4.1'), 'Unexpected installed legacy version');
        recoveryAssert(FeliceCountertopUpdater::FEED === 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-countertop'.($old ? '' : '-v2').'.json', 'Legacy reader is on the wrong channel');
        $updater = new FeliceCountertopUpdater($roots, $base.'/storage', null, '3.0.3.8-ce.1.1', PHP_VERSION);
        $readerClass = 'FeliceCountertopUpdater';
    } else {
        recoveryAssert(FeliceSiteUpdater::VERSION === ($old ? '1.0.0' : '1.0.1'), 'Unexpected installed engine version');
        recoveryAssert(FeliceSiteUpdater::FEED === 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/latest-site'.($old ? '' : '-v2').'.json', 'Site reader is on the wrong channel');
        $updater = new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8-ce.1.1', PHP_VERSION);
        recoveryAssert($updater->currentVersion('felice_countertop') === '0.2.5', 'Engine bridge changed the calculator version');
        $readerClass = 'FeliceSiteUpdater';
    }
    $release = recoveryRelease($dist, $kind, $full);
    $archive = recoveryArchive($dist, $release);
    if ($negative) {
        // This is the complete, unchanged old installer at the user's 256 MiB.
        // The parent requires the specific memory-fatal diagnostic and unchanged code.
        $updater->installArchive($archive, $release);
        throw new RuntimeException('Negative control unexpectedly installed the full package');
    }
    $generic = $kind === 'site' && !$full;
    $manifest = recoveryManifest($archive, $generic);
    recoveryAssert(count($manifest['files']) === ($full ? count(recoveryManifest(recoveryArchive($dist, recoveryRelease($dist, 'legacy', true)), false)['files']) : 2), 'Unexpected payload count');
    if ($full) recoveryAssert(count($manifest['files']) >= 71, 'Full-package recovery must exercise the complete release');
    else recoveryRejectUnsafeArchive($updater, $archive, $release, $base);
    $checked = $readerClass::inspectArchive($archive, $release);
    recoveryAssert(count($checked['files']) === count($manifest['files']), 'Reader did not validate all payload files');
    unset($checked);
    $configBefore = hash_file('sha256', $library.'config.php');
    $controller = $roots['admin'].'/controller/extension/module/felice_countertop.php';
    $controllerBefore = hash_file('sha256', $controller);
    $record = $updater->installArchive($archive, $release);
    recoveryAssert($record['state'] === 'installed' && $record['to'] === $release['version'], 'Install did not finish');
    recoveryVerifyInstalled($roots, $manifest, $full);
    recoveryAssertSentinels($base);
    if (!$full) {
        recoveryAssert(hash_file('sha256', $controller) === $controllerBefore, 'Bridge changed calculator UI');
        if ($kind === 'site') recoveryAssert(hash_file('sha256', $library.'config.php') === $configBefore, 'Site bridge changed HPL config');
        else recoveryAssert(file_get_contents($library.'config.php') === str_replace("const VERSION = '0.2.4';", "const VERSION = '0.2.4.1';", recoveryFixture('config-0.2.4.php')), 'Legacy bridge changed settings/defaults code');
    }
    foreach (array('felice_countertop_updates', 'felice_site_updates') as $directory) {
        recoveryAssert(!is_file($base.'/storage/'.$directory.'/busy.json'), 'Finished recovery left an unfinished marker');
    }
    echo json_encode(array('stage' => $stage, 'payload_files' => count($manifest['files']), 'installed_version' => $record['to'],
        'memory_limit' => ini_get('memory_limit'), 'peak_bytes' => memory_get_peak_usage(true), 'verified' => true))."\n";
}
function recoveryRun($stage, $base, $dist, $negative = false) {
    $command = escapeshellarg(PHP_BINARY).' -d memory_limit='.($negative ? '256M' : '64M').' -d opcache.enable_cli=0 '
        .escapeshellarg(__FILE__).' --worker '.escapeshellarg($stage).' '.escapeshellarg($base).' '.escapeshellarg($dist);
    $pipes = array();
    $process = proc_open($command, array(0 => array('pipe', 'r'), 1 => array('pipe', 'w'), 2 => array('pipe', 'w')), $pipes);
    recoveryAssert(is_resource($process), 'Cannot start recovery worker');
    fclose($pipes[0]); stream_set_blocking($pipes[1], false); stream_set_blocking($pipes[2], false);
    $stdout = ''; $stderr = ''; $deadline = microtime(true) + 45; $exit = null;
    try {
        do {
            $stdout .= stream_get_contents($pipes[1]); $stderr .= stream_get_contents($pipes[2]);
            $status = proc_get_status($process);
            if (!$status['running']) { $exit = $status['exitcode']; break; }
            recoveryAssert(microtime(true) < $deadline, 'Recovery worker timed out: '.$stage);
            usleep(10000);
        } while (true);
        $stdout .= stream_get_contents($pipes[1]); $stderr .= stream_get_contents($pipes[2]);
    } finally {
        if ($exit === null) proc_terminate($process, 9);
        fclose($pipes[1]); fclose($pipes[2]); $closed = proc_close($process);
    }
    if ($exit === -1) $exit = $closed;
    if ($negative) {
        recoveryAssert($exit !== 0 && strpos($stdout.$stderr, 'Allowed memory size of 268435456 bytes exhausted') !== false,
            'Old-reader negative control did not reproduce the reported failure: '.$stage."\n".$stdout.$stderr);
        return array('stage' => $stage, 'memory_limit' => '256M', 'expected_memory_failure' => true);
    }
    recoveryAssert($exit === 0, 'Recovery worker failed: '.$stage."\n".$stdout.$stderr);
    $result = json_decode(trim($stdout), true);
    recoveryAssert(is_array($result) && !empty($result['verified']) && $stderr === '', 'Invalid recovery worker result: '.$stdout.$stderr);
    return $result;
}

if (isset($argv[1]) && $argv[1] === '--worker') {
    try {
        recoveryAssert(count($argv) === 5, 'Invalid worker arguments');
        recoveryWorker($argv[2], $argv[3], $argv[4]);
        exit(0);
    } catch (Throwable $error) { fwrite(STDERR, get_class($error).': '.$error->getMessage()."\n"); exit(1); }
}

recoveryAssert(class_exists('ZipArchive') && function_exists('proc_open'), 'Recovery integration requires ZipArchive and subprocesses');
$dist = getenv('HPL_PACKAGE_DIR'); if (!$dist) $dist = __DIR__.'/../dist';
$dist = realpath($dist); recoveryAssert($dist !== false, 'Build full and recovery packages before this test');
foreach (array_keys(recoveryPins()) as $name) recoveryFixture($name);
$legacy = recoveryRelease($dist, 'legacy', false); $site = recoveryRelease($dist, 'site', false);
$fullLegacy = recoveryRelease($dist, 'legacy', true); $fullSite = recoveryRelease($dist, 'site', true);
recoveryAssert($legacy['version'] === '0.2.4.1' && $legacy['module'] === 'felice_countertop', 'Original legacy channel must only offer its small bridge');
recoveryAssert($site['component'] === 'felice_site_updater' && $site['version'] === '1.0.1', 'Original site channel must only offer its engine bridge');
$sourceConfig = file_get_contents(__DIR__.'/../upload/system/library/felice_countertop/config.php');
recoveryAssert(preg_match('/const\s+VERSION\s*=\s*[\'"]([0-9.]+)[\'"]\s*;/', $sourceConfig, $sourceVersion) === 1, 'Cannot read the complete source release version');
$expectedFullVersion = $sourceVersion[1];
recoveryAssert(version_compare($expectedFullVersion, '0.2.6', '>=') && $fullLegacy['version'] === $expectedFullVersion
    && $fullSite['component'] === 'felice_countertop' && $fullSite['version'] === $expectedFullVersion, 'V2 channels must offer the complete current release');
recoveryAssert($fullLegacy['sha256'] === $fullSite['sha256'] && $fullLegacy['package_url'] === $fullSite['package_url'], 'V2 channels disagree on the complete package');
foreach (array('legacy' => $legacy, 'site' => $site) as $kind => $release) {
    $archive = recoveryArchive($dist, $release); $generic = $kind === 'site';
    $manifest = recoveryManifest($archive, $generic); $paths = array_column($manifest['files'], 'path'); sort($paths);
    $expected = array('system/library/felice_countertop/updater.php', 'system/library/felice_countertop/'.($generic ? 'site_updater.php' : 'config.php')); sort($expected);
    recoveryAssert($paths === $expected, 'A bridge contains unexpected payload paths');
    recoveryAssert($release['package_url'] !== $fullLegacy['package_url'], 'Original feed points at the full archive');
    $zip = new ZipArchive(); recoveryAssert($zip->open($archive) === true, 'Cannot open bridge ZIP');
    recoveryAssert($zip->numFiles === 3 && $zip->locateName('install.xml') === false && $zip->locateName('install.php') === false, 'Recovery bridge includes installer instructions or extra files');
    $zip->close();
}
$temp = sys_get_temp_dir().'/felice-recovery-'.bin2hex(random_bytes(6)); mkdir($temp, 0700);
register_shutdown_function(function() use ($temp) { recoveryRemove($temp); });
try {
    foreach (array('legacy', 'site') as $kind) {
        $base = $temp.'/'.$kind; recoverySeed($base, $kind); $before = recoveryCodeSnapshot($base);
        $negative = recoveryRun('fail-full-'.$kind, $base, $dist, true);
        recoveryAssert(recoveryCodeSnapshot($base) === $before, 'Old memory failure replaced installed files');
        recoveryAssertSentinels($base);
        foreach (array('felice_countertop_updates', 'felice_site_updates') as $directory) {
            foreach (array('busy.json', 'last-backup.json') as $name) recoveryAssert(!is_file($base.'/storage/'.$directory.'/'.$name), 'Memory failure created an install journal or busy marker');
            recoveryAssert(count(glob($base.'/storage/'.$directory.'/backup-*')) === 0, 'Memory failure began a backup/install transaction');
        }
        echo 'PASS '.json_encode($negative)."; installed code and settings unchanged\n";
        foreach (array('old-', 'fixed-') as $prefix) {
            $result = recoveryRun($prefix.$kind, $base, $dist);
            echo 'PASS '.json_encode($result)."\n";
        }
    }
    echo "PASS both original GitHub channels recover through two-file bridges and full ".$expectedFullVersion." under 64 MiB\n";
} finally { recoveryRemove($temp); }
