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

entryTest('Modified actual CE index adds one adjacent GitHub link and preserves upload/history/progress', function() use ($base) {
    $r = entryRegistry();
    $beforeFiles = entrySnapshot($base.'/site/');
    $output = entryPage($r);
    entryNativePreserved($output);
    entryEqual(substr_count($output, 'id="felice-hpl-github-entry"'), 1, 'GitHub wrapper is missing or duplicated');
    $link = entryNode($output, 'felice-hpl-github-update');
    entryAssert($link !== null && $link->tagName === 'a', 'Installed authorised module has no active update link');
    entryEqual($link->getAttribute('href'), 'https://felice.test/renamed-secret-admin/index.php?route=extension/module/felice_countertop&user_token=entry-test-token#felice-hpl-updates', 'Update link lost the native URL, current token or updates anchor');
    entryEqual($link->getAttribute('title'), 'Обновление калькулятора HPL через GitHub', 'Update tooltip changed');
    entryEqual($r->data['model_setting_extension']->reads, array('module'), 'Installed state was not checked exactly once');
    entryEqual($r->data['load']->models, array('setting/extension'), 'Rendering loads unexpected mutable services');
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

entryTest('Uninstalled module with stale permissions and installed module without access show disabled GitHub and native Modules', function() {
    foreach (array(array('installed' => false), array('moduleAccess' => false), array('installed' => false, 'moduleAccess' => false)) as $options) {
        $r = entryRegistry($options);
        $output = entryPage($r);
        entryNativePreserved($output);
        $button = entryNode($output, 'felice-hpl-github-update');
        entryAssert($button !== null && $button->tagName === 'button' && $button->hasAttribute('disabled'), 'Unauthorised or unactivated module retained an active GitHub link');
        entryEqual($button->getAttribute('aria-disabled'), 'true', 'Disabled action is missing accessible state');
        entryAssert(!$button->hasAttribute('href'), 'Disabled action still navigates to module');
        $modules = entryNode($output, 'felice-hpl-activate-module');
        entryAssert($modules !== null, 'Native module activation route is missing');
        entryEqual($modules->getAttribute('href'), 'https://felice.test/renamed-secret-admin/index.php?route=marketplace/extension&user_token=entry-test-token&type=module', 'Fallback uses a hardcoded admin path or loses its token/type');
        foreach ($r->data['url']->calls as $call) entryAssert($call[0] !== 'extension/module/felice_countertop', 'Disabled entry linked to the module index and its event repair');
    }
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

entryTest('Missing module files, absent helper after rollback and model errors preserve native installer availability', function() {
    foreach (array(DIR_APPLICATION.'controller/extension/module/felice_countertop.php', DIR_APPLICATION.'view/template/extension/module/felice_countertop.twig', DIR_SYSTEM.'library/felice_countertop/admin_entry.php') as $file) {
        $bytes = file_get_contents($file);
        unlink($file);
        try {
            $r = entryRegistry();
            entryEqual(entryPage($r), entryNativeHtml(), 'Stale OCMOD broke native installer after removal of '.$file);
            $route = 'marketplace/installer'; $data = array(); $output = entryNativeHtml();
            (new ControllerExtensionModuleFeliceCountertop($r))->installerEntry($route, $data, $output);
            entryEqual($output, entryNativeHtml(), 'Stale after-event broke native installer after removal of '.$file);
        } finally { entryWrite($file, $bytes); }
    }
    $r = entryRegistry(); $r->data['model_setting_extension']->fail = true;
    entryEqual(entryPage($r), entryNativeHtml(), 'Optional extension lookup error broke native index');
    $r->data['load']->afterEvent = true;
    entryEqual(entryPage($r), entryNativeHtml(), 'Optional extension lookup error broke event-enabled native index');
});

entryTest('Current token is encoded and links use the same URL service with safely escaped attributes', function() {
    $token = 'test&token="quoted"';
    $r = entryRegistry(array('token' => $token));
    $output = entryRender($r);
    $link = entryNode($output, 'felice-hpl-github-update');
    entryAssert($link !== null, 'Encoded-token update link is missing');
    $href = $link->getAttribute('href');
    parse_str(parse_url($href, PHP_URL_QUERY), $args);
    entryEqual($args['route'], 'extension/module/felice_countertop', 'Token changed the navigation route');
    entryEqual($args['user_token'], $token, 'Token was not encoded or did not round-trip');
    entryEqual(parse_url($href, PHP_URL_FRAGMENT), 'felice-hpl-updates', 'Token changed the target anchor');
    entryAssert(!$link->hasAttribute('quoted'), 'Token escaped into a new HTML attribute');
    entryEqual($r->data['url']->calls[0], array('extension/module/felice_countertop', 'user_token='.rawurlencode($token), true), 'Bridge bypassed native secure URL service');
});

echo json_encode(array('passed' => $passed, 'failed' => count($failed), 'failures' => $failed), JSON_PRETTY_PRINT | JSON_UNESCAPED_UNICODE)."\n";
exit(count($failed) ? 1 : 0);
