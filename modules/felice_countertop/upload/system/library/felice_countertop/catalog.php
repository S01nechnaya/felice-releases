<?php
require_once __DIR__.'/config.php';

/**
 * Native OpenCart product adapter plus independently testable HPL recognition.
 * No writes to products, stock, categories or prices.
 */
class FeliceCountertopCatalog {
    private $registry;

    public function __construct($registry = null) {
        $this->registry = $registry;
    }

    public static function text($value) {
        return trim(preg_replace('/\s+/u', ' ', html_entity_decode(strip_tags((string)$value), ENT_QUOTES, 'UTF-8')));
    }

    public static function lower($value) {
        $value = self::text($value);
        if (function_exists('mb_strtolower')) {
            return mb_strtolower($value, 'UTF-8');
        }
        return strtr(strtolower($value), array(
            'А'=>'а','Б'=>'б','В'=>'в','Г'=>'г','Д'=>'д','Е'=>'е','Ё'=>'ё','Ж'=>'ж',
            'З'=>'з','И'=>'и','Й'=>'й','К'=>'к','Л'=>'л','М'=>'м','Н'=>'н','О'=>'о',
            'П'=>'п','Р'=>'р','С'=>'с','Т'=>'т','У'=>'у','Ф'=>'ф','Х'=>'х','Ц'=>'ц',
            'Ч'=>'ч','Ш'=>'ш','Щ'=>'щ','Ъ'=>'ъ','Ы'=>'ы','Ь'=>'ь','Э'=>'э','Ю'=>'ю','Я'=>'я'
        ));
    }

    public static function manufacturer($value, $name = '') {
        $source = self::text($value);
        if ($source === '') {
            $source = $name;
        }
        if (preg_match('/(?:^|[^a-zа-яё])(?:arcobaleno|аркобалено|арко\s+балено)(?:$|[^a-zа-яё])/iu', $source)) {
            return 'Arcobaleno';
        }
        if (preg_match('/(?:^|[^a-zа-яё])(?:eterno|этерно)(?:$|[^a-zа-яё])/iu', $source)) {
            return 'Этерно';
        }
        return null;
    }

    /** Handles native storefront attribute groups and simple fixtures. */
    public static function flattenAttributes($nodes, $depth = 0) {
        $out = array();
        if (!is_array($nodes) || $depth > 8) {
            return $out;
        }
        if (isset($nodes['name']) && isset($nodes['text']) && is_scalar($nodes['text'])) {
            $out[] = array('name' => self::text($nodes['name']), 'text' => self::text($nodes['text']));
        }
        foreach ($nodes as $node) {
            if (is_array($node)) {
                $out = array_merge($out, self::flattenAttributes($node, $depth + 1));
            }
        }
        return $out;
    }

    private static function dimensionsInText($text) {
        $out = array('length' => null, 'width' => null, 'thickness' => null);
        $number = '([0-9]{1,5}(?:[.,][0-9]+)?)';
        if (preg_match('/'.$number.'\s*[xх×*]\s*'.$number.'\s*[xх×*]\s*'.$number.'/iu', $text, $m)) {
            $v = array((float)str_replace(',', '.', $m[1]), (float)str_replace(',', '.', $m[2]), (float)str_replace(',', '.', $m[3]));
            if ($v[2] <= 60 && $v[0] >= 100 && $v[1] >= 100) {
                $out = array('length' => $v[0], 'width' => $v[1], 'thickness' => $v[2]);
            } elseif ($v[0] <= 60 && $v[1] >= 100 && $v[2] >= 100) {
                $out = array('length' => $v[1], 'width' => $v[2], 'thickness' => $v[0]);
            }
        }
        if ($out['length'] === null && preg_match('/'.$number.'\s*[xх×*]\s*'.$number.'/iu', $text, $m)) {
            $a = (float)str_replace(',', '.', $m[1]);
            $b = (float)str_replace(',', '.', $m[2]);
            if ($a >= 100 && $b >= 100) {
                $out['length'] = $a;
                $out['width'] = $b;
            }
        }
        if ($out['thickness'] === null && preg_match_all('/(?<![0-9xх×])([0-9]{1,2}(?:[.,][0-9]+)?)\s*(?:мм|mm)(?![\p{L}\p{N}_])/iu', $text, $matches)) {
            foreach ($matches[1] as $value) {
                $value = (float)str_replace(',', '.', $value);
                if ($value > 0 && $value <= 60) {
                    $out['thickness'] = $value;
                    break;
                }
            }
        }
        return $out;
    }

    private static function measure($text, $label) {
        if (!preg_match('/^\s*([0-9]{1,5}(?:[.,][0-9]+)?)\s*(мм|mm|см|cm|м|m)?\s*$/iu', $text, $m)) {
            return null;
        }
        $value = (float)str_replace(',', '.', $m[1]);
        $unit = isset($m[2]) ? self::lower($m[2]) : '';
        if ($unit === '' && preg_match('/(?:\(|,|\s)(мм|mm|см|cm|м|m)\s*\)?$/iu', $label, $u)) {
            $unit = self::lower($u[1]);
        }
        if (in_array($unit, array('см', 'cm'), true)) {
            $value *= 10;
        } elseif (in_array($unit, array('м', 'm'), true)) {
            $value *= 1000;
        }
        return $value;
    }

    public static function parseDimensions($name, $attributes = array(), $override = array()) {
        $fromName = self::dimensionsInText(self::text($name));
        $fromAttributes = array('length' => null, 'width' => null, 'thickness' => null);
        foreach (self::flattenAttributes($attributes) as $attribute) {
            $label = self::lower($attribute['name']);
            foreach (array('length'=>'/(?:^|\s)(длина|length)(?:$|[\s,(])/u',
                'width'=>'/(?:^|\s)(ширина|width)(?:$|[\s,(])/u',
                'thickness'=>'/(?:^|\s)(толщина|thickness)(?:$|[\s,(])/u') as $key => $pattern) {
                if (preg_match($pattern, $label)) {
                    $measure = self::measure($attribute['text'], $label);
                    if ($measure !== null) {
                        $fromAttributes[$key] = $measure;
                    }
                }
            }
            if (preg_match('/размер|габарит|формат|dimensions|size/u', $label)) {
                foreach (self::dimensionsInText($attribute['text']) as $key => $value) {
                    if ($value !== null && $fromAttributes[$key] === null) {
                        $fromAttributes[$key] = $value;
                    }
                }
            }
        }
        $out = array();
        foreach ($fromName as $key => $value) {
            $out[$key] = $fromAttributes[$key] !== null ? $fromAttributes[$key] : $value;
        }
        $out['thicknessConflict'] = $fromName['thickness'] !== null && $fromAttributes['thickness'] !== null
            && abs($fromName['thickness'] - $fromAttributes['thickness']) > 0.001;
        foreach (array('length', 'width') as $key) {
            if (isset($override[$key]) && is_numeric($override[$key])) {
                $out[$key] = (float)$override[$key];
            }
        }
        return $out;
    }

    private static function nameWithoutSizes($name) {
        $name = self::lower($name);
        $name = preg_replace('/[0-9]{1,5}(?:[.,][0-9]+)?\s*[xх×*]\s*[0-9]{1,5}(?:[.,][0-9]+)?(?:\s*[xх×*]\s*[0-9]{1,5}(?:[.,][0-9]+)?)?\s*(?:мм|mm)?/iu', ' ', $name);
        $name = preg_replace('/(?<![0-9])12\s*(?:мм|mm)(?![\p{L}\p{N}_])/iu', ' ', $name);
        $name = preg_replace('/(?<![\p{L}\p{N}_])дв(?![\p{L}\p{N}_])/iu', 'двухсторонний', $name);
        $name = preg_replace('/(?<![\p{L}\p{N}_])двусторонний(?![\p{L}\p{N}_])/iu', 'двухсторонний', $name);
        $name = preg_replace('/(?<![\p{L}\p{N}_])(?:дбсп|hpl|компакт|compact|плита|плиты|лист|листа|eterno|этерно|arcobaleno|аркобалено)(?![\p{L}\p{N}_])/iu', ' ', $name);
        return trim(preg_replace('/[^\p{L}\p{N}]+/u', ' ', $name));
    }

    private static function decor($product, $attributes, $override, $manufacturer) {
        $name = self::text($product['name']);
        $signature = self::nameWithoutSizes($name);
        $head = preg_split('/[0-9]{1,5}\s*[xх×*]|(?:^|\s)[0-9]{1,2}\s*(?:мм|mm)(?![\p{L}\p{N}_])|\(\s*лист/iu', $name, 2);
        $human = preg_replace('/(?<![\p{L}\p{N}_])(?:дбсп|hpl|компакт|compact|плита|плиты|eterno|этерно|arcobaleno|аркобалено)(?![\p{L}\p{N}_])/iu', ' ', $head[0]);
        // PHP trim() treats its character list as bytes: «/» would truncate the
        // last UTF-8 byte of Cyrillic letters such as л in "Азул".
        $human = preg_replace('/^[\s"«»,\-]+|[\s"«»,\-]+$/u', '', preg_replace('/\s+/u', ' ', $human));
        $attributeSignature = array();
        $explicitDecor = '';
        foreach (self::flattenAttributes($attributes) as $attribute) {
            $label = self::lower($attribute['name']);
            if (preg_match('/декор|decor/u', $label) && $attribute['text'] !== '') {
                $explicitDecor = $attribute['text'];
            }
            if (preg_match('/декор|decor|отделк|фактур|поверхност|покрыти|сердцевин|коллекци|finish|texture|core/u', $label)) {
                $attributeSignature[$label] = self::lower($attribute['text']);
            }
        }
        ksort($attributeSignature);
        $brand = $manufacturer === 'Arcobaleno' ? 'arcobaleno' : 'eterno';
        if (!empty($override['decorKey']) && !empty($override['finish'])) {
            $key = 'manual|'.self::lower($override['decorKey']).'|'.self::lower($override['finish']);
        } elseif (($human !== '' && preg_match('/\p{L}{2,}/u', $human)
            && !preg_match('/^(?:про|pro|matt|матт|wood)$/iu', $human)) || $explicitDecor !== '') {
            // Full remaining name retains CO/CK, surface, core colour and sidedness.
            $key = 'name|'.$signature.'|'.json_encode($attributeSignature, JSON_UNESCAPED_UNICODE);
        } else {
            $key = 'sku|'.(int)$product['product_id'];
        }
        return array(
            'decorKey' => $brand.'|hpl12|'.hash('sha256', $key),
            'decorName' => !empty($override['decorName']) ? self::text($override['decorName']) : ($explicitDecor !== '' ? $explicitDecor : ($human !== '' ? $human : $name))
        );
    }

    /**
     * price is the native OpenCart selling price converted to RUB by build().
     * Return null for unsuitable, ambiguous or unavailable/non-orderable goods.
     */
    public static function metadata($product, $attributes = array(), $override = array()) {
        if (!is_array($product) || empty($product['product_id']) || !isset($product['name'])
            || (array_key_exists('enabled', $override) && !$override['enabled'])
            || !isset($product['quantity']) || !is_numeric($product['quantity']) || !is_finite((float)$product['quantity'])
            || (float)$product['quantity'] < 0 || (float)$product['quantity'] > 2147483647
            || !isset($product['price']) || !is_numeric($product['price']) || !is_finite((float)$product['price'])
            || round((float)$product['price'], 2) <= 0
            || (isset($product['status']) && !$product['status'])) {
            return null;
        }
        $quantity = (int)floor((float)$product['quantity']);
        // Native getProduct() returns the configured out-of-stock status even
        // when there are still units in stock. It may permit an explicit order
        // for the shortage, but must never increase the real available count.
        $stockStatus = isset($product['stock_status']) && is_string($product['stock_status'])
            ? self::text($product['stock_status']) : '';
        $orderable = self::orderableStockStatus($stockStatus);
        if ($quantity < 1 && !$orderable) {
            return null;
        }
        $manufacturer = self::manufacturer(isset($product['manufacturer']) ? $product['manufacturer'] : '', $product['name']);
        if ($manufacturer === null) {
            return null;
        }
        $attributeText = '';
        foreach (self::flattenAttributes($attributes) as $attribute) {
            $attributeText .= ' '.$attribute['name'].' '.$attribute['text'];
        }
        $material = self::text($product['name']).' '.$attributeText;
        if (!preg_match('/(?<![\p{L}\p{N}_])(?:hpl|compact|компакт|дбсп)(?![\p{L}\p{N}_])/iu', $material)
            || preg_match('/(?<![\p{L}\p{N}_])(?:мдф|mdf|лдсп|дсп|chipboard)(?![\p{L}\p{N}_])/iu', $material)) {
            return null;
        }
        $d = self::parseDimensions($product['name'], $attributes, $override);
        if ($d['thicknessConflict'] || $d['thickness'] === null || abs($d['thickness'] - 12) > 0.001
            || $d['length'] === null || $d['width'] === null
            || $d['length'] < 10 || $d['width'] < 10 || $d['length'] > 50000 || $d['width'] > 50000
            || floor($d['length']) != $d['length'] || floor($d['width']) != $d['width']) {
            return null;
        }
        $decor = self::decor($product, $attributes, $override, $manufacturer);
        $price = round((float)$product['price'], 2);
        $originalPrice = isset($product['originalPrice']) && is_numeric($product['originalPrice'])
            && is_finite((float)$product['originalPrice']) && round((float)$product['originalPrice'], 2) > 0
            ? round((float)$product['originalPrice'], 2) : $price;
        return array(
            'id' => (int)$product['product_id'], 'name' => self::text($product['name']),
            'manufacturer' => $manufacturer, 'decorKey' => $decor['decorKey'], 'decorName' => $decor['decorName'],
            'length' => (int)$d['length'], 'width' => (int)$d['width'], 'thickness' => 12,
            'quantity' => $quantity, 'orderable' => $orderable, 'stockStatus' => $stockStatus, 'price' => $price,
            'originalPrice' => $originalPrice,
            // build() supplies the native model's current customer/date special. A cheap price alone is not a promotion.
            'isSpecial' => !empty($product['isSpecial']) && $originalPrice > $price,
            'image' => '', 'url' => '', 'directional' => isset($override['directional']) ? (bool)$override['directional'] : true
        );
    }

    private static function orderableStockStatus($status) {
        // Explicit native statuses only: zero stock, subtract=0 and the store's
        // general checkout policy do not establish supplier availability.
        // Felice shows "Доступно под заказ" for "Ожидается поступление"
        // (public HPL category, checked 2026-12-15).
        $status = self::lower($status);
        return in_array($status, array('под заказ', 'подзаказ', 'только под заказ', 'под заказ только',
            'доступно под заказ', 'предзаказ', 'pre-order', 'preorder', 'pre order', 'ожидается поступление'), true);
    }

    private static function httpUrl($value) {
        if (!is_string($value)) {
            return '';
        }
        $value = html_entity_decode(trim($value), ENT_QUOTES, 'UTF-8');
        if (preg_match('/[\\\\\x00-\x20\x7f]/', $value) || filter_var($value, FILTER_VALIDATE_URL) === false) {
            return '';
        }
        $parts = parse_url($value);
        if (!$parts || empty($parts['host']) || empty($parts['scheme'])
            || !in_array(strtolower($parts['scheme']), array('http', 'https'), true)
            || isset($parts['user']) || isset($parts['pass'])) {
            return '';
        }
        return $value;
    }

    /**
     * Reuse existing image files only. Native resize() may decode a large source
     * image and exhaust PHP memory while an otherwise valid catalog is built.
     * The optional directory keeps the read-only path rules independently testable.
     */
    public static function productImageUrl($filename, $config, $imageDirectory = null) {
        if (!is_string($filename) || $filename === '' || strlen($filename) > 2048
            || preg_match('~\A[\p{L}\p{M}\p{N} _().,%+\-/]+\z~u', $filename) !== 1) {
            return '';
        }
        $segments = explode('/', $filename);
        foreach ($segments as $segment) {
            if ($segment === '' || $segment === '.' || $segment === '..') {
                return '';
            }
        }
        $extension = pathinfo($filename, PATHINFO_EXTENSION);
        if (!in_array(strtolower($extension), array('jpg', 'jpeg', 'png', 'gif', 'webp', 'avif', 'bmp', 'svg', 'ico'), true)) {
            return '';
        }
        if ($imageDirectory === null) {
            $imageDirectory = defined('DIR_IMAGE') ? DIR_IMAGE : '';
        }
        if (!is_string($imageDirectory) || $imageDirectory === '' || strpos($imageDirectory, "\0") !== false) {
            return '';
        }
        $imageRoot = @realpath($imageDirectory);
        if ($imageRoot === false || !@is_dir($imageRoot)) {
            return '';
        }
        $imageRoot = rtrim(str_replace('\\', '/', $imageRoot), '/').'/';
        $sizes = array(array(360, 240));
        $theme = $config->get('config_theme');
        if (is_string($theme) && preg_match('/\A[a-zA-Z0-9_\-]{1,64}\z/', $theme)) {
            $width = $config->get('theme_'.$theme.'_image_product_width');
            $height = $config->get('theme_'.$theme.'_image_product_height');
            if ((is_int($width) || is_string($width)) && (is_int($height) || is_string($height))
                && preg_match('/\A[1-9][0-9]{0,3}\z/', (string)$width)
                && preg_match('/\A[1-9][0-9]{0,3}\z/', (string)$height)
                && (int)$width <= 2048 && (int)$height <= 2048) {
                $sizes[] = array((int)$width, (int)$height);
            }
        }
        $sizes[] = array(240, 240);
        $original = self::imageFilePath($imageRoot, $filename);
        $originalModified = $original !== '' ? @filemtime($original) : false;
        $stem = substr($filename, 0, strrpos($filename, '.'));
        $candidates = array();
        foreach ($sizes as $size) {
            $candidates[] = 'cache/'.$stem.'-'.$size[0].'x'.$size[1].'.'.$extension;
        }
        $candidates[] = $filename;
        foreach (array_unique($candidates) as $candidate) {
            $resolved = self::imageFilePath($imageRoot, $candidate);
            if ($resolved === '') {
                continue;
            }
            if ($candidate !== $filename && $original !== '') {
                $cachedModified = @filemtime($resolved);
                // Never regenerate an obsolete thumbnail. Let the browser use
                // the updated original when timestamps cannot confirm this cache.
                if ($originalModified === false || $cachedModified === false || $cachedModified < $originalModified) {
                    continue;
                }
            }
            $branding = self::branding($config);
            return $branding['website'].'image/'.implode('/', array_map('rawurlencode', explode('/', $candidate)));
        }
        return '';
    }

    private static function imageFilePath($imageRoot, $filename) {
        // A missing file, an inaccessible cache or a deletion during this read
        // must not emit PHP warnings into the catalog JSON.
        $resolved = @realpath($imageRoot.$filename);
        if ($resolved === false) {
            return '';
        }
        $resolved = str_replace('\\', '/', $resolved);
        return strpos($resolved, $imageRoot) === 0 && @is_file($resolved) ? $resolved : '';
    }

    /** Read the store's existing branding; never fetch URLs or alter theme settings. */
    public static function branding($config) {
        $website = '';
        foreach (array($config->get('config_ssl'), $config->get('config_url'),
            defined('HTTPS_SERVER') ? HTTPS_SERVER : '', defined('HTTP_SERVER') ? HTTP_SERVER : '') as $candidate) {
            $candidate = self::httpUrl($candidate);
            if ($candidate !== '') {
                // Store URLs may contain a subdirectory, but not a page query or fragment.
                $website = rtrim(preg_replace('/[?#].*$/', '', $candidate), '/').'/';
                break;
            }
        }
        if ($website === '') {
            $website = 'https://felice.ru/';
        }
        $name = $config->get('config_name');
        $name = is_scalar($name) ? self::text($name) : '';
        $telephone = $config->get('config_telephone');
        $telephone = is_scalar($telephone) ? self::text($telephone) : '';
        $logo = $config->get('config_logo');
        $logo = is_string($logo) ? trim($logo) : '';
        $logoUrl = self::httpUrl($logo);
        if ($logoUrl === '' && $logo !== '' && !preg_match('~(?:^|/)(?:\.|\.\.)(?:/|$)|[\\\\\x00-\x1f\x7f?#:]~', $logo)
            && substr($logo, 0, 1) !== '/') {
            // Native config_logo is relative to image/. Encode each filename component, preserving directory separators.
            if (!defined('DIR_IMAGE') || is_file(DIR_IMAGE.$logo)) {
                $logoUrl = $website.'image/'.implode('/', array_map('rawurlencode', explode('/', $logo)));
            }
        }
        return array(
            'name' => $name !== '' ? $name : 'ФЕЛИЧЕ ПРО',
            'logo' => $logoUrl !== '' ? $logoUrl : 'https://felice.ru/image/catalog/Logo/logo_felice_pro_white_site.svg',
            'telephone' => $telephone !== '' ? $telephone : '+7 (347) 292-78-80',
            'website' => $website
        );
    }

    public function build($configuration) {
        $configuration = FeliceCountertopConfig::load($configuration);
        $config = $this->registry->get('config');
        $out = array('version' => FeliceCountertopConfig::VERSION, 'currency' => 'RUB', 'products' => array(),
            'rates' => $configuration['rates'], 'settings' => $configuration['settings'],
            'branding' => self::branding($config), 'warnings' => array());
        $customer = $this->registry->get('customer');
        if ($config->get('config_customer_price') && (!$customer || !$customer->isLogged())) {
            $out['warnings'][] = 'Цены каталога доступны после входа в аккаунт магазина.';
            return $out;
        }
        $db = $this->registry->get('db');
        $currency = $this->registry->get('currency');
        $baseCurrency = (string)$config->get('config_currency');
        if ($baseCurrency !== 'RUB' && (!method_exists($currency, 'has') || !$currency->has('RUB'))) {
            $out['warnings'][] = 'В настройках магазина требуется действующая валюта RUB.';
            return $out;
        }
        $sql = 'SELECT p.product_id, p.quantity, m.name AS manufacturer FROM '.DB_PREFIX.'product p '
            .'INNER JOIN '.DB_PREFIX.'product_to_store ps ON ps.product_id=p.product_id '
            .'INNER JOIN '.DB_PREFIX.'product_description pd ON pd.product_id=p.product_id '
            .'LEFT JOIN '.DB_PREFIX.'manufacturer m ON m.manufacturer_id=p.manufacturer_id '
            .'WHERE p.status=1 AND p.quantity>=0 AND p.date_available<=NOW() '
            .'AND ps.store_id='.(int)$config->get('config_store_id').' AND pd.language_id='.(int)$config->get('config_language_id').' '
            ."AND (LOWER(m.name) LIKE '%arcobaleno%' OR LOWER(m.name) LIKE '%аркобалено%' "
            ."OR LOWER(m.name) LIKE '%eterno%' OR LOWER(m.name) LIKE '%этерно%' "
            ."OR ((m.name IS NULL OR m.name='') AND (LOWER(pd.name) LIKE '%arcobaleno%' OR LOWER(pd.name) LIKE '%аркобалено%' "
            ."OR LOWER(pd.name) LIKE '%eterno%' OR LOWER(pd.name) LIKE '%этерно%'))) "
            .'GROUP BY p.product_id, p.quantity, m.name ORDER BY p.quantity DESC, p.product_id LIMIT 1001';
        $candidates = $db->query($sql)->rows;
        if (count($candidates) > 1000) {
            $out['warnings'][] = 'Проверены первые 1000 товаров выбранных производителей; сначала товары с остатком.';
            $candidates = array_slice($candidates, 0, 1000);
        }
        $productModel = $this->registry->get('model_catalog_product');
        $tax = $this->registry->get('tax');
        $url = $this->registry->get('url');
        foreach ($candidates as $candidate) {
            $product = $productModel->getProduct((int)$candidate['product_id']);
            if (!$product) {
                continue;
            }
            $product['manufacturer'] = $candidate['manufacturer'];
            if (isset($product['minimum']) && (int)$product['minimum'] > 1) {
                continue;
            }
            // getProduct() already applies the current customer group and active date range to special.
            $hasNativeSpecial = isset($product['special']) && $product['special'] !== false && $product['special'] !== null;
            $nativePrice = $hasNativeSpecial ? $product['special'] : (isset($product['price']) ? $product['price'] : null);
            if (!is_numeric($nativePrice) || !is_finite((float)$nativePrice) || (float)$nativePrice <= 0) {
                continue;
            }
            $nativeOriginalPrice = isset($product['price']) && is_numeric($product['price']) && is_finite((float)$product['price'])
                && (float)$product['price'] > 0 ? (float)$product['price'] : (float)$nativePrice;
            $price = $tax->calculate((float)$nativePrice, $product['tax_class_id'], $config->get('config_tax'));
            $originalPrice = $nativeOriginalPrice === (float)$nativePrice ? $price
                : $tax->calculate($nativeOriginalPrice, $product['tax_class_id'], $config->get('config_tax'));
            if ($baseCurrency !== 'RUB') {
                $price = $currency->convert($price, $baseCurrency, 'RUB');
                $originalPrice = $currency->convert($originalPrice, $baseCurrency, 'RUB');
            }
            $product['price'] = $price;
            $product['originalPrice'] = $originalPrice;
            $product['isSpecial'] = $hasNativeSpecial;
            $attributes = $productModel->getProductAttributes((int)$product['product_id']);
            $override = isset($configuration['overrides'][(string)$product['product_id']])
                ? $configuration['overrides'][(string)$product['product_id']] : array();
            $metadata = self::metadata($product, $attributes, $override);
            if ($metadata === null) {
                continue;
            }
            // A mandatory option may change the unit price; do not silently quote the bare product.
            $hasRequiredOption = false;
            foreach ($productModel->getProductOptions((int)$product['product_id']) as $option) {
                if (!empty($option['required'])) {
                    $hasRequiredOption = true;
                    break;
                }
            }
            if ($hasRequiredOption) {
                continue;
            }
            $metadata['image'] = isset($product['image']) ? self::productImageUrl($product['image'], $config) : '';
            $metadata['url'] = html_entity_decode($url->link('product/product', 'product_id='.(int)$product['product_id'], true), ENT_QUOTES, 'UTF-8');
            $out['products'][] = $metadata;
        }
        usort($out['products'], function($a, $b) {
            $cmp = strcmp($a['manufacturer'].'|'.$a['decorName'], $b['manufacturer'].'|'.$b['decorName']);
            return $cmp !== 0 ? $cmp : ($a['id'] <=> $b['id']);
        });
        if (!$out['products']) {
            $out['warnings'][] = 'Сейчас нет подходящих листов HPL 12 мм с положительной ценой в наличии или со статусом под заказ.';
        }
        return $out;
    }
}
