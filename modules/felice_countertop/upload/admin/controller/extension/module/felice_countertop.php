<?php
class ControllerExtensionModuleFeliceCountertop extends Controller {
    private function libraries() {
        require_once DIR_SYSTEM.'library/felice_countertop/config.php';
        require_once DIR_SYSTEM.'library/felice_countertop/catalog.php';
        require_once DIR_SYSTEM.'library/felice_countertop/updater.php';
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

    private function updater() {
        $this->libraries();
        $storage = defined('DIR_STORAGE') ? DIR_STORAGE : DIR_SYSTEM.'storage/';
        return new FeliceCountertopUpdater(array(
            'admin' => DIR_APPLICATION,
            'catalog' => defined('DIR_CATALOG') ? DIR_CATALOG : dirname(rtrim(DIR_APPLICATION, '/\\')).'/catalog/',
            'system' => DIR_SYSTEM
        ), $storage);
    }

    private function savedSettings() {
        $this->load->model('setting/setting');
        $all = $this->model_setting_setting->getSetting('module_felice_countertop', 0);
        return is_array($all) ? $all : array();
    }

    public function index() {
        $this->libraries();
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
        try {
            $this->authorize('access', false);
            if (isset($this->request->server['REQUEST_METHOD']) && $this->request->server['REQUEST_METHOD'] === 'POST') {
                $this->authorize();
                if (!isset($this->request->post['hpl_form_complete']) || $this->request->post['hpl_form_complete'] !== '1') {
                    throw new RuntimeException('Форма передана не полностью. Настройки не изменены.');
                }
                $input = array(
                    'rates' => isset($this->request->post['rates']) ? $this->request->post['rates'] : array(),
                    'overrides' => FeliceCountertopConfig::overridesFromRows(
                        isset($this->request->post['override_rows']) ? $this->request->post['override_rows'] : array())
                );
                $cfg = FeliceCountertopConfig::normalize($input);
                $status = !empty($this->request->post['module_felice_countertop_status']);
                $all[FeliceCountertopConfig::SETTINGS_KEY] = $cfg;
                $all['module_felice_countertop_status'] = $status ? 1 : 0;
                // Keep all pre-existing keys, including the former editor's data.
                $this->model_setting_setting->editSetting('module_felice_countertop', $all, 0);
                $this->session->data['felice_hpl_success'] = 'Настройки HPL-калькулятора сохранены.';
                $this->response->redirect($this->url());
                return;
            }
        } catch (Throwable $e) {
            $error = $e->getMessage();
        }
        $data = array(
            'heading_title' => $this->language->get('heading_title'), 'version' => FeliceCountertopConfig::VERSION,
            'status' => $status, 'rates' => array(), 'override_rows' => array(), 'error_warning' => $error,
            'action' => $this->url(), 'check_url' => $this->url('checkUpdate'),
            'install_url' => $this->url('installUpdate'), 'rollback_url' => $this->url('rollbackUpdate'),
            'search_url' => html_entity_decode($this->url('search'), ENT_QUOTES, 'UTF-8'),
            'cancel' => html_entity_decode($this->url->link('marketplace/extension', 'user_token='.$this->session->data['user_token'].'&type=module', true), ENT_QUOTES, 'UTF-8'),
            'editor_url' => (defined('HTTPS_CATALOG') ? HTTPS_CATALOG : HTTP_CATALOG).'index.php?route=extension/module/felice_countertop',
            'feed_url' => FeliceCountertopUpdater::FEED, 'backup' => $this->updater()->status(),
            'update' => isset($this->session->data['felice_hpl_update']) ? $this->session->data['felice_hpl_update'] : null,
            'success' => isset($this->session->data['felice_hpl_success']) ? $this->session->data['felice_hpl_success'] : ''
        );
        if (isset($this->session->data['felice_hpl_error'])) {
            $data['error_warning'] = $this->session->data['felice_hpl_error'];
        }
        unset($this->session->data['felice_hpl_error'], $this->session->data['felice_hpl_success']);
        if (is_array($data['update'])) {
            $data['update']['available'] = isset($data['update']['version']) && version_compare($data['update']['version'], FeliceCountertopConfig::VERSION, '>');
        }
        foreach (FeliceCountertopConfig::rateDefinitions() as $key => $definition) {
            $data['rates'][] = array('key' => $key, 'label' => $definition[0], 'unit' => $definition[1], 'value' => $cfg['rates'][$key]);
        }
        foreach ($cfg['overrides'] as $id => $row) {
            $data['override_rows'][] = array_merge(array('product_id' => $id, 'length' => '', 'width' => '', 'decorKey' => '',
                'decorName' => '', 'finish' => '', 'directional' => '', 'enabled' => ''), $row);
        }
        $data['bootstrap_json'] = json_encode(array('searchUrl' => $data['search_url']),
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

    public function checkUpdate() {
        try {
            $this->authorize();
            $feed = $this->updater()->check();
            $this->session->data['felice_hpl_update'] = $feed;
            $this->session->data['felice_hpl_success'] = $feed['available'] ? 'Найден выпуск '.$feed['version'].'.' : 'Установлена актуальная или более новая версия.';
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url());
    }

    public function installUpdate() {
        try {
            $this->authorize();
            $version = isset($this->request->post['expected_version']) ? $this->request->post['expected_version'] : null;
            $sha = isset($this->request->post['expected_sha256']) ? $this->request->post['expected_sha256'] : null;
            $result = $this->updater()->install($version, $sha);
            $this->session->data['felice_hpl_success'] = 'Установлена версия '.$result['to'].'. Тарифы и настройки сохранены.';
            unset($this->session->data['felice_hpl_update']);
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url());
    }

    public function rollbackUpdate() {
        try {
            $this->authorize();
            $id = isset($this->request->post['backup_id']) ? $this->request->post['backup_id'] : null;
            $result = $this->updater()->rollback($id);
            $this->session->data['felice_hpl_success'] = 'Восстановлены файлы версии '.$result['from'].'. Тарифы и настройки сохранены.';
        } catch (Throwable $e) {
            $this->session->data['felice_hpl_error'] = $e->getMessage();
        }
        $this->response->redirect($this->url());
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
        $this->model_setting_setting->editSetting('module_felice_countertop', $all, 0);
    }

    public function uninstall() {
        // Keep module data for reinstallation; no product or order data is touched.
    }
}
