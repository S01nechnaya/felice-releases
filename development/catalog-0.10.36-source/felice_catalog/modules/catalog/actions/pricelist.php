<?php
/** Authenticated PDF endpoint; invoked through the normal CRM router. */
ob_start();
require_once('plugins/felice_catalog/includes/catalog.php');
require_once('plugins/felice_catalog/includes/pricelist.php');

$fcPriceStage='bootstrap';
$fcPriceHandled=false;
$fcPriceEmergencyMemory=str_repeat('x',262144);
$fcPriceContext=array(
    'catalog_version'=>felice_catalog::VERSION,
    'php_version'=>PHP_VERSION,
    'php_sapi'=>PHP_SAPI,
    'request_method'=>(string)($_SERVER['REQUEST_METHOD']??''),
    'user_id'=>(int)($app_user['id']??0),
    'memory_limit'=>(string)ini_get('memory_limit'),
    'image_strategy'=>'local-file',
    'imagick_php'=>class_exists('Imagick'),
    'proc_open'=>function_exists('proc_open'),
);

register_shutdown_function(static function() use (&$fcPriceStage,&$fcPriceHandled,&$fcPriceEmergencyMemory,&$fcPriceContext){
    $fcPriceEmergencyMemory=null;
    if($fcPriceHandled)return;
    $error=error_get_last();
    if(!$error || !in_array((int)($error['type']??0),array(E_ERROR,E_PARSE,E_CORE_ERROR,E_COMPILE_ERROR,E_USER_ERROR,E_RECOVERABLE_ERROR),true))return;
    $rid='';
    try{$rid=felice_catalog_pricelist::log_fatal($error,$fcPriceStage,$fcPriceContext);}catch(Throwable $ignored){}
    if(headers_sent())return;
    while(ob_get_level()>0)@ob_end_clean();
    http_response_code(500);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    $message='Критическая ошибка формирования PDF.';
    if($rid!=='')$message.=' Код диагностики: '.$rid.'. Подробности сохранены во вкладке «Ошибки».';
    echo json_encode(array('message'=>$message),JSON_UNESCAPED_UNICODE);
});

try {
    $fcPriceStage='access';
    if (empty($app_user['id'])) throw new RuntimeException('Требуется вход в систему.');
    if (!felice_catalog::installed()) throw new RuntimeException('Felice Catalog требует установки или проверки структуры.');
    felice_catalog_pricelist::assert_access();

    $fcPriceStage='request';
    if (($_SERVER['REQUEST_METHOD']??'') !== 'POST') throw new InvalidArgumentException('Для выгрузки требуется POST.');
    $token = $_POST['token']??'';
    if (!is_string($token) || empty($_SESSION['felice_catalog_token']) || !hash_equals($_SESSION['felice_catalog_token'],$token)) throw new RuntimeException('Окно устарело. Обновите страницу каталога.');

    $fcPriceStage='validate_options';
    $checked = felice_catalog_pricelist::check($_POST['options']??'');
    $options = $checked['options'];
    $fcPriceContext['total_expected']=(int)($checked['total']??0);
    $fcPriceContext['orientation']=(string)($checked['orientation']??'');
    $fcPriceContext['groups_count']=count((array)($options['groups']??array()));
    $fcPriceContext['all_categories']=!empty($options['all_categories']);
    $fcPriceContext['manufacturer_selected']=(string)($options['manufacturer']??'')!=='';
    $fcPriceContext['columns']=array_values(array_map(static function($c){return (string)($c['key']??'');},(array)($options['columns']??array())));

    // Do not keep the user's CRM session locked while images and PDF are being prepared.
    if (session_status() === PHP_SESSION_ACTIVE) session_write_close();
    if (function_exists('set_time_limit')) @set_time_limit(180);

    $fcPriceStage='library';
    felice_catalog_pricelist::load_dompdf(true);

    $fcPriceStage='collect';
    $data = felice_catalog_pricelist::collect($options);
    $fcPriceContext['rows_collected']=(int)($data['total']??0);
    $fcPriceContext['missing_images']=(int)($data['missing_images']??0);

    $warningCode='';

    $fcPriceStage='render_pdf';
    $bytes = felice_catalog_pricelist::pdf($options,$data);

    $fcPriceStage='verify_pdf';
    if (!is_string($bytes) || substr($bytes,0,5)!=='%PDF-') throw new RuntimeException('Библиотека не вернула корректный PDF.');

    if(!empty($data['missing_images'])){
        $warningCode=felice_catalog_pricelist::log_image_warning($data,$fcPriceContext);
        $fcPriceContext['image_warning_code']=$warningCode;
    }

    $fcPriceStage='output';
    $fcPriceHandled=true;
    while(ob_get_level()>0)ob_end_clean();
    header('Content-Type: application/pdf');
    header('Content-Disposition: attachment; filename="Felice_Price_'.date('Y-m-d_H-i').'.pdf"');
    header('Cache-Control: private, no-store, max-age=0');
    header('X-Content-Type-Options: nosniff');
    header('X-Felice-Rows: '.(int)$data['total']);
    header('X-Felice-Image-Warnings: '.(int)$data['missing_images']);
    if($warningCode!=='') header('X-Felice-Image-Warning-Code: '.$warningCode);
    header('Content-Length: '.strlen($bytes));
    echo $bytes;
    exit;
} catch (InvalidArgumentException $e) {
    $fcPriceHandled=true;$status=400;$message=$e->getMessage();
} catch (RuntimeException $e) {
    $fcPriceHandled=true;$status=409;$message=$e->getMessage();
    if(in_array($fcPriceStage,array('library','collect','render_pdf','verify_pdf'),true)){
        $rid=felice_catalog_pricelist::log_exception($e,$fcPriceStage,$fcPriceContext);
        $message.=' Код диагностики: '.$rid.'. Подробности сохранены во вкладке «Ошибки».';
    }
} catch (Throwable $e) {
    $fcPriceHandled=true;$status=500;
    $rid=felice_catalog_pricelist::log_exception($e,$fcPriceStage,$fcPriceContext);
    $message='Ошибка формирования PDF. Код диагностики: '.$rid.'. Подробности сохранены во вкладке «Ошибки».';
}
while(ob_get_level()>0)ob_end_clean();
http_response_code($status);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');
echo json_encode(array('message'=>$message),JSON_UNESCAPED_UNICODE);
exit;
