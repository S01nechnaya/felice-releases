<?php
require_once dirname(__DIR__, 3) . '/classes/inbox.php';
if (!FeliceMessengersInbox::signedIn()) {
    http_response_code(403);
    exit('Для доступа к мессенджерам завершите вход в CRM.');
}
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'GET' || !empty($app_module_action)) {
    http_response_code(405);
    header('Allow: GET');
    exit('Откройте раздел «Мессенджеры» через меню CRM.');
}
if (!headers_sent()) header('Cache-Control: private, no-store');
$feliceMessengersInbox = FeliceMessengersInbox::sections();
