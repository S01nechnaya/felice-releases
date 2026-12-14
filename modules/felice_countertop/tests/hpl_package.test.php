<?php
require_once __DIR__.'/../upload/system/library/felice_countertop/updater.php';

$dist = getenv('HPL_PACKAGE_DIR');
if (!$dist) {
    $dist = __DIR__.'/../dist';
}
$feedPath = $dist.'/latest-countertop.json';
if (!is_file($feedPath)) {
    throw new RuntimeException('Build the real release ZIP before running the package integration test.');
}
$feed = json_decode(file_get_contents($feedPath), true);
$archive = $dist.'/FELICE_COUNTERTOP_v0_2_0.ocmod.zip';
$feed = FeliceCountertopUpdater::validateFeed($feed, '0.1.3', '3.0.3.8-ce.1.1', PHP_VERSION, true);
$checked = FeliceCountertopUpdater::inspectArchive($archive, $feed);
if (!isset($checked['manifest']['version']) || $checked['manifest']['version'] !== FeliceCountertopConfig::VERSION) {
    throw new RuntimeException('Installer/core version mismatch');
}
foreach ($checked['files'] as $name => $contents) {
    $source = __DIR__.'/../upload/'.$name;
    if (!is_file($source) || hash('sha256', $contents) !== hash_file('sha256', $source)) {
        throw new RuntimeException('Release does not reproduce source: '.$name);
    }
}
if (count($checked['files']) < 10) {
    throw new RuntimeException('Incomplete release payload');
}
$bad = $feed;
$bad['sha256'] = str_repeat('0', 64);
$rejected = false;
try {
    FeliceCountertopUpdater::inspectArchive($archive, $bad);
} catch (RuntimeException $e) {
    $rejected = true;
}
if (!$rejected) {
    throw new RuntimeException('Corrupted archive accepted');
}
echo 'PASS real installer ZIP/feed/source integration: '.count($checked['files'])." files; wrong digest rejected\n";
