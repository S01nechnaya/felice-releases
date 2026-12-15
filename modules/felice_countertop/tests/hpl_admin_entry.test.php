<?php
/** Real Club Edition OCMOD compilation and native installer index() integration. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
require_once __DIR__.'/support/hpl_admin_entry_harness.php';
$root = dirname(__DIR__);
$base = entryPrepare();
$passed = 0;
$failed = array();
function entryTest($name, $callback) {
    global $passed, $failed;
    try { $callback(); $passed++; echo 'PASS '.$name."\n"; }
    catch (Throwable $e) { $failed[] = array('test' => $name, 'error' => $e->getMessage()); echo 'FAIL '.$name.': '.$e->getMessage()."\n"; }
}
function entryNode($html, $id) {
    $document = new DOMDocument();
    $previous = libxml_use_internal_errors(true);
    try {
        $document->loadHTML('<?xml encoding="utf-8" ?>'.$html);
        return $document->getElementById($id);
    } finally { libxml_clear_errors(); libxml_use_internal_errors($previous); }
}
function entryPage($r) {
    $beforeSession = $r->data['session']->data;
    $beforeSettings = $r->data['model_setting_setting']->saved;
    $beforePermissions = $r->data['user']->permissions;
    $controller = new ControllerMarketplaceInstaller($r);
    $controller->index();
    entryAssertReadOnly($r, $beforeSession, $beforeSettings, $beforePermissions);
    return $r->data['response']->output;
}
function entryNativePreserved($output) {
    $native = entryNativeHtml();
    preg_match('~<button\b[^>]*id="button-upload"[^>]*>[\s\S]*?</button>~', $native, $match, PREG_OFFSET_CAPTURE);
    entryAssert(isset($match[0]), 'Native upload button fixture is missing');
    $end = $match[0][1] + strlen($match[0][0]);
    entryEqual(substr($output, 0, $end), substr($native, 0, $end), 'Native upload form or button changed');
    $tail = substr($native, $end);
    entryEqual(substr($output, -strlen($tail)), $tail, 'Native upload handler, history or progress UI changed');
    entryEqual(substr_count($output, 'id="button-upload"'), 1, 'Native upload button was duplicated');
}

entryTest('Pinned Club Edition controller, OCMOD compiler, Twig and UI assets match their original Git blobs', function() {
    $metadata = json_decode(file_get_contents(entryFixtureRoot().'sources.json'), true);
    entryEqual($metadata['source_commit'], 'a6c7f713aa7bddd684097dad7c19f1dee74475ab', 'Unexpected CE fixture revision');
    entryEqual(count($metadata['files']), 8, 'Required CE fixtures are incomplete');
    foreach ($metadata['files'] as $name => $record) entryEqual(entryBlobSha(entryFixtureRoot().$name), $record['blob_sha'], 'Upstream fixture changed: '.$name);
});

entryTest('Actual CE refresh applies the single module XML operation without changing native files', function() use ($root) {
    entryAssert(class_exists('DOMDocument'), 'The native OCMOD regression requires ext-dom');
    $xml = file_get_contents($root.'/install.xml');
    $dom = new DOMDocument();
    entryAssert($dom->loadXML($xml), 'Module OCMOD XML is malformed');
    entryEqual($dom->getElementsByTagName('code')->item(0)->textContent, 'felice_countertop_installer_entry', 'OCMOD code is not stable');
    entryEqual($dom->getElementsByTagName('file')->length, 1, 'Bridge must modify only one native controller');
    entryEqual($dom->getElementsByTagName('file')->item(0)->getAttribute('path'), 'admin/controller/marketplace/installer.php', 'OCMOD target changed');
    entryEqual($dom->getElementsByTagName('operation')->length, 1, 'Bridge must use one independent OCMOD operation');
    entryEqual($dom->getElementsByTagName('operation')->item(0)->getAttribute('error'), 'skip', 'Missing native anchor must not abort unrelated modifications');
    entryEqual($dom->getElementsByTagName('add')->item(0)->getAttribute('position'), 'replace', 'Unexpected OCMOD insertion mode');

    require_once entryFixtureRoot().'modification.php';
    $r = entryRegistry();
    $r->data['model_setting_setting']->allowNativeMaintenance = true;
    $r->data['model_setting_modification'] = new HplEntryModifications();
    $r->data['model_setting_modification']->xml = $xml;
    $before = entrySnapshot(dirname(rtrim(DIR_APPLICATION, '/')).'/');
    $controller = new ControllerMarketplaceModification($r);
    $redirected = false;
    try { $controller->refresh(); }
    catch (HplEntryRedirect $e) { $redirected = true; }
    entryAssert($redirected, 'Native OCMOD refresh did not complete');
    entryAssert(strpos($r->data['response']->location, 'route=marketplace/modification') !== false, 'Native refresh redirect changed');
    entryEqual($r->data['model_setting_setting']->mutations, array(array('config', 'config_maintenance', true), array('config', 'config_maintenance', 0)), 'Native compiler did not restore maintenance state');
    entryEqual(entrySnapshot(dirname(rtrim(DIR_APPLICATION, '/')).'/'), $before, 'OCMOD compilation changed original shop files');
    $compiled = DIR_MODIFICATION.'admin/controller/marketplace/installer.php';
    entryAssert(is_file($compiled), 'Native compiler did not generate the installer controller');
    entryEqual(count(entrySnapshot(DIR_MODIFICATION)), 1, 'OCMOD touched additional native files');
    $code = file_get_contents($compiled);
    entryEqual(substr_count($code, 'FeliceCountertopAdminEntry::inject('), 1, 'OCMOD bridge is missing or duplicated');
    entryAssert(strpos(file_get_contents(DIR_LOGS.'ocmod.log'), 'NOT FOUND') === false, 'Native OCMOD search did not match CE source');
    require_once $compiled;
});

if (!class_exists('ControllerMarketplaceInstaller', false)) {
    echo json_encode(array('passed' => $passed, 'failed' => count($failed), 'failures' => $failed), JSON_PRETTY_PRINT)."\n";
    exit(1);
}

entryTest('Modified actual CE index adds one adjacent site updater panel and preserves upload/history/progress', function() use ($base) {
    $r = entryRegistry();
    $beforeFiles = entrySnapshot($base.'/site/');
    $output = entryPage($r);
    entryNativePreserved($output);
    entryEqual(substr_count($output, 'id="felice-site-github-entry"'), 1, 'GitHub wrapper is missing or duplicated');
    $button = entryNode($output, 'felice-site-github-update');
    entryAssert($button !== null && $button->tagName === 'button' && !$button->hasAttribute('disabled'), 'Native installer cannot open site update panel');
    entryAssert(!$button->hasAttribute('href'), 'Site updater must stay inside the installer');
    entryEqual($button->getAttribute('aria-controls'), 'felice-site-updates', 'Button lost its inline panel');
    entryEqual($button->getAttribute('title'), 'Обновление сайта через GitHub', 'Update tooltip is not site-wide');
    entryAssert(entryNode($output, 'felice-site-check') !== null, 'Check/download/install panel missing');
    entryEqual($r->data['model_setting_extension']->reads, array(), 'Rendering still depends on calculator installed state');
    entryEqual($r->data['load']->models, array(), 'Rendering loads unexpected mutable services');
    entryEqual($r->data['load']->controllers, array('common/header', 'common/column_left', 'common/footer'), 'Native index invoked extra controllers');
    entryEqual($r->data['load']->views[0]['data']['user_token'], 'entry-test-token', 'Native view lost its session token');
    entryEqual(entrySnapshot($base.'/site/'), $beforeFiles, 'Installer rendering wrote shop files');
});

entryTest('Expired, missing and malformed tokens and absent installer access leave the native page unchanged', function() {
    foreach (array('wrong', 'missing', 'array', 'missing-session', 'empty-session', 'array-session', 'installer-access') as $case) {
        $r = entryRegistry();
        if ($case === 'wrong') $r->data['request']->get['user_token'] = 'expired';
        elseif ($case === 'missing') unset($r->data['request']->get['user_token']);
        elseif ($case === 'array') $r->data['request']->get['user_token'] = array('entry-test-token');
        elseif ($case === 'missing-session') unset($r->data['session']->data['user_token']);
        elseif ($case === 'empty-session') $r->data['session']->data['user_token'] = '';
        elseif ($case === 'array-session') $r->data['session']->data['user_token'] = array('entry-test-token');
        else $r->data['user']->permissions['access:marketplace/installer'] = false;
        entryEqual(entryRender($r), entryNativeHtml(), 'Unauthorised bridge rendered for '.$case);
        entryEqual($r->data['load']->models, array(), 'Unauthorised bridge queried extension state for '.$case);
        entryEqual($r->data['url']->calls, array(), 'Unauthorised bridge produced privileged links for '.$case);
    }
});

entryTest('Site updater remains available when the calculator is uninstalled, disabled or inaccessible', function() {
    foreach (array(array('installed' => false), array('moduleAccess' => false), array('installed' => false, 'moduleAccess' => false)) as $options) {
        $r = entryRegistry($options);
        $output = entryPage($r);
        entryNativePreserved($output);
        $button = entryNode($output, 'felice-site-github-update');
        entryAssert($button !== null && !$button->hasAttribute('disabled'), 'Calculator state disabled the independent site updater');
        entryAssert(!entryNode($output, 'felice-site-check')->hasAttribute('disabled'), 'Calculator state blocked native installer permissions');
        foreach ($r->data['user']->checks as $check) entryAssert($check[1] !== 'extension/module/felice_countertop', 'Rendering still asks for calculator permissions');
        foreach ($r->data['url']->calls as $call) entryAssert(in_array($call[0], array('marketplace/installer', 'marketplace/modification'), true), 'Site updater navigates outside native installer tools');
        entryEqual($r->data['model_setting_extension']->reads, array(), 'Calculator installed state was queried');
    }
    $r = entryRegistry(array('installerModify' => false));
    $output = entryPage($r);
    entryAssert(entryNode($output, 'felice-site-check')->hasAttribute('disabled'), 'Read-only installer user can submit updates');
    entryAssert(strpos($output, 'права изменения раздела') !== false, 'Read-only explanation missing');
});

entryTest('View-after event uses the exact native route, preserves data and is idempotent with OCMOD', function() {
    $definitions = FeliceCountertopPlacement::adminEvents();
    entryEqual($definitions, array(array('code' => 'felice_hpl_installer_entry', 'trigger' => 'admin/view/marketplace/installer/after', 'action' => 'extension/module/felice_countertop/installerEntry')), 'Native after-event contract changed');
    entryEqual(count(FeliceCountertopPlacement::categoryEvents()), 2, 'Category hooks changed while adding admin entry');
    $r = entryRegistry();
    $controller = new ControllerExtensionModuleFeliceCountertop($r);
    $route = 'marketplace/installer';
    $data = array('native' => array('preserve' => true));
    $beforeData = $data;
    $output = entryNativeHtml();
    $result = $controller->installerEntry($route, $data, $output);
    entryEqual($result, null, 'After-event must mutate output by reference without replacing loader return handling');
    entryEqual($data, $beforeData, 'After-event changed native template data');
    entryEqual($route, 'marketplace/installer', 'After-event changed native view route');
    $once = $output;
    $controller->installerEntry($route, $data, $output);
    entryEqual($output, $once, 'Repeated event duplicated GitHub entry');
    entryEqual(FeliceCountertopAdminEntry::inject($r, $output), $once, 'OCMOD duplicated event-rendered entry');
    $r->data['load']->afterEvent = true;
    entryEqual(entryPage($r), $once, 'Actual CE index with both OCMOD and event rendered different output');
    $other = 'marketplace/installer_history';
    $output = entryNativeHtml();
    $controller->installerEntry($other, $data, $output);
    entryEqual($output, entryNativeHtml(), 'After-event changed an unrelated native view');
});

entryTest('Unrelated routes, missing or ambiguous upload anchors and non-string output pass through', function() {
    $r = entryRegistry();
    $r->data['request']->get['route'] = 'marketplace/extension';
    entryEqual(entryRender($r), entryNativeHtml(), 'Helper changed an unrelated admin page');
    $r = entryRegistry();
    foreach (array('', '<div>Different native layout</div>', entryNativeHtml().'<button id="button-upload">second</button>', 0, false, array('native')) as $value) {
        entryEqual(FeliceCountertopAdminEntry::inject($r, $value), $value, 'Helper changed an unsupported or ambiguous output');
    }
    entryEqual(FeliceCountertopAdminEntry::inject($r, null), null, 'Helper converted null output');
    entryEqual($r->data['load']->models, array(), 'Unsupported output queried module state');
});

entryTest('Calculator file removal does not remove site updating; missing shared helper preserves native installer', function() {
    foreach (array(DIR_APPLICATION.'controller/extension/module/felice_countertop.php', DIR_APPLICATION.'view/template/extension/module/felice_countertop.twig') as $file) {
        $bytes = file_get_contents($file); unlink($file);
        try {
            $r = entryRegistry(); $output = entryPage($r);
            entryNativePreserved($output);
            entryAssert(entryNode($output, 'felice-site-updates') !== null, 'Calculator file removal removed site updates');
        } finally { entryWrite($file, $bytes); }
    }
    foreach (array('admin_entry.php', 'site_admin.php', 'site_updater.php') as $name) {
        $file = DIR_SYSTEM.'library/felice_countertop/'.$name;
        $bytes = file_get_contents($file); unlink($file);
        try {
            $r = entryRegistry();
            entryEqual(entryPage($r), entryNativeHtml(), 'Missing optional helper broke native installer: '.$name);
            $route = 'marketplace/installer'; $data = array(); $output = entryNativeHtml();
            (new ControllerExtensionModuleFeliceCountertop($r))->installerEntry($route, $data, $output);
            entryEqual($output, entryNativeHtml(), 'Stale after-event broke native installer: '.$name);
        } finally { entryWrite($file, $bytes); }
    }
    $r = entryRegistry(); $r->data['model_setting_extension']->fail = true;
    entryAssert(entryNode(entryPage($r), 'felice-site-updates') !== null, 'Site updater still calls extension-installed model');
});

entryTest('Current token uses the native installer URL and is safely encoded in inline bootstrap', function() {
    $token = 'test&token="quoted"';
    $r = entryRegistry(array('token' => $token));
    $output = entryRender($r);
    entryAssert(entryNode($output, 'felice-site-github-update') !== null, 'Encoded-token update button missing');
    entryEqual($r->data['url']->calls[0], array('marketplace/installer', 'user_token='.rawurlencode($token), true), 'Bridge bypassed native secure URL service');
    entryAssert(strpos($output, 'test%26token%3D%22quoted%22') !== false, 'Encoded token missing from action URL');
    entryAssert(strpos($output, 'route=extension/module/felice_countertop') === false, 'Update operations still route through calculator');
});

entryTest('POST actions require native installer modification rights and session token; GET does not change files', function() use ($base) {
    foreach (array('token', 'modify', 'method', 'array-action', 'unknown') as $case) {
        $r = entryRegistry();
        $r->data['request']->post = array('felice_site_action' => 'download');
        $r->data['request']->server['REQUEST_METHOD'] = 'POST';
        if ($case === 'token') $r->data['request']->get['user_token'] = 'expired';
        elseif ($case === 'modify') $r->data['user']->permissions['modify:marketplace/installer'] = false;
        elseif ($case === 'method') $r->data['request']->server['REQUEST_METHOD'] = 'GET';
        elseif ($case === 'array-action') $r->data['request']->post['felice_site_action'] = array('install');
        else $r->data['request']->post['felice_site_action'] = 'arbitrary-code';
        $before = entrySnapshot($base.'/');
        $result = FeliceCountertopAdminEntry::inject($r, entryNativeHtml());
        $decoded = json_decode($result, true);
        entryAssert(is_array($decoded) && $decoded['ok'] === false && !empty($decoded['error']), 'Unsafe action was not rejected: '.$case);
        entryEqual(FeliceCountertopAdminEntry::inject($r, $result), $result, 'Double OCMOD/event invocation executed action again');
        entryEqual(entrySnapshot($base.'/'), $before, 'Rejected action wrote files: '.$case);
        entryEqual(count($r->data['response']->headers), 2, 'Double invocation repeated response side effects');
        entryEqual($r->data['db']->mutations, array(), 'Rejected action mutated database');
    }
    $r = entryRegistry(); $r->data['request']->get['felice_site_action'] = 'install';
    entryAssert(entryNode(entryPage($r), 'felice-site-updates') !== null, 'GET query was treated as an action');
});

entryTest('Legacy update completion flash appears in the native site panel and is consumed once', function() {
    $r = entryRegistry();
    $r->data['session']->data['felice_site_flash'] = array('success' => 'Установлена версия 0.2.5.', 'error' => '');
    $output = FeliceCountertopAdminEntry::inject($r, entryNativeHtml());
    entryAssert(strpos($output, 'Установлена версия 0.2.5.') !== false, 'Old updater completion is not transferred');
    entryAssert(!isset($r->data['session']->data['felice_site_flash']), 'Completion flash was not consumed');
    entryAssert(!entryNode($output, 'felice-site-updates')->hasAttribute('hidden'), 'Completion panel stays hidden');
    entryEqual($r->data['model_setting_setting']->mutations, array(), 'Flash wrote settings');
});

echo json_encode(array('passed' => $passed, 'failed' => count($failed), 'failures' => $failed), JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE)."\n";
exit(count($failed) ? 1 : 0);
