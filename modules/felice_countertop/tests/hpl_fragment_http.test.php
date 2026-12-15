<?php
/** Actual PHP HTTP response, real CE Twig + Response, and a fatal GD call trap. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
function fragmentAssert($condition, $message) { if (!$condition) throw new RuntimeException($message); }
function fragmentEqual($actual, $expected, $message) { fragmentAssert($actual === $expected, $message.' expected '.var_export($expected,true).', got '.var_export($actual,true)); }
function fragmentWrite($path, $contents) {
    if (!is_dir(dirname($path))) mkdir(dirname($path), 0700, true);
    fragmentAssert(file_put_contents($path, $contents) === strlen($contents), 'Cannot create isolated fixture file');
}
function fragmentRemove($path) {
    if (is_dir($path) && !is_link($path)) {
        foreach (scandir($path) as $entry) if ($entry !== '.' && $entry !== '..') fragmentRemove($path.'/'.$entry);
        rmdir($path);
    } elseif (file_exists($path) || is_link($path)) unlink($path);
}
function fragmentRequest($url, $gzip = false) {
    $headers = array();
    $curl = curl_init($url);
    curl_setopt_array($curl, array(CURLOPT_RETURNTRANSFER=>true, CURLOPT_CONNECTTIMEOUT=>2,
        CURLOPT_TIMEOUT=>15, CURLOPT_FOLLOWLOCATION=>false, CURLOPT_PROXY=>'',
        CURLOPT_HTTPHEADER=>array('Accept: application/json'),
        CURLOPT_HEADERFUNCTION=>function($handle, $line) use (&$headers) {
            $colon = strpos($line, ':');
            if ($colon !== false) $headers[strtolower(trim(substr($line,0,$colon)))] = trim(substr($line,$colon+1));
            return strlen($line);
        }));
    if ($gzip) curl_setopt($curl, CURLOPT_ENCODING, 'gzip');
    $body = curl_exec($curl);
    $status = (int)curl_getinfo($curl, CURLINFO_HTTP_CODE);
    $error = curl_error($curl);
    curl_close($curl);
    fragmentAssert(is_string($body) && $status === 200, 'HTTP '.$status.' '.$error.' '.substr((string)$body,0,1800));
    $data = json_decode($body, true);
    fragmentAssert(json_last_error() === JSON_ERROR_NONE && is_array($data), 'Response is not pure valid JSON: '.json_last_error_msg().' '.substr($body,0,1800));
    fragmentEqual(isset($headers['content-type']) ? $headers['content-type'] : '', 'application/json; charset=utf-8', 'Real content type');
    fragmentEqual(isset($headers['cache-control']) ? $headers['cache-control'] : '', 'private, no-store', 'Fresh catalog cache header');
    foreach (array('x-fixture-resize-calls','x-fixture-image-model-loads','x-fixture-catalog-errors') as $name) fragmentEqual(isset($headers[$name]) ? $headers[$name] : null, '0', $name);
    fragmentEqual(isset($headers['x-fixture-memory-limit']) ? $headers['x-fixture-memory-limit'] : null, '64M', 'HTTP worker must use a real 64 MB memory cap');
    if ($gzip) fragmentEqual(isset($headers['content-encoding']) ? $headers['content-encoding'] : null, 'gzip', 'Native Response must apply gzip');
    return array($data, $headers, $body);
}
function fragmentBootstrap($payload, $headers) {
    fragmentEqual(isset($headers['x-fixture-native-twig-views']) ? $headers['x-fixture-native-twig-views'] : null, '1', 'Fragment must render through the genuine native Twig adapter');
    fragmentAssert(isset($payload['html']) && is_string($payload['html']), 'Missing HTML fragment');
    fragmentEqual(count($payload['assets']['styles']), 1, 'One shared stylesheet');
    fragmentEqual(count($payload['assets']['scripts']), 2, 'Core + editor scripts');
    $document = new DOMDocument();
    $previous = libxml_use_internal_errors(true);
    try { fragmentAssert($document->loadHTML('<?xml encoding="utf-8" ?>'.$payload['html'], LIBXML_NONET), 'Native Twig HTML cannot be parsed'); }
    finally { libxml_clear_errors(); libxml_use_internal_errors($previous); }
    $root = $document->getElementById('felice-hpl');
    $bootstrap = $document->getElementById('felice-hpl-bootstrap');
    fragmentAssert($root && $root->nodeName === 'div' && $root->getAttribute('data-embedded') === '1', 'Category mount cannot find its embedded editor');
    fragmentEqual($root->getElementsByTagName('script')->length, 0, 'Editor root must not contain executable scripts');
    fragmentAssert($bootstrap && $bootstrap->getAttribute('type') === 'application/json', 'Category mount cannot find its JSON bootstrap');
    $data = json_decode($bootstrap->textContent, true);
    fragmentAssert(json_last_error() === JSON_ERROR_NONE && is_array($data), 'Inner bootstrap is not valid JSON: '.json_last_error_msg());
    fragmentAssert(isset($data['catalog']['products']) && is_array($data['catalog']['products']), 'Bootstrap has no native catalog');
    fragmentEqual(count($data['catalog']['products']), 4, 'Image fallback must retain actual products, including order-only and missing-image products');
    fragmentAssert(strpos($payload['html'], '{{') === false && strpos($payload['html'], '{%') === false, 'Twig tokens survived the native renderer');
    fragmentEqual($root->getAttribute('data-version'), $data['catalog']['version'], 'Rendered editor and catalog versions');
    return $data;
}

$autoload = getenv('HPL_TWIG_AUTOLOAD');
$twigSource = getenv('HPL_TWIG_SRC');
if (!$autoload || !is_file($autoload) || !$twigSource || !is_file($twigSource.'/Environment.php')) {
    fwrite(STDERR, "NEEDS RUNTIME: set HPL_TWIG_AUTOLOAD to tests/hpl_twig_runtime_autoload.php and HPL_TWIG_SRC to the pinned OpenCart twig/twig/src; this HTTP integration check was NOT run.\n");
    exit(2);
}
$directory = sys_get_temp_dir().'/hpl_fragment_http_'.bin2hex(random_bytes(6));
$process = null;
$failure = null;
mkdir($directory,0700);
$log = $directory.'/server.log';
try {
    fragmentAssert(function_exists('proc_open') && function_exists('curl_init') && class_exists('DOMDocument'), 'HTTP gate requires proc_open, cURL and DOM');
    $pins = json_decode(file_get_contents(__DIR__.'/fixtures/occlub3/http-sources.json'), true);
    foreach ($pins['files'] as $name=>$pin) {
        $bytes = file_get_contents(__DIR__.'/fixtures/occlub3/'.$name);
        fragmentEqual(sha1('blob '.strlen($bytes)."\0".$bytes), $pin['blob_sha'], 'Pinned native CE source changed: '.$name);
    }
    $site = $directory.'/site';
    mkdir($site.'/storage/cache/template',0700,true);
    // Deliberately non-image bytes. Any attempt to decode them, or any native
    // resize call, is a regression. The adapter only needs existing file paths.
    fragmentWrite($site.'/image/catalog/Декор 1.jpg', 'NO IMAGE DECODING: original one');
    fragmentWrite($site.'/image/cache/catalog/Декор 1-360x240.jpg', 'NO IMAGE DECODING: existing cached thumbnail');
    fragmentWrite($site.'/image/catalog/Исходник (2).jpg', 'NO IMAGE DECODING: original fallback');
    $socket = stream_socket_server('tcp://127.0.0.1:0', $errno, $error);
    fragmentAssert(is_resource($socket), 'Cannot reserve loopback port: '.$error);
    $address = stream_socket_get_name($socket, false);
    fclose($socket);
    $environment = getenv();
    $environment['HPL_FRAGMENT_FIXTURE_ROOT'] = $site;
    $environment['HPL_TWIG_AUTOLOAD'] = realpath($autoload);
    $environment['HPL_TWIG_SRC'] = realpath($twigSource);
    $command = 'exec '.escapeshellarg(PHP_BINARY).' -d memory_limit=64M -d display_errors=1 -d log_errors=1 -d opcache.enable_cli=0 -S '
        .escapeshellarg($address).' '.escapeshellarg(__DIR__.'/hpl_fragment_http_fixture.php');
    $process = proc_open($command, array(0=>array('pipe','r'),1=>array('file',$log,'a'),2=>array('file',$log,'a')), $pipes, dirname(__DIR__), $environment);
    fragmentAssert(is_resource($process), 'Cannot start native PHP HTTP fixture');
    fclose($pipes[0]);
    $base = 'http://'.$address;
    $ready = false;
    $deadline = microtime(true)+5;
    do {
        $health = curl_init($base.'/health');
        curl_setopt_array($health,array(CURLOPT_RETURNTRANSFER=>true,CURLOPT_CONNECTTIMEOUT_MS=>100,CURLOPT_TIMEOUT_MS=>200,CURLOPT_PROXY=>''));
        $body = curl_exec($health); $status = (int)curl_getinfo($health,CURLINFO_HTTP_CODE); curl_close($health);
        if ($status === 200 && $body === '{"ok":true}') { $ready = true; break; }
        if (!proc_get_status($process)['running']) break;
        usleep(50000);
    } while (microtime(true)<$deadline);
    fragmentAssert($ready,'HTTP fixture did not become ready in five seconds');
    $fragmentUrl = $base.'/index.php?route=extension/module/felice_countertop/fragment&category_id=87';
    list($payload,$headers) = fragmentRequest($fragmentUrl);
    $bootstrap = fragmentBootstrap($payload,$headers);
    fragmentEqual($bootstrap['catalog_url'], $base.'/index.php?route=extension/module/felice_countertop/catalog', 'Bootstrap must supply the actual catalog route');
    list($catalog,$catalogHeaders) = fragmentRequest($bootstrap['catalog_url']);
    fragmentEqual($catalogHeaders['x-fixture-native-twig-views'], '0', 'Catalog must not render a page');
    fragmentEqual($catalog, $bootstrap['catalog'], 'Fragment and live catalog response disagree');
    $products = array();
    foreach ($catalog['products'] as $product) $products[$product['id']] = $product;
    fragmentEqual($products[501]['image'], $base.'/image/cache/catalog/'.rawurlencode('Декор 1-360x240.jpg'), 'Ready cache should be reused without GD');
    fragmentEqual($products[502]['image'], $base.'/image/catalog/'.rawurlencode('Исходник (2).jpg'), 'Uncached image should use its existing original URL');
    fragmentEqual($products[502]['quantity'], 0, 'Order-only material must keep zero physical stock');
    fragmentEqual($products[502]['orderable'], true, 'Order status must survive the actual JSON response');
    fragmentEqual($products[503]['image'], '', 'Missing image should not be resized or fabricated');
    fragmentEqual($products[504]['image'], '', 'Unsafe image path must not escape the image directory');
    fragmentAssert(strpos($products[501]['name'], '"Тест" & светлый') !== false, 'JSON/Twig layers lost quotes, ampersand or Cyrillic');
    fragmentAssert(!is_file($site.'/resize-called'), 'Image resize trap was reached');
    echo "PASS actual PHP HTTP fragment + native CE Twig + Response::output: valid outer/inner JSON, four real catalog rows, 64M, zero resize/model-load calls, cache/original/missing-image paths\n";
    list($compressed,$compressedHeaders) = fragmentRequest($fragmentUrl.'&gzip=1', true);
    fragmentEqual(fragmentBootstrap($compressed,$compressedHeaders), $bootstrap, 'Native gzip changed the bootstrapped catalog');
    fragmentAssert(!is_file($site.'/resize-called'), 'Compressed response entered native image generation');
    echo "PASS native compressed HTTP response opens the same bootstrap; quote/ampersand/UTF-8 data and explicit order status preserved\n";
} catch (Throwable $e) {
    $failure = $e;
    fwrite(STDERR, 'FAIL public fragment HTTP: '.$e->getMessage()."\n");
    if (is_file($log)) fwrite(STDERR, substr(file_get_contents($log),-16000)."\n");
} finally {
    if (is_resource($process)) {
        proc_terminate($process);
        $deadline = microtime(true)+2;
        while (proc_get_status($process)['running'] && microtime(true)<$deadline) usleep(50000);
        if (proc_get_status($process)['running']) proc_terminate($process,9);
        proc_close($process);
    }
    fragmentRemove($directory);
}
exit($failure ? 1 : 0);
