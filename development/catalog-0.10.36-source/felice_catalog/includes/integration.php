<?php
/** Felice Integration API 3.0 server-side helpers. */
class felice_integration_api
{
    public static function cfg(){ return felice_catalog::config(); }
    private static function table_exists($t){ $q=db_query("SHOW TABLES LIKE '".db_input($t)."'"); return (bool)db_fetch_array($q); }
    private static function ensure_tables(){
        db_query("CREATE TABLE IF NOT EXISTS app_felice_integration_order_map (id INT UNSIGNED NOT NULL AUTO_INCREMENT, external_order_id VARCHAR(64) NOT NULL, crm_order_id INT UNSIGNED NOT NULL, payload_hash CHAR(64) NOT NULL DEFAULT '', last_sync_at DATETIME NULL, PRIMARY KEY(id), UNIQUE KEY external_order_id(external_order_id), KEY crm_order_id(crm_order_id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
        db_query("CREATE TABLE IF NOT EXISTS app_felice_integration_order_line_map (id INT UNSIGNED NOT NULL AUTO_INCREMENT, external_order_id VARCHAR(64) NOT NULL, external_line_id VARCHAR(64) NOT NULL, crm_line_id INT UNSIGNED NOT NULL, PRIMARY KEY(id), UNIQUE KEY ext_line(external_order_id,external_line_id), KEY crm_line_id(crm_line_id)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4");
    }
    private static function clean($v){ return trim(preg_replace('/\s+/u',' ',html_entity_decode(strip_tags((string)$v),ENT_QUOTES,'UTF-8'))); }
    private static function num($v){ if(!is_scalar($v)||is_bool($v))return 0.0;$s=str_replace(array(' ',"\xc2\xa0",','),array('','','.'),trim((string)$v));return preg_match('/^-?\d+(?:\.\d+)?$/D',$s)?(float)$s:0.0; }
    /**
     * Read a numeric CRM field without assuming that it is physically stored in
     * app_entity_27. Rukovoditel fields such as fieldtype_php_code and
     * fieldtype_mysql_query are calculated at runtime. The catalog API must use
     * the calculated value, otherwise dynamic price/stock fields become zero.
     */
    private static function numeric_field($entity,$fid,$row,$empty_zero=false){
        $entity=(int)$entity;$fid=(int)$fid;if($fid<1)return null;$key='field_'.$fid;
        $fields=felice_catalog::fields($entity);$f=$fields[$fid]??null;$type=is_array($f)?(string)($f['type']??''):'';
        $dynamic=in_array($type,array('fieldtype_php_code','fieldtype_mysql_query'),true);

        // Stored/formula values already present in the SELECT are the cheapest and
        // most reliable source. Runtime fields must be rendered by the native CRM
        // engine even when their physical field_* column is empty.
        if(!$dynamic && array_key_exists($key,$row)){
            $n=felice_catalog::number($row[$key]);
            if($n!==null)return $n;
        }

        if(is_array($f) && class_exists('fields_types') && is_callable(array('fields_types','output'))){
            try{
                $value=array_key_exists($key,$row)?$row[$key]:'';
                if(class_exists('items') && is_callable(array('items','prepare_field_value_by_type'))){
                    $value=items::prepare_field_value_by_type($f,$row);
                }
                $text=fields_types::output(array(
                    'class'=>$type,'value'=>$value,'field'=>$f,'item'=>$row,
                    'is_print'=>true,'is_export'=>true,'path'=>$entity.'-'.(int)($row['id']??0)
                ));
                $plain=trim(html_entity_decode(strip_tags((string)$text),ENT_QUOTES,'UTF-8'));
                if($plain==='' && $empty_zero)return 0.0;
                $n=felice_catalog::number($plain);if($n!==null)return $n;
                $plain=str_replace(array("\xc2\xa0","\xe2\x80\xaf","\xe2\x88\x92"),array(' ',' ','-'),$plain);
                if(preg_match('/[-+]?(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?/u',$plain,$m)){
                    $v=str_replace(array(' ',','),array('','.'),$m[0]);
                    if(preg_match('/^-?\d+(?:\.\d+)?$/D',$v))return (float)$v;
                }
            }catch(Throwable $e){
                error_log('Felice Integration runtime field '.$entity.'/'.$fid.': '.$e->getMessage());
            }
        }

        // Fallback for ordinary fields and for installations where a field type
        // class is unavailable in the public endpoint context.
        $text=self::field_value($entity,$fid,$row);
        if(trim((string)$text)==='' && $empty_zero)return 0.0;
        $n=felice_catalog::number($text);if($n!==null)return $n;
        $text=trim(html_entity_decode(strip_tags((string)$text),ENT_QUOTES,'UTF-8'));
        $text=str_replace(array("\xc2\xa0","\xe2\x80\xaf","\xe2\x88\x92"),array(' ',' ','-'),$text);
        if(preg_match('/[-+]?(?:\d{1,3}(?: \d{3})+|\d+)(?:[.,]\d+)?/u',$text,$m)){
            $v=str_replace(array(' ',','),array('','.'),$m[0]);
            if(preg_match('/^-?\d+(?:\.\d+)?$/D',$v))return (float)$v;
        }
        return null;
    }

    /**
     * Fast path for the live Felice warehouse schema. The configured fields
     * 718/965/968/969 are dynamic MySQL-query fields. Rendering them one by one
     * for 4k+ products would execute thousands of correlated queries, so the API
     * calculates the exact same expressions in two grouped queries.
     *
     * Returns null when another field layout is configured; catalog_export then
     * falls back to the native runtime field renderer above.
     */
    private static function stock_prefetch($c){
        if((int)($c['stock1_onhand_field']??0)!==718 || (int)($c['stock1_reserved_field']??0)!==968 ||
           (int)($c['stock2_onhand_field']??0)!==965 || (int)($c['stock2_reserved_field']??0)!==969)return null;
        $fields=felice_catalog::fields(27);
        foreach(array(718,965,968,969) as $fid)if(!isset($fields[$fid]) || (string)($fields[$fid]['type']??'')!=='fieldtype_mysql_query')return null;
        $cfgs=array();foreach(array(718,965,968,969) as $fid){$x=json_decode((string)($fields[$fid]['configuration']??''),true);$cfgs[$fid]=is_array($x)?$x:array();}
        if((int)($cfgs[718]['entity_id']??0)!==30 || trim((string)($cfgs[718]['select_query']??''))!=='[960]' ||
           (int)($cfgs[965]['entity_id']??0)!==30 || trim((string)($cfgs[965]['select_query']??''))!=='[964]' ||
           (int)($cfgs[968]['entity_id']??0)!==37 || strpos((string)($cfgs[968]['select_query']??''),'[967]')===false ||
           strpos((string)($cfgs[968]['where_query']??''),"[616] = '1'")===false ||
           (int)($cfgs[969]['entity_id']??0)!==37 || strpos((string)($cfgs[969]['select_query']??''),'[967]')===false ||
           strpos((string)($cfgs[969]['where_query']??''),"[616] = '6'")===false)return null;
        $f30=felice_catalog::fields(30);$form=array();
        foreach(array(960,964) as $fid){if(!isset($f30[$fid]) || (string)($f30[$fid]['type']??'')!=='fieldtype_formula')return null;$x=json_decode((string)($f30[$fid]['configuration']??''),true);$form[$fid]=is_array($x)?(string)($x['formula']??''):'';}
        foreach(array("[267] = 4","[267] = 5","[271] = '1'","[270] = '1'") as $part)if(strpos($form[960],$part)===false)return null;
        foreach(array("[267] = 4","[267] = 5","[271] = '6'","[270] = '6'") as $part)if(strpos($form[964],$part)===false)return null;
        $out=array();
        try{
            $q=db_query("SELECT CAST(field_264 AS UNSIGNED) AS product_id,
"
                ."SUM(CASE WHEN field_267=4 AND field_271='1' THEN COALESCE(CAST(NULLIF(field_265,'') AS DECIMAL(30,6)),0) ELSE 0 END)-"
                ."SUM(CASE WHEN field_267=5 AND field_270='1' THEN COALESCE(CAST(NULLIF(field_265,'') AS DECIMAL(30,6)),0) ELSE 0 END) AS south_onhand,
"
                ."SUM(CASE WHEN field_267=4 AND field_271='6' THEN COALESCE(CAST(NULLIF(field_265,'') AS DECIMAL(30,6)),0) ELSE 0 END)-"
                ."SUM(CASE WHEN field_267=5 AND field_270='6' THEN COALESCE(CAST(NULLIF(field_265,'') AS DECIMAL(30,6)),0) ELSE 0 END) AS rainbow_onhand
"
                ."FROM app_entity_30 WHERE field_264 IS NOT NULL AND field_264<>'' GROUP BY CAST(field_264 AS UNSIGNED)");
            while($r=db_fetch_array($q)){
                $id=(int)$r['product_id'];if($id<1)continue;
                $out[$id]=array('south_onhand'=>(float)$r['south_onhand'],'rainbow_onhand'=>(float)$r['rainbow_onhand'],'south_reserved'=>0.0,'rainbow_reserved'=>0.0);
            }
            $q=db_query("SELECT CAST(field_602 AS UNSIGNED) AS product_id,
"
                ."SUM(CASE WHEN field_616='1' THEN COALESCE(CAST(NULLIF(field_967,'') AS DECIMAL(30,6)),0) ELSE 0 END) AS south_reserved,
"
                ."SUM(CASE WHEN field_616='6' THEN COALESCE(CAST(NULLIF(field_967,'') AS DECIMAL(30,6)),0) ELSE 0 END) AS rainbow_reserved
"
                ."FROM app_entity_37 WHERE field_602 IS NOT NULL AND field_602<>'' GROUP BY CAST(field_602 AS UNSIGNED)");
            while($r=db_fetch_array($q)){
                $id=(int)$r['product_id'];if($id<1)continue;
                if(!isset($out[$id]))$out[$id]=array('south_onhand'=>0.0,'rainbow_onhand'=>0.0,'south_reserved'=>0.0,'rainbow_reserved'=>0.0);
                $out[$id]['south_reserved']=(float)$r['south_reserved'];$out[$id]['rainbow_reserved']=(float)$r['rainbow_reserved'];
            }
            return $out;
        }catch(Throwable $e){
            error_log('Felice Integration stock prefetch: '.$e->getMessage());
            return null;
        }
    }
    private static function field_value($entity,$fid,$row){
        $fid=(int)$fid;if(!$fid)return '';$raw=(string)($row['field_'.$fid]??'');
        $fields=felice_catalog::fields((int)$entity);if(!isset($fields[$fid]))return self::clean($raw);$f=$fields[$fid];
        try{ if(class_exists('fields_types')&&is_callable(array('fields_types','output'))){$v=fields_types::output(array('class'=>$f['type'],'value'=>$raw,'field'=>$f,'item'=>$row,'is_export'=>true,'path'=>(int)$entity.'-'.(int)($row['id']??0)));return self::clean($v);} }catch(Throwable $e){}
        if(in_array((string)$f['type'],array('fieldtype_dropdown','fieldtype_dropdown_multiple','fieldtype_checkboxes','fieldtype_radioboxes','fieldtype_stages'),true)){
            try{$fc=new fields_types_cfg($f['configuration']);$cl=$fc->get('use_global_list')>0?'global_lists':'fields_choices';if(is_callable(array($cl,'render_value')))return self::clean(call_user_func(array($cl,'render_value'),$raw,true));}catch(Throwable $e){}
        }
        if((string)$f['type']==='fieldtype_boolean')return in_array(strtolower($raw),array('1','true'),true)?'Да':(in_array(strtolower($raw),array('0','false'),true)?'Нет':self::clean($raw));
        return self::clean($raw);
    }
    private static function related_product_ids($row,$fid){
        $fid=(int)$fid;if($fid<1)return array();$key='field_'.$fid;$raw=$row[$key]??'';$ids=array();
        if(is_array($raw))$parts=$raw;else{$parts=preg_split('/[^0-9]+/',(string)$raw,-1,PREG_SPLIT_NO_EMPTY);}
        foreach((array)$parts as $v){$id=(int)$v;if($id>0 && $id!==(int)($row['id']??0))$ids[$id]=$id;}
        return array_values($ids);
    }
    private static function image_meta($row,$fid,$index){
        $fid=(int)$fid;$index=(int)$index;if(!$fid||$index<0||!class_exists('attachments')||!is_callable(array('attachments','parse_filename')))return null;
        $files=array_values(array_filter(array_map('trim',explode(',',(string)($row['field_'.$fid]??''))),'strlen'));if(!isset($files[$index]))return null;$name=$files[$index];
        try{$f=attachments::parse_filename($name);}catch(Throwable $e){return null;}$p=(string)($f['file_path']??'');if($p===''||!is_file($p)||empty($f['is_image']))return null;$size=(int)@filesize($p);if($size<1||$size>20971520)return null;$gi=@getimagesize($p);$mime=is_array($gi)?strtolower((string)($gi['mime']??'')):'';if(!in_array($mime,array('image/jpeg','image/png','image/gif','image/webp','image/bmp'),true))return null;
        return array('filename'=>(string)($f['name']??$name),'file_path'=>$p,'mime'=>$mime,'bytes'=>$size,'hash'=>hash_file('sha256',$p));
    }
    private static function api_base(){ return felice_catalog::site_sync_endpoint_url(); }
    private static function image_url($id,$fid,$index,$hash){ return self::api_base().'?action=product_image&id='.(int)$id.'&field='.(int)$fid.'&index='.(int)$index.'&v='.rawurlencode(substr((string)$hash,0,16)); }
    public static function product_image($id,$fid,$index){$id=(int)$id;$fid=(int)$fid;$index=(int)$index;if($id<1||$fid<1)throw new InvalidArgumentException('Некорректное изображение товара.');$r=db_fetch_array(db_query('SELECT * FROM app_entity_27 WHERE id='.$id.' LIMIT 1'));if(!$r)return null;return self::image_meta($r,$fid,$index);}
    public static function catalog_export(){
        $c=self::cfg();$name=(int)$c['name_field'];$article=(int)$c['article_field'];$man=(int)$c['manufacturer_field'];$unitf=(int)($c['unit_field']??246);$recommendedf=(int)($c['recommended_products_field']??0);$price=(int)($c['retail_price_field']??943);$opt=(int)$c['price_field'];$desc=(int)($c['description_field']??249);$catf=(int)$c['legacy_category_field'];$subf=(int)$c['legacy_subcategory_field'];$photo=(int)$c['photo_field'];$extra=(int)($c['extra_photo_field']??952);
        $catE=(int)$c['legacy_category_entity'];$catN=(int)$c['legacy_category_name_field'];$subE=(int)$c['legacy_subcategory_entity'];$subN=(int)$c['legacy_subcategory_name_field'];$ruleF=(int)($c['category_include_subcategories_field']??1038);
        $cats=array();$q=db_query('SELECT * FROM app_entity_'.$catE);while($r=db_fetch_array($q))$cats[(int)$r['id']]=$r;$subs=array();$q=db_query('SELECT * FROM app_entity_'.$subE);while($r=db_fetch_array($q))$subs[(int)$r['id']]=$r;

        // Price 943 and warehouse/reserve fields 718/965/968/969 in the live
        // Felice database are dynamic Rukovoditel fields. SELECT * only returns
        // their stored placeholder columns. Ask the native formula/query engine
        // to append the real calculated values to every product row.
        $dynamic=array($price,$opt,(int)($c['stock1_onhand_field']??0),(int)($c['stock1_reserved_field']??0),(int)($c['stock2_onhand_field']??0),(int)($c['stock2_reserved_field']??0));
        $formula=felice_catalog::formula_select($dynamic);
        $stockPrefetch=self::stock_prefetch($c);$stockMode=is_array($stockPrefetch)?'felice_grouped':'native_runtime';
        $items=array();$excludedItems=array();$excluded=felice_catalog::site_export_ids();$stats=array('items'=>0,'price_known'=>0,'unit_known'=>0,'related_links'=>0,'stock_south_known'=>0,'stock_rainbow_known'=>0,'stock_mode'=>$stockMode);
        $q=db_query('SELECT e.* '.$formula.' FROM app_entity_27 e ORDER BY e.id');while($r=db_fetch_array($q)){
            $id=(int)$r['id'];$catId=(int)($r['field_'.$catf]??0);$subId=(int)($r['field_'.$subf]??0);if(($catId&&isset($excluded['categories'][$catId]))||($subId&&isset($excluded['subcategories'][$subId]))){$excludedItems[]=$id;continue;}
            if(is_array($stockPrefetch)){
                $sv=$stockPrefetch[$id]??array('south_onhand'=>0.0,'rainbow_onhand'=>0.0,'south_reserved'=>0.0,'rainbow_reserved'=>0.0);
                $stock=array('stock1'=>(float)$sv['south_onhand']-(float)$sv['south_reserved'],'stock2'=>(float)$sv['rainbow_onhand']-(float)$sv['rainbow_reserved']);
            }else{
                $on1=self::numeric_field(27,(int)($c['stock1_onhand_field']??0),$r,true);$rs1=self::numeric_field(27,(int)($c['stock1_reserved_field']??0),$r,true);
                $on2=self::numeric_field(27,(int)($c['stock2_onhand_field']??0),$r,true);$rs2=self::numeric_field(27,(int)($c['stock2_reserved_field']??0),$r,true);
                $stock=array('stock1'=>$on1===null?null:$on1-(float)($rs1??0),'stock2'=>$on2===null?null:$on2-(float)($rs2??0));
            }
            $retail=self::numeric_field(27,$price,$r);$wholesale=self::numeric_field(27,$opt,$r);
            // Live field 943 is a PHP-code field based on wholesale field 935.
            // Keep this only as a last-resort compatibility fallback if the public
            // endpoint context cannot instantiate that field type.
            if($retail===null && $price===943 && $opt===935 && $wholesale!==null)$retail=$wholesale*1.5;
            $unit=self::field_value(27,$unitf,$r);$related=self::related_product_ids($r,$recommendedf);
            $stats['items']++;if($retail!==null)$stats['price_known']++;if($unit!=='')$stats['unit_known']++;$stats['related_links']+=count($related);if($stock['stock1']!==null)$stats['stock_south_known']++;if($stock['stock2']!==null)$stats['stock_rainbow_known']++;
            $main='';$extras=array();$m=self::image_meta($r,$photo,0);if($m)$main=self::image_url($id,$photo,0,$m['hash']);for($i=0;$i<20;$i++){ $im=self::image_meta($r,$extra,$i);if(!$im)break;$extras[]=self::image_url($id,$extra,$i,$im['hash']); }
            $rule='';if($catId&&isset($cats[$catId])&&$ruleF)$rule=self::field_value($catE,$ruleF,$cats[$catId]);$ruleYes=in_array(mb_strtolower($rule,'UTF-8'),array('да','yes','1','true'),true);
            $items[]=array('ruk_id'=>$id,'category'=>$catId&&isset($cats[$catId])?self::field_value($catE,$catN,$cats[$catId]):'','subcategory'=>$subId&&isset($subs[$subId])?self::field_value($subE,$subN,$subs[$subId]):'','model'=>self::field_value(27,$article,$r),'manufacturer'=>self::field_value(27,$man,$r),'unit'=>$unit,'related_ruk_ids'=>$related,'qty_south'=>$stock['stock1'],'qty_rainbow'=>$stock['stock2'],'price'=>$retail,'wholesale_price'=>$wholesale,'name'=>self::field_value(27,$name,$r),'description'=>self::field_value(27,$desc,$r),'main_image'=>$main,'extra_images'=>$extras,'status'=>1,'category_rule'=>array('present'=>$catId>0,'ruk_id'=>$catId,'name'=>$catId&&isset($cats[$catId])?self::field_value($catE,$catN,$cats[$catId]):'','value'=>$ruleYes?'1':'0','has_value'=>$catId>0&&$ruleF>0));
        }
        return array('api'=>'felice_integration','api_version'=>3,'catalog_version'=>felice_catalog::VERSION,'items'=>$items,'excluded_ruk_ids'=>$excludedItems,'stats'=>$stats,'generated_at'=>time());
    }
    public static function customers_export(){
        $c=self::cfg();$e=(int)($c['customer_entity']??33);$map=array('name'=>'customer_name_field','firstname'=>'customer_firstname_field','lastname'=>'customer_lastname_field','email'=>'customer_email_field','phone'=>'customer_phone_field','address'=>'customer_address_field','city'=>'customer_city_field','postcode'=>'customer_postcode_field','discount'=>'customer_discount_field');
        $items=array();$q=db_query('SELECT * FROM app_entity_'.$e.' ORDER BY id');while($r=db_fetch_array($q)){ $o=array('crm_id'=>(int)$r['id']);foreach($map as $k=>$cfgk)$o[$k]=self::field_value($e,(int)($c[$cfgk]??0),$r);if($o['firstname']===''&&$o['name']!=='')$o['firstname']=$o['name'];if($o['lastname']==='')$o['lastname']='.';$items[]=$o; }
        return array('api'=>'felice_integration','api_version'=>3,'customers'=>$items,'generated_at'=>time());
    }
    private static function set_field(&$data,$fid,$value){$fid=(int)$fid;if($fid>0)$data['field_'.$fid]=(string)$value;}
    private static function insert_entity($entity,array $data){
        try{ if(class_exists('items')&&is_callable(array('items','insert'))){$id=(int)items::insert((int)$entity,$data);if($id>0)return $id;} }catch(Throwable $e){ error_log('Felice Integration native insert fallback: '.$e->getMessage()); }
        db_perform('app_entity_'.(int)$entity,$data);return (int)db_insert_id();
    }
    public static function order_upsert(array $p){
        self::ensure_tables();$c=self::cfg();$ext=trim((string)($p['order_id']??''));if($ext===''||strlen($ext)>64)throw new InvalidArgumentException('Некорректный номер заказа OpenCart.');$customerId=(int)($p['crm_customer_id']??0);if($customerId<1)throw new InvalidArgumentException('У заказа нет CRM ID контрагента. Сначала синхронизируйте покупателя.');if(empty($c['order_customer_field']))throw new RuntimeException('В Felice Catalog не настроено поле «Контрагент» сущности 36.');
        $exists=db_fetch_array(db_query("SELECT * FROM app_felice_integration_order_map WHERE external_order_id='".db_input($ext)."' LIMIT 1"));$hash=hash('sha256',json_encode($p,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES));if($exists&&hash_equals((string)$exists['payload_hash'],$hash))return array('ok'=>true,'crm_order_id'=>(int)$exists['crm_order_id'],'unchanged'=>true);
        $h=array('date_updated'=>time());self::set_field($h,(int)($c['order_customer_field']??0),$customerId);self::set_field($h,(int)($c['order_number_field']??0),$ext);self::set_field($h,(int)($c['order_total_field']??0),$p['total']??0);self::set_field($h,(int)($c['order_delivery_field']??0),$p['shipping_method']??'');self::set_field($h,(int)($c['order_payment_field']??0),$p['payment_method']??'');self::set_field($h,(int)($c['order_comment_field']??0),$p['comment']??'');self::set_field($h,(int)($c['order_address_field']??0),$p['shipping_address']??'');
        if($exists){$oid=(int)$exists['crm_order_id'];db_perform('app_entity_36',$h,'update','id='.$oid);}else{$sourceDate=trim((string)($p['date_added']??''));$sourceTs=$sourceDate!==''?strtotime($sourceDate):false;$h['date_added']=$sourceTs!==false?(int)$sourceTs:time();$h['created_by']=0;$oid=self::insert_entity(36,$h);if(!$oid)throw new RuntimeException('CRM не создала заказ.');db_perform('app_felice_integration_order_map',array('external_order_id'=>$ext,'crm_order_id'=>$oid,'payload_hash'=>$hash,'last_sync_at'=>date('Y-m-d H:i:s')));}
        $lineMap=array();$q=db_query("SELECT * FROM app_felice_integration_order_line_map WHERE external_order_id='".db_input($ext)."'");while($r=db_fetch_array($q))$lineMap[(string)$r['external_line_id']]=$r;$seen=array();
        $incomingProducts=(array)($p['products']??array());if(!$incomingProducts)throw new InvalidArgumentException('В интернет-заказе нет товарных позиций.');foreach($incomingProducts as $line){$lid=(string)($line['line_id']??'');$pid=(int)($line['crm_product_id']??0);if($lid==='')throw new InvalidArgumentException('У позиции заказа отсутствует line_id.');if($pid<1)throw new RuntimeException('Товар OpenCart #'.(int)($line['product_id']??0).' ещё не связан с номенклатурой CRM. Сначала завершите синхронизацию каталога.');$d=array('date_updated'=>time(),'parent_item_id'=>$oid);self::set_field($d,(int)($c['order_line_product_field']??602),$pid);self::set_field($d,(int)($c['order_line_qty_field']??606),$line['quantity']??1);self::set_field($d,(int)($c['order_line_base_price_field']??607),$line['price']??0);self::set_field($d,(int)($c['order_line_sale_price_field']??622),$line['price']??0);self::set_field($d,(int)($c['order_line_discount_field']??624),0);if(isset($lineMap[$lid])){$lineId=(int)$lineMap[$lid]['crm_line_id'];db_perform('app_entity_37',$d,'update','id='.$lineId);}else{$d['date_added']=time();$d['created_by']=0;$lineId=self::insert_entity(37,$d);if(!$lineId)throw new RuntimeException('CRM не создала позицию заказа.');db_perform('app_felice_integration_order_line_map',array('external_order_id'=>$ext,'external_line_id'=>$lid,'crm_line_id'=>$lineId));}$seen[$lid]=true;}
        foreach($lineMap as $lid=>$r)if(!isset($seen[$lid])){try{items::delete(37,(int)$r['crm_line_id']);}catch(Throwable $e){db_query('DELETE FROM app_entity_37 WHERE id='.(int)$r['crm_line_id']);}db_query("DELETE FROM app_felice_integration_order_line_map WHERE id=".(int)$r['id']);}
        db_perform('app_felice_integration_order_map',array('payload_hash'=>$hash,'last_sync_at'=>date('Y-m-d H:i:s')),'update',"external_order_id='".db_input($ext)."'");return array('ok'=>true,'crm_order_id'=>$oid,'unchanged'=>false);
    }
}
