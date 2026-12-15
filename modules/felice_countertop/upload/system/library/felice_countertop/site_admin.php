<?php
require_once __DIR__.'/site_updater.php';

/** Native installer adapter. GET renders; only authenticated POST actions can change files. */
class FeliceSiteAdmin {
    const ENTRY_ID = 'felice-site-github-entry';
    private static $handled;

    private static function roots() {
        return array('admin' => DIR_APPLICATION,
            'catalog' => defined('DIR_CATALOG') ? DIR_CATALOG : dirname(rtrim(DIR_APPLICATION, '/\\')).'/catalog/',
            'system' => DIR_SYSTEM);
    }
    private static function storage() { return defined('DIR_STORAGE') ? DIR_STORAGE : DIR_SYSTEM.'storage/'; }
    private static function updater() { return new FeliceSiteUpdater(self::roots(), self::storage()); }
    private static function escape($text) { return htmlspecialchars((string)$text, ENT_QUOTES, 'UTF-8'); }

    private static function legacyUpdater() {
        if (!is_file(__DIR__.'/updater.php') || !is_file(__DIR__.'/config.php')) return null;
        require_once __DIR__.'/updater.php';
        return new FeliceCountertopUpdater(self::roots(), self::storage(), self::updater()->currentVersion('felice_countertop'));
    }

    private static function backup($updater) {
        $record = $updater->status();
        if (!$record) {
            $legacy = self::legacyUpdater();
            $record = $legacy ? $legacy->status() : null;
            if ($record) { $record['component'] = 'felice_countertop'; $record['name'] = 'Калькулятор столешниц'; $record['legacy'] = true; }
        }
        if (!$record) return null;
        return array('id' => $record['id'], 'component' => $record['component'],
            'name' => isset($record['name']) ? $record['name'] : $record['component'], 'from' => $record['from'], 'to' => $record['to'],
            'state' => $record['state'], 'created_at' => isset($record['created_at']) ? $record['created_at'] : '',
            'legacy' => !empty($record['legacy']), 'files_count' => count($record['files']),
            'modification_refresh_required' => !empty($record['modification_files']));
    }

    private static function stage($updater) {
        $stage = $updater->staged();
        if (!$stage) return null;
        return array('id' => $stage['id'], 'component' => $stage['component'], 'version' => $stage['version'],
            'sha256' => $stage['sha256'], 'files_count' => $stage['files_count'], 'release' => $stage['release'],
            'modification_refresh_required' => !empty($stage['modification_files']));
    }

    private static function value($request, $key) {
        return isset($request->post[$key]) && is_string($request->post[$key]) ? $request->post[$key] : null;
    }

    private static function legacyRollbackEvents($registry, $version) {
        if (version_compare($version, '0.2.3', '>=')) return;
        $codes = array('felice_hpl_installer_entry');
        if (version_compare($version, '0.2.1', '<')) $codes = array_merge($codes, array('felice_hpl_category_assets', 'felice_hpl_category_entry'));
        $registry->get('load')->model('setting/event');
        foreach ($codes as $code) $registry->get('model_setting_event')->deleteEventByCode($code);
    }

    private static function dispatch($registry, $request, $user, $authorized) {
        if (self::$handled === null) self::$handled = new SplObjectStorage();
        if (self::$handled->contains($registry)) return self::$handled[$registry];
        try {
            if (!$authorized) throw new RuntimeException('Сессия администратора устарела или нет доступа к установке дополнений.');
            if (!isset($request->server['REQUEST_METHOD']) || $request->server['REQUEST_METHOD'] !== 'POST') throw new RuntimeException('Действие требует отправки формы POST.');
            if (!$user->hasPermission('modify', 'marketplace/installer')) throw new RuntimeException('Нужны права изменения раздела «Установка дополнений».');
            $action = self::value($request, 'felice_site_action');
            $updater = self::updater();
            $result = array('ok' => true);
            if ($action === 'check') {
                $feed = $updater->check();
                $result['releases'] = $feed['releases'];
                $result['message'] = count($feed['releases']) ? 'Каталог обновлений сайта получен.' : 'Опубликованных обновлений пока нет.';
            } elseif ($action === 'download') {
                $updater->download(self::value($request, 'component'), self::value($request, 'version'), self::value($request, 'sha256'));
                $result['message'] = 'Пакет скачан и проверен. Теперь его можно установить.';
            } elseif ($action === 'install') {
                $record = $updater->install(self::value($request, 'component'), self::value($request, 'version'),
                    self::value($request, 'sha256'), self::value($request, 'stage_id'));
                $result['message'] = 'Установлено: '.$record['name'].' '.$record['to'].'. Файлы сохранены в резервной копии.';
                if (!empty($record['modification_files'])) {
                    $result['modification_refresh_required'] = true;
                    $result['message'] = 'Файлы выпуска '.$record['to'].' заменены. Для завершения обновления нажмите «Обновить» в штатном разделе «Модификаторы».';
                }
                $result['installed'] = array('component' => $record['component'], 'version' => $record['to']);
            } elseif ($action === 'rollback') {
                if (self::value($request, 'legacy') === '1') {
                    $record = $updater->withLegacyRollback(function() use ($updater, $request) {
                        if ($updater->status()) throw new RuntimeException('Сначала используйте резервную копию центра обновлений сайта.');
                        $legacy = self::legacyUpdater();
                        if (!$legacy) throw new RuntimeException('Прежняя резервная копия недоступна.');
                        return $legacy->rollback(self::value($request, 'backup_id'));
                    });
                    self::legacyRollbackEvents($registry, $record['from']);
                    $record['component'] = 'felice_countertop';
                    $result['reload'] = true;
                } else $record = $updater->rollback(self::value($request, 'backup_id'));
                $result['message'] = 'Восстановлены файлы версии '.$record['from'].'.';
                if (!empty($record['modification_files'])) {
                    $result['modification_refresh_required'] = true;
                    $result['message'] .= ' Для завершения отката обновите штатные модификаторы.';
                }
                $result['restored'] = array('component' => $record['component'], 'version' => $record['from']);
            } else throw new RuntimeException('Неизвестное действие центра обновлений.');
            $result['stage'] = self::stage($updater);
            $result['backup'] = self::backup($updater);
            $result['versions'] = $updater->versions();
        } catch (Throwable $e) {
            $result = array('ok' => false, 'error' => $e->getMessage());
            // A failed automatic restore must expose its recovery button immediately.
            if (isset($updater)) {
                try { $result['stage'] = self::stage($updater); $result['backup'] = self::backup($updater); $result['versions'] = $updater->versions(); }
                catch (Throwable $statusError) { /* Keep the original operation error. */ }
            }
        }
        $json = json_encode($result, JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT);
        $response = $registry->get('response');
        if (is_object($response)) {
            $response->addHeader('Content-Type: application/json; charset=utf-8');
            $response->addHeader('Cache-Control: no-store');
        }
        self::$handled[$registry] = $json;
        return $json;
    }

    public static function inject($registry, $output) {
        if (!is_string($output) || !is_object($registry) || !method_exists($registry, 'get') || !defined('DIR_APPLICATION') || !defined('DIR_SYSTEM')) return $output;
        $request = $registry->get('request'); $session = $registry->get('session'); $user = $registry->get('user'); $url = $registry->get('url');
        if (!is_object($request) || !isset($request->get) || !is_array($request->get) || !isset($request->get['route'])
            || $request->get['route'] !== 'marketplace/installer' || !is_object($session) || !isset($session->data) || !is_array($session->data)
            || !is_object($user) || !is_object($url)) return $output;
        $sent = isset($request->get['user_token']) && is_string($request->get['user_token']) ? $request->get['user_token'] : '';
        $known = isset($session->data['user_token']) && is_string($session->data['user_token']) ? $session->data['user_token'] : '';
        $authorized = $known !== '' && hash_equals($known, $sent) && $user->hasPermission('access', 'marketplace/installer');
        if (isset($request->post) && is_array($request->post) && array_key_exists('felice_site_action', $request->post)) {
            return self::dispatch($registry, $request, $user, $authorized);
        }
        if (!$authorized || strpos($output, self::ENTRY_ID) !== false) return $output;
        $anchor = '~<button\b(?=[^>]*\bid\s*=\s*(["\'])button-upload\1)[^>]*>[\s\S]*?</button>~i';
        if (preg_match_all($anchor, $output, $matches) !== 1) return $output;
        $href = html_entity_decode($url->link('marketplace/installer', 'user_token='.rawurlencode($known), true), ENT_QUOTES, 'UTF-8');
        $boot = array('url' => $href, 'canModify' => $user->hasPermission('modify', 'marketplace/installer'),
            'releases' => array(), 'versions' => array(), 'stage' => null, 'backup' => null, 'error' => '', 'success' => '');
        $boot['modificationUrl'] = html_entity_decode($url->link('marketplace/modification', 'user_token='.rawurlencode($known), true), ENT_QUOTES, 'UTF-8');
        try {
            $updater = self::updater();
            $boot['versions'] = $updater->versions(); $boot['stage'] = self::stage($updater); $boot['backup'] = self::backup($updater);
        } catch (Throwable $e) { $boot['error'] = $e->getMessage(); }
        if (isset($session->data['felice_site_flash']) && is_array($session->data['felice_site_flash'])) {
            foreach (array('error', 'success') as $key) {
                if (isset($session->data['felice_site_flash'][$key]) && is_string($session->data['felice_site_flash'][$key])) $boot[$key] = $session->data['felice_site_flash'][$key];
            }
            unset($session->data['felice_site_flash']);
        }
        $html = self::panel($boot);
        return preg_replace_callback($anchor, function($match) use ($html) { return $match[0]."\n".$html; }, $output, 1);
    }

    private static function panel($boot) {
        $disabled = $boot['canModify'] ? '' : ' disabled aria-disabled="true"';
        $open = $boot['error'] !== '' || $boot['success'] !== '';
        $html = '<span id="'.self::ENTRY_ID.'" style="display:inline-block;margin-left:6px;max-width:100%;vertical-align:top">'
            .'<button type="button" id="felice-site-github-update" class="btn btn-default" aria-controls="felice-site-updates" aria-expanded="'.($open ? 'true' : 'false').'"'
            .' style="max-width:100%;white-space:normal" title="Обновление сайта через GitHub"><i class="fa fa-github" aria-hidden="true"></i> Обновление через GitHub</button></span>'
            .'<section id="felice-site-updates" class="panel panel-default" style="margin:16px 0 0;max-width:100%"'.($open ? '' : ' hidden').'>'
            .'<div class="panel-heading"><h3 class="panel-title"><i class="fa fa-github" aria-hidden="true"></i> Обновление сайта через GitHub</h3></div>'
            .'<div class="panel-body"><p>Проверяйте и устанавливайте опубликованные обновления сайта, оформления и дополнений.</p>'
            .'<div id="felice-site-notice" role="status" aria-live="polite"></div>'
            .'<button type="button" id="felice-site-check" class="btn btn-primary"'.$disabled.'><i class="fa fa-refresh" aria-hidden="true"></i> Проверить обновления</button>'
            .'<p id="felice-site-github-help" class="help-block" style="margin-top:8px">Сначала скачайте выбранный пакет. После проверки файлов станет доступна установка.</p>'
            .($boot['canModify'] ? '' : '<p class="text-warning">Для скачивания, установки и отката нужны права изменения раздела «Установка дополнений».</p>')
            .'<div id="felice-site-releases" style="margin-top:14px"></div><div id="felice-site-backup" style="margin-top:14px"></div>'
            .'<p class="help-block" style="margin-top:12px">Центр обновлений сайта '.self::escape(FeliceSiteUpdater::VERSION).'. Настройки и данные магазина сохраняются.</p>'
            .'</div></section><style>#felice-site-updates[hidden]{display:none!important}#felice-site-updates .felice-site-card{border:1px solid #ddd;border-radius:4px;padding:12px;margin:12px 0;overflow-wrap:anywhere}'
            .'#felice-site-updates .felice-site-actions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}#felice-site-updates .felice-site-notes{white-space:pre-line;margin:8px 0}'
            .'#felice-site-updates button{max-width:100%;white-space:normal}#felice-site-updates .felice-site-muted{color:#666;font-size:12px}</style>';
        $json = json_encode($boot, JSON_UNESCAPED_UNICODE | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT);
        $script = <<<'JS'
(function () {
  'use strict';
  var boot = __FELICE_SITE_BOOT__, panel = document.getElementById('felice-site-updates');
  if (!panel || panel.getAttribute('data-initialized')) return;
  panel.setAttribute('data-initialized', '1');
  var toggle = document.getElementById('felice-site-github-update'), check = document.getElementById('felice-site-check');
  var releases = document.getElementById('felice-site-releases'), backup = document.getElementById('felice-site-backup'), notice = document.getElementById('felice-site-notice'), busy = false;
  function node(tag, text, className) { var value = document.createElement(tag); if (text !== undefined) value.textContent = text; if (className) value.className = className; return value; }
  function open() { panel.hidden = false; toggle.setAttribute('aria-expanded', 'true'); }
  toggle.addEventListener('click', function () { if (panel.hidden) open(); else { panel.hidden = true; toggle.setAttribute('aria-expanded', 'false'); } });
  if (location.hash === '#felice-site-updates' || boot.error || boot.success) open();
  function message(text, error) { notice.textContent = text || ''; notice.className = text ? 'alert alert-' + (error ? 'danger' : 'success') : ''; }
  function modificationLink(parent) { var link = node('a', 'Открыть штатный раздел «Модификаторы»'); link.href = boot.modificationUrl; link.target = '_blank'; link.rel = 'noopener noreferrer'; parent.appendChild(node('br')); parent.appendChild(link); }
  function versionCompare(left, right) { var a = String(left).split('.'), b = String(right).split('.'); for (var i = 0; i < Math.max(a.length, b.length); i++) { var d = Number(a[i] || 0) - Number(b[i] || 0); if (d) return d; } return 0; }
  function setBusy(value) { busy = value; Array.prototype.forEach.call(panel.querySelectorAll('button'), function (button) { button.disabled = value || !boot.canModify || button.getAttribute('data-unavailable') === '1'; }); }
  function action(name, values, pending) {
    if (busy || !boot.canModify) return;
    open(); setBusy(true); notice.textContent = pending; notice.className = 'alert alert-info';
    var body = 'felice_site_action=' + encodeURIComponent(name);
    Object.keys(values || {}).forEach(function (key) { body += '&' + encodeURIComponent(key) + '=' + encodeURIComponent(values[key]); });
    fetch(boot.url, {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8', 'Accept':'application/json'}, body:body})
      .then(function (response) { return response.json(); })
      .then(function (result) {
        if (!result) throw new Error('Не удалось выполнить действие.');
        ['releases', 'stage', 'backup', 'versions'].forEach(function (key) { if (Object.prototype.hasOwnProperty.call(result, key)) boot[key] = result[key]; });
        if (!result.ok) { render(); throw new Error(result.error || 'Не удалось выполнить действие.'); }
        var changed = result.installed || result.restored;
        if (changed) boot.releases.forEach(function (release) { if (release.component === changed.component) { release.current_version = changed.version; release.available = versionCompare(release.version, changed.version) > 0; } });
        render(); message(result.message + (result.reload ? ' Обновите страницу, чтобы открыть восстановленный интерфейс.' : ''), false);
        if (result.modification_refresh_required) { notice.className = 'alert alert-warning'; modificationLink(notice); }
      })
      .catch(function (error) { message(error.message && error.message !== 'Unexpected token < in JSON at position 0' ? error.message : 'Ответ сервера не получен. Проверьте сессию администратора и повторите действие.', true); })
      .then(function () { setBusy(false); });
  }
  function selection(release) { return {component:release.component, version:release.version, sha256:release.sha256}; }
  function isStaged(release) { return boot.stage && boot.stage.component === release.component && boot.stage.version === release.version && boot.stage.sha256 === release.sha256; }
  function card(release) {
    var box = node('div', undefined, 'felice-site-card'); box.setAttribute('data-component', release.component);
    box.appendChild(node('strong', release.name + ' · ' + release.version));
    box.appendChild(node('p', 'Установленная версия: ' + (release.current_version === '0.0.0' ? 'ещё не установлен' : release.current_version), 'felice-site-muted'));
    if (release.notes) box.appendChild(node('p', release.notes, 'felice-site-notes'));
    if (!release.available) { box.appendChild(node('p', 'Установлена актуальная или более новая версия.', 'text-success')); return box; }
    var controls = node('div', undefined, 'felice-site-actions'), download = node('button', isStaged(release) ? 'Скачать заново' : 'Скачать пакет', 'btn btn-default');
    download.type = 'button'; download.disabled = !boot.canModify;
    download.addEventListener('click', function () { action('download', selection(release), 'Скачиваем и проверяем пакет…'); }); controls.appendChild(download);
    var ready = isStaged(release) && !(boot.backup && ['installing', 'failed'].indexOf(boot.backup.state) !== -1);
    var install = node('button', 'Установить ' + release.version, 'btn btn-success'); install.type = 'button';
    install.setAttribute('data-unavailable', ready ? '0' : '1'); install.disabled = !boot.canModify || !ready;
    install.addEventListener('click', function () { if (!ready) return; var data = selection(release); data.stage_id = boot.stage.id; action('install', data, 'Устанавливаем обновление и сохраняем прежние файлы…'); }); controls.appendChild(install);
    var source = node('a', 'Скачать архив на компьютер'); source.href = release.package_url; source.target = '_blank'; source.rel = 'noopener noreferrer'; controls.appendChild(source);
    box.appendChild(controls);
    if (isStaged(release)) box.appendChild(node('p', 'Пакет скачан. Проверены SHA-256 и ' + boot.stage.files_count + ' файлов. Можно установить.', 'text-success'));
    if (isStaged(release) && boot.stage.modification_refresh_required) {
      var warning = node('p', 'После установки потребуется нажать «Обновить» в штатном разделе «Модификаторы», чтобы изменения вступили в силу.', 'alert alert-warning');
      modificationLink(warning); box.appendChild(warning);
    }
    return box;
  }
  function render() {
    releases.textContent = ''; backup.textContent = '';
    var list = boot.releases.slice();
    if (boot.stage && !list.some(function (release) { return release.component === boot.stage.component; })) list.push(boot.stage.release);
    list.forEach(function (release) { releases.appendChild(card(release)); });
    if (boot.backup) {
      var value = boot.backup, box = node('div', undefined, 'felice-site-card'); box.appendChild(node('strong', 'Резервная копия: ' + value.name));
      box.appendChild(node('p', value.from + ' → ' + value.to + ' · файлов: ' + value.files_count));
      if (['installed', 'installing', 'failed'].indexOf(value.state) !== -1) {
        var rollback = node('button', 'Откатить к ' + value.from, 'btn btn-warning'); rollback.type = 'button'; rollback.disabled = !boot.canModify; rollback.id = 'felice-site-rollback';
        rollback.addEventListener('click', function () { action('rollback', {backup_id:value.id, legacy:value.legacy ? '1' : '0'}, 'Восстанавливаем прежние файлы…'); }); box.appendChild(rollback);
      } else box.appendChild(node('p', 'Откат уже выполнен.', 'text-muted'));
      if (value.modification_refresh_required) { var refresh = node('p', 'Для применения этих файлов требуется обновление модификаторов.', 'text-warning'); modificationLink(refresh); box.appendChild(refresh); }
      backup.appendChild(box);
    }
  }
  check.addEventListener('click', function () { action('check', {}, 'Проверяем опубликованные обновления сайта…'); });
  render(); message(boot.error || boot.success, Boolean(boot.error));
})();
JS;
        return $html.'<script>'.str_replace('__FELICE_SITE_BOOT__', $json, $script).'</script>';
    }
}
