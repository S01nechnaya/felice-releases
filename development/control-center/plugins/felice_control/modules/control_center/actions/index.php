<?php
require_once dirname(__DIR__,3).'/classes/registry.php';
if (!fcc_admin($app_user ?? null)) {
    http_response_code(403);
    exit('Нет доступа к Контрол-центру');
}
require_once dirname(__DIR__,3).'/classes/control.php';
$fccKey = $_GET['section'] ?? 'overview';
if (!is_string($fccKey) || ($fccKey !== 'overview' && !isset(fcc_sections()[$fccKey]))) {
    http_response_code(404);
    exit('Раздел не найден');
}
$fccMethod = $_SERVER['REQUEST_METHOD'] ?? 'GET';
if (!in_array($fccMethod, ['GET','POST'], true)) {
    header('Allow: GET, POST');
    http_response_code(405);
    exit;
}
$fccState = &$_SESSION['felice_control_standalone'];
if (!is_array($fccState) || ($fccState['user'] ?? null) !== (string)$app_user['id']) {
    $fccState = ['user'=>(string)$app_user['id'], 'csrf'=>bin2hex(random_bytes(32)), 'packages'=>[]];
}
$fccURL = url_for(FCC_ROUTE, 'section='.$fccKey);
if ($fccMethod === 'POST') {
    try {
        $fccState['flash'][$fccKey] = ['ok',fcc_command($fccKey, $_POST, $fccState)];
    } catch (Throwable $fccFailure) {
        $fccState['flash'][$fccKey] = ['error', $fccFailure instanceof RuntimeException
            ? $fccFailure->getMessage() : 'Не удалось обработать запрос. Проверьте конфигурацию и формат пакета.'];
    }
    $fccState['csrf'] = bin2hex(random_bytes(32));
    header('Location: '.$fccURL, true, 303);
    exit;
}
$fccFlash = $fccState['flash'][$fccKey] ?? null;
unset($fccState['flash'][$fccKey]);
$fccModules = fcc_registry();
$fccCurrent = $fccModules[$fccKey] ?? ['label'=>'Модули CRM', 'installed'=>false, 'plugin'=>null];
$fccOthers = fcc_other_plugins();
$fccRows = fcc_history($fccKey);
$fccCandidate = $fccState['packages'][$fccKey] ?? null;
$fccReady = false;
$fccFeed = '';
$fccLast = null;
if ($fccKey !== 'other' && $fccKey !== 'overview') {
    try {
        $fccFeed = fcc_feeds()[$fccKey];
        $fccLast = fcc_last($fccKey);
        $fccReady = true;
        if ($fccFeed !== '') fcc_github_url($fccFeed, $fccKey);
    } catch (RuntimeException $fccFailure) {
        $fccFlash = ['error', $fccFailure->getMessage()];
        $fccFeed = '';
    }
}
$fccHealth = ($_GET['diagnostics'] ?? '') === '1' ? fcc_health() : null;
