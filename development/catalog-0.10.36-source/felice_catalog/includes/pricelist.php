<?php
/**
 * Felice Catalog 0.10.26: product-by-product price-list selection + permission-aware PDF.
 * Uses the Dompdf installation shipped with Rukovoditel; no public export endpoint.
 * Native product records, prices, groups and characteristics are never modified.
 */
require_once(__DIR__.'/pdf_runtime.php');

class felice_catalog_pricelist
{
    const USER_KEY = 'felice_catalog_pricelist_v1';
    const MAX_ROWS = 1500;
    const MAX_COLUMNS = 12;
    private static $missing_images = 0;
    private static $image_cache = array();
    private static $missing_image_examples = array();
    private static $image_runtime_warnings = array();
    private static $manufacturers_cache = null;

    public static function can_export()
    {
        global $app_user;
        if (empty($app_user['id']) || !felice_catalog::can_view()) return false;
        if ((int)$app_user['group_id'] === 0) return true;
        $schema = users::get_entities_access_schema(27, (int)$app_user['group_id']);
        return users::has_access('export_selected', $schema);
    }

    public static function assert_access()
    {
        if (!self::can_export()) throw new RuntimeException('Нет права выгрузки номенклатуры. Требуется штатное право «Экспорт выбранных» для сущности 27.');
    }

    public static function can_view_errors()
    {
        global $app_user;
        return !empty($app_user['id']) && (int)($app_user['group_id']??-1)===0 && felice_catalog::table_exists(felice_catalog::TABLE_PRICE_ERRORS);
    }

    private static function diagnostic_code()
    {
        try{return bin2hex(random_bytes(5));}
        catch(Throwable $e){return substr(hash('sha256',uniqid('fc_pdf_',true).microtime(true)),0,10);}
    }

    private static function diagnostic_context($context)
    {
        if(!is_array($context))$context=array('value'=>(string)$context);
        $json=json_encode($context,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_PARTIAL_OUTPUT_ON_ERROR);
        if(!is_string($json))$json='{}';
        return mb_substr($json,0,30000,'UTF-8');
    }

    private static function store_error_row($code,$stage,$type,$message,$file,$line,$trace,$context)
    {
        global $app_user;
        $code=substr((string)$code,0,24);$stage=substr((string)$stage,0,64);$type=substr((string)$type,0,160);
        $message=mb_substr((string)$message,0,12000,'UTF-8');$file=mb_substr((string)$file,0,700,'UTF-8');
        $trace=mb_substr((string)$trace,0,120000,'UTF-8');
        $stored=false;
        try{
            if(felice_catalog::table_exists(felice_catalog::TABLE_PRICE_ERRORS)){
                db_perform(felice_catalog::TABLE_PRICE_ERRORS,array(
                    'diagnostic_code'=>$code,'user_id'=>(int)($app_user['id']??0),'operation'=>'pdf','stage'=>$stage,
                    'error_type'=>$type,'message'=>$message,'file'=>$file,'line'=>(int)$line,'trace'=>$trace,
                    'context'=>self::diagnostic_context($context),'php_version'=>PHP_VERSION,'created_at'=>time(),
                    'resolved'=>0,'resolved_by'=>0,'resolved_at'=>0
                ));
                $stored=true;
            }
        }catch(Throwable $dbError){
            error_log('Felice price diagnostics table '.$code.': '.$dbError->getMessage());
        }
        error_log('Felice price PDF '.$code.' ['.$stage.'] '.$type.': '.$message.($file!==''?' @ '.$file.':'.(int)$line:''));
        return $stored;
    }

    public static function log_exception(Throwable $e,$stage='unknown',$context=array(),$code='')
    {
        if($code==='')$code=self::diagnostic_code();
        self::store_error_row($code,$stage,get_class($e),$e->getMessage(),$e->getFile(),$e->getLine(),$e->getTraceAsString(),$context);
        return $code;
    }

    public static function log_fatal($error,$stage='fatal',$context=array(),$code='')
    {
        if($code==='')$code=self::diagnostic_code();
        $error=is_array($error)?$error:array();
        $type='PHP Fatal #'.(int)($error['type']??0);
        self::store_error_row($code,$stage,$type,(string)($error['message']??'Fatal error'),(string)($error['file']??''),(int)($error['line']??0),'',$context);
        return $code;
    }


    private static function remember_missing_image($label,$reason='')
    {
        $label=trim((string)$label);
        if($label==='')$label='(без имени файла)';
        $entry=$label.($reason!==''?' — '.$reason:'');
        if(count(self::$missing_image_examples)>=12){
            return;
        }
        if(!in_array($entry,self::$missing_image_examples,true)) self::$missing_image_examples[]=$entry;
    }

    private static function remember_image_warning($message)
    {
        $message=trim((string)$message);
        if($message==='' || count(self::$image_runtime_warnings)>=12)return;
        if(!in_array($message,self::$image_runtime_warnings,true)) self::$image_runtime_warnings[]=$message;
    }

    public static function log_image_warning($data,$context=array())
    {
        $count=(int)($data['missing_images']??0);
        if($count<=0)return '';
        $examples=array_slice((array)($data['missing_image_examples']??array()),0,8);
        $runtime=array_slice((array)($data['image_runtime_warnings']??array()),0,8);
        $message='Не удалось включить '.$count.' изображений в PDF.';
        if($examples)$message.=' Примеры: '.implode('; ',$examples).'.';
        if($runtime)$message.=' Диагностика: '.implode('; ',$runtime).'.';
        $code=self::diagnostic_code();
        $ctx=is_array($context)?$context:array();
        $ctx['missing_images']=$count;
        $ctx['missing_image_examples']=$examples;
        $ctx['image_runtime_warnings']=$runtime;
        self::store_error_row($code,'images','Image warning',$message,'',0,'',$ctx);
        return $code;
    }

    public static function errors($limit=100)
    {
        if(!self::can_view_errors())throw new RuntimeException('Журнал ошибок доступен только администратору CRM.');
        $limit=max(1,min(200,(int)$limit));$out=array();
        $q=db_query('SELECT * FROM '.felice_catalog::TABLE_PRICE_ERRORS.' ORDER BY id DESC LIMIT '.$limit);
        while($r=db_fetch_array($q)){
            $out[]=array(
                'id'=>(int)$r['id'],'code'=>(string)$r['diagnostic_code'],'user_id'=>(int)$r['user_id'],
                'operation'=>(string)$r['operation'],'stage'=>(string)$r['stage'],'type'=>(string)$r['error_type'],
                'message'=>(string)$r['message'],'file'=>(string)$r['file'],'line'=>(int)$r['line'],
                'trace'=>(string)$r['trace'],'context'=>(string)$r['context'],'php_version'=>(string)$r['php_version'],
                'created_at'=>(int)$r['created_at'],'created_label'=>(int)$r['created_at']?date('d.m.Y H:i:s',(int)$r['created_at']):'',
                'resolved'=>!empty($r['resolved']),'resolved_by'=>(int)$r['resolved_by'],'resolved_at'=>(int)$r['resolved_at']
            );
        }
        return $out;
    }

    public static function resolve_error($id,$resolved=true)
    {
        global $app_user;if(!self::can_view_errors())throw new RuntimeException('Журнал ошибок доступен только администратору CRM.');
        $id=felice_catalog::id((string)$id);$resolved=!empty($resolved);
        db_perform(felice_catalog::TABLE_PRICE_ERRORS,array('resolved'=>$resolved?1:0,'resolved_by'=>$resolved?(int)$app_user['id']:0,'resolved_at'=>$resolved?time():0),'update','id='.$id);
        return true;
    }

    public static function delete_error($id)
    {
        if(!self::can_view_errors())throw new RuntimeException('Журнал ошибок доступен только администратору CRM.');
        $id=felice_catalog::id((string)$id);db_query('DELETE FROM '.felice_catalog::TABLE_PRICE_ERRORS.' WHERE id='.$id.' LIMIT 1');return true;
    }

    public static function columns()
    {
        $out = felice_catalog::available_columns();
        unset($out['cart']);
        $cfg = felice_catalog::config();
        $unit = (int)$cfg['unit_field'];
        if ($unit && felice_catalog::visible($unit) && felice_catalog::field_exists(27, $unit)) {
            unset($out['f_'.$unit]);
            $out['unit'] = array('key'=>'unit','name'=>'Ед. изм.','kind'=>'text','field_id'=>$unit);
        }
        if (isset($out['stock1'])) $out['stock1']['name'] = 'Свободно: Юг';
        if (isset($out['stock2'])) $out['stock2']['name'] = 'Свободно: Радуга';
        foreach ($out as $key => &$col) {
            $col['weight'] = $key === 'name' ? 40 : ($key === 'unit' ? 8 : ($key === 'photo' ? 14 : 17));
            $col['money'] = $key === 'price' || (!empty($cfg['retail_price_field']) && (int)($col['field_id']??0) === (int)$cfg['retail_price_field']);
        }
        unset($col);
        return $out;
    }

    /** The same native manufacturer choices as the catalogue, including field permissions. */
    public static function manufacturer_options()
    {
        if (self::$manufacturers_cache !== null) return self::$manufacturers_cache;
        $cfg = felice_catalog::config();
        $fid = (int)($cfg['manufacturer_field']??0);
        $out = array('enabled'=>false, 'field_id'=>$fid, 'options'=>array());
        if (!$fid || !felice_catalog::visible($fid) || !felice_catalog::field_exists(27, $fid)) {
            return self::$manufacturers_cache = $out;
        }
        $out['enabled'] = true;
        foreach (felice_catalog::manufacturer_filter_options() as $option) {
            $value = (string)$option['value'];
            if ($value !== '' && mb_strlen($value, 'UTF-8') <= 500) {
                $out['options'][] = array('value'=>$value, 'label'=>(string)$option['label']);
            }
        }
        return self::$manufacturers_cache = $out;
    }

    private static function manufacturer_label($value)
    {
        $meta = self::manufacturer_options();
        if (!$meta['enabled']) throw new InvalidArgumentException('Поле производителя недоступно. Уберите фильтр производителя или проверьте права на поле.');
        foreach ($meta['options'] as $option) {
            if ($option['value'] === $value) return $option['label'];
        }
        throw new InvalidArgumentException('Выбранный производитель недоступен или удалён. Откройте настройку прайса заново.');
    }

    private static function flat_manufacturer($o)
    {
        return ($o['manufacturer']??'') !== '' && ($o['manufacturer_mode']??'all') === 'all';
    }

    private static function manufacturer_sql($o)
    {
        $value = $o['manufacturer']??'';
        if ($value === '') return '';
        // Check again at export time: never silently drop an unavailable filter.
        self::manufacturer_label($value);
        $cfg = felice_catalog::config(); $fid = (int)$cfg['manufacturer_field'];
        $value = db_input($value);
        // Matches the catalogue filter; also supports native multi-value choices.
        return " AND (e.field_{$fid}='".$value."' OR FIND_IN_SET('".$value."',REPLACE(e.field_{$fid},' ',''))>0)";
    }

    public static function defaults()
    {
        $available = self::columns();
        $columns = array();
        foreach (array('photo','article','name','unit','price') as $key) {
            if (isset($available[$key])) $columns[] = array('key'=>$key,'label'=>$available[$key]['name'],'weight'=>$available[$key]['weight']);
        }
        return array(
            'all_categories'=>true, 'groups'=>array(), 'include_children'=>true, 'unassigned'=>false,
            'manufacturer'=>'', 'manufacturer_mode'=>'all', 'positive_stock_only'=>false,
            'columns'=>$columns, 'orientation'=>'auto', 'font_size'=>9, 'image_mm'=>18,
            'title'=>'Прайс-лист', 'subtitle'=>'Мебельная фурнитура и материалы',
            'company'=>'ФЕЛИЧЕ ПРО', 'website'=>'felice.ru',
            'phones'=>'+7 (347) 292-78-80 · +7 (927) 230-37-37',
            'address'=>'г. Уфа, ул. Малая Гражданская, 35А, корпус 3',
            'email'=>'admin@felice.ru', 'hours'=>'Будни, с 10:00 до 17:00',
            'note'=>'Цены в рублях за единицу. Наличие и условия поставки уточняйте у менеджера.',
            'logo'=>'', 'show_date'=>true, 'new_page_category'=>false, 'empty_price'=>'quote',
            'search'=>'', 'manual_products'=>false, 'product_ids'=>array(), 'unique_ids'=>array(), 'unique_label'=>'Уникальное предложение',
            'unique_text'=>'', 'unique_first'=>true,
        );
    }

    private static function text($v, $limit, $label)
    {
        if (!is_scalar($v) || is_bool($v)) throw new InvalidArgumentException('Некорректное значение: '.$label.'.');
        $v = trim((string)$v);
        if (!preg_match('//u', $v)) throw new InvalidArgumentException('Некорректная кодировка: '.$label.'.');
        $v = preg_replace('/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/u', '', $v);
        if (mb_strlen($v, 'UTF-8') > $limit) throw new InvalidArgumentException($label.': максимум '.$limit.' символов.');
        return $v;
    }

    private static function ids($values, $limit)
    {
        if (!is_array($values) || count($values) > $limit) throw new InvalidArgumentException('Некорректный или слишком большой список ID.');
        $out = array();
        foreach ($values as $id) {
            if (!is_scalar($id) || !preg_match('/^[1-9][0-9]{0,10}$/D', (string)$id)) throw new InvalidArgumentException('Некорректный ID.');
            $out[(int)$id] = (int)$id;
        }
        return array_values($out);
    }

    public static function normalize($raw)
    {
        if (is_string($raw)) {
            if (strlen($raw) > 90000) throw new InvalidArgumentException('Слишком большой запрос настроек прайса.');
            $raw = json_decode($raw, true);
        }
        if (!is_array($raw)) throw new InvalidArgumentException('Некорректные настройки прайса.');
        $o = self::defaults();
        foreach (array('title'=>80,'subtitle'=>150,'company'=>60,'website'=>80,'phones'=>130,'address'=>200,'email'=>100,'hours'=>80,'note'=>600,'search'=>150,'unique_label'=>38,'unique_text'=>300) as $key=>$max) {
            if (array_key_exists($key, $raw)) $o[$key] = self::text($raw[$key], $max, $key);
        }
        if ($o['title'] === '' || $o['company'] === '' || $o['unique_label'] === '') throw new InvalidArgumentException('Название прайса, компания и подпись предложения не должны быть пустыми.');
        foreach (array('all_categories','include_children','unassigned','show_date','new_page_category','unique_first','manual_products','positive_stock_only') as $key) {
            if (array_key_exists($key, $raw)) $o[$key] = in_array($raw[$key], array(true,1,'1'), true);
        }
        $o['groups'] = self::ids($raw['groups']??array(), 800);
        $groups = felice_catalog::groups_flat();
        foreach ($o['groups'] as $id) if (!isset($groups[$id])) throw new InvalidArgumentException('Выбранная категория недоступна или удалена. Откройте настройку прайса заново.');
        $o['manufacturer'] = self::text($raw['manufacturer']??'', 500, 'Производитель');
        $mode = $raw['manufacturer_mode']??'all';
        if (!is_string($mode) || !in_array($mode, array('all','categories'), true)) throw new InvalidArgumentException('Некорректный режим фильтра производителя.');
        $o['manufacturer_mode'] = $mode;
        if ($o['manufacturer'] !== '') self::manufacturer_label($o['manufacturer']);
        // With a manufacturer, 'categories' means explicitly chosen folders,
        // even when the previous template had the 'all_categories' checkbox set.
        $needsGroups = $o['manufacturer'] !== '' ? $mode === 'categories' : !$o['all_categories'];
        if ($needsGroups && !$o['groups'] && !$o['unassigned']) throw new InvalidArgumentException('Выберите хотя бы одну категорию или «Без категории».');
        $o['product_ids'] = self::ids($raw['product_ids']??array(), self::MAX_ROWS);
        if ($o['manual_products'] && !$o['product_ids']) throw new InvalidArgumentException('В режиме потоварного подбора выберите хотя бы один товар.');
        $o['unique_ids'] = self::ids($raw['unique_ids']??array(), 200);
        $o['orientation'] = in_array($raw['orientation']??'auto', array('auto','portrait','landscape'), true) ? ($raw['orientation']??'auto') : 'auto';
        $o['font_size'] = max(8, min(12, (int)($raw['font_size']??9)));
        $o['image_mm'] = max(12, min(30, (int)($raw['image_mm']??18)));
        $o['empty_price'] = ($raw['empty_price']??'quote') === 'blank' ? 'blank' : 'quote';
        $available = self::columns();
        $cols = $raw['columns']??$o['columns'];
        if (!is_array($cols) || !$cols || count($cols) > self::MAX_COLUMNS) throw new InvalidArgumentException('Выберите от 1 до '.self::MAX_COLUMNS.' колонок.');
        $o['columns'] = array(); $seen = array();
        foreach ($cols as $col) {
            if (!is_array($col) || !is_string($col['key']??null) || !isset($available[$col['key']])) throw new InvalidArgumentException('Колонка недоступна. Проверьте права на поля и откройте настройку прайса заново.');
            $key = $col['key'];
            if (isset($seen[$key])) throw new InvalidArgumentException('Колонки не должны повторяться.');
            $seen[$key] = true;
            $label = self::text($col['label']??$available[$key]['name'], 60, 'Заголовок колонки');
            $weight = felice_catalog::number($col['weight']??$available[$key]['weight']);
            if ($weight === null || $weight < 5 || $weight > 100) throw new InvalidArgumentException('Относительная ширина колонки: от 5 до 100.');
            $o['columns'][] = array('key'=>$key,'label'=>$label!==''?$label:$available[$key]['name'],'weight'=>$weight);
        }
        if (!isset($seen['name'])) throw new InvalidArgumentException('Для прайса нужна доступная колонка «Наименование».');
        $pageWidth = self::orientation($o)==='landscape' ? 273 : 186;
        $sumWeight = array_sum(array_column($o['columns'],'weight'));
        foreach ($o['columns'] as $col) {
            $minimum = $col['key']==='name' ? 42 : ($col['key']==='unit' ? 9 : 13);
            if ($pageWidth*$col['weight']/$sumWeight < $minimum) throw new InvalidArgumentException('Колонка «'.$col['label'].'» слишком узкая для PDF. Увеличьте её ширину, уберите лишние колонки или выберите альбомный A4.');
        }
        if (isset($raw['logo'])) $o['logo'] = self::validate_logo($raw['logo']);
        return $o;
    }

    private static function validate_logo($value)
    {
        if ($value === '') return '';
        if (!is_string($value) || strlen($value)>42000 || !preg_match('~^data:image/(png|jpeg);base64,([a-zA-Z0-9+/=]+)$~D', $value, $m)) throw new InvalidArgumentException('Логотип: используйте загрузку PNG/JPG, не ссылку или SVG.');
        $data = base64_decode($m[2], true);
        $info = $data === false ? false : @getimagesizefromstring($data);
        if (!$info || !in_array((int)$info[2],array(IMAGETYPE_PNG,IMAGETYPE_JPEG),true) || $info[0]>1200 || $info[1]>600 || $info[0]*$info[1]>600000) throw new InvalidArgumentException('Не удалось проверить изображение логотипа.');
        if (($info['mime']??'') !== 'image/'.$m[1]) throw new InvalidArgumentException('Формат логотипа не соответствует данным.');
        return $value;
    }

    private static function positive_stock_fields()
    {
        $cfg=felice_catalog::config(); $out=array();
        foreach(array(1,2) as $n){
            $display=(int)($cfg['stock_field_'.$n]??0);
            $on=(int)($cfg['stock'.$n.'_onhand_field']??0);
            $res=(int)($cfg['stock'.$n.'_reserved_field']??0);
            if($display && !felice_catalog::visible($display))continue;
            if(!$on || !felice_catalog::visible($on) || ($res && !felice_catalog::visible($res)))continue;
            $out[$on]=$on;if($res)$out[$res]=$res;
        }
        return array_values($out);
    }

    private static function positive_stock_row($row)
    {
        $stock=felice_catalog::stock_values($row);
        return ((isset($stock['stock1']) && $stock['stock1']!==null && (float)$stock['stock1']>0) ||
            (isset($stock['stock2']) && $stock['stock2']!==null && (float)$stock['stock2']>0));
    }

    private static function matching_ids($o,$limit=0)
    {
        $limit=max(0,(int)$limit);$where=self::where_sql($o);
        $cfg=felice_catalog::config();$name=(int)$cfg['name_field'];
        if(empty($o['positive_stock_only'])){
            $sql='SELECT e.id FROM app_entity_27 e'.$where.' ORDER BY e.field_'.$name.',e.id'.($limit?' LIMIT '.$limit:'');
            $q=db_query($sql);$ids=array();while($r=db_fetch_array($q))$ids[]=(int)$r['id'];return $ids;
        }
        $stockFields=self::positive_stock_fields();
        if(!$stockFields)throw new RuntimeException('Фильтр положительного остатка недоступен: нет доступа к полям остатков Юг/Радуга.');
        $formula=felice_catalog::formula_select($stockFields);
        $q=db_query('SELECT e.id FROM app_entity_27 e'.$where.' ORDER BY e.field_'.$name.',e.id');
        $ids=array();$batch=array();
        $flush=static function($batch) use (&$ids,$formula,$limit){
            if(!$batch)return false;
            $qr=db_query('SELECT e.* '.$formula.' FROM app_entity_27 e WHERE e.id IN ('.implode(',',$batch).')'.felice_catalog::access_sql().' ORDER BY FIELD(e.id,'.implode(',',$batch).')');
            while($row=db_fetch_array($qr)){
                if(self::positive_stock_row($row))$ids[]=(int)$row['id'];
                if($limit && count($ids)>=$limit)return true;
            }
            return false;
        };
        while($r=db_fetch_array($q)){
            $batch[]=(int)$r['id'];
            if(count($batch)>=100){if($flush($batch))return $ids;$batch=array();}
        }
        if($batch)$flush($batch);
        return $ids;
    }

    public static function payload()
    {
        self::assert_access();
        $options = self::defaults(); $saved = false; $warning = '';
        if (class_exists('users_cfg')) {
            $store = new users_cfg(); $raw = $store->get(self::USER_KEY, '');
            if (is_string($raw) && $raw !== '') {
                try { $options = self::normalize($raw); $saved = true; }
                catch (Throwable $e) { $warning = 'Сохранённый шаблон содержит недоступные поля или категории; показаны исходные настройки. '.$e->getMessage(); }
            }
        }
        return array('options'=>$options,'saved'=>$saved,'warning'=>$warning,'columns'=>array_values(self::columns()),
            'groups'=>array_values(felice_catalog::groups_flat()),'max_rows'=>self::MAX_ROWS,
            'manufacturers'=>self::manufacturer_options(),
            'pdf_available'=>self::load_dompdf(false), 'pdf_diagnostics'=>self::pdf_diagnostics(), 'unique_products'=>self::search('', $options['unique_ids']),
            'manual_products'=>self::search('', $options['product_ids']),
            'can_view_errors'=>self::can_view_errors());
    }

    public static function save($raw)
    {
        self::assert_access(); $o = self::normalize($raw);
        if (!class_exists('users_cfg')) throw new RuntimeException('В ядре CRM недоступно сохранение личных настроек.');
        $encoded = json_encode($o, JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);
        if (strlen($encoded)>60000) throw new InvalidArgumentException('Настройки слишком большие. Уменьшите логотип или число выбранных предложений.');
        $store = new users_cfg(); $store->set(self::USER_KEY, $encoded);
        return $o;
    }

    public static function search($q, $ids = null, $positiveOnly = false)
    {
        self::assert_access();
        $q = self::text($q,150,'Поиск'); $cfg = felice_catalog::config();
        if ($ids !== null) {
            $ids = self::ids($ids,self::MAX_ROWS); if (!$ids) return array();
            $where = ' AND e.id IN ('.implode(',',$ids).')';
        } else {
            if ($q === '') return array();
            $where = self::search_sql($q);
        }
        $stockFields=$positiveOnly?self::positive_stock_fields():array();
        if($positiveOnly && !$stockFields)throw new RuntimeException('Фильтр положительного остатка недоступен: нет доступа к полям остатков Юг/Радуга.');
        $formula=$stockFields?felice_catalog::formula_select($stockFields):'';
        $sql = 'SELECT e.* '.$formula.' FROM app_entity_27 e WHERE e.id>0'.felice_catalog::access_sql().$where.' ORDER BY e.id'.($ids!==null?' LIMIT '.min(self::MAX_ROWS,count($ids)):($positiveOnly?'':' LIMIT 40'));
        $result = db_query($sql); $out = array();
        while ($row = db_fetch_array($result)) {
            if($positiveOnly && !self::positive_stock_row($row))continue;
            $out[] = array('id'=>(int)$row['id'],'name'=>felice_catalog::render_field($cfg['name_field'],$row),
                'article'=>felice_catalog::render_field($cfg['article_field'],$row),'image'=>felice_catalog::image_url($row));
            if($ids===null && count($out)>=40)break;
        }
        return $out;
    }

    private static function search_sql($q)
    {
        if ($q === '') return '';
        $cfg = felice_catalog::config();
        $tokens = preg_split('/\s+/u', trim($q), -1, PREG_SPLIT_NO_EMPTY);
        if (!$tokens) return '';
        $and = array();
        foreach (array_slice($tokens,0,8) as $token) {
            $parts = array();
            $like = db_input('%'.str_replace(array('!','%','_'), array('!!','!%','!_'), $token).'%');
            foreach (array($cfg['name_field'],$cfg['article_field']) as $fid) {
                if ($fid && felice_catalog::visible($fid)) $parts[] = 'e.field_'.(int)$fid." LIKE '".$like."' ESCAPE '!'";
            }
            if (ctype_digit($token) && strlen($token)<11) $parts[] = 'e.id='.(int)$token;
            if (!$parts) return ' AND 1=0';
            $and[] = '('.implode(' OR ', $parts).')';
        }
        return $and ? ' AND '.implode(' AND ', $and) : '';
    }

    public static function product_search($q, $raw=array())
    {
        self::assert_access();
        $q = self::text($q,150,'Поиск');
        if ($q === '') return array('rows'=>array(),'total'=>0,'limited'=>false);
        if (is_string($raw)) $raw = json_decode($raw,true);
        if (!is_array($raw)) $raw=array();
        $o=self::defaults();
        foreach(array('manufacturer','manufacturer_mode','all_categories','include_children','unassigned','groups','positive_stock_only') as $key) {
            if(array_key_exists($key,$raw)) $o[$key]=$raw[$key];
        }
        // Use the normal validator, but keep the picker independent from a saved manual selection.
        $o['search']=$q; $o['manual_products']=false; $o['product_ids']=array();
        $o=self::normalize($o);
        $ids=self::matching_ids($o,0);$total=count($ids);$show=array_slice($ids,0,self::MAX_ROWS);
        $cfg=felice_catalog::config(); $rows=array();
        if($show){
            $result=db_query('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',$show).')'.felice_catalog::access_sql().' ORDER BY FIELD(e.id,'.implode(',',$show).')');
            while($row=db_fetch_array($result)) {
                $rows[]=array('id'=>(int)$row['id'],'name'=>felice_catalog::render_field($cfg['name_field'],$row),
                    'article'=>felice_catalog::render_field($cfg['article_field'],$row),'image'=>felice_catalog::image_url($row));
            }
        }
        return array('rows'=>$rows,'total'=>$total,'limited'=>$total>count($rows));
    }

    public static function where_sql($o)
    {
        if (!empty($o['manual_products'])) {
            $ids=self::ids($o['product_ids']??array(),self::MAX_ROWS);
            return ' WHERE e.id>0'.felice_catalog::access_sql().' AND e.id IN ('.implode(',',$ids).')';
        }
        $where = ' WHERE e.id>0'.felice_catalog::access_sql().self::search_sql($o['search']).self::manufacturer_sql($o);
        // All manufacturer products form one list, including unassigned products.
        if (self::flat_manufacturer($o)) return $where;
        $cfg = felice_catalog::config(); $cf = (int)$cfg['legacy_category_field']; $sf = (int)$cfg['legacy_subcategory_field'];
        if (($o['manufacturer']??'') === '' && $o['all_categories']) return $o['unassigned'] ? $where : $where." AND (e.field_{$cf} IS NOT NULL AND e.field_{$cf}<>'' AND e.field_{$cf}<>'0')";
        $groups = felice_catalog::groups_flat(); $parts = array();
        foreach ($o['groups'] as $id) {
            if (!isset($groups[$id])) throw new RuntimeException('Категория недоступна.');
            $g = $groups[$id];
            if ((int)$g['level'] === 0) {
                $condition = "e.field_{$cf}='".(int)$g['item_id']."'";
                if (!$o['include_children']) $condition .= " AND (e.field_{$sf} IS NULL OR e.field_{$sf}='' OR e.field_{$sf}='0')";
            } else {
                $condition = "e.field_{$sf}='".(int)$g['item_id']."' AND e.field_{$cf}='".(int)$g['parent_id']."'";
            }
            $parts[] = '('.$condition.')';
        }
        if ($o['unassigned']) $parts[] = "(e.field_{$cf} IS NULL OR e.field_{$cf}='' OR e.field_{$cf}='0')";
        return $where.' AND ('.($parts?implode(' OR ', $parts):'1=0').')';
    }

    public static function check($raw)
    {
        self::assert_access(); $o = self::normalize($raw);
        $matched=self::matching_ids($o,self::MAX_ROWS+1);$total=count($matched);
        if (!$total) throw new RuntimeException('Нет доступных товаров по выбранным условиям. Проверьте производителя, категории и строку поиска.');
        if ($total > self::MAX_ROWS) throw new RuntimeException('Найдено '.$total.' товаров. В один PDF допускается до '.self::MAX_ROWS.' позиций. Разделите прайс по категориям: товары не будут обрезаны автоматически.');
        return array('total'=>$total,'orientation'=>self::orientation($o),'options'=>$o,'pdf_available'=>self::load_dompdf(false),'pdf_diagnostics'=>self::pdf_diagnostics());
    }

    public static function orientation($o)
    {
        return $o['orientation']==='auto' ? (count($o['columns'])>6?'landscape':'portrait') : $o['orientation'];
    }

    private static function cell($key, $meta, $row, $stock, $warehouseStock=array())
    {
        $cfg = felice_catalog::config();
        if ($key === 'id') return array('text'=>(string)(int)$row['id'],'kind'=>'number');
        if ($key === 'stock1' || $key === 'stock2') return array('text'=>felice_catalog::format_number($stock[$key]??null),'kind'=>'number');
        if (!empty($meta['warehouse_id'])) {
            $wid=(int)$meta['warehouse_id'];$values=$warehouseStock[$wid]??array('free'=>0.0);
            return array('text'=>felice_catalog::format_number((float)($values['free']??0.0)),'kind'=>'number');
        }
        $fid = (int)($meta['field_id']??0);
        if (!$fid || !felice_catalog::visible($fid)) return array('text'=>'','kind'=>'text');
        if ($meta['kind'] === 'image') return array('kind'=>'image','src'=>self::product_image($row,$fid));
        $cell = felice_catalog::generic_field_cell($fid, $row);
        if (!empty($meta['money'])) {
            $n = felice_catalog::number($row['field_'.$fid]??null);
            if ($n === null) $n = felice_catalog::number($cell['text']??'');
            // Never recompute a selling price; native 27/935 is the default source.
            $cell = array('kind'=>'money','text'=>$n!==null && $n>0?number_format($n,2,',',' ').' ₽':'','number'=>$n);
        }
        return $cell;
    }

    public static function collect($o)
    {
        self::assert_access();
        self::$missing_images=0;
        self::$image_cache=array();
        self::$missing_image_examples=array();
        self::$image_runtime_warnings=array();
        $cfg = felice_catalog::config(); $available = self::columns();
        $cf=(int)$cfg['legacy_category_field']; $sf=(int)$cfg['legacy_subcategory_field'];
        $name=(int)$cfg['name_field']; $where=self::where_sql($o);
        $unique = array_fill_keys($o['unique_ids'],true); $groups=felice_catalog::groups_flat();
        $need=array($cf,$sf,$name); $stockNeeded=false;$warehouseIds=array();
        foreach ($o['columns'] as $col) {
            $meta=$available[$col['key']]; if (!empty($meta['field_id'])) $need[]=(int)$meta['field_id'];
            if (in_array($col['key'],array('stock1','stock2'),true)) $stockNeeded=true;
            elseif(!empty($meta['warehouse_id']))$warehouseIds[(int)$meta['warehouse_id']]=(int)$meta['warehouse_id'];
        }
        if ($stockNeeded) foreach (array('stock1_onhand_field','stock1_reserved_field','stock2_onhand_field','stock2_reserved_field') as $key) if (felice_catalog::visible($cfg[$key])) $need[]=(int)$cfg[$key];
        $formula=felice_catalog::formula_select(array_values(array_unique($need)));
        $ids=self::matching_ids($o,self::MAX_ROWS+1);
        if(count($ids)>self::MAX_ROWS) throw new RuntimeException('Состав изменился: превышен лимит PDF. Уменьшите число категорий.');
        if(!$ids) throw new RuntimeException('Нет товаров для выгрузки.');
        $warehouseStocks=$warehouseIds?felice_catalog::warehouse_stock_prefetch($ids,array_values($warehouseIds)):array();
        $sections=array(); $total=0; $marked=0;
        $flatManufacturer = self::flat_manufacturer($o);
        $manufacturerLabel = $flatManufacturer ? self::manufacturer_label($o['manufacturer']) : '';
        foreach(array_chunk($ids,80) as $chunk) {
            $qr=db_query('SELECT e.* '.$formula.' FROM app_entity_27 e'.$where.' AND e.id IN ('.implode(',',$chunk).') ORDER BY FIELD(e.id,'.implode(',',$chunk).')');
            while($r=db_fetch_array($qr)) {
                $gid=felice_catalog::product_group((int)$r['id'],$r);
                $label='Без категории';
                if ($gid>0) {
                    $label='Номенклатура';
                    if (isset($groups[$gid])) {
                        $g=$groups[$gid]; $label=$g['name'];
                        if (!empty($g['parent_id']) && isset($groups[$g['parent_id']])) $label=$groups[$g['parent_id']]['name'].' / '.$label;
                    }
                }
                if ($flatManufacturer) { $gid = 0; $label = 'Производитель: '.$manufacturerLabel; }
                if (!isset($sections[$gid])) $sections[$gid]=array('name'=>$label,'rows'=>array());
                $stock=$stockNeeded?felice_catalog::stock_values($r):array(); $cells=array();
                $warehouseStock=$warehouseStocks[(int)$r['id']]??array();
                foreach($o['columns'] as $col) $cells[$col['key']]=self::cell($col['key'],$available[$col['key']],$r,$stock,$warehouseStock);
                $isUnique=isset($unique[(int)$r['id']]);
                $sections[$gid]['rows'][]=array('id'=>(int)$r['id'],'cells'=>$cells,'unique'=>$isUnique);
                $total++; if($isUnique) $marked++;
            }
        }
        uasort($sections,static function($a,$b){return strnatcasecmp($a['name'],$b['name']);});
        if ($o['unique_first']) foreach($sections as &$section) {
            $first=array();$other=array();foreach($section['rows'] as $r){if($r['unique'])$first[]=$r;else $other[]=$r;}
            $section['rows']=array_merge($first,$other);
        }
        unset($section);
        if (!$total) throw new RuntimeException('Товары больше недоступны для выгрузки.');
        return array('sections'=>array_values($sections),'total'=>$total,'marked'=>$marked,'missing_images'=>self::$missing_images,'missing_image_examples'=>self::$missing_image_examples,'image_runtime_warnings'=>self::$image_runtime_warnings);
    }

    private static function image_roots()
    {
        static $roots=null;
        if($roots!==null)return $roots;
        $candidates=array();
        foreach(array('DIR_WS_ATTACHMENTS','DIR_WS_IMAGES') as $constant){
            if(defined($constant) && is_string(constant($constant)) && constant($constant)!=='') $candidates[]=constant($constant);
        }
        $cwd=getcwd();
        if(is_string($cwd) && $cwd!==''){
            $candidates[]=rtrim($cwd,'/\\').'/uploads/attachments';
            $candidates[]=rtrim($cwd,'/\\').'/uploads/images';
        }
        $roots=array();
        foreach($candidates as $candidate){
            $real=realpath($candidate);
            if($real!==false && is_dir($real) && !in_array($real,$roots,true))$roots[]=$real;
        }
        return $roots;
    }

    private static function local_file_uri($path)
    {
        $real=realpath($path);
        if($real===false || !is_file($real))return '';
        $parts=explode('/',str_replace('\\','/',$real));
        foreach($parts as &$part)if($part!=='')$part=rawurlencode($part);
        unset($part);
        return 'file://'.implode('/',$parts);
    }

    private static function in_roots($path, $roots)
    {
        $real=realpath($path); if($real===false || !is_file($real) || !is_readable($real)) return false;
        foreach($roots as $root) {
            $root=realpath($root);
            if($root!==false && strpos($real, rtrim($root,DIRECTORY_SEPARATOR).DIRECTORY_SEPARATOR)===0) return $real;
        }
        return false;
    }

    private static function product_image($row,$fid)
    {
        $raw=(string)($row['field_'.$fid]??''); if($raw==='')return '';
        $cacheKey=sha1($fid.'|'.$raw);
        if(array_key_exists($cacheKey,self::$image_cache)) return self::$image_cache[$cacheKey];
        $roots=self::image_roots();
        if(!$roots){
            self::$missing_images++;
            self::remember_missing_image($raw,'каталоги изображений недоступны');
            self::$image_cache[$cacheKey]='';
            return '';
        }
        foreach(array_slice(explode(',',$raw),0,10) as $filename) {
            $filename=trim($filename);
            if(strlen($filename)>500 || !preg_match('/\.(png|jpe?g|gif|webp|bmp)$/iD',$filename) || preg_match('~[\\\\/\x00:]~',$filename))continue;
            $candidates=array();
            if(class_exists('attachments') && is_callable(array('attachments','parse_filename'))) {
                try{$f=attachments::parse_filename($filename);if(!empty($f['file_path']))$candidates[]=$f['file_path'];}catch(Throwable $e){}
            }
            $stamp=(int)strtok($filename,'_');
            foreach($roots as $root) {
                $root=rtrim($root,'/\\').'/';
                $candidates[]=$root.$filename;
                if($stamp>0) { $folder=date('Y/m/d',$stamp).'/'; $candidates[]=$root.$folder.$filename;$candidates[]=$root.$folder.sha1($filename); }
            }
            foreach($candidates as $path) {
                $real=self::in_roots($path,$roots);if(!$real)continue;
                $src=self::raster_data($real);
                if($src!=='') {self::$image_cache[$cacheKey]=$src;return $src;}
            }
        }
        self::$missing_images++; self::remember_missing_image($raw,'файл не найден или не удалось подготовить'); self::$image_cache[$cacheKey]='';return '';
    }

    private static function image_file_mime($path)
    {
        if(function_exists('finfo_open')){
            $fi=@finfo_open(FILEINFO_MIME_TYPE);
            if($fi){
                $mime=@finfo_file($fi,$path);
                @finfo_close($fi);
                if(is_string($mime) && $mime!=='')return strtolower(trim($mime));
            }
        }
        return '';
    }

    private static function imagick_thumbnail_data($path,$reasonPrefix='Imagick')
    {
        if(!class_exists('Imagick')){
            self::remember_image_warning($reasonPrefix.': PHP-расширение Imagick недоступно');
            return '';
        }
        $im=null;
        try{
            $im=new Imagick();
            if(method_exists($im,'setOption')) @$im->setOption('jpeg:size','480x480');
            $im->readImage($path);
            if(method_exists($im,'getNumberImages') && $im->getNumberImages()>1 && method_exists($im,'setIteratorIndex')) @$im->setIteratorIndex(0);
            $w=method_exists($im,'getImageWidth')?(int)$im->getImageWidth():0;
            $h=method_exists($im,'getImageHeight')?(int)$im->getImageHeight():0;
            if($w<1 || $h<1 || $w*$h>24000000)throw new RuntimeException('некорректные размеры '.$w.'×'.$h);
            if(method_exists($im,'autoOrient'))@$im->autoOrient();
            elseif(method_exists($im,'autoOrientImage'))@$im->autoOrientImage();
            if(method_exists($im,'thumbnailImage'))$im->thumbnailImage(240,240,true,true);
            if(method_exists($im,'setImageBackgroundColor'))$im->setImageBackgroundColor('white');
            if(method_exists($im,'setImageAlphaChannel') && defined('Imagick::ALPHACHANNEL_REMOVE'))@$im->setImageAlphaChannel(Imagick::ALPHACHANNEL_REMOVE);
            if(method_exists($im,'setImageFormat'))$im->setImageFormat('png');
            if(method_exists($im,'stripImage'))@$im->stripImage();
            $encoded=method_exists($im,'getImageBlob')?$im->getImageBlob():'';
            if(is_string($encoded) && strncmp($encoded,"\x89PNG\r\n\x1a\n",8)===0)return 'data:image/png;base64,'.base64_encode($encoded);
            throw new RuntimeException('пустой или некорректный результат перекодирования');
        }catch(Throwable $e){
            self::remember_image_warning($reasonPrefix.': '.basename($path).' — '.mb_substr($e->getMessage(),0,220,'UTF-8'));
            return '';
        }finally{
            if($im instanceof Imagick){
                try{if(method_exists($im,'clear'))$im->clear();}catch(Throwable $ignored){}
                try{if(method_exists($im,'destroy'))$im->destroy();}catch(Throwable $ignored){}
            }
        }
    }

    private static function imagemagick_cli_binary()
    {
        static $binary=null,$checked=false;
        if($checked)return $binary;
        $checked=true;
        foreach(array('/usr/bin/magick','/usr/local/bin/magick','/usr/bin/convert','/usr/local/bin/convert','/bin/convert') as $candidate){
            if(is_file($candidate) && is_executable($candidate)){
                $binary=$candidate;
                return $binary;
            }
        }
        $binary='';
        return '';
    }

    private static function imagemagick_cli_thumbnail_data($path,$reasonPrefix='ImageMagick CLI')
    {
        $binary=self::imagemagick_cli_binary();
        if($binary===''){
            self::remember_image_warning($reasonPrefix.': convert/magick не найден');
            return '';
        }
        if(!function_exists('proc_open')){
            self::remember_image_warning($reasonPrefix.': proc_open недоступен в PHP');
            return '';
        }
        $input=$path.'[0]';
        $cmd=array($binary,$input,'-auto-orient','-thumbnail','240x240>','-background','white','-alpha','remove','-alpha','off','-strip','png:-');
        $spec=array(0=>array('pipe','r'),1=>array('pipe','w'),2=>array('pipe','w'));
        $pipes=array();
        try{
            $proc=@proc_open($cmd,$spec,$pipes,null,null,array('bypass_shell'=>true));
            if(!is_resource($proc))throw new RuntimeException('не удалось запустить '.basename($binary));
            @fclose($pipes[0]);
            $out=stream_get_contents($pipes[1]);
            $err=stream_get_contents($pipes[2]);
            @fclose($pipes[1]);@fclose($pipes[2]);
            $status=proc_close($proc);
            if(is_string($out) && strncmp($out,"\x89PNG\r\n\x1a\n",8)===0)return 'data:image/png;base64,'.base64_encode($out);
            $err=trim((string)$err);
            if($err==='')$err='код завершения '.$status.', PNG не получен';
            throw new RuntimeException($err);
        }catch(Throwable $e){
            self::remember_image_warning($reasonPrefix.': '.basename($path).' — '.mb_substr(preg_replace('/\s+/u',' ',(string)$e->getMessage()),0,320,'UTF-8'));
            return '';
        }
    }

    private static function raster_data($path)
    {
        $size=(int)@filesize($path);
        if($size<1)return '';
        if($size>20*1024*1024){
            self::remember_image_warning('Слишком большой файл изображения: '.basename($path).' ('.round($size/1048576,1).' МБ)');
            return '';
        }
        $info=@getimagesize($path);
        if(!$info || $info[0]<1 || $info[1]<1 || $info[0]*$info[1]>24000000 || !in_array($info[2],array(IMAGETYPE_PNG,IMAGETYPE_JPEG,IMAGETYPE_GIF,IMAGETYPE_WEBP,IMAGETYPE_BMP),true)){
            // Some real-world JPEG files are readable by ImageMagick even when PHP getimagesize() rejects them.
            // Try to normalize such a file to a tiny PNG before declaring it damaged.
            $rescued=self::imagick_thumbnail_data($path,'Восстановление PHP Imagick не удалось');
            if($rescued!=='')return $rescued;
            $rescued=self::imagemagick_cli_thumbnail_data($path,'Восстановление ImageMagick CLI не удалось');
            if($rescued!=='')return $rescued;
            $mime=self::image_file_mime($path);
            self::remember_image_warning('Неподдерживаемое или повреждённое изображение: '.basename($path).' ('.round($size/1024,1).' КБ'.($mime!==''?', MIME '.$mime:'').')');
            return '';
        }

        // JPEG/PNG/GIF are handed to Dompdf as validated local files.
        // This avoids huge base64 HTML and does not require GD JPEG support.
        if(in_array($info[2],array(IMAGETYPE_JPEG,IMAGETYPE_PNG,IMAGETYPE_GIF),true)){
            $uri=self::local_file_uri($path);
            if($uri!=='')return $uri;
        }

        // WebP/BMP need conversion for reliable Dompdf rendering. Prefer Imagick.
        $converted=self::imagick_thumbnail_data($path,'PHP Imagick');
        if($converted!=='')return $converted;
        $converted=self::imagemagick_cli_thumbnail_data($path,'ImageMagick CLI');
        if($converted!=='')return $converted;

        // Last conversion fallback through GD only when this build can decode it.
        if(function_exists('imagecreatefromstring') && function_exists('imagecreatetruecolor') && function_exists('imagepng')){
            $bytes=@file_get_contents($path);
            if($bytes!==false){
                $src=@imagecreatefromstring($bytes);
                if($src){
                    $ratio=min(1,240/$info[0],240/$info[1]);$w=max(1,(int)round($info[0]*$ratio));$h=max(1,(int)round($info[1]*$ratio));
                    $dst=imagecreatetruecolor($w,$h);$white=imagecolorallocate($dst,255,255,255);imagefilledrectangle($dst,0,0,$w,$h,$white);
                    imagecopyresampled($dst,$src,0,0,0,0,$w,$h,$info[0],$info[1]);
                    ob_start();imagepng($dst,null,6);$encoded=ob_get_clean();
                    imagedestroy($dst);imagedestroy($src);
                    if(is_string($encoded) && $encoded!=='')return 'data:image/png;base64,'.base64_encode($encoded);
                }
            }
        }

        self::remember_image_warning('Нет декодера для '.strtoupper(image_type_to_extension($info[2],false)).': '.basename($path));
        return '';
    }

    public static function load_dompdf($required = true)
    {
        return felice_catalog_pdf_runtime::load($required);
    }

    public static function pdf_diagnostics()
    {
        self::assert_access();
        return felice_catalog_pdf_runtime::status();
    }

    public static function h($text)
    {
        return htmlspecialchars((string)$text,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');
    }

    public static function html($o,$data)
    {
        // Every dynamic value is escaped; no user HTML/CSS or external image URL is accepted.
        $h=array(__CLASS__,'h'); $orientation=self::orientation($o);
        $font=(int)$o['font_size'];$image=(int)$o['image_mm'];
        $css='@page{size:A4 '.$orientation.';margin:43mm 12mm 18mm}*{box-sizing:border-box}body{font-family:"DejaVu Sans",sans-serif;color:#253746;font-size:'.$font.'pt;line-height:1.35;margin:0}table{border-collapse:collapse;width:100%;table-layout:fixed}header{position:fixed;top:-33mm;left:0;right:0;height:29mm;border-bottom:2px solid #b9272f}header td{vertical-align:top;padding:0}header .brand{width:37%;padding-right:10mm}header .contacts{width:63%;text-align:right;font-size:7.6pt;line-height:1.4;color:#455767}header .company{font-size:21pt;font-weight:bold;letter-spacing:0.5pt}header .brand-small{font-size:7pt;color:#7c8894;letter-spacing:1pt;margin-top:3mm}header img{max-width:55mm;max-height:16mm}footer{position:fixed;bottom:-11mm;left:0;right:0;height:7mm;border-top:1px solid #dbe2e8;font-size:7pt;color:#788592;padding-top:2mm}.hero td{padding:0 0 6mm;vertical-align:top}.hero .title{font-size:23pt;font-weight:bold;line-height:1.1;margin:0 0 2mm}.sub{font-size:9pt;color:#647686}.date{text-align:right;font-size:8pt;color:#647686;width:28%}.summary{font-size:8pt;color:#647686;margin-bottom:4mm}.offer-note{background:#fff0ed;border-left:3px solid #b9272f;padding:3mm 4mm;font-size:9pt;margin:0 0 5mm}.products{margin:0 0 6mm;word-wrap:break-word}.products thead{display:table-header-group}.products .group td{background:#253746;color:white;padding:3mm 3mm;font-size:11pt;font-weight:bold}.products .heads th{background:#eef2f5;text-align:left;color:#60717e;padding:2.5mm 2mm;font-size:8pt;border-bottom:1px solid #d9e1e6}.products tbody td{border-bottom:1px solid #e2e7eb;padding:3mm 2mm;vertical-align:middle;word-wrap:break-word}.products tr{page-break-inside:avoid}.products .shade td{background:#f7f9fa}.products .unique td{background:#fff0ed}.products .num{text-align:right}.products .img{text-align:center}.products .img img{max-width:100%;max-height:'.$image.'mm}.products .name{font-weight:bold}.products .article{font-size:8pt;color:#637482}.products .price{font-weight:bold;white-space:normal}.products .unique .price{color:#b9272f}.badge{display:inline-block;color:#b9272f;font-size:7pt;line-height:1.4;font-weight:bold;margin-bottom:1.5mm}.placeholder{color:#a5afb7;font-size:7pt}.notes{font-size:8pt;color:#647686;border-top:1px solid #dfe5e9;padding-top:3mm}.new-category{page-break-before:always}';
        $html='<!doctype html><html lang="ru"><head><meta charset="UTF-8"><title>'.$h($o['title']).'</title><style>'.$css.'</style></head><body>';
        $logo=$o['logo']!==''?'<img src="'.$h($o['logo']).'" alt="'.$h($o['company']).'">':'<div class="company">'.$h($o['company']).'</div>';
        $contacts=array();foreach(array('phones','address','email','hours') as $key)if($o[$key]!=='')$contacts[]=$h($o[$key]);
        $html.='<header><table><tr><td class="brand">'.$logo.'<div class="brand-small">'.$h($o['website']).'</div></td><td class="contacts">'.implode('<br>',$contacts).'</td></tr></table></header>';
        $html.='<footer>'.$h($o['company']).($o['website']!==''?' · '.$h($o['website']):'').'</footer>';
        $html.='<table class="hero"><tr><td><div class="title">'.$h($o['title']).'</div><div class="sub">'.$h($o['subtitle']).'</div></td><td class="date">'.($o['show_date']?'Дата выгрузки<br><b>'.date('d.m.Y').'</b><br>':'').'Цены в рублях</td></tr></table>';
        $html.='<div class="summary">Позиций: '.(int)$data['total'].' &nbsp; / &nbsp; Разделов: '.count($data['sections']).'</div>';
        if($data['marked']>0 && $o['unique_text']!=='')$html.='<div class="offer-note"><b>'.$h($o['unique_label']).'</b><br>'.nl2br($h($o['unique_text'])).'</div>';
        $totalWeight=0;foreach($o['columns'] as $col)$totalWeight+=$col['weight'];
        foreach($data['sections'] as $index=>$section) {
            if($o['new_page_category'] && $index>0)$html.='<div class="new-category"></div>';
            $html.='<table class="products"><colgroup>';
            foreach($o['columns'] as $col)$html.='<col style="width:'.sprintf('%.3F',100*$col['weight']/$totalWeight).'%">';
            $html.='</colgroup><thead><tr class="group"><td colspan="'.count($o['columns']).'">'.$h($section['name']).'</td></tr><tr class="heads">';
            foreach($o['columns'] as $col)$html.='<th style="width:'.sprintf('%.3F',100*$col['weight']/$totalWeight).'%">'.$h($col['label']).'</th>';
            $html.='</tr></thead><tbody>';
            foreach($section['rows'] as $n=>$row) {
                $html.='<tr class="'.($row['unique']?'unique':($n%2?'shade':'')).'">';
                foreach($o['columns'] as $col) {
                    $key=$col['key'];$cell=$row['cells'][$key]??array('kind'=>'text','text'=>'');$kind=$cell['kind']??'text';$classes=array();
                    if($key==='name')$classes[]='name';if($key==='article')$classes[]='article';
                    if($kind==='money')$classes[]='price';if(in_array($kind,array('money','number'),true))$classes[]='num';
                    if($kind==='image')$classes[]='img';
                    $html.='<td class="'.implode(' ',$classes).'">';
                    if($key==='name' && $row['unique'])$html.='<span class="badge">'.$h($o['unique_label']).'</span><br>';
                    if($kind==='image') {
                        // Image dimension calculation prevents distortion even in older Dompdf builds.
                        $src=$cell['src']??'';
                        if($src!=='') {
                            $widthMm=($orientation==='landscape'?273:186)*$col['weight']/$totalWeight-4;
                            $info=false;
                            if(strpos($src,'file://')===0){
                                $local=rawurldecode(substr($src,7));
                                $info=@getimagesize($local);
                            }elseif(strpos($src,'data:image/')===0){
                                $comma=strpos($src,',');
                                if($comma!==false){$raw=base64_decode(substr($src,$comma+1),true);if($raw!==false)$info=@getimagesizefromstring($raw);}
                            }
                            $w=max(1,$widthMm);$ht=$image;
                            if($info){$ratio=min($w/$info[0],$ht/$info[1]);$w=$info[0]*$ratio;$ht=$info[1]*$ratio;}
                            $html.='<img src="'.$h($src).'" style="width:'.sprintf('%.2F',$w).'mm;height:'.sprintf('%.2F',$ht).'mm" alt="">';
                        }else $html.='<span class="placeholder">—</span>';
                    } else {
                        $text=$cell['text']??'';
                        if($kind==='money' && $text==='' && $o['empty_price']==='quote')$text='По запросу';
                        // Dompdf cannot split one table cell between pages. Reject oversized text
                        // instead of silently truncating product names or characteristic values.
                        $cellWidth=($orientation==='landscape'?273:186)*$col['weight']/$totalWeight-4;
                        $charsPerLine=max(1,(int)floor($cellWidth/($font*0.3528*0.65)));
                        $estimatedLines=0;
                        foreach (preg_split('/\R/u',(string)$text) as $line) $estimatedLines+=max(1,(int)ceil(mb_strlen($line,'UTF-8')/$charsPerLine));
                        $maxLines=(int)floor(75/($font*0.3528*1.35));
                        if ($estimatedLines>$maxLines) throw new RuntimeException('Слишком длинное значение в колонке «'.$col['label'].'», товар ID '.(int)$row['id'].'. Увеличьте ширину колонки, уменьшите шрифт или исключите это поле. Текст не был обрезан.');
                        $html.=nl2br($h($text));
                    }
                    $html.='</td>';
                }
                $html.='</tr>';
            }
            $html.='</tbody></table>';
        }
        if($o['note']!=='')$html.='<div class="notes">'.nl2br($h($o['note'])).'</div>';
        return $html.'</body></html>';
    }

    public static function pdf($o,$data)
    {
        self::load_dompdf(true);
        $pdf=new \Dompdf\Dompdf();
        $options=$pdf->getOptions();
        $options->set('isRemoteEnabled',false);
        $options->set('isPhpEnabled',false);
        $options->set('isJavascriptEnabled',false);
        $options->set('defaultFont','DejaVu Sans');
        $imageRoots=self::image_roots();
        if($imageRoots && method_exists($options,'setChroot')){
            $baseRoots=method_exists($options,'getChroot')?(array)$options->getChroot():array();
            $options->setChroot(array_values(array_unique(array_merge($baseRoots,$imageRoots))));
        }
        $pdf->setOptions($options);
        $pdf->setPaper('A4',self::orientation($o));
        $pdf->loadHtml(self::html($o,$data),'UTF-8');
        $pdf->render();
        $canvas=$pdf->getCanvas();
        $font=$pdf->getFontMetrics()->getFont('DejaVu Sans','normal');
        $canvas->page_text($canvas->get_width()-109,$canvas->get_height()-31,'{PAGE_NUM} / {PAGE_COUNT}',$font,8,array(.4,.46,.51));
        return $pdf->output();
    }
}
