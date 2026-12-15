<?php
/** Browser fixture producer: real CE Twig + real module bridge, stdout is JSON only. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
require_once __DIR__.'/support/hpl_admin_entry_harness.php';
entryPrepare();
$token = 'entry-test-token';
$enabledRegistry = entryRegistry(array('prefix' => '', 'token' => $token));
$enabled = entryRender($enabledRegistry);
$denied = entryRender(entryRegistry(array('prefix' => '', 'token' => $token, 'moduleAccess' => false)));
$notInstalled = entryRender(entryRegistry(array('prefix' => '', 'token' => $token, 'installed' => false)));
echo json_encode(array(
    'enabled' => $enabled,
    'denied' => $denied,
    'notInstalled' => $notInstalled,
    'duplicate' => entryRender($enabledRegistry, $enabled),
    'expectedUrl' => 'index.php?route=extension/module/felice_countertop&user_token='.$token.'#felice-hpl-updates',
    'modulesUrl' => 'index.php?route=marketplace/extension&user_token='.$token.'&type=module',
    'token' => $token
), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR)."\n";
