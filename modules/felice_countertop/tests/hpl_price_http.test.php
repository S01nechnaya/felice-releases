<?php
/** Real multipart upload through PHP, actual controller and PDF parser, no external network. */
error_reporting(E_ALL);
set_error_handler(function($severity, $message, $file, $line) {
    if (error_reporting() & $severity) throw new ErrorException($message, 0, $severity, $file, $line);
    return false;
});
function priceHttpAssert($condition, $message) { if (!$condition) throw new RuntimeException($message); }
function priceHttpEqual($actual, $expected, $message) {
    priceHttpAssert($actual === $expected, $message.' expected '.var_export($expected,true).', got '.var_export($actual,true));
}
function priceHttpRequest($base, $cookie, $action = 'state', $fields = null, $query = array()) {
    $url = $base.'/index.php?'.http_build_query(array_merge(array('action'=>$action,'user_token'=>'price-http-session-token'),$query));
    $curl = curl_init($url);
    curl_setopt_array($curl, array(
        CURLOPT_RETURNTRANSFER=>true, CURLOPT_CONNECTTIMEOUT=>2, CURLOPT_TIMEOUT=>25,
        CURLOPT_FOLLOWLOCATION=>false, CURLOPT_COOKIEFILE=>$cookie, CURLOPT_COOKIEJAR=>$cookie,
        CURLOPT_PROXY=>'', CURLOPT_HTTPHEADER=>array('Accept: application/json')
    ));
    if ($fields !== null) {
        curl_setopt($curl, CURLOPT_POST, true);
        curl_setopt($curl, CURLOPT_POSTFIELDS, $fields);
    }
    $body = curl_exec($curl);
    $status = (int)curl_getinfo($curl, CURLINFO_HTTP_CODE);
    $error = curl_error($curl);
    curl_close($curl);
    priceHttpAssert($body !== false && $status === 200, 'Fixture request failed: HTTP '.$status.' '.$error.' '.substr((string)$body,0,4000));
    $data = json_decode($body, true);
    priceHttpAssert(is_array($data) && !isset($data['fixture_error']), 'Invalid fixture response: '.substr($body,0,4000));
    return $data;
}
function priceHttpUpload($base, $cookie, $file, $name, $query = array()) {
    $response = priceHttpRequest($base,$cookie,'previewPriceList',array('price_file'=>new CURLFile($file,'application/pdf',$name)),$query);
    priceHttpAssert($response['received_upload'] === true, 'PHP must receive a genuine is_uploaded_file multipart upload');
    return $response;
}
function priceHttpRemove($directory) {
    foreach (scandir($directory) as $entry) {
        if ($entry === '.' || $entry === '..') continue;
        $file = $directory.'/'.$entry;
        if (is_dir($file) && !is_link($file)) priceHttpRemove($file); else unlink($file);
    }
    rmdir($directory);
}

$directory = sys_get_temp_dir().'/hpl_price_http_'.bin2hex(random_bytes(8));
$process = null;
$failure = null;
mkdir($directory,0700);
$log = $directory.'/server.log';
try {
    priceHttpAssert(function_exists('proc_open') && function_exists('curl_init'), 'HTTP integration gate needs proc_open and PHP cURL');
    $socket = stream_socket_server('tcp://127.0.0.1:0',$errno,$error);
    priceHttpAssert(is_resource($socket),'Cannot reserve a loopback port: '.$error);
    $address = stream_socket_get_name($socket,false);
    fclose($socket);
    $command = 'exec '.escapeshellarg(PHP_BINARY).' -d '.escapeshellarg('session.save_path='.$directory)
        .' -d '.escapeshellarg('display_errors=0').' -d '.escapeshellarg('log_errors=1')
        .' -d '.escapeshellarg('post_max_size=8M').' -d '.escapeshellarg('upload_max_filesize=8M')
        .' -d '.escapeshellarg('max_execution_time=20').' -S '.escapeshellarg($address).' '.escapeshellarg(__DIR__.'/hpl_price_http_fixture.php');
    $process = proc_open($command,array(0=>array('pipe','r'),1=>array('file',$log,'a'),2=>array('file',$log,'a')),$pipes,dirname(__DIR__));
    priceHttpAssert(is_resource($process),'Cannot start the isolated PHP HTTP server');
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
    priceHttpAssert($ready,'PHP HTTP fixture did not become ready in five seconds');
    $cookie = $directory.'/cookies.txt';
    $initial = priceHttpRequest($base,$cookie);
    priceHttpEqual($initial['writes'],0,'Initial settings were written');
    $original = __DIR__.'/fixtures/prices/felice_processing_2024_04_17.pdf';
    priceHttpAssert(is_file($original),'Original Felice PDF fixture is missing');
    $preview = priceHttpUpload($base,$cookie,$original,'Прайс обработки Феличе.pdf');
    priceHttpAssert($preview['preview']['result']['ok'] === true, 'Original PDF preview failed: '.json_encode($preview['preview']));
    priceHttpEqual(count($preview['preview']['result']['rates']),16,'Original PDF must preview all16 rates');
    priceHttpEqual($preview['settings'],$initial['settings'],'Uploading and previewing changed persisted settings');
    priceHttpEqual($preview['writes'],0,'Preview invoked editSetting');
    priceHttpAssert(is_string($preview['preview']['token']) && strlen($preview['preview']['token']) === 48,'Server-generated confirmation nonce is missing');
    priceHttpAssert(strpos($preview['redirect'],'#felice-hpl-price-import') !== false,'Preview did not return to its admin panel');
    echo "PASS actual multipart original PDF: is_uploaded_file=true,16 recognized rates, review nonce and no settings write\n";

    $applied = priceHttpRequest($base,$cookie,'applyPriceList',array('preview_token'=>$preview['preview']['token']));
    priceHttpEqual($applied['writes'],1,'Confirmed preview must persist exactly once');
    priceHttpEqual($applied['preview'],null,'Successful apply did not consume its nonce');
    priceHttpAssert($applied['success'] !== '' && $applied['error'] === '', 'Apply did not report success');
    $key = 'module_felice_countertop_hpl';
    foreach ($preview['preview']['result']['rates'] as $name=>$value) {
        priceHttpEqual($applied['settings'][$key]['rates'][$name],$value,'Confirmed rate differs: '.$name);
    }
    priceHttpAssert($applied['settings'][$key]['rates']['rough'] !== $initial['settings'][$key]['rates']['rough'],'Test must prove an actual tariff change');
    priceHttpEqual($applied['settings'][$key]['rates']['tiePack'],$initial['settings'][$key]['rates']['tiePack'],'Processing PDF must preserve the separate tie-package price');
    priceHttpEqual($applied['settings'][$key]['overrides'],$initial['settings'][$key]['overrides'],'Import changed catalog overrides');
    priceHttpEqual($applied['settings'][$key]['settings'],$initial['settings'][$key]['settings'],'Import changed cutting geometry');
    foreach ($initial['settings'] as $name=>$value) if ($name !== $key) priceHttpEqual($applied['settings'][$name],$value,'Import changed unrelated key: '.$name);
    priceHttpEqual($applied['settings']['module_felice_countertop_price_import']['operations'],16,'Last import metadata lost operation count');
    echo "PASS nonce-confirmed HTTP apply updates actual tariffs and preserves disabled status, category, overrides and legacy settings\n";

    foreach (array('wrong session token'=>array('user_token'=>'wrong-token'),'read-only user'=>array('readonly'=>'1')) as $name=>$query) {
        $denied = priceHttpUpload($base,$cookie,$original,'prices.pdf',$query);
        priceHttpAssert($denied['error'] !== '','Denied '.$name.' upload needs an error');
        priceHttpEqual($denied['preview'],null,'Denied '.$name.' upload created a usable preview');
        priceHttpEqual($denied['settings'],$applied['settings'],'Denied '.$name.' upload changed settings');
        priceHttpEqual($denied['writes'],1,'Denied '.$name.' upload wrote settings');
    }
    echo "PASS actual uploads with wrong session token or read-only permissions cannot preview or change tariffs\n";

    $fake = $directory.'/invalid.pdf';
    file_put_contents($fake,'This is not a PDF, despite the multipart filename and content type.');
    foreach (array('malformed PDF'=>$fake,'PDF scan'=>__DIR__.'/fixtures/prices/image_only.pdf') as $name=>$file) {
        $bad = priceHttpUpload($base,$cookie,$file,'prices.pdf');
        priceHttpAssert(is_array($bad['preview']) && $bad['preview']['result']['ok'] === false,$name.' must produce a blocked preview');
        priceHttpAssert(count($bad['preview']['result']['errors'])>0,$name.' needs a readable error');
        priceHttpEqual($bad['preview']['result']['rates'],array(),$name.' must not expose applicable partial rates');
        priceHttpEqual($bad['settings'],$applied['settings'],$name.' upload changed settings');
        $denied = priceHttpRequest($base,$cookie,'applyPriceList',array('preview_token'=>$bad['preview']['token']));
        priceHttpAssert($denied['error'] !== '',$name.' nonce must still be rejected by Apply');
        priceHttpEqual($denied['settings'],$applied['settings'],$name.' was applied despite its blocked preview');
        priceHttpEqual($denied['writes'],1,$name.' triggered another settings write');
    }
    echo "PASS malformed PDF and image-only scan remain unappliable even with their real server preview nonce\n";
} catch (Throwable $e) {
    $failure = $e;
    fwrite(STDERR,'FAIL real multipart price import: '.$e->getMessage()."\n");
    if (is_file($log)) fwrite(STDERR,substr(file_get_contents($log),-24000)."\n");
} finally {
    if (is_resource($process)) {
        proc_terminate($process);
        $deadline = microtime(true)+2;
        while (proc_get_status($process)['running'] && microtime(true)<$deadline) usleep(50000);
        if (proc_get_status($process)['running']) proc_terminate($process,9);
        proc_close($process);
    }
    priceHttpRemove($directory);
}
exit($failure ? 1 : 0);
