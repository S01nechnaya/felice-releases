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
        return is_file(rtrim($storage, '/\\').'/felice_countertop_updates/busy.json');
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
                'warnings' => array('Не удалось получить каталог столешниц. Повторите загрузку страницы.'));
        }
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
        $data = array('heading_title' => $heading, 'version' => FeliceCountertopConfig::VERSION);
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
        $this->document->addStyle('catalog/view/stylesheet/felice_countertop/editor.css?v='.$version);
        $this->document->addScript('catalog/view/javascript/felice_countertop/core.js?v='.$version);
        $this->document->addScript('catalog/view/javascript/felice_countertop/editor.js?v='.$version);
        $data['catalog_url'] = html_entity_decode($this->url->link('extension/module/felice_countertop/catalog', '', true), ENT_QUOTES, 'UTF-8');
        $data['bootstrap_json'] = json_encode(array('catalog' => $this->catalogData(), 'catalog_url' => $data['catalog_url']),
            JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_UNICODE);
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
}
