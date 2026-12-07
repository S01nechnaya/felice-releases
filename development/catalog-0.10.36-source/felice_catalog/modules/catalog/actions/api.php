<?php
$fc_buffer_level = ob_get_level();
ob_start();
require_once('plugins/felice_catalog/includes/catalog.php');
require_once('plugins/felice_catalog/includes/pricelist.php');
$reply = static function($status,$message,$extra=array()) use ($fc_buffer_level){
    while(ob_get_level()>$fc_buffer_level){$noise=ob_get_clean();if(trim($noise)!=='')error_log('Felice Catalog unexpected output: '.substr(strip_tags($noise),0,2000));}
    http_response_code($status);header('Content-Type: application/json; charset=utf-8');header('Cache-Control: no-store');
    echo json_encode(array_merge(array('message'=>$message),$extra),JSON_UNESCAPED_UNICODE);exit;
};
try {
    if (empty($app_user['id'])) $reply(403,'Требуется вход в систему.');
    if (!felice_catalog::installed()) $reply(503,'Felice Catalog ещё не установлен. Откройте настройку модуля.');
    if (!felice_catalog::can_view()) $reply(403,'Нет доступа к Felice Catalog.');
    $op = isset($_REQUEST['op']) ? (string)$_REQUEST['op'] : '';
    $mutations=array('product_location_move','inventory_locations_migrate','inventory_locations_keep_native','inventory_create','inventory_create_remaining','inventory_save','inventory_approve','inventory_reissue','inventory_cancel','inventory_delete','inventory_finish','pricelist_save','pricelist_check','pricelist_error_resolve','pricelist_error_delete','create_group','rename_group','delete_group','move_group','move_products','create_attribute','bind_attribute','unbind_attribute','update_attribute','delete_attribute','save_filter_order','save_option_order','save_product_values','bulk_save_product_values','delete_product','save_columns','save_column_width','save_column_widths','reset_column_widths','save_tree_state','save_user_preferences','set_site_export_group','invoice_add_product','save_recommended_products');
    if(in_array($op,$mutations,true)||($op==='inventory_products'&&($_SERVER['REQUEST_METHOD']??'')==='POST')){
        if(($_SERVER['REQUEST_METHOD']??'')!=='POST')$reply(405,'Требуется POST.');
        $token=isset($_POST['token'])?$_POST['token']:'';
        if(!is_string($token)||empty($_SESSION['felice_catalog_token'])||!hash_equals($_SESSION['felice_catalog_token'],$token))$reply(403,'Окно устарело. Обновите страницу каталога.');
    }

    if($op==='pricelist_diagnostics')$reply(200,'',array('pdf_diagnostics'=>felice_catalog_pricelist::pdf_diagnostics()));
    if($op==='pricelist_errors')$reply(200,'',array('errors'=>felice_catalog_pricelist::errors(isset($_GET['limit'])?$_GET['limit']:100)));
    if($op==='pricelist_options')$reply(200,'',felice_catalog_pricelist::payload());
    if($op==='pricelist_search')$reply(200,'',array('rows'=>felice_catalog_pricelist::search($_GET['q']??'',null,!empty($_GET['positive_stock_only']))));
    if($op==='pricelist_product_search')$reply(200,'',felice_catalog_pricelist::product_search($_GET['q']??'',$_GET['options']??array()));
    if($op==='pricelist_save')$reply(200,'Настройки прайса сохранены.',array('options'=>felice_catalog_pricelist::save($_POST['options']??'')));
    if($op==='pricelist_check')$reply(200,'',felice_catalog_pricelist::check($_POST['options']??''));
    if($op==='pricelist_error_resolve'){felice_catalog_pricelist::resolve_error(isset($_POST['id'])?$_POST['id']:0,!empty($_POST['resolved']));$reply(200,!empty($_POST['resolved'])?'Ошибка отмечена решённой.':'Ошибка возвращена в новые.');}
    if($op==='pricelist_error_delete'){felice_catalog_pricelist::delete_error(isset($_POST['id'])?$_POST['id']:0);$reply(200,'Запись ошибки удалена.');}

    if($op==='inventory_locations_preview')$reply(200,'Предварительная проверка переноса.',felice_catalog::inv_location_migrate_batch($_GET['after']??0,true));
    if($op==='inventory_locations_migrate')$reply(200,'Пакет переноса обработан.',felice_catalog::inv_location_migrate_batch($_POST['after']??0,false));
    if($op==='inventory_locations_keep_native')$reply(200,'Родное значение сохранено.',felice_catalog::inv_location_keep_native($_POST['product_id']??0,$_POST['expected_current']??''));

    // Large preselected lists are resolved read-only via POST to avoid URL limits.
    if($op==='inventory_products'){
        $method=$_SERVER['REQUEST_METHOD']??'GET';if(!in_array($method,['GET','POST'],true))$reply(405,'Требуется GET или POST.');
        $input=$method==='POST'?$_POST:$_GET;
        $reply(200,'',felice_catalog::inv_products($input['q']??'',$input['page']??1,$input['ids']??null,$input['warehouse']??0));
    }
    if($op==='inventory_options')$reply(200,'',felice_catalog::inv_options());
    if($op==='inventory_reports')$reply(200,'',felice_catalog::inv_reports($_GET['warehouse']??0,$_GET['days']??90,$_GET['months']??2));
    if($op==='inventory_list')$reply(200,'',felice_catalog::inv_list($_GET['page']??1,$_GET['warehouse']??0));
    if($op==='inventory_detail')$reply(200,'',felice_catalog::inv_detail($_GET['id']??0));
    if($op==='inventory_create'){$id=felice_catalog::inv_create($_POST['group']??0,$_POST['warehouse']??0,$_POST['note']??'',$_POST['mode']??'group',$_POST['products']??'[]');$reply(200,'Ведомость создана.',array('id'=>$id));}
    if($op==='inventory_create_remaining'){$result=felice_catalog::inv_create_remaining($_POST['id']??0,$_POST['version']??0);$reply(200,$result['existing']?'Открыта ранее созданная ведомость.':'Создана ведомость по непосчитанным товарам.',$result);}
    if($op==='inventory_save')$reply(200,'Результаты сохранены.',felice_catalog::inv_save($_POST['id']??0,$_POST['version']??0,$_POST['rows']??''));
    if($op==='inventory_approve')$reply(200,'Результаты подтверждены.',felice_catalog::inv_approve($_POST['id']??0,$_POST['version']??0,$_POST['revision']??0));
    if($op==='inventory_reissue')$reply(200,'Строки штатной ревизии восстановлены из сохранённых результатов инвентаризации. Проверьте накладную перед проведением.',felice_catalog::inv_reissue($_POST['id']??0,$_POST['version']??0,$_POST['revision']??0));
    if($op==='inventory_cancel')$reply(200,'Документ отменён.',felice_catalog::inv_cancel($_POST['id']??0,$_POST['version']??0));
    if($op==='inventory_delete')$reply(200,'Ведомость удалена. Блокировка товаров снята.',felice_catalog::inv_delete($_POST['id']??0,$_POST['version']??0));
    if($op==='inventory_preflight')$reply(200,'',felice_catalog::inv_preflight($_GET['id']??0,$_GET['version']??0));
    if($op==='inventory_finish')$reply(200,'Проведение проверено.',felice_catalog::inv_finish($_POST['id']??0,$_POST['version']??0));

    if($op==='tree')$reply(200,'',felice_catalog::tree());
    if($op==='products')$reply(200,'',felice_catalog::products($_GET));
    if($op==='group_attributes')$reply(200,'',felice_catalog::group_attribute_payload(isset($_GET['group'])?$_GET['group']:0));
    if($op==='manage_attributes')$reply(200,'',felice_catalog::characteristics_management_payload(isset($_GET['group'])?$_GET['group']:0));
    if($op==='attribute_delete_diagnostics')$reply(200,'',array('diagnostics'=>felice_catalog::attribute_delete_diagnostics(isset($_GET['id'])?$_GET['id']:0)));
    if($op==='product')$reply(200,'',array('product'=>felice_catalog::product_card(isset($_GET['id'])?$_GET['id']:0)));
    if($op==='product_locations')$reply(200,'',felice_catalog::inv_product_location_payload($_GET['id']??0));
    if($op==='product_location_edit')$reply(200,'',felice_catalog::inv_product_location_edit($_GET['id']??0));
    if($op==='product_location_move'){$result=felice_catalog::inv_product_location_move($_POST['product_id']??0,$_POST['warehouse_id']??0,$_POST['address']??'',$_POST['expected_raw']??null);$reply(200,$result['message'],$result);}
    if($op==='product_workspace')$reply(200,'',array('workspace'=>felice_catalog::product_workspace(isset($_GET['id'])?$_GET['id']:0)));
    if($op==='bulk_edit_payload'){$ids=json_decode(isset($_GET['ids'])?$_GET['ids']:'[]',true);if(!is_array($ids))throw new InvalidArgumentException('Некорректный список товаров.');$reply(200,'',array('bulk'=>felice_catalog::bulk_edit_payload($ids)));}
    if($op==='product_report')$reply(200,'',array('report'=>felice_catalog::product_report(isset($_GET['id'])?$_GET['id']:0,isset($_GET['report'])?$_GET['report']:'',$_GET)));
    if($op==='group_diagnostics')$reply(200,'',array('diagnostics'=>felice_catalog::group_diagnostics(isset($_GET['id'])?$_GET['id']:0)));
    if($op==='delete_diagnostics')$reply(200,'',array('diagnostics'=>felice_catalog::product_delete_diagnostics(isset($_GET['id'])?$_GET['id']:0)));
    if($op==='replacement_search')$reply(200,'',array('rows'=>felice_catalog::replacement_search(isset($_GET['q'])?$_GET['q']:'',isset($_GET['exclude'])?$_GET['exclude']:0)));
    if($op==='invoice_search')$reply(200,'',felice_catalog::invoice_search(isset($_GET['q'])?$_GET['q']:''));
    if($op==='invoice_revision_prepare')$reply(200,'',felice_catalog::invoice_revision_prepare(isset($_GET['product_id'])?$_GET['product_id']:0));
    if($op==='invoice_revision_documents')$reply(200,'',felice_catalog::invoice_revision_documents(isset($_GET['warehouse_id'])?$_GET['warehouse_id']:0,isset($_GET['action'])?$_GET['action']:''));
    if($op==='recommended_search')$reply(200,'',array('rows'=>felice_catalog::recommended_search(isset($_GET['product_id'])?$_GET['product_id']:0,isset($_GET['q'])?$_GET['q']:'')));

    if($op==='create_group'){ $id=felice_catalog::create_group(isset($_POST['name'])?$_POST['name']:'',isset($_POST['parent_id'])?$_POST['parent_id']:0);$reply(200,'Папка создана.',array('id'=>$id)); }
    if($op==='rename_group'){felice_catalog::rename_group(isset($_POST['id'])?$_POST['id']:0,isset($_POST['name'])?$_POST['name']:'');$reply(200,'Папка переименована.');}
    if($op==='delete_group'){felice_catalog::delete_group(isset($_POST['id'])?$_POST['id']:0);$reply(200,'Папка удалена.');}
    if($op==='move_group'){felice_catalog::move_group(isset($_POST['id'])?$_POST['id']:0,isset($_POST['target_id'])?$_POST['target_id']:0,isset($_POST['mode'])?$_POST['mode']:'inside');$reply(200,'Папка перемещена.');}
    if($op==='move_products'){$ids=json_decode(isset($_POST['ids'])?$_POST['ids']:'[]',true);if(!is_array($ids))throw new InvalidArgumentException('Некорректный список товаров.');felice_catalog::move_products($ids,isset($_POST['group_id'])?$_POST['group_id']:0);$reply(200,'Товары перемещены.');}
    if($op==='create_attribute'){$id=felice_catalog::create_attribute($_POST,isset($_POST['group_id'])?$_POST['group_id']:0);$reply(200,'Штатное поле-характеристика создано.',array('id'=>$id));}
    if($op==='bind_attribute'){felice_catalog::bind_attribute(isset($_POST['group_id'])?$_POST['group_id']:0,isset($_POST['attribute_id'])?$_POST['attribute_id']:0,!empty($_POST['required']),!empty($_POST['inherit']),isset($_POST['filterable'])?!empty($_POST['filterable']):true);$reply(200,'Штатная характеристика назначена папке.');}
    if($op==='unbind_attribute'){felice_catalog::unbind_attribute(isset($_POST['group_id'])?$_POST['group_id']:0,isset($_POST['attribute_id'])?$_POST['attribute_id']:0);$reply(200,'Характеристика отвязана от папки.');}
    if($op==='update_attribute'){$payload=felice_catalog::update_attribute_definition($_POST);$reply(200,'Характеристика сохранена.',$payload);}
    if($op==='delete_attribute'){$result=felice_catalog::delete_attribute_definition(isset($_POST['attribute_id'])?$_POST['attribute_id']:0,isset($_POST['confirmation'])?$_POST['confirmation']:'');$reply(200,'Характеристика удалена.',$result);}
    if($op==='save_filter_order'){$ids=json_decode(isset($_POST['order'])?$_POST['order']:'[]',true);if(!is_array($ids))throw new InvalidArgumentException('Некорректный порядок фильтров.');$saved=felice_catalog::save_filter_order(isset($_POST['group_id'])?$_POST['group_id']:0,$ids);$reply(200,'Порядок фильтров сохранён.',array('order'=>$saved));}
    if($op==='save_option_order'){$ids=json_decode(isset($_POST['order'])?$_POST['order']:'[]',true);if(!is_array($ids))throw new InvalidArgumentException('Некорректный порядок значений.');$saved=felice_catalog::save_option_order(isset($_POST['attribute_id'])?$_POST['attribute_id']:0,$ids);$reply(200,'Порядок значений сохранён.',array('order'=>$saved));}
    if($op==='save_product_values'){$values=json_decode(isset($_POST['values'])?$_POST['values']:'{}',true);felice_catalog::save_product_values(isset($_POST['product_id'])?$_POST['product_id']:0,$values);$reply(200,'Характеристики товара сохранены.');}
    if($op==='bulk_save_product_values'){$ids=json_decode(isset($_POST['ids'])?$_POST['ids']:'[]',true);$values=json_decode(isset($_POST['values'])?$_POST['values']:'{}',true);$result=felice_catalog::bulk_save_product_values($ids,$values);$reply(200,'Массовые изменения сохранены.',$result);}
    if($op==='delete_product'){$result=felice_catalog::delete_product_action(isset($_POST['id'])?$_POST['id']:0,isset($_POST['mode'])?$_POST['mode']:'',isset($_POST['replacement_id'])?$_POST['replacement_id']:0,isset($_POST['confirmation'])?$_POST['confirmation']:'');$reply(200,'Операция выполнена.',$result);}
    if($op==='save_columns'){$columns=json_decode(isset($_POST['columns'])?$_POST['columns']:'[]',true);$saved=felice_catalog::save_user_columns($columns);$reply(200,'Настройка колонок сохранена.',array('columns'=>$saved));}
    if($op==='save_column_width'){$widths=felice_catalog::save_user_column_width(isset($_POST['key'])?$_POST['key']:'',isset($_POST['width'])?$_POST['width']:0);$reply(200,'Ширина колонки сохранена.',array('widths'=>$widths));}
    if($op==='save_column_widths'){$values=json_decode(isset($_POST['widths'])?$_POST['widths']:'{}',true);$widths=felice_catalog::save_user_column_widths($values);$reply(200,'Ширина колонок подобрана по ширине страницы.',array('widths'=>$widths));}
    if($op==='reset_column_widths'){$widths=felice_catalog::reset_user_column_widths();$reply(200,'Ширина колонок сброшена.',array('widths'=>$widths));}
    if($op==='save_tree_state'){$collapsed=json_decode(isset($_POST['collapsed'])?$_POST['collapsed']:'[]',true);$saved=felice_catalog::save_tree_state($collapsed);$reply(200,'',array('collapsed'=>$saved));}
    if($op==='save_user_preferences'){$prefs=json_decode(isset($_POST['preferences'])?$_POST['preferences']:'{}',true);$saved=felice_catalog::save_user_preferences($prefs);$reply(200,'Личные настройки сохранены.',array('preferences'=>$saved));}
    if($op==='set_site_export_group'){$state=felice_catalog::set_group_site_export(isset($_POST['id'])?$_POST['id']:0,!empty($_POST['excluded']));$reply(200,!empty($state['excluded'])?'Ветка исключена из выгрузки на сайт.':'Ветка снова выгружается на сайт.',array('site_export'=>$state));}
    if($op==='invoice_add_product'){$result=felice_catalog::invoice_add_product(isset($_POST['document_id'])?$_POST['document_id']:0,isset($_POST['product_id'])?$_POST['product_id']:0,isset($_POST['action'])?$_POST['action']:'',isset($_POST['warehouse_id'])?$_POST['warehouse_id']:0,isset($_POST['quantity'])?$_POST['quantity']:0);$reply(200,$result['message'],$result);}
    if($op==='save_recommended_products'){$raw=isset($_POST['items'])?$_POST['items']:(isset($_POST['ids'])?$_POST['ids']:'[]');if(!is_string($raw)||strlen($raw)>50000)throw new InvalidArgumentException('Некорректный список рекомендуемых товаров.');$items=json_decode($raw,true);if(!is_array($items))throw new InvalidArgumentException('Некорректный список рекомендуемых товаров.');$recommended=felice_catalog::save_recommended_products(isset($_POST['product_id'])?$_POST['product_id']:0,$items);$reply(200,'Рекомендуемые товары сохранены.',array('recommended'=>$recommended));}
    $reply(400,'Неизвестная операция.');
} catch (InvalidArgumentException $e) { $reply(400,$e->getMessage()); }
  catch (RuntimeException $e) { $reply(409,$e->getMessage()); }
  catch (Throwable $e) { error_log('Felice Catalog API: '.$e->getMessage()); $reply(500,'Ошибка Felice Catalog. Подробности записаны в журнал PHP.'); }
