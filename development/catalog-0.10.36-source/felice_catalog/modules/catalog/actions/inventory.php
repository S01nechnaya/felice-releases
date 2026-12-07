<?php
require_once('plugins/felice_catalog/includes/catalog.php');
if (!felice_catalog::inv_can()) {http_response_code(403);echo 'Нет доступа к инвентаризации.';exit;}
if(empty($_SESSION['felice_catalog_token']))$_SESSION['felice_catalog_token']=bin2hex(random_bytes(32));
$fc_inv_ready=felice_catalog::inv_installed();
$fc_inv_group=isset($_GET['group'])&&is_scalar($_GET['group'])?max(0,(int)$_GET['group']):0;
$fc_inv_id=isset($_GET['id'])&&is_scalar($_GET['id'])?max(0,(int)$_GET['id']):0;
$fc_inv_product_ids=[];
$fc_inv_selection_error='';
$fc_inv_selection_requested=array_key_exists('products',$_GET)||array_key_exists('selection',$_GET);
// Small direct links are useful for a single catalogue row. Larger selections
// are transferred within the same browser tab and resolved through the API.
if(array_key_exists('products',$_GET)){
    try{
        $raw=$_GET['products'];
        if(!is_string($raw)||strlen($raw)>1500||substr(ltrim($raw),0,1)!=='[')throw new InvalidArgumentException();
        $ids=json_decode($raw,true);
        if(!is_array($ids)||$ids!==array_values($ids)||count($ids)<1||count($ids)>50)throw new InvalidArgumentException();
        $seen=[];
        foreach($ids as $id){
            if(!is_int($id)||$id<1||$id>2147483647||isset($seen[$id]))throw new InvalidArgumentException();
            $seen[$id]=true;
        }
        $fc_inv_product_ids=$ids;
    }catch(Throwable $e){
        $fc_inv_selection_error='Не удалось прочитать выбранные товары. Выберите их заново в форме инвентаризации или вернитесь в каталог.';
    }
}
