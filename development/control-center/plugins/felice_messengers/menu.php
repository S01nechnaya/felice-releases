<?php
require_once __DIR__ . '/classes/inbox.php';
if (FeliceMessengersInbox::signedIn()) {
    $app_plugin_menu['menu'][] = [
        'title' => 'Мессенджеры',
        'url' => url_for('felice_messengers/inbox/index', '', true),
        'class' => 'fa-comments',
    ];
}
