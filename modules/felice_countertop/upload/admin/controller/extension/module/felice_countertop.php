<?php
class ControllerExtensionModuleFeliceCountertop extends Controller {
    private function libraries() {
        require_once DIR_SYSTEM.'library/felice_countertop/config.php';
        require_once DIR_SYSTEM.'library/felice_countertop/catalog.php';
        require_once DIR_SYSTEM.'library/felice_countertop/placement.php';
    }

    private function token() {
        $sent = isset($this->request->get['user_token']) && is_string($this->request->get['user_token'])
            ? $this->request->get['user_token'] : '';
        $known = isset($this->session->data['user_token']) && is_string($this->session->data['user_token'])
            ? $this->session->data['user_token'] : '';
        if ($known === '' || !hash_equals($known, $sent)) {
            throw new RuntimeException('Сессия администратора устарела. Войдите заново.');
        }
    }

    private function authorize($permission = 'modify', $post = true) {
        if ($post && (!isset($this->request->server['REQUEST_METHOD']) || $this->request->server['REQUEST_METHOD'] !== 'POST')) {
            throw new RuntimeException('Действие требует отправки формы POST.');
        }
        $this->token();
        if (!$this->user->hasPermission($permission, 'extension/module/felice_countertop')) {
            throw new RuntimeException('Недостаточно прав для этого действия.');
        }
    }

    private function url($action = '') {
        return html_entity_decode($this->url->link('extension/module/felice_countertop'.($action !== '' ? '/'.$action : ''),
            'user_token='.$this->session->data['user_token'], true), ENT_QUOTES, 'UTF-8');
    }

    private function installerUrl() {
        return html_entity_decode($this->url->link('marketplace/installer',
            'user_token='.$this->session->data['user_token'], true), ENT_QUOTES, 'UTF-8').'#felice-site-updates';
    }

    /** Old bookmarks and the one-time 0.2.4 installation return to the site update centre. */
    private function redirectUpdates() {
        try {
            $this->token();
            if (!$this->user->hasPermission('access', 'marketplace/installer')) {
                throw new RuntimeException('Недостаточно прав для установки дополнений.');
            }
            $this->session->data['felice_site_flash'] = array(
                'success' => isset($this->session->data['felice_hpl_success']) ? $this->session->data['felice_hpl_success'] : '',
                'error' => isset($this->session->data['felice_hpl_error']) ? $this->session->data['felice_hpl_error'] : ''
            );
            unset($this->session->data['felice_hpl_success'], $this->session->data['felice_hpl_error'],
                $this->session->data['felice_hpl_update_feedback'], $this->session->data['felice_hpl_update']);
            $this->response->redirect($this->installerUrl());
        } catch (Throwable $e) {
            $this->response->addHeader('HTTP/1.1 403 Forbidden');
            $this->response->setOutput(htmlspecialchars($e->getMessage(), ENT_QUOTES, 'UTF-8'));
        }
    }

    private function savedSettings() {
        $this->load->model('setting/setting');
        $all = $this->model_setting_setting->getSetting('module_felice_countertop', 0);
        return is_array($all) ? $all : array();
    }

    /** File-only upgrades do not invoke install(): repair our own events on the next authorised admin visit. */
    private function ensureEvents() {
        $this->load->model('setting/event');
        $existing = $this->model_setting_event->getEvents();
        foreach (FeliceCountertopPlacement::events() as $definition) {
            $matching = array();
            foreach ($existing as $event) {
                if (isset($event['code']) && $event['code'] === $definition['code']) {
                    $matching[] = $event;
                }
            }
            if (count($matching) === 1 && $matching[0]['trigger'] === $definition['trigger']
                && $matching[0]['action'] === $definition['action'] && (int)$matching[0]['status'] === 1
                && (int)$matching[0]['sort_order'] === 100) {
                continue;
            }
            // Only module-owned codes are touched; duplicate or obsolete copies are replaced together.
            $this->model_setting_event->deleteEventByCode($definition['code']);
            $this->model_setting_event->addEvent($definition['code'], $definition['trigger'], $definition['action'], 1, 100);
        }
    }

    private function removeEvents($definitions = null) {
        $this->load->model('setting/event');
        foreach ($definitions === null ? FeliceCountertopPlacement::events() : $definitions as $definition) {
            $this->model_setting_event->deleteEventByCode($definition['code']);
        }
    }

    /** Same optional bridge as OCMOD, for modules upgraded through their own updater. */
    public function installerEntry(&$route = null, &$data = null, &$output = null) {
        if ($route !== 'marketplace/installer' || !is_string($output)) {
            return;
        }
        $helper = DIR_SYSTEM.'library/felice_countertop/admin_entry.php';
        if (is_file($helper)) {
            try {
                require_once $helper;
                $output = FeliceCountertopAdminEntry::inject($this->registry, $output);
            } catch (Throwable $e) {
                // A removed or rolled-back helper must not interrupt the native installer.
            }
        }
    }

    private function categoryPlacement($categoryId) {
        return FeliceCountertopPlacement::resolve($this->db, 0, (int)$this->config->get('config_language_id'), $categoryId);
    }

    public function index() {
        $this->libraries();
        if (!empty($this->session->data['felice_hpl_update_feedback'])) {
            $this->redirectUpdates();
            return;
        }
        try {
            $this->authorize('access', false);
        } catch (Throwable $e) {
            $this->response->addHeader('HTTP/1.1 403 Forbidden');
            $this->response->setOutput(htmlspecialchars($e->getMessage(), ENT_QUOTES, 'UTF-8'));
            return;
        }
        $this->load->language('extension/module/felice_countertop');
        $this->document->setTitle($this->language->get('heading_title'));
        $error = '';
        $all = $this->savedSettings();
        $cfg = FeliceCountertopConfig::load(isset($all[FeliceCountertopConfig::SETTINGS_KEY]) ? $all[FeliceCountertopConfig::SETTINGS_KEY] : null);
        $status = array_key_exists('module_felice_countertop_status', $all) ? (bool)$all['module_felice_countertop_status'] : true;
        $categoryId = isset($all[FeliceCountertopPlacement::CATEGORY_KEY]) ? $all[FeliceCountertopPlacement::CATEGORY_KEY] : 0;
        try {
            $this->authorize('access', false);
            if ($this->user->hasPermission('modify', 'extension/module/felice_countertop')) {
                $this->ensureEvents();
            }
            if (isset($this->request->server['REQUEST_METHOD']) && $this->request->server['REQUEST_METHOD'] === 'POST') {
                $this->authorize();
                if (!isset($this->request->post['hpl_form_complete']) || $this->request->post['hpl_form_complete'] !== '1') {
                    throw new RuntimeException('Форма передана не полностью. Настройки не изменены.');
                }
                $postedRates = array_key_exists('rates', $this->request->post) ? $this->request->post['rates'] : array();
                if (!is_array($postedRates)) {
                    throw new RuntimeException('Тарифы переданы в неверном формате. Настройки не изменены.');
                }
                $input = array(
                    // Preserve prices missing from an older open admin form,
                    // including accessories managed outside the processing PDF.
                    'rates' => array_replace($cfg['rates'], $postedRates),
                    'overrides' => FeliceCountertopConfig::overridesFromRows(
                        isset($this->request->post['override_rows']) ? $this->request->post['override_rows'] : array())
                );
                $cfg = FeliceCountertopConfig::normalize($input);
                $categoryId = FeliceCountertopPlacement::categoryId(isset($this->request->post[FeliceCountertopPlacement::CATEGORY_KEY])
                    ? $this->request->post[FeliceCountertopPlacement::CATEGORY_KEY] : $categoryId);
                if ($categoryId > 0) {
                    $selected = $this->categoryPlacement($categoryId);
                    if (empty($selected['id'])) {
                        throw new RuntimeException($selected['message']);
                    }
                }
                $status = !empty($this->request->post['module_felice_countertop_status']);
                $all[FeliceCountertopConfig::SETTINGS_KEY] = $cfg;
                $all['module_felice_countertop_status'] = $status ? 1 : 0;
                $all[FeliceCountertopPlacement::CATEGORY_KEY] = $categoryId;
                // Keep all pre-existing keys, including the former editor's data.
                $this->model_setting_setting->editSetting('module_felice_countertop', $all, 0);
                $this->session->data['felice_hpl_success'] = 'Настройки HPL-калькулятора сохранены.';
                $this->response->redirect($this->url());
                return;
            }
        } catch (Throwable $e) {
            $error = $e->getMessage();
        }
        try {
            $placement = $this->categoryPlacement($categoryId);
        } catch (Throwable $e) {
            $placement = array('id' => 0, 'message' => 'Не удалось определить категорию. Проверьте ID категории и журнал ошибок.');
            $this->log->write('FELICE HPL placement: '.$e->getMessage());
        }
        $data = array(
            'heading_title' => $this->language->get('heading_title'), 'version' => FeliceCountertopConfig::VERSION,
            'status' => $status, 'rates' => array(), 'accessory_rates' => array(), 'override_rows' => array(), 'error_warning' => $error,
            'action' => $this->url(), 'can_modify' => $this->user->hasPermission('modify', 'extension/module/felice_countertop'),
            'price_preview_url' => $this->url('previewPriceList'),
            'price_apply_url' => $this->url('applyPriceList'),
            'price_cancel_url' => $this->url('cancelPriceList'),
            'price_template_url' => $this->url('priceTemplate'),
            'price_preview' => isset($this->session->data['felice_hpl_price_preview']) ? $this->session->data['felice_hpl_price_preview'] : null,
            'price_last_import' => isset($all['module_felice_countertop_price_import']) ? $all['module_felice_countertop_price_import'] : null,
            'search_url' => html_entity_decode($this->url('search'), ENT_QUOTES, 'UTF-8'),
            'cancel' => html_entity_decode($this->url->link('marketplace/extension', 'user_token='.$this->session->data['user_token'].'&type=module', true), ENT_QUOTES, 'UTF-8'),
            'editor_url' => (defined('HTTPS_CATALOG') ? HTTPS_CATALOG : HTTP_CATALOG).'index.php?route=extension/module/felice_countertop',
            'category_id' => is_scalar($categoryId) ? $categoryId : 0,
            'placement_message' => $placement['message'], 'placement_valid' => !empty($placement['id']),
            'category_url' => !empty($placement['id']) ? (defined('HTTPS_CATALOG') ? HTTPS_CATALOG : HTTP_CATALOG)
                .'index.php?route=product/category&path='.(int)$placement['id'] : '',
            'success' => isset($this->session->data['felice_hpl_success']) ? $this->session->data['felice_hpl_success'] : ''
        );
        if (isset($this->session->data['felice_hpl_error'])) {
            $data['error_warning'] = $this->session->data['felice_hpl_error'];
        }
        unset($this->session->data['felice_hpl_error'], $this->session->data['felice_hpl_success'], $this->session->data['felice_hpl_update_feedback']);
        foreach (FeliceCountertopConfig::rateDefinitions() as $key => $definition) {
            $data['rates'][] = array('key' => $key, 'label' => $definition[0], 'unit' => $definition[1], 'value' => $cfg['rates'][$key]);
        }
        foreach (FeliceCountertopConfig::accessoryDefinitions() as $key => $definition) {
            $data['accessory_rates'][] = array('key' => $key, 'label' => $definition[0], 'unit' => $definition[1], 'value' => $cfg['rates'][$key]);
        }
        foreach ($cfg['overrides'] as $id => $row) {
            $data['override_rows'][] = array_merge(array('product_id' => $id, 'length' => '', 'width' => '', 'decorKey' => '',
                'decorName' => '', 'finish' => '', 'directional' => '', 'enabled' => ''), $row);
        }
        $data['bootstrap_json'] = json_encode(array('searchUrl' => $data['search_url'], 'installerUrl' => $this->installerUrl()),
            JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE);
        $data['breadcrumbs'] = array(
            array('text' => 'Главная', 'href' => html_entity_decode($this->url->link('common/dashboard', 'user_token='.$this->session->data['user_token'], true), ENT_QUOTES, 'UTF-8')),
            array('text' => 'Модули', 'href' => $data['cancel']),
            array('text' => $data['heading_title'], 'href' => $data['action'])
        );
        $data['header'] = $this->load->controller('common/header');
        $data['column_left'] = $this->load->controller('common/column_left');
        $data['footer'] = $this->load->controller('common/footer');
        $this->response->setOutput($this->load->view('extension/module/felice_countertop', $data));
    }

    public function search() {
        $this->libraries();
        $this->response->addHeader('Content-Type: application/json; charset=utf-8');
        try {
            $this->authorize('access', false);
            $query = isset($this->request->get['q']) && is_string($this->request->get['q']) ? trim($this->request->get['q']) : '';
            if (strlen($query) < 2 || strlen($query) > 200) {
                $this->response->setOutput('[]');
                return;
            }
            $escaped = $this->db->escape(str_replace(array('%', '_'), array('\\%', '\\_'), $query));
            $where = "(pd.name LIKE '%".$escaped."%' OR p.model LIKE '%".$escaped."%' OR p.sku LIKE '%".$escaped."%'"
                .(ctype_digit($query) ? ' OR p.product_id='.(int)$query : '').')';
            $rows = $this->db->query('SELECT p.product_id, p.model, p.quantity, p.status, pd.name, m.name AS manufacturer '
                .'FROM '.DB_PREFIX.'product p INNER JOIN '.DB_PREFIX.'product_description pd ON pd.product_id=p.product_id '
                .'LEFT JOIN '.DB_PREFIX.'manufacturer m ON m.manufacturer_id=p.manufacturer_id '
                .'WHERE pd.language_id='.(int)$this->config->get('config_language_id').' AND '.$where.' ORDER BY pd.name LIMIT 40')->rows;
            $out = array();
            foreach ($rows as $row) {
                if (FeliceCountertopCatalog::manufacturer($row['manufacturer'], $row['name']) !== null) {
                    $row['dimensions'] = FeliceCountertopCatalog::parseDimensions($row['name']);
                    $out[] = $row;
                }
            }
            $this->response->setOutput(json_encode($out, JSON_UNESCAPED_UNICODE));
        } catch (Throwable $e) {
            $this->response->setOutput(json_encode(array('error' => $e->getMessage()), JSON_UNESCAPED_UNICODE));
        }
    }

    /** Compatibility routes never update from the calculator settings. */
    public function checkUpdate() { $this->redirectUpdates(); }
    public function installUpdate() { $this->redirectUpdates(); }
    public function rollbackUpdate() { $this->redirectUpdates(); }

    private function ratesHash($rates) {
        ksort($rates);
        foreach ($rates as $key => $value) {
            $rates[$key] = number_format((float)$value, 2, '.', '');
        }
        return hash('sha256', json_encode($rates));
    }

    public function priceTemplate() {
        try {
            $this->libraries();
            $this->authorize('access', false);
            require_once DIR_SYSTEM.'library/felice_countertop/price_import.php';
            $all = $this->savedSettings();
            $cfg = FeliceCountertopConfig::load(isset($all[FeliceCountertopConfig::SETTINGS_KEY]) ? $all[FeliceCountertopConfig::SETTINGS_KEY] : null);
            $this->response->addHeader('Content-Type: text/csv; charset=utf-8');
            $this->response->addHeader('Content-Disposition: attachment; filename="felice_hpl_processing_prices.csv"');
            $this->response->addHeader('Cache-Control: private, no-store');
            $this->response->setOutput(FeliceCountertopPriceImport::templateCsv($cfg['rates']));
        } catch (Throwable $e) {
            $this->response->addHeader('HTTP/1.1 403 Forbidden');
            $this->response->setOutput(htmlspecialchars($e->getMessage(), ENT_QUOTES, 'UTF-8'));
        }
    }

    public function previewPriceList() {
        try {
            $this->libraries();
            $this->authorize();
            unset($this->session->data['felice_hpl_price_preview']);
            $file = isset($this->request->files['price_file']) ? $this->request->files['price_file'] : null;
            if (!is_array($file) || !isset($file['error'], $file['tmp_name'], $file['name'])
                || (int)$file['error'] !== UPLOAD_ERR_OK || !is_string($file['tmp_name'])
                || !is_string($file['name']) || !is_uploaded_file($file['tmp_name'])) {
                throw new RuntimeException('Не удалось получить прайс. Выберите PDF и проверьте допустимый размер загрузки на сервере.');
            }
            if (filesize($file['tmp_name']) < 1 || filesize($file['tmp_name']) > 2097152) {
                throw new RuntimeException('Размер прайса должен быть не больше 2 МБ.');
            }
            require_once DIR_SYSTEM.'library/felice_countertop/price_import.php';
            $all = $this->savedSettings();
            $cfg = FeliceCountertopConfig::load(isset($all[FeliceCountertopConfig::SETTINGS_KEY]) ? $all[FeliceCountertopConfig::SETTINGS_KEY] : null);
            $filename = basename(str_replace('\\', '/', $file['name']));
            $filename = preg_replace('/[\x00-\x1f\x7f]/', '', $filename);
            $filename = preg_match('//u', $filename) ? (function_exists('mb_strcut') ? mb_strcut($filename, 0, 240, 'UTF-8') : $filename) : 'price.pdf';
            $preview = FeliceCountertopPriceImport::preview($file['tmp_name'], $filename, $cfg['rates']);
            $this->session->data['felice_hpl_price_preview'] = array(
                'token' => bin2hex(random_bytes(24)), 'created' => time(), 'filename' => $filename,
                'base_hash' => $this->ratesHash($cfg['rates']), 'result' => $preview
            );
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url().'#felice-hpl-price-import');
    }

    public function applyPriceList() {
        try {
            $this->libraries();
            $this->authorize();
            $preview = isset($this->session->data['felice_hpl_price_preview']) ? $this->session->data['felice_hpl_price_preview'] : null;
            $token = isset($this->request->post['preview_token']) ? $this->request->post['preview_token'] : null;
            if (!is_array($preview) || !isset($preview['token'], $preview['created'], $preview['base_hash'], $preview['result'])
                || !is_string($token) || !hash_equals($preview['token'], $token)
                || $preview['created'] < time() - 1800 || $preview['created'] > time()
                || empty($preview['result']['ok']) || empty($preview['result']['rates'])
                || !is_array($preview['result']['rates'])) {
                throw new RuntimeException('Предварительный просмотр недействителен или устарел. Загрузите прайс заново.');
            }
            $all = $this->savedSettings();
            $cfg = FeliceCountertopConfig::load(isset($all[FeliceCountertopConfig::SETTINGS_KEY]) ? $all[FeliceCountertopConfig::SETTINGS_KEY] : null);
            if (!hash_equals($preview['base_hash'], $this->ratesHash($cfg['rates']))) {
                throw new RuntimeException('После загрузки прайса тарифы были изменены. Загрузите файл заново, чтобы сравнить с актуальными ценами.');
            }
            foreach ($preview['result']['rates'] as $key => $value) {
                if (!array_key_exists($key, $cfg['rates'])) {
                    throw new RuntimeException('В прайсе есть неизвестная услуга. Загрузите файл заново.');
                }
                $cfg['rates'][$key] = $value;
            }
            $all[FeliceCountertopConfig::SETTINGS_KEY] = FeliceCountertopConfig::normalize($cfg);
            $all['module_felice_countertop_price_import'] = array(
                'filename' => $preview['filename'], 'date' => date('d.m.Y H:i'),
                'operations' => count($preview['result']['rates'])
            );
            // Only confirmed tariff changes are merged into freshly read settings.
            $this->model_setting_setting->editSetting('module_felice_countertop', $all, 0);
            unset($this->session->data['felice_hpl_price_preview']);
            $this->session->data['felice_hpl_success'] = 'Прайс применён: '.count($preview['result']['rates']).' услуг. Новые расчёты используют эти тарифы.';
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url().'#felice-hpl-price-import');
    }

    public function cancelPriceList() {
        try {
            $this->authorize();
            unset($this->session->data['felice_hpl_price_preview']);
            $this->session->data['felice_hpl_success'] = 'Загрузка прайса отменена. Тарифы сохранены без изменений.';
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url().'#felice-hpl-price-import');
    }

    /** Called by OpenCart's native extension installation lifecycle. */
    public function install() {
        $this->libraries();
        $this->token();
        if (!$this->user->hasPermission('modify', 'extension/extension/module')
            && !$this->user->hasPermission('modify', 'extension/module/felice_countertop')) {
            throw new RuntimeException('Недостаточно прав для установки.');
        }
        $this->load->model('user/user_group');
        $this->model_user_user_group->addPermission($this->user->getGroupId(), 'access', 'extension/module/felice_countertop');
        $this->model_user_user_group->addPermission($this->user->getGroupId(), 'modify', 'extension/module/felice_countertop');
        $all = $this->savedSettings();
        if (!array_key_exists('module_felice_countertop_status', $all)) {
            $all['module_felice_countertop_status'] = 1;
        }
        if (!isset($all[FeliceCountertopConfig::SETTINGS_KEY])) {
            $all[FeliceCountertopConfig::SETTINGS_KEY] = FeliceCountertopConfig::defaults();
        }
        if (!array_key_exists(FeliceCountertopPlacement::CATEGORY_KEY, $all)) {
            $all[FeliceCountertopPlacement::CATEGORY_KEY] = 0;
        }
        $this->model_setting_setting->editSetting('module_felice_countertop', $all, 0);
        $this->ensureEvents();
    }

    public function uninstall() {
        $this->libraries();
        $this->token();
        if (!$this->user->hasPermission('modify', 'extension/extension/module')
            && !$this->user->hasPermission('modify', 'extension/module/felice_countertop')) {
            throw new RuntimeException('Недостаточно прав для удаления модуля.');
        }
        $this->removeEvents(FeliceCountertopPlacement::categoryEvents());
        // The shared site update centre remains available in the native installer.
        // Keep module data for reinstallation; no product or order data is touched.
    }
}
