<?php
/**
 * Reproduce the production 256 MiB failure in isolated child processes, then
 * inspect, install and roll back the actual full release with a 64 MiB limit.
 * No network requests or real shop files are involved.
 */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
require_once __DIR__.'/../upload/system/library/felice_countertop/updater.php';
require_once __DIR__.'/../upload/system/library/felice_countertop/site_updater.php';

function memoryAssert($ok, $message) {
    if (!$ok) throw new RuntimeException($message);
}

function memoryWrite($path, $bytes) {
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0755, true);
    memoryAssert(file_put_contents($path, $bytes) === strlen($bytes), 'Fixture write failed: '.$path);
    clearstatcache(true, $path);
}

function memoryRemove($path) {
    if (is_file($path) || is_link($path)) { unlink($path); return; }
    if (!is_dir($path)) return;
    foreach (scandir($path) as $entry) {
        if ($entry !== '.' && $entry !== '..') memoryRemove($path.'/'.$entry);
    }
    rmdir($path);
}

function memoryTarget($roots, $path) {
    $parts = explode('/', $path, 2);
    memoryAssert(count($parts) === 2 && isset($roots[$parts[0]]), 'Unknown fixture root');
    return $roots[$parts[0]].'/'.$parts[1];
}

function memoryPackage($dist) {
    // The old feed may advertise a small recovery bridge. Exercise the full
    // release advertised by the site feed, never that two-file bootstrap.
    $feedPath = $dist.'/latest-site-v2.json';
    memoryAssert(is_file($feedPath), 'Build the actual release before running the memory regression');
    $siteFeed = json_decode(file_get_contents($feedPath), true);
    $siteFeed = FeliceSiteUpdater::validateFeed($siteFeed, array(), '3.0.3.8', PHP_VERSION);
    $release = null;
    foreach ($siteFeed['releases'] as $candidate) {
        if ($candidate['component'] === FeliceCountertopUpdater::MODULE) $release = $candidate;
    }
    memoryAssert(is_array($release) && $release['package_schema'] === FeliceCountertopUpdater::PACKAGE_SCHEMA,
        'The full countertop release must be present in the site feed');
    $legacy = $release;
    $legacy['schema'] = FeliceCountertopUpdater::FEED_SCHEMA;
    $legacy['module'] = FeliceCountertopUpdater::MODULE;
    $legacy = FeliceCountertopUpdater::validateFeed($legacy, '0.1.3', '3.0.3.8', PHP_VERSION);
    $archive = $dist.'/'.basename(parse_url($release['package_url'], PHP_URL_PATH));
    memoryAssert(is_file($archive) && hash_file('sha256', $archive) === $release['sha256'],
        'The release ZIP must match its published descriptor');
    return array($archive, $legacy, $release);
}

function memoryOldReader($archive, $limit) {
    $zip = new ZipArchive();
    memoryAssert($zip->open($archive, ZipArchive::CHECKCONS) === true, 'Cannot open full release ZIP');
    $manifest = json_decode($zip->getFromName('felice-countertop-package.json'), true);
    $nonEmpty = 0;
    foreach ($manifest['files'] as $entry) {
        $stat = $zip->statName('upload/'.$entry['path']);
        if ($stat['size'] > 0) $nonEmpty++;
    }
    memoryAssert($nonEmpty * ($limit + 1) > 256 * 1048576,
        'The real package no longer reproduces the old reader at the production memory limit');
    // This is the faulty pre-fix read, intentionally restricted to a subprocess.
    // php_zip_get_from() allocates len before reading and retains that capacity.
    // Reference: php/php-src, php-7.3.33 and php-8.3.15, ext/zip/php_zip.c.
    $files = array();
    foreach ($manifest['files'] as $entry) {
        $files[$entry['path']] = $zip->getFromName('upload/'.$entry['path'], $limit + 1);
        memoryAssert($files[$entry['path']] !== false
            && hash('sha256', $files[$entry['path']]) === $entry['sha256'], 'Old reader encountered corrupt test data');
    }
    $zip->close();
    throw new RuntimeException('The old unbounded-capacity reader unexpectedly survived 256 MiB');
}

function memoryFixedReader($engine, $archive, $legacy, $release) {
    $checked = $engine === 'legacy'
        ? FeliceCountertopUpdater::inspectArchive($archive, $legacy)
        : FeliceSiteUpdater::inspectArchive($archive, $release);
    $entries = $checked['manifest']['files'];
    memoryAssert(count($entries) === count($checked['files']), 'Inspection lost payload files');
    $payloadBytes = 0;
    foreach ($entries as $entry) {
        $bytes = $checked['files'][$entry['path']];
        memoryAssert(hash('sha256', $bytes) === $entry['sha256'], 'Inspection changed payload bytes');
        $payloadBytes += strlen($bytes);
    }

    $base = sys_get_temp_dir().'/felice-update-memory-'.bin2hex(random_bytes(6));
    mkdir($base, 0700);
    register_shutdown_function(function() use ($base) { memoryRemove($base); });
    $roots = array('admin' => $base.'/renamed-admin', 'catalog' => $base.'/catalog', 'system' => $base.'/system');
    foreach ($roots as $path) mkdir($path, 0755, true);
    mkdir($base.'/storage', 0700);
    $original = array();
    foreach ($entries as $index => $entry) {
        $path = $entry['path'];
        // Include both replacement files and files that did not previously exist.
        $before = null;
        if ($path === 'system/library/felice_countertop/config.php') {
            $before = "<?php class PreviousConfig { const VERSION = '0.1.3'; }\n";
        } elseif ($index % 3 !== 0) {
            $before = $checked['files'][$path]."\n// Previous fixture bytes\r\n\0";
        }
        $original[$path] = $before === null ? null : hash('sha256', $before);
        if ($before !== null) memoryWrite(memoryTarget($roots, $path), $before);
    }
    unset($checked, $bytes, $before);
    $marker = $roots['catalog'].'/customer-file.txt';
    memoryWrite($marker, 'Unrelated shop file');
    $updater = $engine === 'legacy'
        ? new FeliceCountertopUpdater($roots, $base.'/storage', '0.1.3', '3.0.3.8', PHP_VERSION)
        : new FeliceSiteUpdater($roots, $base.'/storage', '3.0.3.8', PHP_VERSION);
    $record = $updater->installArchive($archive, $engine === 'legacy' ? $legacy : $release);
    memoryAssert($record['state'] === 'installed' && count($record['files']) === count($entries),
        'Full release installation did not finish');
    foreach ($entries as $entry) {
        $target = memoryTarget($roots, $entry['path']);
        memoryAssert(is_file($target) && hash_file('sha256', $target) === $entry['sha256'],
            'Installed bytes differ: '.$entry['path']);
    }
    $record = $updater->rollback($record['id']);
    memoryAssert($record['state'] === 'rolled_back', 'Rollback did not finish');
    foreach ($original as $path => $hash) {
        $target = memoryTarget($roots, $path);
        memoryAssert($hash === null ? !file_exists($target) : is_file($target) && hash_file('sha256', $target) === $hash,
            'Rollback did not restore original bytes: '.$path);
    }
    memoryAssert(file_get_contents($marker) === 'Unrelated shop file', 'An unrelated shop file changed');
    memoryAssert(!file_exists($base.'/storage/felice_countertop_updates/busy.json')
        && !file_exists($base.'/storage/felice_site_updates/busy.json'), 'An update busy marker remained');
    return array('engine' => $engine, 'files' => count($entries), 'payload_bytes' => $payloadBytes,
        'peak_bytes' => memory_get_peak_usage(true), 'memory_limit' => ini_get('memory_limit'),
        'installed' => true, 'rolled_back' => true);
}

function memoryChild($mode, $dist, $budget) {
    $command = escapeshellarg(PHP_BINARY).' -d memory_limit='.$budget
        .' -d display_errors=stderr -d log_errors=0 -d html_errors=0 -d opcache.enable_cli=0 '
        .escapeshellarg(__FILE__).' --child '.escapeshellarg($mode).' '.escapeshellarg($dist);
    $pipes = array();
    $process = proc_open($command, array(0 => array('pipe', 'r'), 1 => array('pipe', 'w'), 2 => array('pipe', 'w')), $pipes);
    memoryAssert(is_resource($process), 'Cannot launch isolated memory regression');
    fclose($pipes[0]);
    $stdout = stream_get_contents($pipes[1]); fclose($pipes[1]);
    $stderr = stream_get_contents($pipes[2]); fclose($pipes[2]);
    return array('status' => proc_close($process), 'stdout' => $stdout, 'stderr' => $stderr);
}

if (isset($argv[1]) && $argv[1] === '--child') {
    memoryAssert(isset($argv[2], $argv[3]), 'Missing child mode or release directory');
    $mode = $argv[2];
    memoryAssert(in_array($mode, array('legacy-old', 'site-old', 'legacy-fixed', 'site-fixed'), true), 'Unknown memory regression mode');
    list($archive, $legacy, $release) = memoryPackage($argv[3]);
    if ($mode === 'legacy-old' || $mode === 'site-old') {
        memoryOldReader($archive, $mode === 'legacy-old' ? FeliceCountertopUpdater::MAX_FILE : FeliceSiteUpdater::MAX_FILE);
    } else {
        echo json_encode(memoryFixedReader($mode === 'legacy-fixed' ? 'legacy' : 'site', $archive, $legacy, $release))."\n";
    }
    exit(0);
}

$dist = getenv('HPL_PACKAGE_DIR');
if (!$dist) $dist = __DIR__.'/../dist';
memoryAssert(class_exists('ZipArchive') && function_exists('proc_open'), 'Memory regression requires real ZipArchive and subprocess support');
memoryPackage($dist);
foreach (array('legacy', 'site') as $engine) {
    $old = memoryChild($engine.'-old', $dist, '256M');
    memoryAssert($old['status'] !== 0 && strpos($old['stdout'].$old['stderr'], 'Allowed memory size of 268435456 bytes exhausted') !== false,
        'Expected the original '.$engine.' reader to exhaust 256 MiB; got '.json_encode($old));
    echo 'PASS '.$engine.' original ZIP reader reproduces the production 256 MiB exhaustion in an isolated process'."\n";
    $fixed = memoryChild($engine.'-fixed', $dist, '64M');
    memoryAssert($fixed['status'] === 0 && trim($fixed['stderr']) === '',
        'Fixed '.$engine.' reader failed under 64 MiB: '.json_encode($fixed));
    $report = json_decode(trim($fixed['stdout']), true);
    memoryAssert(is_array($report) && $report['engine'] === $engine && $report['installed'] && $report['rolled_back']
        && $report['memory_limit'] === '64M' && $report['peak_bytes'] <= 64 * 1048576,
        'Missing or invalid bounded-memory installation result: '.$fixed['stdout']);
    echo 'PASS '.$engine.' full ZIP inspection, installation and byte-exact rollback under 64 MiB: '
        .$report['files'].' files, '.$report['payload_bytes'].' payload bytes, '.$report['peak_bytes'].' peak bytes'."\n";
}
