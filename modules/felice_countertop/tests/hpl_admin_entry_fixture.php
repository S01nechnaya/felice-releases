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
$denied = entryRender(entryRegistry(array('prefix' => '', 'token' => $token, 'installerModify' => false)));
$moduleDenied = entryRender(entryRegistry(array('prefix' => '', 'token' => $token, 'moduleAccess' => false)));
$flashRegistry = entryRegistry(array('prefix' => '', 'token' => $token));
$flashRegistry->data['session']->data['felice_site_flash'] = array('success' => 'Установлена версия 0.2.5.', 'error' => '');
$flash = FeliceCountertopAdminEntry::inject($flashRegistry, entryNativeHtml());
$notInstalled = entryRender(entryRegistry(array('prefix' => '', 'token' => $token, 'installed' => false)));
echo json_encode(array(
    'enabled' => $enabled,
    'denied' => $denied,
    'moduleDenied' => $moduleDenied,
    'flash' => $flash,
    'notInstalled' => $notInstalled,
    'duplicate' => entryRender($enabledRegistry, $enabled),
    'expectedUrl' => 'index.php?route=marketplace/installer&user_token='.$token,
    'modulesUrl' => 'index.php?route=marketplace/extension&user_token='.$token.'&type=module',
    'token' => $token
), JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR)."\n";
