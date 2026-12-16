<?php
/** Run with PHP 7.3+ and ext-zip: php tests/hpl_backend.test.php */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) {
        throw new ErrorException($message, 0, $severity, $file, $line);
    }
    return false;
});
$root = dirname(__DIR__);
require_once $root.'/upload/system/library/felice_countertop/config.php';
require_once $root.'/upload/system/library/felice_countertop/catalog.php';
require_once $root.'/upload/system/library/felice_countertop/updater.php';

$passed = 0;
$failed = array();
function hplAssert($condition, $message = 'Assertion failed') {
    if (!$condition) {
        throw new RuntimeException($message);
    }
}
function hplEqual($actual, $expected, $message = '') {
    hplAssert($actual === $expected, $message.' expected '.var_export($expected, true).', got '.var_export($actual, true));
}
function hplThrows($callback) {
    try { call_user_func($callback); } catch (Throwable $e) { return $e; }
    throw new RuntimeException('Expected an exception');
}
function hplTest($name, $callback) {
    global $passed, $failed;
    try {
        call_user_func($callback);
        $passed++;
        echo "PASS ".$name."\n";
    } catch (Throwable $e) {
        $failed[] = array('test' => $name, 'error' => $e->getMessage());
        echo "FAIL ".$name.": ".$e->getMessage()."\n";
    }
}
function hplProduct($name, $manufacturer = 'Arcobaleno', $id = 101) {
    return array('product_id' => $id, 'name' => $name, 'manufacturer' => $manufacturer,
        'quantity' => 5, 'price' => 20000, 'status' => 1, 'tax_class_id' => 1, 'minimum' => 1);
}
$azulFull = 'ДБСП HPL Азул 12 мм (лист 3050х1320, СО, сланец, EVO tech, black, нешерохованный, двухсторонний)';
$azulHalf = 'ДБСП HPL Азул 12 мм (лист 3050х650, СО, сланец, EVO tech, black, нешерохованный, дв)';
$azulLong = 'ДБСП HPL Азул 12 мм (лист 4200х1320, СО, сланец, EVO tech, black, нешерохованный, двухсторонний)';
$royalFull = 'ДБСП "Этерно Компакт" ПРО Роял (KPKC-317) 3050х1320х12мм';
$royalHalf = 'ДБСП "Этерно Компакт" ПРО Роял (KPKC-317) 3050х650х12мм';

hplTest('Default rates and fixed per-side allowance', function() {
    $cfg = FeliceCountertopConfig::defaults();
    hplEqual($cfg['settings'], array('kerf'=>2, 'allowance'=>2, 'maxParts'=>20));
    hplEqual($cfg['rates']['clean'] + 2 * $cfg['rates']['chamfer'], 1020);
    hplEqual($cfg['rates']['sinkCutout'] + $cfg['rates']['sinkGlue'], 6900);
    hplEqual($cfg['rates']['hobGroove'], 2900);
    hplEqual($cfg['rates']['hobCutout'], 2900);
    hplEqual($cfg['rates']['tiePack'], 660);
    hplEqual(count(FeliceCountertopConfig::rateDefinitions()), 16);
    hplAssert(!isset(FeliceCountertopConfig::rateDefinitions()['tiePack']), 'Accessories are not processing-PDF operations');
    hplEqual(FeliceCountertopConfig::accessoryDefinitions()['tiePack'], array('Стяжки для соединений', '₽/уп.'));
    hplEqual(FeliceCountertopConfig::VERSION, '0.2.10');
});
hplTest('Saved tariffs merge without being reset', function() {
    $cfg = FeliceCountertopConfig::load(array('rates'=>array('rough'=>450, 'sinkGlue'=>4250, 'tiePack'=>715.5)));
    hplEqual($cfg['rates']['rough'], 450.0);
    hplEqual($cfg['rates']['sinkGlue'], 4250.0);
    hplEqual($cfg['rates']['holeSmall'], 200);
    hplEqual($cfg['rates']['hobCutout'], 2900, 'New separate hob cutout gets its default when upgrading old saved settings');
    hplEqual($cfg['rates']['tiePack'], 715.5);
    hplEqual(FeliceCountertopConfig::load(array('rates'=>array('rough'=>450)))['rates']['tiePack'], 660,
        'Older stored settings receive the agreed accessory price');
});
hplTest('Tariff and geometry validation rejects invalid numbers', function() {
    foreach (array(-1, 'NaN', 'Infinity', array(1), 1000001) as $bad) {
        hplThrows(function() use ($bad) { FeliceCountertopConfig::normalize(array('rates'=>array('rough'=>$bad))); });
    }
    hplThrows(function() { FeliceCountertopConfig::normalize(array('settings'=>array('allowance'=>4))); });
    $cfg = FeliceCountertopConfig::normalize(array('rates'=>array('rough'=>'310,50')));
    hplEqual($cfg['rates']['rough'], 310.5);
});
hplTest('Accessory prices have independent validation and processing definitions stay unchanged', function() {
    hplEqual(FeliceCountertopConfig::normalize(array('rates'=>array('tiePack'=>'715,50')))['rates']['tiePack'], 715.5);
    foreach (array(-1, INF, NAN, 'not a price', array(660), 1000001) as $bad) {
        $error = hplThrows(function() use ($bad) { FeliceCountertopConfig::normalize(array('rates'=>array('tiePack'=>$bad))); });
        hplAssert(strpos($error->getMessage(), 'Стяжки') !== false);
    }
});
hplTest('Optional override rows and manual group validation', function() {
    $rows = array(array('product_id'=>'101','length'=>'3050','width'=>'650','directional'=>'0'));
    $cfg = FeliceCountertopConfig::normalize(array('overrides'=>FeliceCountertopConfig::overridesFromRows($rows)));
    hplEqual($cfg['overrides'][101]['directional'], false);
    hplThrows(function() { FeliceCountertopConfig::normalize(array('overrides'=>array(101=>array('decorKey'=>'same')))); });
    hplThrows(function() { FeliceCountertopConfig::overridesFromRows(array(array('product_id'=>'101'),array('product_id'=>'101'))); });
    hplThrows(function() { FeliceCountertopConfig::normalize(array('overrides'=>array('../x'=>array()))); });
});
hplTest('Arcobaleno real full, half and long formats share decor', function() use ($azulFull, $azulHalf, $azulLong) {
    $a = FeliceCountertopCatalog::metadata(hplProduct($azulFull));
    $b = FeliceCountertopCatalog::metadata(hplProduct($azulHalf, 'Arcobaleno', 102));
    $c = FeliceCountertopCatalog::metadata(hplProduct($azulLong, 'Аркобалено', 103));
    hplAssert($a !== null && $b !== null && $c !== null);
    hplEqual(array($a['length'],$a['width'],$a['thickness']), array(3050,1320,12));
    hplEqual(array($b['length'],$b['width']), array(3050,650));
    hplEqual($c['length'], 4200);
    hplEqual($a['decorKey'], $b['decorKey'], 'Azul 3050x1320 versus 3050x650 (дв)');
    hplEqual($a['decorKey'], $c['decorKey'], 'Azul 3050x1320 versus 4200x1320');
    hplEqual($a['decorName'], 'Азул');
});
hplTest('Eterno Royal format grouping retains common decor code', function() use ($royalFull, $royalHalf) {
    $a = FeliceCountertopCatalog::metadata(hplProduct($royalFull, 'Этерно', 201));
    $b = FeliceCountertopCatalog::metadata(hplProduct($royalHalf, 'ЭТЕРНО', 202));
    hplAssert($a !== null && $b !== null);
    hplEqual($a['decorKey'], $b['decorKey']);
    hplEqual($b['width'], 650);
    hplAssert(strpos($a['decorName'], '(KPKC-317)') !== false);
});
hplTest('Arcobaleno small Budda sheet is recognized', function() {
    $p = FeliceCountertopCatalog::metadata(hplProduct('ДБСП HPL Будда 12 мм (лист 1120х650, СО, стоун EVO tech, black, нешерохованный, двухсторонний)'));
    hplAssert($p !== null);
    hplEqual(array($p['length'],$p['width'],$p['decorName']), array(1120,650,'Будда'));
});
hplTest('Core colour, finish, CO/CK and manufacturers remain separate', function() use ($azulFull) {
    $base = FeliceCountertopCatalog::metadata(hplProduct($azulFull));
    foreach (array(str_replace('СО', 'СК', $azulFull), str_replace('black','white',$azulFull),
        str_replace('сланец','стоун',$azulFull), str_replace('двухсторонний','односторонний',$azulFull),
        str_replace('EVO tech','',$azulFull)) as $different) {
        $p = FeliceCountertopCatalog::metadata(hplProduct($different));
        hplAssert($p !== null && $base['decorKey'] !== $p['decorKey'], 'Finish must remain separate: '.$different);
    }
    $other = FeliceCountertopCatalog::metadata(hplProduct($azulFull, 'Этерно'));
    hplAssert($other !== null && $base['decorKey'] !== $other['decorKey']);
});
hplTest('Thin panel, MDF and chipboard exclusions use Unicode boundaries', function() use ($azulFull) {
    foreach (array(str_replace('12 мм','4 мм',$azulFull), 'Плита МДФ HPL Азул 3050х1320х12мм',
        'Плита ДСП HPL Азул 3050х1320х12мм', 'Плита HPL-МДФ 3050х1320х12мм') as $name) {
        hplEqual(FeliceCountertopCatalog::metadata(hplProduct($name)), null);
    }
});
hplTest('Stock and price exclusions do not create free or unavailable sheets', function() use ($azulFull) {
    foreach (array(0, -1, null, INF, 0.001) as $price) {
        $p = hplProduct($azulFull); $p['price'] = $price;
        hplEqual(FeliceCountertopCatalog::metadata($p), null);
    }
    foreach (array(0, -2, 0.5, INF, NAN, 'not a number', null) as $stock) {
        $p = hplProduct($azulFull); $p['quantity'] = $stock;
        hplEqual(FeliceCountertopCatalog::metadata($p), null);
    }
    $p = hplProduct($azulFull); $p['quantity'] = 1.8;
    hplEqual(FeliceCountertopCatalog::metadata($p)['quantity'], 1);
    hplEqual(FeliceCountertopCatalog::metadata(hplProduct($azulFull), array(), array('enabled'=>false)), null);
    hplEqual(FeliceCountertopCatalog::metadata(hplProduct($azulFull, 'Другой производитель')), null);
});
hplTest('Explicit native order status permits a shortage without changing the whole-sheet stock', function() use ($azulFull) {
    foreach (array('Под заказ', 'ПОД ЗАКАЗ', '  Под  заказ  ', 'Подзаказ', 'Только под заказ',
        'Доступно под заказ', 'Предзаказ', 'Pre-Order', 'Ожидается поступление') as $status) {
        foreach (array(0, 1, 2) as $quantity) {
            $p = hplProduct($azulFull); $p['quantity'] = $quantity; $p['stock_status'] = $status;
            $m = FeliceCountertopCatalog::metadata($p);
            hplAssert($m !== null, 'Explicit orderable status disappeared: '.$status);
            hplEqual($m['quantity'], $quantity, 'Orderability must not add imaginary stock');
            hplEqual($m['orderable'], true);
            hplEqual($m['stockStatus'], FeliceCountertopCatalog::text($status));
        }
    }
    $p = hplProduct($azulFull); $p['quantity'] = 1.8; $p['stock_status'] = 'Ожидается поступление';
    $m = FeliceCountertopCatalog::metadata($p); hplEqual($m['quantity'], 1); hplEqual($m['orderable'], true);
    $p['quantity'] = 0.9; $m = FeliceCountertopCatalog::metadata($p);
    hplEqual($m['quantity'], 0, 'A partial remaining unit cannot become a whole available sheet');
});
hplTest('Missing, unavailable or negative order statuses never fabricate availability', function() use ($azulFull) {
    foreach (array('', 'Нет в наличии', 'В наличии', 'Не под заказ', 'Под заказ недоступно', 'Снят с производства',
        'Возможно поступление', null, array('Под заказ')) as $status) {
        $p = hplProduct($azulFull); $p['stock_status'] = $status;
        $m = FeliceCountertopCatalog::metadata($p); hplAssert($m !== null); hplEqual($m['quantity'], 5); hplEqual($m['orderable'], false);
        $p['quantity'] = 0; $p['orderable'] = true; $p['subtract'] = 0;
        hplEqual(FeliceCountertopCatalog::metadata($p), null, 'Only the native status can establish orderability');
    }
    foreach (array(-1, -0.1, null, INF, NAN, 'unknown', 2147483648) as $quantity) {
        $p = hplProduct($azulFull); $p['quantity'] = $quantity; $p['stock_status'] = 'Под заказ';
        hplEqual(FeliceCountertopCatalog::metadata($p), null, 'Order status cannot repair invalid stock');
    }
});
hplTest('Order-only cards retain manufacturer, thickness, price, dimensions and disabled-card guards', function() use ($azulFull) {
    $base = hplProduct($azulFull); $base['quantity'] = 0; $base['stock_status'] = 'Под заказ';
    foreach (array(array('price', 0), array('price', INF), array('name', str_replace('12 мм', '4 мм', $azulFull)),
        array('manufacturer', 'Другой производитель'), array('status', 0), array('name', 'Неизвестный материал')) as $change) {
        $p = $base; $p[$change[0]] = $change[1]; hplEqual(FeliceCountertopCatalog::metadata($p), null);
    }
    hplEqual(FeliceCountertopCatalog::metadata($base, array(), array('enabled'=>false)), null);
    $base['stock_status'] = 'Нет в наличии';
    hplEqual(FeliceCountertopCatalog::metadata($base, array(), array('enabled'=>true)), null);
});
hplTest('Promotion metadata requires a native special and a real rounded reduction', function() use ($azulFull) {
    $p = hplProduct($azulFull);
    $m = FeliceCountertopCatalog::metadata($p);
    hplEqual($m['originalPrice'], $m['price']);
    hplEqual($m['isSpecial'], false);
    $p['originalPrice'] = 25000;
    hplEqual(FeliceCountertopCatalog::metadata($p)['isSpecial'], false, 'A low selling price alone is not a promotion');
    $p['isSpecial'] = true;
    hplEqual(FeliceCountertopCatalog::metadata($p)['isSpecial'], true);
    $p['originalPrice'] = 20000.004;
    hplEqual(FeliceCountertopCatalog::metadata($p)['isSpecial'], false, 'Rounded-equal prices must not claim a discount');
    foreach (array(0, -1, INF, NAN, null) as $original) {
        $p['originalPrice'] = $original;
        $m = FeliceCountertopCatalog::metadata($p);
        hplEqual($m['originalPrice'], $m['price']);
        hplEqual($m['isSpecial'], false);
    }
});
hplTest('Attribute dimensions convert declared units, override only selected fields', function() use ($azulFull) {
    $attributes = array(array('attribute'=>array(
        array('name'=>'Длина, м','text'=>'3,05'), array('name'=>'Ширина','text'=>'132 см'), array('name'=>'Толщина','text'=>'12 мм'))));
    $d = FeliceCountertopCatalog::parseDimensions('Компакт HPL Азул', $attributes, array('width'=>650));
    hplEqual(array($d['length'],$d['width'],$d['thickness']), array(3050.0,650.0,12.0));
    $conflict = array(array('name'=>'Толщина','text'=>'4 мм'));
    hplEqual(FeliceCountertopCatalog::metadata(hplProduct($azulFull), $conflict), null);
});
hplTest('Unknown decor falls back to unique SKU, explicit group stays manufacturer-scoped', function() {
    $a = FeliceCountertopCatalog::metadata(hplProduct('ДБСП HPL 12 мм (лист 3050х1320)', 'Arcobaleno', 1));
    $b = FeliceCountertopCatalog::metadata(hplProduct('ДБСП HPL 12 мм (лист 3050х650)', 'Arcobaleno', 2));
    hplAssert($a !== null && $b !== null && $a['decorKey'] !== $b['decorKey']);
    $override = array('decorKey'=>'shared', 'finish'=>'СО slate black', 'directional'=>false);
    $a = FeliceCountertopCatalog::metadata(hplProduct('ДБСП HPL Альфа 12 мм (лист 3050х1320)'), array(), $override);
    $b = FeliceCountertopCatalog::metadata(hplProduct('ДБСП HPL Бета 12 мм (лист 3050х650)'), array(), $override);
    hplEqual($a['decorKey'], $b['decorKey']);
    hplEqual($a['directional'], false);
});

class HplTestRegistry {
    public $data = array();
    public function get($key) { return isset($this->data[$key]) ? $this->data[$key] : null; }
    public function set($key, $value) { $this->data[$key] = $value; }
    public function has($key) { return array_key_exists($key, $this->data); }
}
class HplTestConfig {
    public $data = array();
    public function get($key) { return isset($this->data[$key]) ? $this->data[$key] : null; }
}
class HplTestDb {
    public $rows = array();
    public $lastSql = '';
    public function query($sql) { $this->lastSql = $sql; return (object)array('rows'=>$this->rows); }
}
class HplTestProductModel {
    public $products = array();
    public $options = array();
    public function getProduct($id) { return isset($this->products[$id]) ? $this->products[$id] : null; }
    public function getProductAttributes($id) { return array(); }
    public function getProductOptions($id) { return isset($this->options[$id]) ? $this->options[$id] : array(); }
}
class HplTestCustomer { public $logged = true; public function isLogged() { return $this->logged; } }
class HplTestCurrency {
    public function has($code) { return $code === 'RUB'; }
    public function convert($value, $from, $to) { hplEqual($from,'EUR'); hplEqual($to,'RUB'); return $value * 100; }
}
class HplTestTax { public function calculate($price, $class, $include) { return $include ? $price * 1.2 : $price; } }
class HplTestImage {
    public $calls = 0;
    public function resize($image, $w, $h) {
        $this->calls++;
        throw new RuntimeException('Native image decoding must never run during catalog calculation');
    }
}
class HplTestUrl { public function link($route, $args = '', $secure = false) { return 'https://felice.test/index.php?route='.$route.($args !== '' ? '&'.$args : ''); } }
if (!defined('DB_PREFIX')) define('DB_PREFIX', 'oc_');
function hplRegistry($product) {
    $r = new HplTestRegistry();
    $r->data['config'] = new HplTestConfig();
    $r->data['config']->data = array('config_currency'=>'EUR','config_tax'=>true,'config_store_id'=>0,'config_language_id'=>1);
    $r->data['db'] = new HplTestDb();
    $r->data['db']->rows = array(array('product_id'=>$product['product_id'],'manufacturer'=>$product['manufacturer']));
    $r->data['model_catalog_product'] = new HplTestProductModel();
    $r->data['model_catalog_product']->products[$product['product_id']] = $product;
    $r->data['customer'] = new HplTestCustomer();
    $r->data['currency'] = new HplTestCurrency();
    $r->data['tax'] = new HplTestTax();
    $r->data['model_tool_image'] = new HplTestImage();
    $r->data['url'] = new HplTestUrl();
    return $r;
}
hplTest('Print branding follows current store settings and encodes native image paths', function() {
    $config = new HplTestConfig();
    $config->data = array('config_name'=>'<b>ФЕЛИЧЕ ПРО</b>', 'config_ssl'=>'https://shop.example/shop/',
        'config_url'=>'http://shop.example/shop/', 'config_logo'=>'catalog/Logo/Felice logo.svg',
        'config_telephone'=>'+7 (347) 292-78-80');
    hplEqual(FeliceCountertopCatalog::branding($config), array('name'=>'ФЕЛИЧЕ ПРО',
        'logo'=>'https://shop.example/shop/image/catalog/Logo/Felice%20logo.svg',
        'telephone'=>'+7 (347) 292-78-80', 'website'=>'https://shop.example/shop/'));
    $config->data['config_logo'] = 'https://cdn.example/felice.svg?revision=2';
    hplEqual(FeliceCountertopCatalog::branding($config)['logo'], 'https://cdn.example/felice.svg?revision=2');
    $config->data['config_ssl'] = 'javascript:alert(1)';
    hplEqual(FeliceCountertopCatalog::branding($config)['website'], 'http://shop.example/shop/');
});
hplTest('Missing branding uses the observed Felice logo and phone, invalid schemes cannot become print images', function() {
    $config = new HplTestConfig();
    $fallback = FeliceCountertopCatalog::branding($config);
    hplEqual($fallback, array('name'=>'ФЕЛИЧЕ ПРО', 'logo'=>'https://felice.ru/image/catalog/Logo/logo_felice_pro_white_site.svg',
        'telephone'=>'+7 (347) 292-78-80', 'website'=>'https://felice.ru/'));
    foreach (array('javascript:alert(1)', 'data:image/svg+xml,test', '../logo.svg', 'catalog/../logo.svg',
        '//evil.example/logo.svg', 'https://user:pass@evil.example/logo.svg', "catalog/\\logo.svg", "catalog/\x00logo.svg", array('logo')) as $bad) {
        $config->data['config_logo'] = $bad;
        hplEqual(FeliceCountertopCatalog::branding($config)['logo'], $fallback['logo']);
    }
});

$imageTemp = sys_get_temp_dir().'/felice_hpl_images_'.bin2hex(random_bytes(8));
mkdir($imageTemp, 0700);
hplTest('Catalog never calls native image resize and preserves stock and prices when an image is unavailable', function() use ($azulFull) {
    foreach (array(0, 1, 2) as $quantity) {
        $p = hplProduct($azulFull);
        $p['image'] = 'catalog/hpl-test-without-native-resize.jpg';
        $p['quantity'] = $quantity;
        $p['stock_status'] = 'Ожидается поступление';
        $p['price'] = 100;
        $p['special'] = 80;
        $r = hplRegistry($p);
        $out = (new FeliceCountertopCatalog($r))->build(FeliceCountertopConfig::defaults());
        hplEqual($r->data['model_tool_image']->calls, 0);
        hplEqual(count($out['products']), 1);
        hplEqual($out['products'][0]['quantity'], $quantity);
        hplEqual($out['products'][0]['orderable'], true);
        hplEqual($out['products'][0]['price'], 9600.0);
        hplEqual($out['products'][0]['originalPrice'], 12000.0);
        hplEqual($out['products'][0]['isSpecial'], true);
        hplEqual($out['products'][0]['length'], 3050);
        hplEqual($out['products'][0]['width'], 1320);
        hplEqual($out['products'][0]['image'], '');
        hplAssert(is_string(json_encode($out, JSON_UNESCAPED_UNICODE)), 'Catalog remains valid JSON without an image');
        unset($r->data['model_tool_image']);
        hplEqual((new FeliceCountertopCatalog($r))->build(array())['products'], $out['products'],
            'Catalog does not depend on the native image model being loaded');
    }
});
hplTest('Original image fallback encodes native UTF-8 filenames without reading or decoding image bytes', function() use ($imageTemp) {
    $directory = $imageTemp.'/encoded';
    $filename = 'catalog/Дуб 50% (1).jpg';
    hplWrite($directory.'/'.$filename, 'Not an image: decoding these bytes would fail.');
    $config = new HplTestConfig();
    $config->data = array('config_ssl'=>'https://shop.example/shop/');
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory),
        'https://shop.example/shop/image/catalog/%D0%94%D1%83%D0%B1%2050%25%20%281%29.jpg');
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/missing.jpg', $config, $directory), '');
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory.'/missing-directory'), '');
});
hplTest('Existing cache priority is calculator size, configured theme size, category size, then original', function() use ($imageTemp) {
    $directory = $imageTemp.'/priority';
    $filename = 'catalog/Дуб (1).jpg';
    $original = $directory.'/'.$filename;
    $calculator = $directory.'/cache/catalog/Дуб (1)-360x240.jpg';
    $theme = $directory.'/cache/catalog/Дуб (1)-320x200.jpg';
    $category = $directory.'/cache/catalog/Дуб (1)-240x240.jpg';
    foreach (array($original, $calculator, $theme, $category) as $file) hplWrite($file, 'No GD decoder needed');
    $config = new HplTestConfig();
    $config->data = array('config_ssl'=>'https://shop.example/', 'config_theme'=>'prostore',
        'theme_prostore_image_product_width'=>'320', 'theme_prostore_image_product_height'=>200);
    $base = 'https://shop.example/image/cache/catalog/%D0%94%D1%83%D0%B1%20%281%29-';
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory), $base.'360x240.jpg');
    unlink($calculator);
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory), $base.'320x200.jpg');
    unlink($theme);
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory), $base.'240x240.jpg');
    unlink($original);
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory), $base.'240x240.jpg',
        'An existing safe cache can be used without the original');
    unlink($category);
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory), '');
    hplWrite($original, 'Original fallback');
    hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $directory),
        'https://shop.example/image/catalog/%D0%94%D1%83%D0%B1%20%281%29.jpg');
});
hplTest('An outdated cached decor is skipped without regenerating or modifying image files', function() use ($imageTemp) {
    $directory = $imageTemp.'/freshness';
    $original = $directory.'/catalog/decor.jpg';
    $cached = $directory.'/cache/catalog/decor-360x240.jpg';
    hplWrite($original, 'New decor');
    hplWrite($cached, 'Old decor');
    touch($cached, 1000000000);
    touch($original, 1000000100);
    clearstatcache(true);
    $config = new HplTestConfig();
    $config->data = array('config_ssl'=>'https://shop.example/');
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/decor.jpg', $config, $directory),
        'https://shop.example/image/catalog/decor.jpg');
    hplEqual(file_get_contents($cached), 'Old decor');
    hplEqual(filemtime($cached), 1000000000);
    touch($cached, 1000000200);
    clearstatcache(true);
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/decor.jpg', $config, $directory),
        'https://shop.example/image/cache/catalog/decor-360x240.jpg');
});
hplTest('Image lookup rejects unsafe paths and invalid UTF-8 without warnings or JSON contamination', function() use ($imageTemp) {
    $config = new HplTestConfig();
    $badPaths = array('', null, false, array('catalog/decor.jpg'), '../decor.jpg', 'catalog/../decor.jpg',
        'catalog/./decor.jpg', '/catalog/decor.jpg', '//evil.example/decor.jpg', 'https://evil.example/decor.jpg',
        'data:image/svg+xml,test', 'catalog//decor.jpg', 'catalog/decor.jpg?size=1', 'catalog/decor.jpg#x',
        'catalog/decor.php', 'catalog/decor.svg.php', "catalog\\decor.jpg", "catalog/\0decor.jpg",
        "catalog/\ndecor.jpg", "catalog/\xD0.jpg", "catalog/\xFF\xFE.jpg", str_repeat('a', 2050).'.jpg');
    foreach ($badPaths as $filename) {
        hplEqual(FeliceCountertopCatalog::productImageUrl($filename, $config, $imageTemp), '');
    }
});
hplTest('Invalid theme dimensions cannot form cache paths or replace the safe original fallback', function() use ($imageTemp) {
    $directory = $imageTemp.'/theme-values';
    hplWrite($directory.'/catalog/decor.jpg', 'Original');
    hplWrite($directory.'/cache/catalog/decor-300x200.jpg', 'Theme cache');
    $config = new HplTestConfig();
    foreach (array(array(), true, -1, 0, '300.5', '300/../../', 2049, INF, NAN) as $bad) {
        $config->data = array('config_ssl'=>'https://shop.example/', 'config_theme'=>'prostore',
            'theme_prostore_image_product_width'=>$bad, 'theme_prostore_image_product_height'=>200);
        hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/decor.jpg', $config, $directory),
            'https://shop.example/image/catalog/decor.jpg');
    }
    foreach (array(array('prostore'), '../prostore', 'prostore/../', 'prostore?x', str_repeat('x', 65)) as $badTheme) {
        $config->data = array('config_ssl'=>'https://shop.example/', 'config_theme'=>$badTheme,
            'theme_prostore_image_product_width'=>300, 'theme_prostore_image_product_height'=>200);
        hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/decor.jpg', $config, $directory),
            'https://shop.example/image/catalog/decor.jpg');
    }
});
hplTest('Original and cache symlinks must stay inside the image root', function() use ($imageTemp) {
    $directory = $imageTemp.'/containment/image';
    $outside = $imageTemp.'/containment/image-other/decor.jpg';
    hplWrite($directory.'/catalog/inside.jpg', 'Inside');
    hplWrite($outside, 'Outside sibling must not match the image prefix');
    symlink($outside, $directory.'/catalog/escape.jpg');
    symlink($directory.'/catalog/inside.jpg', $directory.'/catalog/alias.jpg');
    $config = new HplTestConfig();
    $config->data = array('config_ssl'=>'https://shop.example/');
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/escape.jpg', $config, $directory), '');
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/alias.jpg', $config, $directory),
        'https://shop.example/image/catalog/alias.jpg');
    hplWrite($directory.'/cache/catalog/placeholder.txt', 'Ensure cache directory exists');
    symlink($outside, $directory.'/cache/catalog/inside-360x240.jpg');
    hplEqual(FeliceCountertopCatalog::productImageUrl('catalog/inside.jpg', $config, $directory),
        'https://shop.example/image/catalog/inside.jpg', 'Unsafe cached symlink falls back to the safe original');
    symlink(dirname($outside), $directory.'/external');
    hplEqual(FeliceCountertopCatalog::productImageUrl('external/decor.jpg', $config, $directory), '');
});
hplTest('Native special price, tax and RUB conversion are used', function() use ($azulFull) {
    $p = hplProduct($azulFull); $p['price'] = 100; $p['special'] = 80;
    $r = hplRegistry($p);
    $out = (new FeliceCountertopCatalog($r))->build(FeliceCountertopConfig::defaults());
    hplEqual(count($out['products']), 1);
    hplEqual($out['products'][0]['price'], 9600.0);
    hplEqual($out['products'][0]['originalPrice'], 12000.0);
    hplEqual($out['products'][0]['isSpecial'], true);
    hplEqual($out['branding']['telephone'], '+7 (347) 292-78-80');
    hplEqual($out['currency'], 'RUB');
    hplAssert(strpos($r->data['db']->lastSql, 'p.quantity>=0') !== false, 'The candidate query must not discard explicitly orderable zero-stock cards');
});
hplTest('Inactive or non-discount specials do not produce promotion labels', function() use ($azulFull) {
    foreach (array(false, null, 100, 120) as $special) {
        $p = hplProduct($azulFull); $p['price'] = 100; $p['special'] = $special;
        $r = hplRegistry($p);
        $m = (new FeliceCountertopCatalog($r))->build(array())['products'][0];
        hplEqual($m['price'], $special === 120 ? 14400.0 : 12000.0);
        hplEqual($m['originalPrice'], 12000.0);
        hplEqual($m['isSpecial'], false);
    }
});
hplTest('Invalid or free native specials are excluded instead of silently quoting the regular price', function() use ($azulFull) {
    foreach (array(0, -1, INF, NAN, 'invalid', '') as $special) {
        $p = hplProduct($azulFull); $p['special'] = $special;
        hplEqual((new FeliceCountertopCatalog(hplRegistry($p)))->build(array())['products'], array());
    }
});
hplTest('Availability is read again for each calculation catalog and promotions never resurrect stock', function() use ($azulFull) {
    $p = hplProduct($azulFull); $p['special'] = 10000; $p['quantity'] = 1;
    $r = hplRegistry($p);
    $adapter = new FeliceCountertopCatalog($r);
    hplEqual(count($adapter->build(array())['products']), 1);
    $r->data['model_catalog_product']->products[101]['quantity'] = 0;
    hplEqual($adapter->build(array())['products'], array());
    $r->data['model_catalog_product']->products[101]['quantity'] = 0.9;
    hplEqual($adapter->build(array())['products'], array());
});
hplTest('Native catalog refresh preserves exact stock and moves explicit shortages into orderable data', function() use ($azulFull) {
    $p = hplProduct($azulFull); $p['quantity'] = 2; $p['stock_status'] = 'Ожидается поступление';
    $p['price'] = 100; $p['special'] = 80;
    $r = hplRegistry($p); $adapter = new FeliceCountertopCatalog($r);
    foreach (array(2, 1, 0) as $quantity) {
        $r->data['model_catalog_product']->products[101]['quantity'] = $quantity;
        $out = $adapter->build(array('rates'=>array('tiePack'=>715.5)));
        hplEqual(count($out['products']), 1);
        $row = $out['products'][0];
        hplEqual($row['quantity'], $quantity); hplEqual($row['orderable'], true);
        hplEqual($row['stockStatus'], 'Ожидается поступление');
        hplEqual($row['price'], 9600.0); hplEqual($row['originalPrice'], 12000.0); hplEqual($row['isSpecial'], true);
        hplEqual($out['rates']['tiePack'], 715.5);
    }
    $r->data['model_catalog_product']->products[101]['stock_status'] = 'Нет в наличии';
    hplEqual($adapter->build(array())['products'], array(), 'A sale must not turn missing stock into an orderable product');
});
hplTest('Order-only native cards still respect required options, minimum quantities and guest price policy', function() use ($azulFull) {
    $p = hplProduct($azulFull); $p['quantity'] = 0; $p['stock_status'] = 'Под заказ';
    $r = hplRegistry($p); $adapter = new FeliceCountertopCatalog($r);
    hplEqual(count($adapter->build(array())['products']), 1);
    $r->data['model_catalog_product']->products[101]['minimum'] = 2;
    hplEqual($adapter->build(array())['products'], array());
    $r->data['model_catalog_product']->products[101]['minimum'] = 1;
    $r->data['model_catalog_product']->options[101] = array(array('required'=>1));
    hplEqual($adapter->build(array())['products'], array());
    $r->data['model_catalog_product']->options[101] = array();
    $r->data['config']->data['config_customer_price'] = true; $r->data['customer']->logged = false;
    hplEqual($adapter->build(array())['products'], array());
});
hplTest('Guest price restriction and required product options are respected', function() use ($azulFull) {
    $r = hplRegistry(hplProduct($azulFull));
    $r->data['config']->data['config_customer_price'] = true;
    $r->data['customer']->logged = false;
    hplEqual((new FeliceCountertopCatalog($r))->build(array())['products'], array());
    $r->data['customer']->logged = true;
    $r->data['model_catalog_product']->options[101] = array(array('required'=>1));
    hplEqual((new FeliceCountertopCatalog($r))->build(array())['products'], array());
});

function hplFeed($version = '0.2.1') {
    return array('schema'=>FeliceCountertopUpdater::FEED_SCHEMA, 'module'=>'felice_countertop', 'version'=>$version,
        'package_url'=>'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/FELICE_COUNTERTOP_v0_2_1.ocmod.zip',
        'sha256'=>str_repeat('a',64), 'min_opencart'=>'3.0.0.0', 'max_opencart_exclusive'=>'4.0.0.0', 'min_php'=>'7.3.0', 'notes'=>'Test');
}
hplTest('Update feed accepts CE suffix but rejects incompatible versions', function() {
    hplEqual(FeliceCountertopUpdater::validateFeed(hplFeed(),'0.2.0','3.0.3.8-ce.1.1','7.3.33')['version'],'0.2.1');
    foreach (array(array('3.0.3.8','7.2.34'),array('4.0.2.3','8.3.0'),array('2.3.0.2','7.3.0')) as $bad) {
        hplThrows(function() use ($bad) { FeliceCountertopUpdater::validateFeed(hplFeed(),'0.2.0',$bad[0],$bad[1]); });
    }
    hplThrows(function() { FeliceCountertopUpdater::validateFeed(hplFeed('0.2.0'),'0.2.0','3.0.3.8','7.3.33'); });
    hplThrows(function() { FeliceCountertopUpdater::validateFeed(hplFeed('0.1.3'),'0.2.0','3.0.3.8','7.3.33'); });
});
hplTest('Updater restricts package origin and all destination paths', function() {
    hplAssert(FeliceCountertopUpdater::allowedPackageUrl(hplFeed()['package_url']));
    foreach (array('https://raw.githubusercontent.com/Other/felice-releases/main/releases/test.ocmod.zip',
        'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/test.ocmod.zip',
        'https://evil.test/release.ocmod.zip',hplFeed()['package_url'].'?redirect=evil','file:///tmp/test.ocmod.zip') as $bad) {
        hplAssert(!FeliceCountertopUpdater::allowedPackageUrl($bad));
    }
    foreach (array('catalog/view/stylesheet/felice_countertop/editor.css','system/library/felice_countertop/config.php',
        'admin/controller/extension/module/felice_countertop.php') as $good) hplAssert(FeliceCountertopUpdater::allowedPath($good));
    foreach (array('../config.php','admin/config.php','catalog/../../config.php','/system/library/felice_countertop/config.php',
        'system/library/felice_countertop/../evil.php','system/library/felice_countertop/install.php',
        'system\\library\\felice_countertop\\config.php',"system/library/felice_countertop/x.php\0.txt") as $bad) {
        hplAssert(!FeliceCountertopUpdater::allowedPath($bad), $bad);
    }
});

$temp = sys_get_temp_dir().'/felice_hpl_backend_'.bin2hex(random_bytes(8));
mkdir($temp, 0700);
function hplWrite($path, $data) {
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0755, true);
    file_put_contents($path, $data);
}
function hplZip($path, $files, $extra = array(), $version = '0.2.1', $manifestMutator = null) {
    $manifest = array('schema'=>FeliceCountertopUpdater::PACKAGE_SCHEMA,'module'=>'felice_countertop','version'=>$version,'files'=>array());
    foreach ($files as $name=>$data) $manifest['files'][] = array('path'=>$name,'sha256'=>hash('sha256',$data));
    if ($manifestMutator) $manifest = $manifestMutator($manifest);
    $zip = new ZipArchive();
    hplAssert($zip->open($path, ZipArchive::CREATE | ZipArchive::OVERWRITE) === true);
    $zip->addFromString('felice-countertop-package.json', json_encode($manifest));
    $zip->addFromString('README_RU.md', 'Информационный файл.');
    foreach ($files as $name=>$data) $zip->addFromString('upload/'.$name, $data);
    foreach ($extra as $name=>$data) $zip->addFromString($name,$data);
    $zip->close();
    $feed = hplFeed($version);
    $feed['sha256'] = hash_file('sha256',$path);
    return $feed;
}
function hplSite($base) {
    $roots = array('admin'=>$base.'/renamed-admin','catalog'=>$base.'/catalog','system'=>$base.'/system');
    foreach ($roots as $path) mkdir($path,0755,true);
    mkdir($base.'/storage',0700);
    hplWrite($roots['system'].'/library/felice_countertop/config.php', "<?php class BeforeConfig { const VERSION = '0.2.0'; }\n");
    hplWrite($roots['admin'].'/controller/extension/module/felice_countertop.php', "<?php // previous controller\n");
    return $roots;
}
class HplFailingUpdater extends FeliceCountertopUpdater {
    public $failPath = '';
    public $failCount = 0;
    protected function writeFile($path,$data,$mode=0644) {
        if ($this->failCount > 0 && $path === $this->failPath) {
            $this->failCount--;
            throw new RuntimeException('Injected filesystem replacement failure');
        }
        parent::writeFile($path,$data,$mode);
    }
}
hplTest('ZipArchive extension is available for the installation gate', function() { hplAssert(class_exists('ZipArchive')); });
if (class_exists('ZipArchive')) {
    $payload = array(
        'system/library/felice_countertop/config.php'=>"<?php class AfterConfig { const VERSION = '0.2.1'; }\n",
        'admin/controller/extension/module/felice_countertop.php'=>"<?php // next controller\n",
        'catalog/view/javascript/felice_countertop/new-file.js'=>"/* new payload */\n"
    );
    hplTest('Real ZIP passport and informational README are accepted', function() use ($temp,$payload) {
        $file = $temp.'/valid.zip'; $feed = hplZip($file,$payload);
        $checked = FeliceCountertopUpdater::inspectArchive($file,$feed);
        hplEqual($checked['files'],$payload);
    });
    hplTest('ZIP traversal and unlisted payload are rejected before writes', function() use ($temp,$payload) {
        foreach (array('upload/../../outside.php','upload/admin/config.php','upload/catalog/view/javascript/felice_countertop/unlisted.js') as $i=>$bad) {
            $file=$temp.'/bad-path-'.$i.'.zip'; $feed=hplZip($file,$payload,array($bad=>'bad'));
            hplThrows(function() use($file,$feed) { FeliceCountertopUpdater::inspectArchive($file,$feed); });
        }
    });
    hplTest('ZIP whole-package SHA, file SHA and declared version are checked', function() use($temp,$payload) {
        $file=$temp.'/hash.zip'; $feed=hplZip($file,$payload);
        $bad=$feed; $bad['sha256']=str_repeat('0',64);
        hplThrows(function() use($file,$bad) { FeliceCountertopUpdater::inspectArchive($file,$bad); });
        $feed=hplZip($file,$payload,array(),'0.2.1',function($m) { $m['files'][0]['sha256']=str_repeat('0',64);return $m; });
        hplThrows(function() use($file,$feed) { FeliceCountertopUpdater::inspectArchive($file,$feed); });
        $feed=hplZip($file,$payload,array(),'0.2.2');
        hplThrows(function() use($file,$feed) { FeliceCountertopUpdater::inspectArchive($file,$feed); });
    });
    hplTest('ZIP symbolic link and excessive compression are rejected', function() use($temp,$payload) {
        $file=$temp.'/symlink.zip'; $feed=hplZip($file,$payload);
        $zip=new ZipArchive();$zip->open($file);
        $zip->setExternalAttributesName('upload/catalog/view/javascript/felice_countertop/new-file.js',ZipArchive::OPSYS_UNIX,0120777 << 16);
        $zip->close();$feed['sha256']=hash_file('sha256',$file);
        hplThrows(function() use($file,$feed) { FeliceCountertopUpdater::inspectArchive($file,$feed); });
        $bomb=$payload;$bomb['catalog/view/javascript/felice_countertop/new-file.js']=str_repeat('A',1048576);
        $feed=hplZip($file,$bomb);
        hplThrows(function() use($file,$feed) { FeliceCountertopUpdater::inspectArchive($file,$feed); });
    });
    hplTest('Install and rollback restore originals and remove only newly added files', function() use($temp,$payload) {
        $base=$temp.'/site-ok';$roots=hplSite($base);
        $before=file_get_contents($roots['system'].'/library/felice_countertop/config.php');
        hplWrite($base.'/settings.json','{"legacy":"keep","rough":450}');
        $file=$temp.'/install.zip';$feed=hplZip($file,$payload);
        $updater=new FeliceCountertopUpdater($roots,$base.'/storage','0.2.0','3.0.3.8-ce.1.1','7.3.33');
        $record=$updater->installArchive($file,$feed);
        hplEqual($record['state'],'installed');
        hplEqual(file_get_contents($roots['system'].'/library/felice_countertop/config.php'),$payload['system/library/felice_countertop/config.php']);
        hplAssert(is_file($roots['catalog'].'/view/javascript/felice_countertop/new-file.js'));
        hplThrows(function() use($updater) { $updater->rollback('wrong-copy'); });
        $updater->rollback($record['id']);
        hplEqual(file_get_contents($roots['system'].'/library/felice_countertop/config.php'),$before);
        hplAssert(!is_file($roots['catalog'].'/view/javascript/felice_countertop/new-file.js'));
        hplEqual(file_get_contents($base.'/settings.json'),'{"legacy":"keep","rough":450}');
        hplAssert(!is_file($base.'/storage/felice_countertop_updates/busy.json'));
    });
    hplTest('Failure after partial replacement automatically rolls back', function() use($temp,$payload) {
        $base=$temp.'/site-failure';$roots=hplSite($base);
        $oldConfig=file_get_contents($roots['system'].'/library/felice_countertop/config.php');
        $oldController=file_get_contents($roots['admin'].'/controller/extension/module/felice_countertop.php');
        $file=$temp.'/failure.zip';$feed=hplZip($file,$payload);
        $updater=new HplFailingUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
        $updater->failPath=$roots['system'].'/library/felice_countertop/config.php';$updater->failCount=1;
        hplThrows(function() use($updater,$file,$feed) { $updater->installArchive($file,$feed); });
        hplEqual(file_get_contents($roots['system'].'/library/felice_countertop/config.php'),$oldConfig);
        hplEqual(file_get_contents($roots['admin'].'/controller/extension/module/felice_countertop.php'),$oldController);
        hplAssert(!is_file($roots['catalog'].'/view/javascript/felice_countertop/new-file.js'));
        hplEqual($updater->status()['state'],'rolled_back');
    });
    hplTest('A manual code change blocks rollback without altering other files', function() use($temp,$payload) {
        $base=$temp.'/site-edited';$roots=hplSite($base);$file=$temp.'/edited.zip';$feed=hplZip($file,$payload);
        $updater=new FeliceCountertopUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
        $record=$updater->installArchive($file,$feed);
        $target=$roots['admin'].'/controller/extension/module/felice_countertop.php';file_put_contents($target,'manual edit');
        hplThrows(function() use($updater,$record) { $updater->rollback($record['id']); });
        hplEqual(file_get_contents($target),'manual edit');
        hplEqual(file_get_contents($roots['system'].'/library/felice_countertop/config.php'),$payload['system/library/felice_countertop/config.php']);
    });
    hplTest('Updater lock prevents overlapping installations', function() use($temp,$payload) {
        $base=$temp.'/site-lock';$roots=hplSite($base);$file=$temp.'/lock.zip';$feed=hplZip($file,$payload);
        mkdir($base.'/storage/felice_countertop_updates',0700);
        $lock=fopen($base.'/storage/felice_countertop_updates/update.lock','c+');flock($lock,LOCK_EX);
        try {
            $updater=new FeliceCountertopUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
            hplThrows(function() use($updater,$file,$feed) { $updater->installArchive($file,$feed); });
        } finally {flock($lock,LOCK_UN);fclose($lock);}
        hplAssert(!is_file($roots['catalog'].'/view/javascript/felice_countertop/new-file.js'));
    });
    hplTest('Destination symlink cannot overwrite an unrelated file', function() use($temp,$payload) {
        $base=$temp.'/site-link';$roots=hplSite($base);$file=$temp.'/link.zip';$feed=hplZip($file,$payload);
        $outside=$base.'/outside.txt';file_put_contents($outside,'untouched');
        $target=$roots['admin'].'/controller/extension/module/felice_countertop.php';unlink($target);symlink($outside,$target);
        $updater=new FeliceCountertopUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
        hplThrows(function() use($updater,$file,$feed) { $updater->installArchive($file,$feed); });
        hplEqual(file_get_contents($outside),'untouched');
    });
    hplTest('Downloaded PHP files are copied without being executed', function() use($temp,$payload) {
        $base=$temp.'/site-no-exec';$roots=hplSite($base);
        $marker=$base.'/unexpected-execution.txt';
        $withProbe=$payload;
        $withProbe['system/library/felice_countertop/probe.php']='<?php file_put_contents('.var_export($marker,true).', "executed");';
        $file=$temp.'/no-exec.zip';$feed=hplZip($file,$withProbe);
        $updater=new FeliceCountertopUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
        $updater->installArchive($file,$feed);
        hplAssert(is_file($roots['system'].'/library/felice_countertop/probe.php'));
        hplAssert(!file_exists($marker));
    });
    hplTest('Interrupted manual rollback keeps maintenance and can resume', function() use($temp,$payload) {
        $base=$temp.'/site-rollback-retry';$roots=hplSite($base);
        $before=file_get_contents($roots['system'].'/library/felice_countertop/config.php');
        $file=$temp.'/rollback-retry.zip';$feed=hplZip($file,$payload);
        $updater=new HplFailingUpdater($roots,$base.'/storage','0.2.0','3.0.3.8','7.3.33');
        $record=$updater->installArchive($file,$feed);
        $updater->failPath=$roots['admin'].'/controller/extension/module/felice_countertop.php';$updater->failCount=1;
        hplThrows(function() use($updater,$record) { $updater->rollback($record['id']); });
        hplEqual($updater->status()['state'],'failed');
        hplAssert(is_file($base.'/storage/felice_countertop_updates/busy.json'));
        hplEqual(file_get_contents($roots['system'].'/library/felice_countertop/config.php'),$before);
        $updater->rollback($record['id']);
        hplEqual($updater->status()['state'],'rolled_back');
        hplAssert(!is_file($roots['catalog'].'/view/javascript/felice_countertop/new-file.js'));
        hplAssert(!is_file($base.'/storage/felice_countertop_updates/busy.json'));
    });
}

// Exercise the actual OpenCart admin controller with native-model stubs.
if (!defined('DIR_SYSTEM')) define('DIR_SYSTEM',$root.'/upload/system/');
if (!defined('DIR_APPLICATION')) define('DIR_APPLICATION',$root.'/upload/admin/');
if (!defined('DIR_CATALOG')) define('DIR_CATALOG',$root.'/upload/catalog/');
if (!defined('DIR_STORAGE')) define('DIR_STORAGE',$temp.'/controller-storage/');
if (!defined('HTTPS_CATALOG')) define('HTTPS_CATALOG','https://felice.test/');
class Controller {
    protected $registry;
    public function __construct($registry) { $this->registry=$registry; }
    public function __get($key) { return $this->registry->get($key); }
}
class HplTestLoad {
    public function model($name) {}
    public function language($name) {}
    public function controller($name) { return ''; }
    public function view($name,$data) { return json_encode($data); }
}
class HplTestSettings {
    public $saved=array();
    public function getSetting($code,$store=0) { return $this->saved; }
    public function editSetting($code,$data,$store=0) { hplEqual($code,'module_felice_countertop');$this->saved=$data; }
}
class HplTestEvents {
    public $events = array();
    public $mutations = array();
    public function getEvents() { return $this->events; }
    public function deleteEventByCode($code) {
        $this->mutations[] = array('delete', $code);
        $this->events = array_values(array_filter($this->events, function($event) use ($code) { return $event['code'] !== $code; }));
    }
    public function addEvent($code, $trigger, $action, $status = 1, $sortOrder = 0) {
        $this->mutations[] = array('add', $code);
        $this->events[] = array('code'=>$code, 'trigger'=>$trigger, 'action'=>$action, 'status'=>$status, 'sort_order'=>$sortOrder);
    }
}
class HplTestLog { public $messages = array(); public function write($message) { $this->messages[] = $message; } }
class HplTestUser {
    public $modify=true;
    public function hasPermission($permission,$route) { return $permission!=='modify'||$this->modify; }
    public function getGroupId() { return 1; }
}
class HplTestGroups { public function addPermission($group,$permission,$route) {} }
class HplTestDocument { public function setTitle($text) {} }
class HplTestLanguage { public function get($key) { return $key; } }
class HplTestResponse {
    public $output='';public $location='';
    public function addHeader($header) {}
    public function setOutput($output) { $this->output=$output; }
    public function redirect($url) { $this->location=$url; }
}
require_once $root.'/upload/admin/controller/extension/module/felice_countertop.php';
function hplAdmin($saved=array()) {
    $r=new HplTestRegistry();
    $r->data['request']=(object)array('get'=>array('user_token'=>'test-token'),'post'=>array(),'server'=>array('REQUEST_METHOD'=>'POST'));
    $r->data['session']=(object)array('data'=>array('user_token'=>'test-token'));
    $r->data['user']=new HplTestUser();$r->data['load']=new HplTestLoad();
    $r->data['model_setting_setting']=new HplTestSettings();$r->data['model_setting_setting']->saved=$saved;
    $r->data['model_user_user_group']=new HplTestGroups();
    $r->data['model_setting_event']=new HplTestEvents();
    $r->data['db']=new HplTestDb();$r->data['log']=new HplTestLog();
    $r->data['document']=new HplTestDocument();$r->data['language']=new HplTestLanguage();
    $r->data['response']=new HplTestResponse();$r->data['url']=new HplTestUrl();
    $r->data['config']=new HplTestConfig();
    $r->data['config']->data=array('config_language_id'=>1,'config_store_id'=>0);
    return array(new ControllerExtensionModuleFeliceCountertop($r),$r);
}
hplTest('Native install preserves legacy data and explicitly disabled status',function() {
    $saved=array('module_felice_countertop_status'=>0,'module_felice_countertop_data'=>array('products'=>array(123),'systems'=>array('legacy')),'module_felice_countertop_extra'=>'keep');
    list($controller,$r)=hplAdmin($saved);
    // Native OpenCart grants module permissions in the DB before calling this
    // hook, while the current User object's permission cache may still be old.
    $r->data['user']=new class extends HplTestUser {
        public function hasPermission($permission,$route) {
            return $permission==='modify' && $route==='extension/extension/module';
        }
    };
    $controller->install();$after=$r->data['model_setting_setting']->saved;
    foreach($saved as $key=>$value) hplEqual($after[$key],$value);
    hplAssert(isset($after['module_felice_countertop_hpl']));
    list($controller,$r)=hplAdmin();$controller->install();
    hplEqual($r->data['model_setting_setting']->saved['module_felice_countertop_status'],1);
});
hplTest('Native save retains old data and saves only module settings',function() {
    $saved=array('module_felice_countertop_data'=>array('legacy'=>'untouched'),'module_felice_countertop_extra'=>'keep');
    list($controller,$r)=hplAdmin($saved);
    $rates=FeliceCountertopConfig::defaults()['rates'];$rates['rough']='499.50';
    $r->data['request']->post=array('hpl_form_complete'=>'1','rates'=>$rates,'module_felice_countertop_status'=>'1');
    $controller->index();$after=$r->data['model_setting_setting']->saved;
    hplEqual($after['module_felice_countertop_data'],$saved['module_felice_countertop_data']);
    hplEqual($after['module_felice_countertop_extra'],'keep');
    hplEqual($after['module_felice_countertop_hpl']['rates']['rough'],499.5);
});
hplTest('Admin keeps accessory prices separate and does not reset them from an older form',function() {
    list($controller,$r)=hplAdmin();$r->data['request']->server['REQUEST_METHOD']='GET';
    $controller->index();$view=json_decode($r->data['response']->output,true);
    hplEqual(count($view['rates']),16);
    hplEqual($view['accessory_rates'],array(array('key'=>'tiePack','label'=>'Стяжки для соединений','unit'=>'₽/уп.','value'=>660)));
    $cfg=FeliceCountertopConfig::load(array('rates'=>array('tiePack'=>715.5,'rough'=>477)));
    $saved=array('module_felice_countertop_hpl'=>$cfg,'module_felice_countertop_extra'=>'keep');
    list($controller,$r)=hplAdmin($saved);
    $r->data['request']->post=array('hpl_form_complete'=>'1','rates'=>array('rough'=>'499.50'),'module_felice_countertop_status'=>'1');
    $controller->index();$after=$r->data['model_setting_setting']->saved;
    hplEqual($after['module_felice_countertop_hpl']['rates']['tiePack'],715.5);
    hplEqual($after['module_felice_countertop_hpl']['rates']['rough'],499.5);
    hplEqual($after['module_felice_countertop_extra'],'keep');
});
hplTest('Malformed admin rate inputs cannot overwrite saved work or accessory prices',function() {
    $saved=array('module_felice_countertop_hpl'=>FeliceCountertopConfig::load(array('rates'=>array('tiePack'=>715.5,'rough'=>477))));
    foreach(array('660',660,null) as $invalid) {
        list($controller,$r)=hplAdmin($saved);
        $r->data['request']->post=array('hpl_form_complete'=>'1','rates'=>$invalid,'module_felice_countertop_status'=>'1');
        $controller->index();
        hplEqual($r->data['model_setting_setting']->saved,$saved);
        $view=json_decode($r->data['response']->output,true);hplAssert(!empty($view['error_warning']));
    }
});
hplTest('Calculator update bookmarks redirect to the shared installer without mutations',function() {
    foreach(array('checkUpdate','installUpdate','rollbackUpdate') as $action) {
        list($controller,$r)=hplAdmin(array('module_felice_countertop_extra'=>'keep'));
        $r->data['request']->server['REQUEST_METHOD']='GET';
        $r->data['user']->modify=false;
        $controller->$action();
        hplAssert(strpos($r->data['response']->location,'marketplace/installer')!==false);
        hplAssert(strpos($r->data['response']->location,'#felice-site-updates')!==false);
        hplEqual($r->data['model_setting_setting']->saved,array('module_felice_countertop_extra'=>'keep'));
        hplEqual($r->data['model_setting_event']->mutations,array());
    }
    list($controller,$r)=hplAdmin();$r->data['request']->get['user_token']='wrong';$controller->installUpdate();
    hplEqual($r->data['response']->location,'');hplAssert($r->data['response']->output!=='');
});
hplTest('Native install registers the two category hooks and the native installer entry',function() {
    list($controller,$r)=hplAdmin();$controller->install();
    $events=$r->data['model_setting_event']->events;
    hplEqual(count($events),3);
    foreach(FeliceCountertopPlacement::events() as $index=>$definition) {
        foreach(array('code','trigger','action') as $key) hplEqual($events[$index][$key],$definition[$key]);
        hplEqual($events[$index]['status'],1);hplEqual($events[$index]['sort_order'],100);
    }
    hplEqual($r->data['model_setting_setting']->saved[FeliceCountertopPlacement::CATEGORY_KEY],0);
});
hplTest('Event repair is idempotent and preserves unrelated extension events',function() {
    list($controller,$r)=hplAdmin();
    $unrelated=array('code'=>'other_extension','trigger'=>'catalog/view/*/before','action'=>'extension/module/other/run','status'=>1,'sort_order'=>3);
    $events=$r->data['model_setting_event'];$events->events=array($unrelated);
    $controller->install();$expected=$events->events;$events->mutations=array();
    $controller->install();
    hplEqual($events->events,$expected);hplEqual($events->mutations,array());
    $events->events[]=array('code'=>'felice_hpl_category_entry','trigger'=>'obsolete','action'=>'obsolete','status'=>0,'sort_order'=>0);
    $controller->install();
    hplEqual(count($events->events),4);
    hplEqual($events->events[0],$unrelated);
    hplEqual(count(array_filter($events->events,function($event) { return $event['code']==='felice_hpl_category_entry'; })),1);
});
hplTest('Authorised admin visit repairs hooks after a file-only upgrade',function() {
    list($controller,$r)=hplAdmin(array('module_felice_countertop_status'=>0));
    $r->data['request']->server['REQUEST_METHOD']='GET';$controller->index();
    hplEqual(count($r->data['model_setting_event']->events),3);
    hplEqual($r->data['model_setting_setting']->saved,array('module_felice_countertop_status'=>0));
});
hplTest('Read-only or expired admin session cannot mutate module events',function() {
    foreach(array('readonly','expired') as $case) {
        list($controller,$r)=hplAdmin();$r->data['request']->server['REQUEST_METHOD']='GET';
        if($case==='readonly') $r->data['user']->modify=false;
        else $r->data['request']->get['user_token']='expired';
        $controller->index();hplEqual($r->data['model_setting_event']->mutations,array());
    }
});
hplTest('Calculator uninstall keeps the shared installer hook and saved tariffs',function() {
    $saved=array('module_felice_countertop_status'=>1,'module_felice_countertop_hpl'=>array('rates'=>array('rough'=>477)), 'module_felice_countertop_category_id'=>87);
    list($controller,$r)=hplAdmin($saved);$controller->install();
    $events=$r->data['model_setting_event'];
    $other=array('code'=>'unrelated','trigger'=>'catalog/view/*/before','action'=>'other','status'=>1,'sort_order'=>0);
    $events->events[]=$other;$before=$r->data['model_setting_setting']->saved;
    $installer=array_values(array_filter($events->events,function($event) { return $event['code']==='felice_hpl_installer_entry'; }));
    $controller->uninstall();hplEqual($events->events,array_merge($installer,array($other)));
    hplEqual($r->data['model_setting_setting']->saved,$before);
});

function hplPricePreview($cfg, $rates) {
    $old=$cfg['rates'];ksort($old);
    foreach($old as $key=>$value) $old[$key]=number_format((float)$value,2,'.','');
    return array('token'=>'preview-secret','created'=>time(),'filename'=>'prices.pdf',
        'base_hash'=>hash('sha256',json_encode($old)),
        'result'=>array('ok'=>true,'rates'=>$rates,'rows'=>array()));
}
hplTest('Confirmed PDF tariffs update only matched rates and preserve all other module settings',function() {
    $cfg=FeliceCountertopConfig::load(array('rates'=>array('rough'=>477,'sinkGlue'=>4250,'tiePack'=>715.5),
        'overrides'=>array(101=>array('length'=>3050,'width'=>650))));
    $saved=array('module_felice_countertop_hpl'=>$cfg,'module_felice_countertop_status'=>0,
        'module_felice_countertop_category_id'=>87,'module_felice_countertop_data'=>array('legacy'=>'keep'));
    list($controller,$r)=hplAdmin($saved);
    $r->data['session']->data['felice_hpl_price_preview']=hplPricePreview($cfg,array('rough'=>510,'chamfer'=>275));
    $r->data['request']->post=array('preview_token'=>'preview-secret','rates'=>array('rough'=>'1'));
    $controller->applyPriceList();$after=$r->data['model_setting_setting']->saved;
    hplEqual($after['module_felice_countertop_hpl']['rates']['rough'],510.0);
    hplEqual($after['module_felice_countertop_hpl']['rates']['chamfer'],275.0);
    hplEqual($after['module_felice_countertop_hpl']['rates']['sinkGlue'],4250.0);
    hplEqual($after['module_felice_countertop_hpl']['rates']['tiePack'],715.5);
    hplEqual($after['module_felice_countertop_hpl']['overrides'],$cfg['overrides']);
    foreach(array('module_felice_countertop_status','module_felice_countertop_category_id','module_felice_countertop_data') as $key) hplEqual($after[$key],$saved[$key]);
    hplEqual($after['module_felice_countertop_price_import']['operations'],2);
    hplAssert(!isset($r->data['session']->data['felice_hpl_price_preview']));
    $controller->applyPriceList();hplEqual($r->data['model_setting_setting']->saved,$after,'Preview cannot be applied twice');
});
hplTest('Price import refuses expired preview, CSRF, read-only, GET, malformed or changed rates',function() {
    foreach(array('expired','token','previewtoken','readonly','get','invalid','unknown','ambiguous','changed') as $case) {
        $cfg=FeliceCountertopConfig::defaults();$saved=array('module_felice_countertop_hpl'=>$cfg);
        list($controller,$r)=hplAdmin($saved);
        $r->data['session']->data['felice_hpl_price_preview']=hplPricePreview($cfg,array('rough'=>510));
        $preview=&$r->data['session']->data['felice_hpl_price_preview'];
        $r->data['request']->post=array('preview_token'=>'preview-secret');
        if($case==='expired') $preview['created']=time()-1801;
        if($case==='token') $r->data['request']->get['user_token']='wrong';
        if($case==='previewtoken') $r->data['request']->post['preview_token']='wrong';
        if($case==='readonly') $r->data['user']->modify=false;
        if($case==='get') $r->data['request']->server['REQUEST_METHOD']='GET';
        if($case==='invalid') $preview['result']['rates']['rough']=-100;
        if($case==='unknown') $preview['result']['rates']['other']=100;
        if($case==='ambiguous') $preview['result']['ok']=false;
        if($case==='changed') $r->data['model_setting_setting']->saved['module_felice_countertop_hpl']['rates']['rough']=999;
        $before=$r->data['model_setting_setting']->saved;
        $controller->applyPriceList();hplEqual($r->data['model_setting_setting']->saved,$before,$case);
        hplAssert(!empty($r->data['session']->data['felice_hpl_error']),$case.' must report an error');
        unset($preview);
    }
});
hplTest('Cancelling an import and rejecting a forged upload preserve tariffs',function() {
    $cfg=FeliceCountertopConfig::defaults();$saved=array('module_felice_countertop_hpl'=>$cfg);
    list($controller,$r)=hplAdmin($saved);
    $r->data['session']->data['felice_hpl_price_preview']=hplPricePreview($cfg,array('rough'=>510));
    $controller->cancelPriceList();hplEqual($r->data['model_setting_setting']->saved,$saved);
    hplAssert(!isset($r->data['session']->data['felice_hpl_price_preview']));
    $r->data['request']->files=array('price_file'=>array('error'=>0,'name'=>'prices.pdf','tmp_name'=>__FILE__));
    $controller->previewPriceList();hplEqual($r->data['model_setting_setting']->saved,$saved);
    hplAssert(!isset($r->data['session']->data['felice_hpl_price_preview']));
    hplAssert(!empty($r->data['session']->data['felice_hpl_error']));
});
hplTest('Module settings contain PDF upload but no software update controls',function() {
    list($controller,$r)=hplAdmin();$r->data['request']->server['REQUEST_METHOD']='GET';$controller->index();
    $data=json_decode($r->data['response']->output,true);
    hplAssert(isset($data['price_preview_url'],$data['price_apply_url'],$data['price_cancel_url']));
    foreach(array('check_url','install_url','rollback_url','feed_url','backup','update') as $key) hplAssert(!array_key_exists($key,$data));
    $twig=file_get_contents(dirname(__DIR__).'/upload/admin/view/template/extension/module/felice_countertop.twig');
    hplAssert(strpos($twig,'id="felice-hpl-updates"')===false);
    hplAssert(strpos($twig,'application/pdf')!==false);
});

function hplRemoveTree($path) {
    if (is_link($path) || is_file($path)) {unlink($path);return;}
    if (!is_dir($path)) return;
    foreach(scandir($path) as $entry) if($entry!=='.'&&$entry!=='..') hplRemoveTree($path.'/'.$entry);
    rmdir($path);
}
hplRemoveTree($temp);
hplRemoveTree($imageTemp);
echo json_encode(array('passed'=>$passed,'failed'=>count($failed),'failures'=>$failed),JSON_UNESCAPED_UNICODE|JSON_PRETTY_PRINT)."\n";
exit(count($failed) ? 1 : 0);
