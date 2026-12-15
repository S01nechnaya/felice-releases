<?php
class ControllerExtensionModuleFeliceCountertop extends Controller {
    private function loadHpl() {
        require_once DIR_SYSTEM.'library/felice_countertop/config.php';
        require_once DIR_SYSTEM.'library/felice_countertop/catalog.php';
        $this->load->model('catalog/product');
        $this->load->model('tool/image');
    }

    private function enabled() {
        $status = $this->config->get('module_felice_countertop_status');
        return $status === null ? true : (bool)$status;
    }

    private function busy() {
        $storage = defined('DIR_STORAGE') ? DIR_STORAGE : DIR_SYSTEM.'storage/';
        return is_file(rtrim($storage, '/\\').'/felice_countertop_updates/busy.json')
            || is_file(rtrim($storage, '/\\').'/felice_site_updates/busy.json');
    }

    private function placement() {
        require_once DIR_SYSTEM.'library/felice_countertop/config.php';
        require_once DIR_SYSTEM.'library/felice_countertop/placement.php';
        if ($this->registry->has('felice_hpl_category_placement')) {
            return $this->registry->get('felice_hpl_category_placement');
        }
        try {
            $placement = FeliceCountertopPlacement::resolve($this->db,
                (int)$this->config->get('config_store_id'), (int)$this->config->get('config_language_id'),
                $this->config->get(FeliceCountertopPlacement::CATEGORY_KEY));
        } catch (Throwable $e) {
            $this->log->write('FELICE HPL placement: '.$e->getMessage());
            $placement = array('id' => 0, 'name' => '', 'source' => 'error');
        }
        $this->registry->set('felice_hpl_category_placement', $placement);
        return $placement;
    }

    private function isTargetCategory() {
        if (!$this->enabled() || $this->busy()) {
            return false;
        }
        $placement = $this->placement();
        $path = isset($this->request->get['path']) ? $this->request->get['path'] : '';
        return !empty($placement['id']) && FeliceCountertopPlacement::currentCategoryId($path) === (int)$placement['id'];
    }

    /** OpenCart 3 controller/before receives (&$route, &$args). Assets only: no product catalogue here. */
    public function categoryBefore(&$route = null, &$args = null) {
        if (!is_string($route) || $route !== 'product/category' || !$this->isTargetCategory()) {
            return;
        }
        $version = FeliceCountertopConfig::VERSION;
        // The shared bundle also contains the estimate's print rules.
        $this->document->addStyle('catalog/view/javascript/felice_countertop/style.css?v='.$version, 'stylesheet', 'all');
        $this->document->addScript('catalog/view/javascript/felice_countertop/category.js?v='.$version);
    }

    /** OpenCart 3 view/before receives (&$route, &$data, &$code). Preserve the native template and other modules. */
    public function categoryView(&$route = null, &$data = null, &$code = null) {
        if (!is_string($route) || !preg_match('~(?:^|/)product/category$~D', $route)
            || !is_array($data) || !$this->isTargetCategory()) {
            return;
        }
        $content = isset($data['content_top']) && is_string($data['content_top']) ? $data['content_top'] : '';
        if (strpos($content, 'id="felice-hpl-category"') !== false) {
            return;
        }
        $placement = $this->placement();
        $entry = array(
            'category_entry' => true, 'embedded' => false, 'version' => FeliceCountertopConfig::VERSION,
            'category_title' => isset($data['heading_title']) ? $data['heading_title'] : $placement['name'],
            'fragment_url' => html_entity_decode($this->url->link('extension/module/felice_countertop/fragment',
                'category_id='.(int)$placement['id'], true), ENT_QUOTES, 'UTF-8'),
            'editor_url' => html_entity_decode($this->url->link('extension/module/felice_countertop', '', true), ENT_QUOTES, 'UTF-8')
        );
        $data['content_top'] = $this->load->view('extension/module/felice_countertop', $entry).$content;
    }

    private function catalogData() {
        $this->loadHpl();
        $configuration = FeliceCountertopConfig::load($this->config->get(FeliceCountertopConfig::SETTINGS_KEY));
        $adapter = new FeliceCountertopCatalog($this->registry);
        try {
            return $adapter->build($configuration);
        } catch (Throwable $e) {
            $this->log->write('FELICE HPL catalog: '.$e->getMessage());
            return array('version' => FeliceCountertopConfig::VERSION, 'currency' => 'RUB', 'products' => array(),
                'rates' => $configuration['rates'], 'settings' => $configuration['settings'],
                'branding' => FeliceCountertopCatalog::branding($this->config),
                'warnings' => array('Не удалось получить каталог столешниц. Повторите загрузку страницы.'));
        }
    }

    private function bootstrapJson($catalogUrl) {
        $catalog = $this->catalogData();
        return json_encode(array('catalog' => $catalog, 'catalog_url' => $catalogUrl, 'branding' => $catalog['branding']),
            JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE);
    }

    public function index() {
        if ($this->busy()) {
            $this->response->addHeader('HTTP/1.1 503 Service Unavailable');
            $this->response->addHeader('Retry-After: 30');
            $this->response->addHeader('Cache-Control: private, no-store');
            $this->document->setTitle('Калькулятор столешниц обновляется');
            $data = array('message' => 'Калькулятор обновляется. Повторите открытие через полминуты.',
                'header' => $this->load->controller('common/header'), 'footer' => $this->load->controller('common/footer'));
            $this->response->setOutput($this->load->view('extension/module/felice_countertop_disabled', $data));
            return;
        }
        $this->loadHpl();
        $heading = 'Калькулятор столешниц HPL — Феличе';
        $this->document->setTitle($heading);
        $this->document->setDescription('Расчёт листов компакт-плиты HPL 12 мм, раскроя и обработки по вашим размерам.');
        $data = array('heading_title' => $heading, 'version' => FeliceCountertopConfig::VERSION,
            'category_entry' => false, 'embedded' => false);
        $this->response->addHeader('Cache-Control: private, no-store');
        if (!$this->enabled() || $this->busy()) {
            if ($this->busy()) {
                $this->response->addHeader('HTTP/1.1 503 Service Unavailable');
                $this->response->addHeader('Retry-After: 30');
                $data['message'] = 'Калькулятор обновляется. Повторите открытие через полминуты.';
            } else {
                $data['message'] = 'Калькулятор столешниц временно отключён.';
            }
            $data['header'] = $this->load->controller('common/header');
            $data['footer'] = $this->load->controller('common/footer');
            $this->response->setOutput($this->load->view('extension/module/felice_countertop_disabled', $data));
            return;
        }
        $version = FeliceCountertopConfig::VERSION;
        $this->document->addStyle('catalog/view/javascript/felice_countertop/style.css?v='.$version, 'stylesheet', 'all');
        $this->document->addScript('catalog/view/javascript/felice_countertop/core.js?v='.$version);
        $this->document->addScript('catalog/view/javascript/felice_countertop/editor.js?v='.$version);
        $data['catalog_url'] = html_entity_decode($this->url->link('extension/module/felice_countertop/catalog', '', true), ENT_QUOTES, 'UTF-8');
        $data['bootstrap_json'] = $this->bootstrapJson($data['catalog_url']);
        $data['column_left'] = $this->load->controller('common/column_left');
        $data['column_right'] = $this->load->controller('common/column_right');
        $data['content_top'] = $this->load->controller('common/content_top');
        $data['content_bottom'] = $this->load->controller('common/content_bottom');
        $data['header'] = $this->load->controller('common/header');
        $data['footer'] = $this->load->controller('common/footer');
        $this->response->setOutput($this->load->view('extension/module/felice_countertop', $data));
    }

    public function catalog() {
        $this->response->addHeader('Content-Type: application/json; charset=utf-8');
        $this->response->addHeader('Cache-Control: private, no-store');
        if (!$this->enabled() || $this->busy()) {
            $this->response->addHeader('HTTP/1.1 503 Service Unavailable');
            $this->response->setOutput(json_encode(array('error' => 'Калькулятор временно недоступен.'), JSON_UNESCAPED_UNICODE));
            return;
        }
        $this->loadHpl();
        $this->response->setOutput(json_encode($this->catalogData(),
            JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE));
    }

    /** Requested only after the visitor opens the category calculator. No page navigation or contact gate. */
    public function fragment() {
        $this->response->addHeader('Content-Type: application/json; charset=utf-8');
        $this->response->addHeader('Cache-Control: private, no-store');
        $this->response->addHeader('X-Robots-Tag: noindex');
        if (!$this->enabled() || $this->busy()) {
            $this->response->addHeader('HTTP/1.1 503 Service Unavailable');
            $this->response->addHeader('Retry-After: 30');
            $this->response->setOutput(json_encode(array('error' => $this->busy()
                ? 'Калькулятор обновляется. Повторите открытие через полминуты.'
                : 'Калькулятор временно отключён.'), JSON_UNESCAPED_UNICODE));
            return;
        }
        $placement = $this->placement();
        $requested = isset($this->request->get['category_id']) ? $this->request->get['category_id'] : '';
        if (empty($placement['id']) || !is_scalar($requested) || (string)$requested !== (string)$placement['id']) {
            $this->response->addHeader('HTTP/1.1 404 Not Found');
            $this->response->setOutput(json_encode(array('error' => 'Калькулятор не подключён к этой категории.'), JSON_UNESCAPED_UNICODE));
            return;
        }
        $version = FeliceCountertopConfig::VERSION;
        $catalogUrl = html_entity_decode($this->url->link('extension/module/felice_countertop/catalog', '', true), ENT_QUOTES, 'UTF-8');
        $data = array('category_entry' => false, 'embedded' => true, 'version' => $version,
            'heading_title' => 'Расчёт столешницы HPL 12 мм', 'catalog_url' => $catalogUrl,
            'bootstrap_json' => $this->bootstrapJson($catalogUrl));
        $result = array('html' => $this->load->view('extension/module/felice_countertop', $data),
            'assets' => array('styles' => array('catalog/view/javascript/felice_countertop/style.css?v='.$version),
                'scripts' => array('catalog/view/javascript/felice_countertop/core.js?v='.$version,
                    'catalog/view/javascript/felice_countertop/editor.js?v='.$version)));
        $this->response->setOutput(json_encode($result,
            JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE));
    }
}
