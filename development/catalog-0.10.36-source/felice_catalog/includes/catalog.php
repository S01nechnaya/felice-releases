<?php
/**
 * Felice Catalog 0.10.36
 * Tree-style catalogue and dynamic product characteristics for CRM Rukovoditel.
 * Target installation: Rukovoditel 3.7.2, product entity 27.
 * No core files are modified.
 */

require_once __DIR__.'/inventory.php';
require_once __DIR__.'/inventory_locations.php';
require_once __DIR__.'/inventory_guard.php';

class felice_catalog
{
    use felice_catalog_inventory, felice_catalog_inventory_guard, felice_catalog_inventory_locations;
    const VERSION = '0.10.36';
    const CONFIG_KEY = 'FELICE_CATALOG_V1';
    const NATIVE_ATTR_CONFIG_KEY = 'FELICE_CATALOG_NATIVE_CHARACTERISTICS_V1';
    const FILTER_ORDER_CONFIG_KEY = 'FELICE_CATALOG_FILTER_ORDER_V1';
    const OPTION_ORDER_CONFIG_KEY = 'FELICE_CATALOG_OPTION_ORDER_V1';
    const TABLE_GROUPS = 'app_felice_catalog_groups';
    const TABLE_PRODUCT_GROUPS = 'app_felice_catalog_product_groups';
    const TABLE_ATTRIBUTES = 'app_felice_catalog_attributes';
    const TABLE_ATTRIBUTE_OPTIONS = 'app_felice_catalog_attribute_options';
    const TABLE_GROUP_ATTRIBUTES = 'app_felice_catalog_group_attributes';
    const TABLE_PRODUCT_VALUES = 'app_felice_catalog_product_values';
    const TABLE_ACCESS = 'app_felice_catalog_access';
    const TABLE_AUDIT = 'app_felice_catalog_audit';
    const TABLE_RECOMMENDED_QTY = 'app_felice_catalog_recommended_qty';
    const TABLE_PRICE_ERRORS = 'app_felice_catalog_price_errors';
    const USER_COLUMNS_KEY = 'felice_catalog_columns_v1';
    const USER_COLUMN_WIDTHS_KEY = 'felice_catalog_column_widths_v1';
    const USER_TREE_KEY = 'felice_catalog_tree_collapsed_v1';
    const USER_PREFS_KEY = 'felice_catalog_user_prefs_v1';
    const SUBGROUP_OFFSET = 1000000000;
    const WAREHOUSE_PROGRAM_FIELD = 953;

    private static $fields_cache = null;
    private static $config_cache = null;
    private static $native_groups_cache = null;
    private static $characteristics_cache = null;
    private static $filter_order_cache = null;
    private static $option_order_cache = null;
    private static $warehouse_program_ids_cache = null;

    public static function defaults()
    {
        return array(
            'version' => 12,
            'product_entity' => 27,
            'name_field' => 235,
            'article_field' => 236,
            'photo_field' => 289,
            'manufacturer_field' => 896,
            // Native unit of measure (global-list field in the current CRM schema).
            'unit_field' => 246,
            // Explicit unit of the existing native field 27/717; never guess from values.
            'inventory_weight_storage_unit' => '',
            'price_field' => 935,

            // Display/permission fields used by the existing CRM catalogue.
            // 944/945 are PHP display fields; the actual numeric stock below is
            // calculated from the same sources as AVK/ZAKUP, because PHP fields
            // are not stored as reliable table values.
            'stock_field_1' => 944,
            'stock_field_2' => 945,
            'stock1_onhand_field' => 718,
            'stock1_reserved_field' => 968,
            'stock2_onhand_field' => 965,
            'stock2_reserved_field' => 969,

            // User-facing column captions. Administrators may rename them.
            'label_name' => 'Наименование',
            'label_article' => 'Артикул',
            'label_manufacturer' => 'Производитель',
            'label_price' => 'Цена Опт',
            'label_stock1' => 'Остаток склад Юг',
            'label_stock2' => 'Остаток склад Радуга',

            // native = штатный пункт «Номенклатура» открывает Felice Catalog.
            // before/after/end = отдельный пункт Felice Catalog.
            'menu_mode' => 'native',
            'menu_title' => 'Номенклатура Felice',

            // Only records from these entities may be physically removed by the
            // dangerous «delete product and linked records» action. Other links
            // block cascade deletion and require replacement instead.
            'safe_delete_entities' => '30,32,37',

            'legacy_category_field' => 233,
            'legacy_subcategory_field' => 237,
            'legacy_category_entity' => 25,
            'legacy_category_name_field' => 220,
            'legacy_subcategory_entity' => 26,
            'legacy_subcategory_name_field' => 224,
            // Optional native image fields of category entities. They stay ordinary CRM fields;
            // Felice Catalog only exposes them to the protected site-sync API.
            'category_image_field' => 0,
            'subcategory_image_field' => 0,
            // Native form tab where new characteristics created from Felice Catalog are placed.
            // Existing characteristic fields may live on any tab.
            'characteristics_form_tab' => 64,

            // Server-to-server exchange with felice.ru. Product/category data stay native;
            // this token only authorises a read-only JSON projection of assigned fields.
            'site_sync_enabled' => 1,
            'site_sync_token' => '',
            'site_sync_max_ids' => 500,
            // Comma-separated internal group keys excluded from website export.
            // Excluding a top-level category automatically excludes all child subcategories.
            'site_sync_excluded_groups' => '',
            'retail_price_field' => 943,
            'description_field' => 249,
            'extra_photo_field' => 952,
            // Optional entity-AJAX field on entity 27 that points to other products (27).
            // Values are exported to OpenCart standard product_related relations.
            'recommended_products_field' => 0,
            'category_include_subcategories_field' => 1038,
            'customer_entity' => 33,
            'customer_name_field' => 0, 'customer_firstname_field' => 0, 'customer_lastname_field' => 0,
            'customer_email_field' => 0, 'customer_phone_field' => 0, 'customer_address_field' => 0, 'customer_city_field' => 0, 'customer_postcode_field' => 0, 'customer_discount_field' => 488,
            'order_customer_field' => 528, 'order_number_field' => 0, 'order_total_field' => 0, 'order_delivery_field' => 0, 'order_payment_field' => 0, 'order_comment_field' => 0, 'order_address_field' => 0,
            'order_line_product_field' => 602, 'order_line_qty_field' => 606, 'order_line_base_price_field' => 607, 'order_line_sale_price_field' => 622, 'order_line_discount_field' => 624,
        );
    }

    public static function config()
    {
        if (self::$config_cache !== null) return self::$config_cache;
        $cfg = self::defaults();
        $q = db_query("SELECT configuration_value FROM app_configuration WHERE configuration_name='" . db_input(self::CONFIG_KEY) . "' LIMIT 1");
        if ($row = db_fetch_array($q)) {
            $saved = json_decode($row['configuration_value'], true);
            if (is_array($saved)) {
                foreach ($cfg as $k => $v) if (array_key_exists($k, $saved)) $cfg[$k] = $saved[$k];
            }
        }

        // 0.8.4: the user's native group-image fields are 25/1094 and 26/1095.
        // Older saved configs contain explicit zeroes, so defaults alone would not activate them.
        // Auto-select only when the expected field really exists on the configured entity and is an image field.
        foreach (array('category_image_field'=>array((int)$cfg['legacy_category_entity'],1094),
                       'subcategory_image_field'=>array((int)$cfg['legacy_subcategory_entity'],1095)) as $key=>$spec) {
            if (!empty($cfg[$key])) continue;
            $entity=(int)$spec[0];$candidate=(int)$spec[1];$fields=self::fields($entity);
            if (isset($fields[$candidate]) && in_array((string)($fields[$candidate]['type']??''),array('fieldtype_image','fieldtype_image_ajax'),true)) {
                $cfg[$key]=$candidate;
            }
        }
        // The Felice production schema uses exactly 27/912 for «Рекомендуемые товары».
        // If that field is valid, it is the single source for site sync, AVK and the product workspace.
        $allFields=self::fields(27);
        $field912=$allFields[912]??null;
        if($field912 && (string)($field912['type']??'')==='fieldtype_entity_ajax'){
            $fc=json_decode((string)($field912['configuration']??''),true);
            if(is_array($fc) && (int)($fc['entity_id']??0)===27)$cfg['recommended_products_field']=912;
        }
        if(empty($cfg['recommended_products_field']))foreach($allFields as $fid=>$f){
            if((string)($f['type']??'')!=='fieldtype_entity_ajax')continue;$fc=json_decode((string)($f['configuration']??''),true);
            if(!is_array($fc)||(int)($fc['entity_id']??0)!==27)continue;$nm=trim(mb_strtolower((string)($f['name']??''),'UTF-8'));
            if(in_array($nm,array('рекомендуемые товары','рекомендуемые'),true)){$cfg['recommended_products_field']=(int)$fid;break;}
        }
        self::$config_cache = $cfg;
        return $cfg;
    }

    public static function save_config($raw)
    {
        global $app_user;
        if (empty($app_user['id']) || (int)$app_user['group_id'] !== 0) throw new RuntimeException('Только администратор может менять настройки каталога.');
        if (!is_array($raw)) throw new InvalidArgumentException('Некорректные настройки.');
        // Preserve settings that may live on a different setup tab/form.
        // Each setup form posts only the fields it edits.
        $cfg = self::config();

        $id_keys = array(
            'product_entity','name_field','article_field','photo_field','manufacturer_field','unit_field','price_field',
            'stock_field_1','stock_field_2','stock1_onhand_field','stock1_reserved_field','stock2_onhand_field','stock2_reserved_field',
            'legacy_category_field','legacy_subcategory_field','legacy_category_entity','legacy_category_name_field',
            'legacy_subcategory_entity','legacy_subcategory_name_field','category_image_field','subcategory_image_field','retail_price_field','description_field','extra_photo_field','recommended_products_field','category_include_subcategories_field','customer_entity','customer_name_field','customer_firstname_field','customer_lastname_field','customer_email_field','customer_phone_field','customer_address_field','customer_city_field','customer_postcode_field','customer_discount_field','order_customer_field','order_number_field','order_total_field','order_delivery_field','order_payment_field','order_comment_field','order_address_field','order_line_product_field','order_line_qty_field','order_line_base_price_field','order_line_sale_price_field','order_line_discount_field'
        );
        foreach ($id_keys as $k) {
            $cfg[$k] = self::id(isset($raw[$k]) ? (string)$raw[$k] : (string)$cfg[$k], true);
        }
        if ((int)$cfg['product_entity'] !== 27) throw new InvalidArgumentException('Felice Catalog рассчитан на номенклатуру в сущности 27.');
        if (!$cfg['name_field']) throw new InvalidArgumentException('Поле наименования обязательно.');

        foreach (array('name_field','article_field','photo_field','manufacturer_field','unit_field','price_field','stock_field_1','stock_field_2','stock1_onhand_field','stock1_reserved_field','stock2_onhand_field','stock2_reserved_field','legacy_category_field','legacy_subcategory_field') as $key) {
            if ($cfg[$key] && !self::field_exists(27, $cfg[$key])) throw new InvalidArgumentException('Поле 27/' . $cfg[$key] . ' не найдено.');
        }
        if (!empty($cfg['recommended_products_field'])) {
            $rfid=(int)$cfg['recommended_products_field'];$rfields=self::fields(27);$rf=$rfields[$rfid]??null;
            if(!$rf) throw new InvalidArgumentException('Поле рекомендуемых товаров 27/'.$rfid.' не найдено.');
            if((string)($rf['type']??'')!=='fieldtype_entity_ajax') throw new InvalidArgumentException('Поле рекомендуемых товаров должно иметь тип «Сущность AJAX».');
            $rcfg=json_decode((string)($rf['configuration']??''),true);
            if(!is_array($rcfg)||(int)($rcfg['entity_id']??0)!==27) throw new InvalidArgumentException('Поле рекомендуемых товаров должно ссылаться на сущность 27 «Номенклатура».');
        }
        if ($cfg['legacy_category_name_field'] && !self::field_exists($cfg['legacy_category_entity'], $cfg['legacy_category_name_field'])) throw new InvalidArgumentException('Поле названия штатной категории не найдено.');
        if ($cfg['legacy_subcategory_name_field'] && !self::field_exists($cfg['legacy_subcategory_entity'], $cfg['legacy_subcategory_name_field'])) throw new InvalidArgumentException('Поле названия штатной подкатегории не найдено.');
        foreach (array('category_image_field'=>$cfg['legacy_category_entity'],'subcategory_image_field'=>$cfg['legacy_subcategory_entity']) as $key=>$entity) {
            $fid=(int)$cfg[$key]; if(!$fid) continue;
            $fields=self::fields((int)$entity);
            if(!isset($fields[$fid])) throw new InvalidArgumentException('Поле изображения группы не найдено: '.(int)$entity.'/'.$fid.'.');
            if(!in_array((string)$fields[$fid]['type'],array('fieldtype_image','fieldtype_image_ajax'),true)) throw new InvalidArgumentException('Поле '.(int)$entity.'/'.$fid.' должно иметь тип изображения.');
        }

        foreach (array('label_name','label_article','label_manufacturer','label_price','label_stock1','label_stock2','menu_title') as $k) {
            $v = trim(preg_replace('/\s+/u',' ',isset($raw[$k]) ? (string)$raw[$k] : (string)$cfg[$k]));
            if ($v === '') $v = (string)self::defaults()[$k];
            if ((function_exists('mb_strlen') ? mb_strlen($v,'UTF-8') : strlen($v)) > 80) throw new InvalidArgumentException('Слишком длинное название колонки или пункта меню.');
            $cfg[$k] = $v;
        }

        $mode = isset($raw['menu_mode']) ? (string)$raw['menu_mode'] : $cfg['menu_mode'];
        if (!in_array($mode,array('native','before','after','end'),true)) throw new InvalidArgumentException('Некорректный режим меню.');
        $cfg['menu_mode'] = $mode;

        $safe_raw = isset($raw['safe_delete_entities']) ? (string)$raw['safe_delete_entities'] : $cfg['safe_delete_entities'];
        $safe = array();
        foreach (preg_split('/[^0-9]+/',$safe_raw) as $v) if ($v !== '') {
            $n = self::id($v);
            if (!isset($safe[$n])) $safe[$n] = true;
        }
        if (count($safe) > 50) throw new InvalidArgumentException('Слишком много сущностей в списке безопасного удаления.');
        $cfg['safe_delete_entities'] = implode(',',array_keys($safe));

        if (array_key_exists('site_sync_enabled',$raw)) $cfg['site_sync_enabled'] = !empty($raw['site_sync_enabled']) ? 1 : 0;
        if (array_key_exists('site_sync_token',$raw)) {
            $tok=trim((string)$raw['site_sync_token']);
            if ($tok!=='' && !preg_match('/^[a-f0-9]{64}$/D',$tok)) throw new InvalidArgumentException('Некорректный токен синхронизации сайта.');
            $cfg['site_sync_token']=$tok;
        }
        if (array_key_exists('inventory_weight_storage_unit',$raw)) {
            $wu=(string)$raw['inventory_weight_storage_unit'];
            if(!in_array($wu,['','g','kg'],true))throw new InvalidArgumentException('Выберите единицу поля 717: г или кг.');
            if($wu!==''&&!self::inv_weight_schema())throw new InvalidArgumentException('Поле 27/717 «Вес» отсутствует или не является сохраняемым числовым/текстовым полем.');
            if($wu!==($cfg['inventory_weight_storage_unit']??'')&&self::table_exists(self::INV_ROW)&&self::table_column_exists(self::INV_ROW,'weight_storage_unit')&&db_fetch_array(db_query('SELECT r.product_id FROM '.self::INV_ROW.' r JOIN '.self::INV_DOC." d ON d.id=r.inventory_id WHERE d.status='draft' AND r.weight_storage_unit<>'' LIMIT 1")))throw new RuntimeException('Есть незавершённые ведомости с введённым весом. Завершите их или очистите измерения перед изменением единицы поля 717.');
            $cfg['inventory_weight_storage_unit']=$wu;
        }
        $cfg['site_sync_max_ids']=500;
        $cfg['version'] = 8;

        $data = array('configuration_name'=>self::CONFIG_KEY,'configuration_value'=>json_encode($cfg, JSON_UNESCAPED_UNICODE));
        $q = db_query("SELECT configuration_name FROM app_configuration WHERE configuration_name='" . db_input(self::CONFIG_KEY) . "' LIMIT 1");
        if (db_fetch_array($q)) db_perform('app_configuration', $data, 'update', "configuration_name='" . db_input(self::CONFIG_KEY) . "'");
        else db_perform('app_configuration', $data);
        self::$config_cache = null;
        return self::config();
    }

    public static function id($value, $zero = false)
    {
        if ((!is_int($value) && !is_string($value)) || !ctype_digit((string)$value)) throw new InvalidArgumentException('Некорректный идентификатор.');
        $n = (int)$value;
        if ($n < ($zero ? 0 : 1) || $n > 2147483647) throw new InvalidArgumentException('Некорректный идентификатор.');
        return $n;
    }

    public static function table_exists($table)
    {
        $q = db_query("SHOW TABLES LIKE '" . db_input($table) . "'");
        return (bool)db_fetch_array($q);
    }

    public static function installed()
    {
        // 0.5.0 has one source of truth for both hierarchy and characteristics:
        // categories are native 25/26 + 27/233/237, characteristics are native
        // fields of entity 27. Legacy Felice mirror/value tables are accepted
        // only long enough for the one-time Setup migration.
        foreach (array(self::TABLE_GROUPS,self::TABLE_PRODUCT_GROUPS,self::TABLE_ATTRIBUTES,self::TABLE_ATTRIBUTE_OPTIONS,self::TABLE_GROUP_ATTRIBUTES,self::TABLE_PRODUCT_VALUES) as $t) {
            if (self::table_exists($t)) return false;
        }
        foreach (array(self::TABLE_ACCESS,self::TABLE_AUDIT,self::TABLE_RECOMMENDED_QTY,self::TABLE_PRICE_ERRORS) as $t) if (!self::table_exists($t)) return false;
        return true;
    }

    public static function install()
    {
        global $app_user;
        if (empty($app_user['id']) || (int)$app_user['group_id'] !== 0) throw new RuntimeException('Только администратор может устанавливать структуру модуля.');
        $sql = array();
        $sql[] = "CREATE TABLE IF NOT EXISTS `" . self::TABLE_ACCESS . "` (
          `group_id` int(11) NOT NULL,
          `catalog_access` tinyint(1) NOT NULL DEFAULT 1,
          `create_product` tinyint(1) NOT NULL DEFAULT 0,
          `edit_product` tinyint(1) NOT NULL DEFAULT 0,
          `delete_product` tinyint(1) NOT NULL DEFAULT 0,
          `manage_groups` tinyint(1) NOT NULL DEFAULT 0,
          `move_products` tinyint(1) NOT NULL DEFAULT 0,
          `manage_attributes` tinyint(1) NOT NULL DEFAULT 0,
          `edit_attributes` tinyint(1) NOT NULL DEFAULT 0,
          `replace_product` tinyint(1) NOT NULL DEFAULT 0,
          `delete_linked_records` tinyint(1) NOT NULL DEFAULT 0,
          `updated_by` int(11) NOT NULL DEFAULT 0,
          `updated_at` int(11) NOT NULL DEFAULT 0,
          PRIMARY KEY (`group_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci";
        $sql[] = "CREATE TABLE IF NOT EXISTS `" . self::TABLE_AUDIT . "` (
          `id` int(11) NOT NULL AUTO_INCREMENT,
          `user_id` int(11) NOT NULL DEFAULT 0,
          `action` varchar(64) NOT NULL,
          `product_id` int(11) NOT NULL DEFAULT 0,
          `replacement_id` int(11) NOT NULL DEFAULT 0,
          `details` mediumtext NOT NULL,
          `created_at` int(11) NOT NULL DEFAULT 0,
          PRIMARY KEY (`id`),
          KEY `product_time` (`product_id`,`created_at`),
          KEY `action_time` (`action`,`created_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci";
        $sql[] = "CREATE TABLE IF NOT EXISTS `" . self::TABLE_RECOMMENDED_QTY . "` (
          `product_id` int(11) NOT NULL,
          `related_product_id` int(11) NOT NULL,
          `quantity_per_unit` decimal(30,8) DEFAULT NULL,
          `updated_by` int(11) NOT NULL DEFAULT 0,
          `updated_at` int(11) NOT NULL DEFAULT 0,
          PRIMARY KEY (`product_id`,`related_product_id`),
          KEY `related_product` (`related_product_id`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci";
        $sql[] = "CREATE TABLE IF NOT EXISTS `" . self::TABLE_PRICE_ERRORS . "` (
          `id` int(11) unsigned NOT NULL AUTO_INCREMENT,
          `diagnostic_code` varchar(24) NOT NULL,
          `user_id` int(11) NOT NULL DEFAULT 0,
          `operation` varchar(64) NOT NULL DEFAULT 'pdf',
          `stage` varchar(64) NOT NULL DEFAULT '',
          `error_type` varchar(160) NOT NULL DEFAULT '',
          `message` text NOT NULL,
          `file` varchar(700) NOT NULL DEFAULT '',
          `line` int(11) NOT NULL DEFAULT 0,
          `trace` mediumtext NOT NULL,
          `context` mediumtext NOT NULL,
          `php_version` varchar(40) NOT NULL DEFAULT '',
          `created_at` int(11) NOT NULL DEFAULT 0,
          `resolved` tinyint(1) NOT NULL DEFAULT 0,
          `resolved_by` int(11) NOT NULL DEFAULT 0,
          `resolved_at` int(11) NOT NULL DEFAULT 0,
          PRIMARY KEY (`id`),
          KEY `diagnostic_code` (`diagnostic_code`),
          KEY `created_at` (`created_at`),
          KEY `resolved_time` (`resolved`,`created_at`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci";
        foreach ($sql as $q) db_query($q);
        self::inv_install();
        self::inv_guard_install();

        $q = db_query("SELECT configuration_name FROM app_configuration WHERE configuration_name='" . db_input(self::CONFIG_KEY) . "' LIMIT 1");
        if (!db_fetch_array($q)) {
            $initial=self::defaults();$initial['site_sync_token']=self::new_site_sync_token();
            db_perform('app_configuration', array('configuration_name'=>self::CONFIG_KEY,'configuration_value'=>json_encode($initial, JSON_UNESCAPED_UNICODE)));
        } else {
            self::$config_cache = null;
            $merged = self::config();
            $merged['version'] = 12;
            if (empty($merged['characteristics_form_tab'])) {
                $tabs=self::form_tabs(27); if($tabs) $merged['characteristics_form_tab']=(int)array_key_first($tabs);
            }
            if (empty($merged['site_sync_token'])) $merged['site_sync_token']=self::new_site_sync_token();
            $merged['site_sync_enabled']=isset($merged['site_sync_enabled'])?!empty($merged['site_sync_enabled']):1;
            $merged['site_sync_max_ids']=500;
            db_perform('app_configuration',array('configuration_value'=>json_encode($merged,JSON_UNESCAPED_UNICODE)),'update',"configuration_name='".db_input(self::CONFIG_KEY)."'");
        }
        self::$config_cache = null;

        // Ordering is deliberate. 0.4 first makes category IDs native; then 0.5
        // converts the old Felice-only characteristic definitions/values into
        // real fields of entity 27 and finally drops the four old attribute tables.
        $tree=self::migrate_shadow_groups();
        $attrs=self::migrate_legacy_attributes_to_native();
        return array('tree'=>$tree,'characteristics'=>$attrs);
    }

    public static function fields($entity = 27)
    {
        if (self::$fields_cache === null) self::$fields_cache = array();
        $entity = (int)$entity;
        if (!isset(self::$fields_cache[$entity])) {
            $out = array();
            $q = db_query('SELECT * FROM app_fields WHERE entities_id=' . $entity . ' ORDER BY sort_order,name,id');
            while ($f = db_fetch_array($q)) $out[(int)$f['id']] = $f;
            self::$fields_cache[$entity] = $out;
        }
        return self::$fields_cache[$entity];
    }

    public static function image_fields($entity)
    {
        $out=array();
        foreach(self::fields((int)$entity) as $id=>$f) if(in_array((string)($f['type']??''),array('fieldtype_image','fieldtype_image_ajax'),true)) $out[(int)$id]=$f;
        return $out;
    }

    public static function field_exists($entity, $field)
    {
        $f = self::fields($entity);
        return isset($f[(int)$field]);
    }

    public static function form_tabs($entity = 27)
    {
        $out=array();
        if(!self::table_exists('app_forms_tabs')) return $out;
        $q=db_query('SELECT id,name FROM app_forms_tabs WHERE entities_id='.(int)$entity.' ORDER BY sort_order,id');
        while($r=db_fetch_array($q)) $out[(int)$r['id']]=(string)$r['name'];
        return $out;
    }

    public static function form_tab_exists($entity,$tab_id)
    {
        if(!(int)$tab_id) return false;
        $tabs=self::form_tabs((int)$entity);
        return isset($tabs[(int)$tab_id]);
    }

    /**
     * All characteristics created from Felice Catalog belong to the native
     * entity-27 form tab «Технические данные». We resolve the tab by name so
     * its numeric ID may safely differ between installations.
     */
    public static function technical_data_tab()
    {
        $tabs=self::form_tabs(27);
        foreach($tabs as $id=>$name){
            $n=self::normalize_characteristic_name($name);
            if($n==='технические данные') return array('id'=>(int)$id,'name'=>(string)$name,'found'=>true);
        }
        foreach($tabs as $id=>$name){
            $n=self::normalize_characteristic_name($name);
            if(strpos($n,'техническ')!==false && strpos($n,'данн')!==false)
                return array('id'=>(int)$id,'name'=>(string)$name,'found'=>true);
        }
        return array('id'=>0,'name'=>'Технические данные','found'=>false);
    }

    private static function reset_fields_cache()
    {
        self::$fields_cache=null;
    }

    /**
     * Do not include modules/items/module_top.php from inside this class.
     * In PHP an included file inherits the current function scope; Rukovoditel's
     * module_top.php expects the normal global controller scope and may redirect
     * a valid plugin request to dashboard/page_not_found.  All catalogue queries
     * below pass entity 27 explicitly and perform their own access checks, so a
     * synthetic items context is neither required nor desirable.
     */
    public static function product_context()
    {
        return;
    }

    public static function can_view()
    {
        global $app_user;
        if (empty($app_user['id'])) return false;
        $schema = users::get_entities_access_schema(27, $app_user['group_id']);
        $native = users::has_access('view', $schema) || users::has_access('view_assigned', $schema);
        if (!$native) return false;
        $rights = self::rights((int)$app_user['group_id']);
        return !empty($rights['catalog_access']);
    }

    public static function can_manage()
    {
        return self::can('manage_groups') || self::can('move_products') || self::can('manage_attributes') || self::can('edit_attributes');
    }

    public static function permission_keys()
    {
        return array(
            'catalog_access'=>'Доступ к Felice Catalog',
            'create_product'=>'Создание товаров',
            'edit_product'=>'Редактирование карточек товаров',
            'delete_product'=>'Удаление товаров',
            'manage_groups'=>'Создание / переименование / перемещение папок',
            'move_products'=>'Перемещение товаров по папкам',
            'manage_attributes'=>'Создание и назначение характеристик',
            'edit_attributes'=>'Редактирование значений характеристик товара',
            'replace_product'=>'Замена удаляемого товара в связанных записях',
            'delete_linked_records'=>'Удаление товара вместе со связанными записями',
            'inventory_view'=>'Инвентаризация: просмотр, печать ведомостей и ячеек',
            'inventory_count'=>'Инвентаризация: создание и ввод фактических остатков',
            'inventory_approve'=>'Инвентаризация: подтверждение, коррекция, отмена и удаление неподтверждённых'
        );
    }

    private static function native_entity_right($action, $group_id)
    {
        $schema = users::get_entities_access_schema(27, (int)$group_id);
        if ($action === 'view') return users::has_access('view',$schema) || users::has_access('view_assigned',$schema);
        return users::has_access($action,$schema);
    }

    public static function default_rights($group_id)
    {
        $group_id = (int)$group_id;
        if ($group_id === 0) {
            $out=array(); foreach(self::permission_keys() as $k=>$v)$out[$k]=true; return $out;
        }
        $view=self::native_entity_right('view',$group_id);
        $create=self::native_entity_right('create',$group_id);
        $update=self::native_entity_right('update',$group_id);
        $delete=self::native_entity_right('delete',$group_id);
        return array(
            'catalog_access'=>$view,
            'create_product'=>$create,
            'edit_product'=>$update,
            'delete_product'=>$delete,
            'manage_groups'=>$update,
            'move_products'=>$update,
            'manage_attributes'=>$update,
            'edit_attributes'=>$update,
            'replace_product'=>$delete && $update,
            'delete_linked_records'=>false,
            'inventory_view'=>false, 'inventory_count'=>false, 'inventory_approve'=>false,
        );
    }

    public static function rights($group_id = null)
    {
        global $app_user;
        if ($group_id === null) $group_id = isset($app_user['group_id']) ? (int)$app_user['group_id'] : -1;
        $group_id=(int)$group_id;
        if ($group_id === 0) return self::default_rights(0);
        $out=self::default_rights($group_id);
        if ($group_id < 0 || !self::table_exists(self::TABLE_ACCESS)) return $out;
        $q=db_query('SELECT * FROM '.self::TABLE_ACCESS.' WHERE group_id='.$group_id.' LIMIT 1');
        if($r=db_fetch_array($q)) foreach(self::permission_keys() as $k=>$label) if(isset($r[$k])) $out[$k]=!empty($r[$k]);
        return $out;
    }

    public static function can($permission)
    {
        global $app_user;
        $keys = self::permission_keys();
        if (empty($app_user['id']) || !isset($keys[$permission])) return false;
        if ((int)$app_user['group_id'] === 0) return true;
        $r=self::rights((int)$app_user['group_id']);
        if (empty($r['catalog_access']) || empty($r[$permission])) return false;
        if ($permission==='create_product') return self::native_entity_right('create',$app_user['group_id']);
        if ($permission==='edit_product') return self::native_entity_right('update',$app_user['group_id']);
        if ($permission==='delete_product' || $permission==='replace_product' || $permission==='delete_linked_records') return self::native_entity_right('delete',$app_user['group_id']);
        return true;
    }

    public static function access_groups()
    {
        $out=array();
        if (!self::table_exists('app_access_groups')) return $out;
        $q=db_query('SELECT * FROM app_access_groups ORDER BY id');
        while($r=db_fetch_array($q)){
            $id=(int)$r['id']; if($id===0)continue;
            $name=''; foreach(array('name','group_name','title') as $k) if(isset($r[$k])&&trim((string)$r[$k])!==''){$name=trim((string)$r[$k]);break;}
            if($name==='')$name='Группа #'.$id;
            $out[$id]=$name;
        }
        return $out;
    }

    public static function save_access_matrix($matrix)
    {
        global $app_user;
        if(empty($app_user['id']) || (int)$app_user['group_id']!==0)throw new RuntimeException('Только администратор может менять права Felice Catalog.');
        if(!self::table_exists(self::TABLE_ACCESS))throw new RuntimeException('Сначала нажмите «Создать / проверить таблицы».');
        if(!is_array($matrix))$matrix=array();
        if(!self::inv_installed())foreach($matrix as $row)if(is_array($row)&&(!empty($row['inventory_view'])||!empty($row['inventory_count'])||!empty($row['inventory_approve'])))throw new RuntimeException('Сначала обновите структуру инвентаризации в разделе 1.');
        $groups=self::access_groups();
        db_query('START TRANSACTION');
        try{
            foreach($groups as $gid=>$name){
                $row=isset($matrix[$gid])&&is_array($matrix[$gid])?$matrix[$gid]:array();
                $data=array('group_id'=>(int)$gid,'updated_by'=>(int)$app_user['id'],'updated_at'=>time());
                foreach(self::permission_keys() as $k=>$label){if(strpos($k,'inventory_')===0 && !self::inv_installed())continue;$data[$k]=!empty($row[$k])?1:0;}
                $exists=db_fetch_array(db_query('SELECT group_id FROM '.self::TABLE_ACCESS.' WHERE group_id='.(int)$gid.' LIMIT 1'));
                if($exists)db_perform(self::TABLE_ACCESS,$data,'update','group_id='.(int)$gid);else db_perform(self::TABLE_ACCESS,$data);
            }
            db_query('COMMIT');
        }catch(Throwable $e){db_query('ROLLBACK');throw $e;}
    }

    public static function column_labels()
    {
        $c=self::config();
        return array('name'=>(string)$c['label_name'],'article'=>(string)$c['label_article'],'manufacturer'=>(string)$c['label_manufacturer'],
            'price'=>(string)$c['label_price'],'stock1'=>(string)$c['label_stock1'],'stock2'=>(string)$c['label_stock2']);
    }

    private static function user_store()
    {
        if (!class_exists('users_cfg') || !method_exists('users_cfg','get') || !method_exists('users_cfg','set')) return null;
        return new users_cfg();
    }

    public static function avk_basket_available()
    {
        if (!defined('AVAILABLE_PLUGINS')) return false;
        $plugins=array_filter(array_map('trim',explode(',',(string)AVAILABLE_PLUGINS)));
        return in_array('avk',$plugins,true) && file_exists('plugins/avk/modules/avk/views/index.php');
    }

    private static function supported_column_field($field)
    {
        if (!is_array($field) || empty($field['id']) || empty($field['type'])) return false;
        $types=array(
            'fieldtype_input','fieldtype_textarea','fieldtype_input_numeric','fieldtype_input_masked',
            'fieldtype_formula','fieldtype_dropdown','fieldtype_dropdown_multiple','fieldtype_checkboxes',
            'fieldtype_radioboxes','fieldtype_stages','fieldtype_boolean','fieldtype_input_date',
            'fieldtype_input_datetime','fieldtype_input_date_extra','fieldtype_entity','fieldtype_entity_ajax',
            'fieldtype_image','fieldtype_image_ajax'
        );
        return in_array((string)$field['type'],$types,true);
    }

    public static function available_columns()
    {
        $c=self::config();
        $labels=self::column_labels();
        $out=array();
        // System record ID is not a regular field_* value, so expose it explicitly.
        // It can be enabled from the personal column chooser, resized and sorted.
        $out['id']=array('key'=>'id','name'=>'ID','kind'=>'number','width'=>82,'builtin'=>true,'system'=>true);
        if ((int)$c['photo_field'] && self::visible((int)$c['photo_field']))
            $out['photo']=array('key'=>'photo','name'=>'Изображение','kind'=>'image','width'=>58,'builtin'=>true,'field_id'=>(int)$c['photo_field']);
        if ((int)$c['name_field'] && self::visible((int)$c['name_field']))
            $out['name']=array('key'=>'name','name'=>$labels['name'],'kind'=>'text','width'=>340,'builtin'=>true,'field_id'=>(int)$c['name_field']);
        if ((int)$c['article_field'] && self::visible((int)$c['article_field']))
            $out['article']=array('key'=>'article','name'=>$labels['article'],'kind'=>'text','width'=>135,'builtin'=>true,'field_id'=>(int)$c['article_field']);
        if ((int)$c['manufacturer_field'] && self::visible((int)$c['manufacturer_field']))
            $out['manufacturer']=array('key'=>'manufacturer','name'=>$labels['manufacturer'],'kind'=>'text','width'=>155,'builtin'=>true,'field_id'=>(int)$c['manufacturer_field']);
        if ((int)$c['stock_field_1'] === 0 || self::visible((int)$c['stock_field_1']))
            $out['stock1']=array('key'=>'stock1','name'=>$labels['stock1'],'kind'=>'number','width'=>150,'builtin'=>true);
        if ((int)$c['stock_field_2'] === 0 || self::visible((int)$c['stock_field_2']))
            $out['stock2']=array('key'=>'stock2','name'=>$labels['stock2'],'kind'=>'number','width'=>150,'builtin'=>true,'warehouse_id'=>6);

        // 0.10.24: expose every native warehouse as an optional catalogue column.
        // Warehouses 1 and 6 keep their legacy stock1/stock2 keys when those
        // historical columns are available. If they are hidden by field rights,
        // the same warehouses still remain selectable as warehouse_1/warehouse_6.
        foreach(self::warehouse_options() as $warehouseId=>$warehouse){
            $warehouseId=(int)$warehouseId;if($warehouseId<1)continue;
            if($warehouseId===1 && isset($out['stock1'])){$out['stock1']['warehouse_id']=1;continue;}
            if($warehouseId===6 && isset($out['stock2'])){$out['stock2']['warehouse_id']=6;continue;}
            $warehouseName=(string)($warehouse['name']??('Склад #'.$warehouseId));
            if(empty($warehouse['active']))$warehouseName.=' · неактивен';
            $key='warehouse_'.$warehouseId;
            $out[$key]=array('key'=>$key,'name'=>'Остаток · '.$warehouseName,'kind'=>'number','width'=>150,'builtin'=>true,'warehouse_id'=>$warehouseId);
        }
        if ((int)$c['price_field'] && self::visible((int)$c['price_field']))
            $out['price']=array('key'=>'price','name'=>$labels['price'],'kind'=>'number','width'=>128,'builtin'=>true,'field_id'=>(int)$c['price_field']);
        if (self::inv_can() && self::inv_installed() && self::visible(247) && self::inv_location_schema()['ready'])
            $out['locations']=array('key'=>'locations','name'=>'Ячейки хранения','kind'=>'text','width'=>200,'builtin'=>true);
        if (self::avk_basket_available())
            $out['cart']=array('key'=>'cart','name'=>'Корзина','kind'=>'cart','width'=>72,'builtin'=>true);

        $mapped=array();
        foreach(array('name_field','article_field','photo_field','manufacturer_field','price_field') as $k) if((int)$c[$k])$mapped[(int)$c[$k]]=true;
        foreach(self::fields(27) as $id=>$f){
            $id=(int)$id;
            if(isset($mapped[$id]) || !self::visible($id) || !self::supported_column_field($f))continue;
            $kind=in_array((string)$f['type'],array('fieldtype_image','fieldtype_image_ajax'),true)?'image':
                ((string)$f['type']==='fieldtype_input_numeric' || (string)$f['type']==='fieldtype_formula'?'number':'text');
            $name=self::plain(isset($f['name'])?$f['name']:''); if($name==='')$name='Поле #'.$id;
            $out['f_'.$id]=array('key'=>'f_'.$id,'name'=>$name,'kind'=>$kind,'width'=>$kind==='image'?58:145,'builtin'=>false,'field_id'=>$id);
        }
        return $out;
    }

    public static function default_user_columns($available=null)
    {
        if($available===null)$available=self::available_columns();
        $wanted=array('photo','name','article','manufacturer','stock1','stock2','price','cart');
        $out=array();foreach($wanted as $k)if(isset($available[$k]))$out[]=$k;
        if(!$out && $available){foreach($available as $k=>$v){$out[]=$k;break;}}
        return $out;
    }

    public static function user_columns($available=null)
    {
        if($available===null)$available=self::available_columns();
        $store=self::user_store(); if(!$store)return self::default_user_columns($available);
        $raw=$store->get(self::USER_COLUMNS_KEY,'');
        if(!is_string($raw) || $raw==='')return self::default_user_columns($available);
        $data=json_decode($raw,true); if(!is_array($data))return self::default_user_columns($available);
        $out=array();
        foreach($data as $key){
            if(!is_string($key) || !preg_match('/^(?:id|photo|name|article|manufacturer|stock1|stock2|price|cart|warehouse_[1-9][0-9]{0,9}|f_[1-9][0-9]{0,9})$/D',$key))continue;
            if(isset($available[$key]) && !in_array($key,$out,true))$out[]=$key;
            if(count($out)>=30)break;
        }
        return $out?:self::default_user_columns($available);
    }

    public static function save_user_columns($columns)
    {
        if(!is_array($columns) || count($columns)<1 || count($columns)>30)throw new InvalidArgumentException('Выберите от 1 до 30 колонок.');
        $available=self::available_columns();$out=array();
        foreach($columns as $key){
            if(!is_string($key) || !isset($available[$key]))throw new InvalidArgumentException('Колонка недоступна. Обновите окно настройки.');
            if(!in_array($key,$out,true))$out[]=$key;
        }
        if(!$out)throw new InvalidArgumentException('Нужно оставить хотя бы одну колонку.');
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        $store->set(self::USER_COLUMNS_KEY,json_encode($out,JSON_UNESCAPED_UNICODE));
        return $out;
    }

    public static function user_column_widths($available=null)
    {
        if($available===null)$available=self::available_columns();
        $store=self::user_store();if(!$store)return array();
        $raw=$store->get(self::USER_COLUMN_WIDTHS_KEY,'');
        if(!is_string($raw) || $raw==='')return array();
        $data=json_decode($raw,true);if(!is_array($data))return array();
        $out=array();
        foreach($data as $key=>$width){
            if(!is_string($key) || !isset($available[$key]))continue;
            if(!is_int($width) && !is_string($width) && !is_float($width))continue;
            $width=(int)$width;if($width<48 || $width>900)continue;
            $out[$key]=$width;
            if(count($out)>=50)break;
        }
        return $out;
    }

    public static function save_user_column_width($key,$width)
    {
        $key=is_string($key)?trim($key):'';$width=(int)$width;
        $available=self::available_columns();
        if($key==='' || !isset($available[$key]))throw new InvalidArgumentException('Колонка недоступна. Обновите страницу.');
        if($width<48 || $width>900)throw new InvalidArgumentException('Ширина колонки должна быть от 48 до 900 пикселей.');
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        $widths=self::user_column_widths($available);$widths[$key]=$width;
        $store->set(self::USER_COLUMN_WIDTHS_KEY,json_encode($widths,JSON_UNESCAPED_UNICODE));
        return $widths;
    }

    public static function save_user_column_widths($widths)
    {
        if(!is_array($widths) || count($widths)<1 || count($widths)>50)throw new InvalidArgumentException('Некорректный набор ширин колонок.');
        $available=self::available_columns();$out=array();
        foreach($widths as $key=>$width){
            if(!is_string($key) || !isset($available[$key]))throw new InvalidArgumentException('Колонка недоступна. Обновите страницу.');
            if(!is_int($width) && !is_string($width) && !is_float($width))throw new InvalidArgumentException('Некорректная ширина колонки.');
            $width=(int)$width;if($width<48 || $width>900)throw new InvalidArgumentException('Ширина колонки должна быть от 48 до 900 пикселей.');
            $out[$key]=$width;
        }
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        // Auto-fit is also a reset: obsolete widths of hidden/removed columns are discarded.
        $store->set(self::USER_COLUMN_WIDTHS_KEY,json_encode($out,JSON_UNESCAPED_UNICODE));
        return $out;
    }

    public static function reset_user_column_widths()
    {
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        $store->set(self::USER_COLUMN_WIDTHS_KEY,'{}');
        return array();
    }

    public static function public_columns($available=null,$keys=null)
    {
        if($available===null)$available=self::available_columns();
        if($keys===null)$keys=self::user_columns($available);
        $widths=self::user_column_widths($available);
        $out=array();foreach($keys as $key)if(isset($available[$key])){
            $c=$available[$key];unset($c['field']);
            if(isset($widths[$key]))$c['width']=(int)$widths[$key];
            $out[]=$c;
        }
        return $out;
    }

    public static function tree_state()
    {
        $store=self::user_store();if(!$store)return array('collapsed'=>array());
        $raw=$store->get(self::USER_TREE_KEY,'');$data=json_decode((string)$raw,true);
        if(!is_array($data))return array('collapsed'=>array());
        $collapsed=isset($data['collapsed'])&&is_array($data['collapsed'])?$data['collapsed']:array();$out=array();
        foreach($collapsed as $id){
            if((is_int($id)||is_string($id))&&ctype_digit((string)$id)&&(int)$id>0)$out[(int)$id]=(int)$id;
            if(count($out)>=5000)break;
        }
        return array('collapsed'=>array_values($out));
    }

    public static function save_tree_state($collapsed)
    {
        if(!is_array($collapsed) || count($collapsed)>5000)throw new InvalidArgumentException('Некорректное состояние дерева.');
        $groups=self::groups_flat();$out=array();
        foreach($collapsed as $id){
            if((!is_int($id)&&!is_string($id)) || !ctype_digit((string)$id) || (int)$id<1)continue;
            $id=(int)$id;if(isset($groups[$id]))$out[$id]=$id;
        }
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        $store->set(self::USER_TREE_KEY,json_encode(array('collapsed'=>array_values($out)),JSON_UNESCAPED_UNICODE));
        return array_values($out);
    }

    public static function user_preferences()
    {
        $defaults=array('hide_empty_groups_on_filter'=>false);
        $store=self::user_store();if(!$store)return $defaults;
        $raw=$store->get(self::USER_PREFS_KEY,'');if(!is_string($raw)||$raw==='')return $defaults;
        $data=json_decode($raw,true);if(!is_array($data))return $defaults;
        return array('hide_empty_groups_on_filter'=>!empty($data['hide_empty_groups_on_filter']));
    }

    public static function save_user_preferences($prefs)
    {
        if(!is_array($prefs))throw new InvalidArgumentException('Некорректные настройки пользователя.');
        $clean=array('hide_empty_groups_on_filter'=>!empty($prefs['hide_empty_groups_on_filter']));
        $store=self::user_store();if(!$store)throw new RuntimeException('Ядро CRM не поддерживает сохранение личных настроек.');
        $store->set(self::USER_PREFS_KEY,json_encode($clean,JSON_UNESCAPED_UNICODE));
        return $clean;
    }

    public static function access_sql()
    {
        return items::add_access_query(27, '') . records_visibility::add_access_query(27) . items::add_access_query_for_parent_entities(27);
    }

    /**
     * IDs of accessible products that belong to the warehouse programme (27/953 = true).
     * Used by the global UI decorator so the marker is consistent on native CRM pages
     * and in custom product pickers without patching the Rukovoditel core.
     */
    public static function warehouse_program_ids()
    {
        if (self::$warehouse_program_ids_cache !== null) return self::$warehouse_program_ids_cache;
        $ids=array();
        if (!self::field_exists(27,self::WAREHOUSE_PROGRAM_FIELD)) {
            self::$warehouse_program_ids_cache=$ids;
            return $ids;
        }
        $sql="SELECT e.id FROM app_entity_27 e WHERE LOWER(TRIM(COALESCE(e.field_".self::WAREHOUSE_PROGRAM_FIELD.",'')))='true'".self::access_sql()." ORDER BY e.id";
        $q=db_query($sql);
        while($r=db_fetch_array($q)) { $id=(int)($r['id']??0); if($id>0)$ids[]=$id; }
        self::$warehouse_program_ids_cache=$ids;
        return $ids;
    }

    public static function warehouse_program_flag($row)
    {
        if(!is_array($row))return false;
        $v=strtolower(trim((string)($row['field_'.self::WAREHOUSE_PROGRAM_FIELD]??'')));
        return $v==='true'||$v==='1'||$v==='yes'||$v==='да';
    }

    public static function fields_access()
    {
        global $app_user, $current_entity_id, $roles_fields_acccess_schema;

        // Public server-to-server API runs without a CRM user session.
        // In that context there is no group_id and configured API fields must
        // remain readable after successful token authentication. Returning an
        // empty restriction schema means "no per-user field restrictions".
        // This also prevents PHP warnings from corrupting the JSON response.
        if (!is_array($app_user) || !array_key_exists('group_id', $app_user)) {
            return array();
        }

        $schema = users::get_fields_access_schema(27, (int)$app_user['group_id']);
        if (!is_array($schema)) $schema = array();
        if ((int)(isset($current_entity_id) ? $current_entity_id : 0) === 27 && isset($roles_fields_acccess_schema) && is_array($roles_fields_acccess_schema)) {
            $schema = $roles_fields_acccess_schema + $schema;
        }
        return $schema;
    }

    public static function visible($field)
    {
        $schema = self::fields_access();
        return (!isset($schema[(int)$field]) || $schema[(int)$field] !== 'hide');
    }

    public static function editable($field)
    {
        // Native Rukovoditel field access uses an empty restriction for editable
        // fields. Any non-empty restriction (including view-only/hide) must not
        // be turned into write permission by Felice Catalog.
        $schema = self::fields_access();
        return (!isset($schema[(int)$field]) || $schema[(int)$field] === '');
    }

    public static function formula_select(array $fields)
    {
        if (!class_exists('fieldtype_formula') || !is_callable(array('fieldtype_formula','prepare_query_select'))) return '';
        $ids = array();
        foreach ($fields as $f) if ((int)$f > 0) $ids[] = (int)$f;
        $ids = array_values(array_unique($ids));
        if (!$ids) return '';
        try {
            $m = new ReflectionMethod('fieldtype_formula', 'prepare_query_select');
            if ($m->getNumberOfParameters() >= 4 && is_callable(array('fieldtype_formula','check_formula_query_needed'))) {
                return fieldtype_formula::prepare_query_select(27, '', false, array('fields_in_listing'=>implode(',', $ids)));
            }
            return fieldtype_formula::prepare_query_select(27, '', false);
        } catch (Throwable $e) {
            error_log('Felice Catalog formula: ' . $e->getMessage());
            return '';
        }
    }

    public static function plain($value)
    {
        return trim(html_entity_decode(strip_tags((string)$value), ENT_QUOTES, 'UTF-8'));
    }

    public static function render_field($field_id, $row)
    {
        $field_id = (int)$field_id;
        if (!$field_id || !self::visible($field_id)) return '';
        $fields = self::fields(27);
        if (!isset($fields[$field_id])) return '';
        $f = $fields[$field_id];
        $raw = isset($row['field_' . $field_id]) ? $row['field_' . $field_id] : '';
        if (!is_scalar($raw) && $raw !== null) return '';
        $raw = (string)$raw;
        if (in_array($f['type'], array('fieldtype_dropdown','fieldtype_dropdown_multiple','fieldtype_checkboxes','fieldtype_radioboxes','fieldtype_stages'), true)) {
            try {
                $cfg = new fields_types_cfg($f['configuration']);
                $class = $cfg->get('use_global_list') > 0 ? 'global_lists' : 'fields_choices';
                if (is_callable(array($class,'render_value'))) $raw = call_user_func(array($class,'render_value'), $raw, true);
            } catch (Throwable $e) { $raw = ''; }
        } elseif ($f['type'] === 'fieldtype_boolean') {
            $raw = in_array(strtolower($raw), array('true','1'), true) ? 'Да' : (in_array(strtolower($raw), array('false','0'), true) ? 'Нет' : $raw);
        }
        return self::plain($raw);
    }

    public static function number($value)
    {
        if (!is_scalar($value) || is_bool($value)) return null;
        $v=str_replace(array(' ',"\xc2\xa0","\xe2\x80\xaf",','),array('','','','.'),trim((string)$value));
        if(!preg_match('/^-?\d+(?:\.\d+)?$/D',$v))return null;
        $n=(float)$v; if(!is_finite($n)||abs($n)>1.0e15)return null; return $n;
    }

    public static function format_number($value)
    {
        if($value===null)return '';
        $s=number_format((float)$value,3,'.',' ');
        $s=rtrim(rtrim($s,'0'),'.');
        return $s==='-0'?'0':$s;
    }

    public static function stock_values($row)
    {
        $c=self::config();
        $out=array('stock1'=>null,'stock2'=>null,'reserved1'=>null,'reserved2'=>null);
        foreach(array(1,2) as $n){
            $display=(int)$c['stock_field_'.$n];
            $on=(int)$c['stock'.$n.'_onhand_field'];
            $res=(int)$c['stock'.$n.'_reserved_field'];
            if($display && !self::visible($display))continue;
            if(!$on || !self::visible($on) || ($res && !self::visible($res)))continue;
            $onhand=self::number(isset($row['field_'.$on])?$row['field_'.$on]:null);
            // Dynamic MySQL/PHP fields are not stored in app_entity_27. Render
            // them with the native field engine exactly as the CRM UI does.
            if($onhand===null)$onhand=self::number(self::render_field($on,$row));
            if($onhand===null)continue;
            $reserved=0.0;
            if($res){
                $rawRes=isset($row['field_'.$res])?$row['field_'.$res]:null;
                $reserved=self::number($rawRes);
                if($reserved===null){$rendered=trim((string)self::render_field($res,$row));$reserved=$rendered===''?0.0:self::number($rendered);}
                if($reserved===null)continue;
            }
            $out['reserved'.$n]=$reserved;
            $out['stock'.$n]=$onhand-$reserved;
        }
        return $out;
    }

    /**
     * All warehouses created in native entity 29 that the current user may view.
     * Inactive warehouses are deliberately kept in the list: old movements can
     * still have a balance there, and an administrator asked to be able to show
     * any created warehouse as a catalogue column.
     */
    public static function warehouse_options()
    {
        if(!self::table_exists('app_entity_29') || !self::field_exists(29,256) || !self::native_can(29,'view')) return array();
        $hasActive=self::field_exists(29,394);
        $sql='SELECT e.id,e.field_256 AS name'.($hasActive?',e.field_394 AS active':'').' FROM app_entity_29 e WHERE e.id>0'.self::native_access_sql(29).' ORDER BY e.field_256,e.id';
        $out=array();$q=db_query($sql);
        while($r=db_fetch_array($q)){
            $id=(int)$r['id'];if($id<1)continue;
            $name=self::plain($r['name']??'');if($name==='')$name='Склад #'.$id;
            $active=true;if($hasActive)$active=in_array(strtolower(trim((string)($r['active']??''))),array('1','true','yes','да'),true);
            $out[$id]=array('id'=>$id,'name'=>$name,'active'=>$active);
        }
        return $out;
    }

    private static function warehouse_stock_sql($warehouse_id,$alias='e')
    {
        $warehouse_id=(int)$warehouse_id;if($warehouse_id<1)return '0';
        $alias=preg_match('/^[a-zA-Z][a-zA-Z0-9_]*$/D',(string)$alias)?$alias:'e';
        $parts=array();
        if(self::table_exists('app_entity_30') && self::field_exists(30,264) && self::field_exists(30,265) && self::field_exists(30,267) && self::field_exists(30,270) && self::field_exists(30,271)){
            $parts[]="COALESCE((SELECT SUM(CAST(NULLIF(m.field_265,'') AS DECIMAL(30,8))) FROM app_entity_30 m WHERE m.field_264={$alias}.id AND m.field_267=4 AND m.field_271='".$warehouse_id."'),0)";
            $parts[]="-COALESCE((SELECT SUM(CAST(NULLIF(m.field_265,'') AS DECIMAL(30,8))) FROM app_entity_30 m WHERE m.field_264={$alias}.id AND m.field_267=5 AND m.field_270='".$warehouse_id."'),0)";
        }
        if(self::table_exists('app_entity_37') && self::field_exists(37,602) && self::field_exists(37,616) && self::field_exists(37,967)){
            $parts[]="-COALESCE((SELECT SUM(CAST(NULLIF(o.field_967,'') AS DECIMAL(30,8))) FROM app_entity_37 o WHERE o.field_602={$alias}.id AND o.field_616='".$warehouse_id."'),0)";
        }
        return $parts?'('.implode('',$parts).')':'0';
    }

    /**
     * Bulk stock calculation for arbitrary warehouses. The calculation mirrors
     * the production fields used for Юг/Радуга: receipt movements (30/267=4)
     * minus write-offs (30/267=5), then minus order reserve 37/967 by 37/616.
     */
    public static function warehouse_stock_prefetch($product_ids,$warehouse_ids)
    {
        $products=array();foreach((array)$product_ids as $id){$id=(int)$id;if($id>0)$products[$id]=$id;}
        $warehouses=array();foreach((array)$warehouse_ids as $id){$id=(int)$id;if($id>0)$warehouses[$id]=$id;}
        if(!$products||!$warehouses)return array();
        $out=array();foreach($products as $pid)foreach($warehouses as $wid)$out[$pid][$wid]=array('onhand'=>0.0,'reserved'=>0.0,'free'=>0.0);
        $productSql=implode(',',array_values($products));$warehouseSql=implode(',',array_values($warehouses));
        if(self::table_exists('app_entity_30') && self::field_exists(30,264) && self::field_exists(30,265) && self::field_exists(30,267) && self::field_exists(30,270) && self::field_exists(30,271)){
            $q=db_query("SELECT CAST(e.field_264 AS UNSIGNED) AS product_id,e.field_267 AS movement_type,CAST(e.field_270 AS UNSIGNED) AS from_warehouse,CAST(e.field_271 AS UNSIGNED) AS to_warehouse,SUM(COALESCE(CAST(NULLIF(e.field_265,'') AS DECIMAL(30,8)),0)) AS qty FROM app_entity_30 e WHERE CAST(e.field_264 AS UNSIGNED) IN (".$productSql.") AND ((e.field_267=4 AND CAST(e.field_271 AS UNSIGNED) IN (".$warehouseSql.")) OR (e.field_267=5 AND CAST(e.field_270 AS UNSIGNED) IN (".$warehouseSql."))) GROUP BY CAST(e.field_264 AS UNSIGNED),e.field_267,CAST(e.field_270 AS UNSIGNED),CAST(e.field_271 AS UNSIGNED)");
            while($r=db_fetch_array($q)){
                $pid=(int)$r['product_id'];$type=(int)$r['movement_type'];$qty=self::number($r['qty'])??0.0;
                $wid=$type===4?(int)$r['to_warehouse']:(int)$r['from_warehouse'];
                if(!isset($out[$pid][$wid]))continue;
                if($type===4)$out[$pid][$wid]['onhand']+=$qty;elseif($type===5)$out[$pid][$wid]['onhand']-=$qty;
            }
        }
        if(self::table_exists('app_entity_37') && self::field_exists(37,602) && self::field_exists(37,616) && self::field_exists(37,967)){
            $q=db_query("SELECT CAST(e.field_602 AS UNSIGNED) AS product_id,CAST(e.field_616 AS UNSIGNED) AS warehouse_id,SUM(COALESCE(CAST(NULLIF(e.field_967,'') AS DECIMAL(30,8)),0)) AS qty FROM app_entity_37 e WHERE CAST(e.field_602 AS UNSIGNED) IN (".$productSql.") AND CAST(e.field_616 AS UNSIGNED) IN (".$warehouseSql.") GROUP BY CAST(e.field_602 AS UNSIGNED),CAST(e.field_616 AS UNSIGNED)");
            while($r=db_fetch_array($q)){
                $pid=(int)$r['product_id'];$wid=(int)$r['warehouse_id'];if(!isset($out[$pid][$wid]))continue;
                $out[$pid][$wid]['reserved']=self::number($r['qty'])??0.0;
            }
        }
        foreach($out as $pid=>&$byWarehouse)foreach($byWarehouse as $wid=>&$values)$values['free']=$values['onhand']-$values['reserved'];
        unset($byWarehouse,$values);
        return $out;
    }


    public static function image_url_for_field($row,$fid)
    {
        $fid=(int)$fid;
        if (!$fid || !self::visible($fid) || !class_exists('attachments') || !is_callable(array('attachments','parse_filename'))) return '';
        $raw = isset($row['field_' . $fid]) ? (string)$row['field_' . $fid] : '';
        foreach (array_slice(explode(',', $raw), 0, 20) as $filename) {
            $filename = trim($filename);
            if ($filename === '' || strlen($filename) > 1000 || !preg_match('/\.(jpe?g|png|gif|webp|bmp)$/iD', $filename)) continue;
            try {
                $file = attachments::parse_filename($filename);
                if (empty($file['is_image'])) continue;
                return url_for('items/info', 'path=27-' . (int)$row['id'] . '&action=download_attachment&preview=1&field=' . $fid . '&file=' . urlencode(base64_encode($filename)));
            } catch (Throwable $e) { continue; }
        }
        return '';
    }

    public static function image_url($row)
    {
        $cfg=self::config();return self::image_url_for_field($row,(int)$cfg['photo_field']);
    }

    public static function generic_field_cell($field_id,$row)
    {
        $field_id=(int)$field_id;$fields=self::fields(27);
        if(!$field_id || !self::visible($field_id) || !isset($fields[$field_id]))return array('kind'=>'text','text'=>'');
        $f=$fields[$field_id];
        if(in_array((string)$f['type'],array('fieldtype_image','fieldtype_image_ajax'),true))
            return array('kind'=>'image','src'=>self::image_url_for_field($row,$field_id));
        $raw=isset($row['field_'.$field_id])?$row['field_'.$field_id]:'';$text='';
        try{
            if(class_exists('fields_types') && is_callable(array('fields_types','output'))){
                $text=fields_types::output(array('class'=>$f['type'],'value'=>$raw,'field'=>$f,'item'=>$row,'is_export'=>true,'path'=>'27-'.(int)$row['id']));
            }else $text=self::render_field($field_id,$row);
        }catch(Throwable $e){$text=self::render_field($field_id,$row);}
        return array('kind'=>((string)$f['type']==='fieldtype_input_numeric'||(string)$f['type']==='fieldtype_formula')?'number':'text','text'=>self::plain($text));
    }

    private static function native_access_sql($entity_id)
    {
        $sql = '';
        if (class_exists('items') && is_callable(array('items','add_access_query'))) $sql .= items::add_access_query((int)$entity_id, '');
        if (class_exists('records_visibility') && is_callable(array('records_visibility','add_access_query'))) $sql .= records_visibility::add_access_query((int)$entity_id);
        if (class_exists('items') && is_callable(array('items','add_access_query_for_parent_entities'))) $sql .= items::add_access_query_for_parent_entities((int)$entity_id);
        return $sql;
    }

    private static function native_can($entity_id, $action)
    {
        global $app_user;
        if (empty($app_user['id'])) return false;
        if ((int)$app_user['group_id'] === 0) return true;
        $schema = users::get_entities_access_schema((int)$entity_id, (int)$app_user['group_id']);
        if ($action === 'view') return users::has_access('view',$schema) || users::has_access('view_assigned',$schema);
        return users::has_access($action,$schema);
    }

    public static function group_key($entity_id, $item_id)
    {
        $item_id = self::id($item_id);
        if ((int)$entity_id === (int)self::config()['legacy_category_entity']) return $item_id;
        if ((int)$entity_id === (int)self::config()['legacy_subcategory_entity']) {
            if ($item_id >= self::SUBGROUP_OFFSET) throw new RuntimeException('ID подкатегории слишком велик для внутреннего ключа Felice Catalog.');
            return self::SUBGROUP_OFFSET + $item_id;
        }
        throw new InvalidArgumentException('Неизвестный тип папки каталога.');
    }

    public static function decode_group($group_id)
    {
        $group_id = self::id($group_id);
        $cfg = self::config();
        if ($group_id >= self::SUBGROUP_OFFSET) {
            $item_id = $group_id - self::SUBGROUP_OFFSET;
            if ($item_id <= 0) throw new InvalidArgumentException('Некорректная подкатегория.');
            $row = db_fetch_array(db_query('SELECT * FROM app_entity_' . (int)$cfg['legacy_subcategory_entity'] . ' WHERE id=' . (int)$item_id . ' LIMIT 1'));
            if (!$row) throw new RuntimeException('Подкатегория больше не существует в штатном справочнике.');
            return array('entity_id'=>(int)$cfg['legacy_subcategory_entity'],'item_id'=>$item_id,'parent_item_id'=>(int)$row['parent_item_id'],'row'=>$row,'level'=>1);
        }
        $row = db_fetch_array(db_query('SELECT * FROM app_entity_' . (int)$cfg['legacy_category_entity'] . ' WHERE id=' . (int)$group_id . ' LIMIT 1'));
        if (!$row) throw new RuntimeException('Категория больше не существует в штатном справочнике.');
        return array('entity_id'=>(int)$cfg['legacy_category_entity'],'item_id'=>$group_id,'parent_item_id'=>0,'row'=>$row,'level'=>0);
    }

    public static function group_exists($id)
    {
        if ((int)$id === 0) return true;
        try { self::decode_group($id); return true; } catch (Throwable $e) { return false; }
    }

    public static function groups_flat()
    {
        if (self::$native_groups_cache !== null) return self::$native_groups_cache;
        $cfg=self::config();$out=array();
        $catE=(int)$cfg['legacy_category_entity'];$catF=(int)$cfg['legacy_category_name_field'];
        $subE=(int)$cfg['legacy_subcategory_entity'];$subF=(int)$cfg['legacy_subcategory_name_field'];
        if (!$catE || !$catF || !$subE || !$subF) return self::$native_groups_cache=$out;
        $catOrder=self::table_column_exists('app_entity_'.$catE,'sort_order')?'e.sort_order,':'';
        $q=db_query('SELECT e.* FROM app_entity_'.$catE.' e WHERE e.id>0'.self::native_access_sql($catE).' ORDER BY '.$catOrder.'e.field_'.$catF.',e.id');
        while($r=db_fetch_array($q)){
            $id=(int)$r['id'];$key=self::group_key($catE,$id);
            $out[$key]=array('id'=>$key,'parent_id'=>0,'name'=>self::plain($r['field_'.$catF]??''),'entity_id'=>$catE,'item_id'=>$id,'level'=>0,'sort_order'=>(int)($r['sort_order']??0));
        }
        $subOrder=self::table_column_exists('app_entity_'.$subE,'sort_order')?'e.sort_order,':'';
        $q=db_query('SELECT e.* FROM app_entity_'.$subE.' e WHERE e.id>0'.self::native_access_sql($subE).' ORDER BY e.parent_item_id,'.$subOrder.'e.field_'.$subF.',e.id');
        while($r=db_fetch_array($q)){
            $parent=(int)$r['parent_item_id'];if(!isset($out[$parent]))continue;
            $id=(int)$r['id'];$key=self::group_key($subE,$id);
            $out[$key]=array('id'=>$key,'parent_id'=>$parent,'name'=>self::plain($r['field_'.$subF]??''),'entity_id'=>$subE,'item_id'=>$id,'level'=>1,'sort_order'=>(int)($r['sort_order']??0));
        }
        return self::$native_groups_cache=$out;
    }

    private static function reset_groups_cache(){ self::$native_groups_cache=null; }

    public static function lineage($group_id)
    {
        $group_id=(int)$group_id;if($group_id<=0)return array();$groups=self::groups_flat();
        if(!isset($groups[$group_id]))return array();
        if((int)$groups[$group_id]['level']===0)return array($group_id);
        return array((int)$groups[$group_id]['parent_id'],$group_id);
    }

    public static function descendants($group_id, $include_self = true)
    {
        $group_id=(int)$group_id;if($group_id<=0)return array();$groups=self::groups_flat();if(!isset($groups[$group_id]))return array();
        $out=$include_self?array($group_id):array();
        if((int)$groups[$group_id]['level']===0)foreach($groups as $id=>$g)if((int)$g['parent_id']===$group_id)$out[]=(int)$id;
        return $out;
    }

    public static function site_sync_excluded_groups()
    {
        $cfg=self::config();$raw=(string)($cfg['site_sync_excluded_groups']??'');$out=array();
        foreach(preg_split('/[\s,;]+/',$raw,-1,PREG_SPLIT_NO_EMPTY) as $v){if(ctype_digit((string)$v)&&(int)$v>0)$out[(int)$v]=true;}
        return $out;
    }

    public static function group_site_export_state($group_id)
    {
        $group_id=(int)$group_id;$groups=self::groups_flat();if(!$group_id||!isset($groups[$group_id]))return array('direct'=>false,'excluded'=>false,'inherited'=>false);
        $direct=self::site_sync_excluded_groups();$isDirect=!empty($direct[$group_id]);$inherited=false;
        if(!$isDirect && (int)$groups[$group_id]['parent_id']>0)$inherited=!empty($direct[(int)$groups[$group_id]['parent_id']]);
        return array('direct'=>$isDirect,'excluded'=>$isDirect||$inherited,'inherited'=>$inherited);
    }

    public static function set_group_site_export($group_id,$excluded)
    {
        global $app_user;$group_id=self::id($group_id);if(empty($app_user['id']))throw new RuntimeException('Требуется вход в систему.');
        $rights=self::rights();if((int)($app_user['group_id']??-1)!==0 && empty($rights['manage_groups']))throw new RuntimeException('Нет права менять настройки групп.');
        if(!$group_id||!self::group_exists($group_id))throw new InvalidArgumentException('Группа не найдена.');
        $set=self::site_sync_excluded_groups();if($excluded)$set[$group_id]=true;else unset($set[$group_id]);$ids=array_keys($set);sort($ids,SORT_NUMERIC);
        $cfg=self::config();$cfg['site_sync_excluded_groups']=implode(',',$ids);$cfg['version']=9;
        db_perform('app_configuration',array('configuration_value'=>json_encode($cfg,JSON_UNESCAPED_UNICODE)),'update',"configuration_name='".db_input(self::CONFIG_KEY)."'");self::$config_cache=null;
        self::audit('site_export_group',0,0,array('group_id'=>$group_id,'excluded'=>$excluded?1:0));
        return self::group_site_export_state($group_id);
    }

    public static function site_export_ids()
    {
        $groups=self::groups_flat();$direct=self::site_sync_excluded_groups();$cats=array();$subs=array();
        foreach($groups as $gid=>$g){$excluded=!empty($direct[$gid])||((int)$g['parent_id']>0&&!empty($direct[(int)$g['parent_id']]));if(!$excluded)continue;if((int)$g['level']===0)$cats[(int)$g['item_id']]=true;else$subs[(int)$g['item_id']]=true;}
        return array('categories'=>$cats,'subcategories'=>$subs);
    }

    public static function manufacturer_filter_options()
    {
        $cfg=self::config();$fid=(int)($cfg['manufacturer_field']??0);if(!$fid||!self::visible($fid))return array();$fields=self::fields(27);if(!isset($fields[$fid]))return array();
        $native=self::native_characteristic_type($fields[$fid]);$out=array();
        if($native&&$native['type']==='list'){
            foreach(self::native_choices($fields[$fid]) as $o)$out[]=array('value'=>(string)$o['id'],'label'=>self::plain($o['value']));
            return $out;
        }
        $q=db_query('SELECT DISTINCT e.field_'.$fid.' AS v FROM app_entity_27 e WHERE e.id>0'.self::access_sql()." AND e.field_{$fid} IS NOT NULL AND e.field_{$fid}<>'' ORDER BY e.field_{$fid} LIMIT 1000");
        while($r=db_fetch_array($q)){$raw=trim((string)($r['v']??''));if($raw==='')continue;$fake=array('id'=>0,'field_'.$fid=>$raw);$label=self::plain(self::render_field($fid,$fake));if($label==='')$label=$raw;$out[]=array('value'=>$raw,'label'=>$label);}
        usort($out,function($a,$b){return strnatcasecmp($a['label'],$b['label']);});return $out;
    }

    public static function tree()
    {
        $cfg=self::config();$groups=self::groups_flat();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];
        $catCount=array();$subCount=array();$unassigned=0;
        $q=db_query('SELECT e.field_'.$cf.' AS c,e.field_'.$sf.' AS s,COUNT(*) AS n FROM app_entity_27 e WHERE e.id>0'.self::access_sql().' GROUP BY e.field_'.$cf.',e.field_'.$sf);
        while($r=db_fetch_array($q)){
            $c=(int)$r['c'];$sub=(int)$r['s'];$n=(int)$r['n'];
            if($c<=0){$unassigned+=$n;continue;}
            if(!isset($catCount[$c]))$catCount[$c]=0;$catCount[$c]+=$n;
            if($sub>0){if(!isset($subCount[$sub]))$subCount[$sub]=0;$subCount[$sub]+=$n;}
        }
        $children=array();foreach($groups as $id=>$g)if((int)$g['level']===1)$children[(int)$g['parent_id']][]=$id;
        $roots=array();foreach($groups as $id=>$g){if((int)$g['level']!==0)continue;$kids=array();foreach($children[$id]??array() as $kid){$sg=$groups[$kid];$st=self::group_site_export_state($kid);$kids[]=array('id'=>(int)$kid,'parent_id'=>(int)$id,'name'=>$sg['name'],'direct_count'=>(int)($subCount[(int)$sg['item_id']]??0),'total_count'=>(int)($subCount[(int)$sg['item_id']]??0),'children'=>array(),'entity_id'=>(int)$sg['entity_id'],'item_id'=>(int)$sg['item_id'],'level'=>1,'site_export_excluded'=>!empty($st['excluded']),'site_export_direct'=>!empty($st['direct']),'site_export_inherited'=>!empty($st['inherited']));}
            $st=self::group_site_export_state($id);$roots[]=array('id'=>(int)$id,'parent_id'=>0,'name'=>$g['name'],'direct_count'=>max(0,(int)($catCount[(int)$g['item_id']]??0)-array_sum(array_map(function($x){return (int)$x['total_count'];},$kids))),'total_count'=>(int)($catCount[(int)$g['item_id']]??0),'children'=>$kids,'entity_id'=>(int)$g['entity_id'],'item_id'=>(int)$g['item_id'],'level'=>0,'site_export_excluded'=>!empty($st['excluded']),'site_export_direct'=>!empty($st['direct']),'site_export_inherited'=>!empty($st['inherited']));
        }
        return array('groups'=>$roots,'unassigned'=>$unassigned,'native'=>true);
    }

    private static function native_name_duplicate($entity,$field,$name,$parent=0,$exclude=0)
    {
        $where="field_".(int)$field."='".db_input($name)."'";
        if((int)$entity===(int)self::config()['legacy_subcategory_entity'])$where.=' AND parent_item_id='.(int)$parent;
        if($exclude)$where.=' AND id<>'.(int)$exclude;
        return (bool)db_fetch_array(db_query('SELECT id FROM app_entity_'.(int)$entity.' WHERE '.$where.' LIMIT 1'));
    }

    private static function insert_native_group($entity,$name,$parent=0)
    {
        global $app_user;$cfg=self::config();$field=((int)$entity===(int)$cfg['legacy_category_entity'])?(int)$cfg['legacy_category_name_field']:(int)$cfg['legacy_subcategory_name_field'];
        $data=array('date_added'=>time(),'created_by'=>(int)$app_user['id'],'parent_item_id'=>(int)$parent,'field_'.$field=>$name);
        if(self::table_column_exists('app_entity_'.(int)$entity,'date_updated'))$data['date_updated']=0;
        if(class_exists('items')&&is_callable(array('items','insert'))){$id=(int)items::insert((int)$entity,$data);if($id>0)return $id;}
        db_perform('app_entity_'.(int)$entity,$data);return (int)db_insert_id();
    }

    public static function create_group($name, $parent_id)
    {
        if (!self::can('manage_groups')) throw new RuntimeException('Нет права изменять структуру каталога.');
        $name=trim(preg_replace('/\s+/u',' ',(string)$name));if($name===''||(function_exists('mb_strlen')?mb_strlen($name,'UTF-8'):strlen($name))>120)throw new InvalidArgumentException('Название группы: от 1 до 120 символов.');
        $parent_id=self::id($parent_id,true);$cfg=self::config();
        if($parent_id===0){$entity=(int)$cfg['legacy_category_entity'];$field=(int)$cfg['legacy_category_name_field'];$parent=0;}
        else{$p=self::decode_group($parent_id);if((int)$p['entity_id']!==(int)$cfg['legacy_category_entity'])throw new RuntimeException('Штатная структура поддерживает два уровня: Категория → Подкатегория. Третий уровень не создаётся.');$entity=(int)$cfg['legacy_subcategory_entity'];$field=(int)$cfg['legacy_subcategory_name_field'];$parent=(int)$p['item_id'];}
        if(!self::native_can($entity,'create'))throw new RuntimeException('Нет штатного права создания в справочнике '.self::entity_name($entity).'.');
        if(self::native_name_duplicate($entity,$field,$name,$parent))throw new RuntimeException('В этом разделе уже есть папка с таким названием.');
        $item=self::insert_native_group($entity,$name,$parent);if(!$item)throw new RuntimeException('Не удалось создать штатную категорию.');self::reset_groups_cache();return self::group_key($entity,$item);
    }

    public static function rename_group($id, $name)
    {
        if(!self::can('manage_groups'))throw new RuntimeException('Нет права изменять структуру каталога.');$g=self::decode_group(self::id($id));
        if(!self::native_can($g['entity_id'],'update'))throw new RuntimeException('Нет штатного права редактирования этой категории.');
        $name=trim(preg_replace('/\s+/u',' ',(string)$name));if($name===''||(function_exists('mb_strlen')?mb_strlen($name,'UTF-8'):strlen($name))>120)throw new InvalidArgumentException('Название группы: от 1 до 120 символов.');
        $cfg=self::config();$field=((int)$g['entity_id']===(int)$cfg['legacy_category_entity'])?(int)$cfg['legacy_category_name_field']:(int)$cfg['legacy_subcategory_name_field'];
        if(self::native_name_duplicate($g['entity_id'],$field,$name,$g['parent_item_id'],$g['item_id']))throw new RuntimeException('В этом разделе уже есть папка с таким названием.');
        $data=array('field_'.$field=>$name);if(self::table_column_exists('app_entity_'.$g['entity_id'],'date_updated'))$data['date_updated']=time();db_perform('app_entity_'.$g['entity_id'],$data,'update','id='.(int)$g['item_id']);self::reset_groups_cache();
    }

    public static function delete_group($id)
    {
        if(!self::can('manage_groups'))throw new RuntimeException('Нет права изменять структуру каталога.');$g=self::decode_group(self::id($id));$cfg=self::config();
        if(!self::native_can($g['entity_id'],'delete'))throw new RuntimeException('Нет штатного права удаления этой категории.');$diag=self::group_diagnostics($id);
        if($diag['children']>0)throw new RuntimeException('Сначала переместите или удалите вложенные подкатегории.');if($diag['total_products']>0)throw new RuntimeException('Категория содержит товары. Сначала переместите их.');
        $map=self::characteristic_bindings();if(isset($map[(int)$id])){unset($map[(int)$id]);self::save_characteristic_bindings($map);}items::delete((int)$g['entity_id'],(int)$g['item_id']);self::reset_groups_cache();
    }

    public static function group_diagnostics($id)
    {
        $id=self::id($id);$g=self::decode_group($id);$cfg=self::config();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];
        if((int)$g['entity_id']===(int)$cfg['legacy_category_entity']){
            $children=db_fetch_array(db_query('SELECT COUNT(*) AS c FROM app_entity_'.(int)$cfg['legacy_subcategory_entity'].' WHERE parent_item_id='.(int)$g['item_id']));
            $direct=db_fetch_array(db_query("SELECT COUNT(*) AS c FROM app_entity_27 e WHERE e.field_{$cf}='".(int)$g['item_id']."' AND (e.field_{$sf} IS NULL OR e.field_{$sf}='' OR e.field_{$sf}='0')".self::access_sql()));
            $total=db_fetch_array(db_query("SELECT COUNT(*) AS c FROM app_entity_27 e WHERE e.field_{$cf}='".(int)$g['item_id']."'".self::access_sql()));
        }else{$children=array('c'=>0);$direct=db_fetch_array(db_query("SELECT COUNT(*) AS c FROM app_entity_27 e WHERE e.field_{$sf}='".(int)$g['item_id']."'".self::access_sql()));$total=$direct;}
        return array('id'=>$id,'children'=>(int)($children['c']??0),'direct_products'=>(int)($direct['c']??0),'total_products'=>(int)($total['c']??0),'entity_id'=>(int)$g['entity_id'],'item_id'=>(int)$g['item_id']);
    }

    private static function reorder_native($entity,$parent,$moving,$target,$mode)
    {
        $table='app_entity_'.(int)$entity;if(!self::table_column_exists($table,'sort_order'))return;
        $where=((int)$entity===(int)self::config()['legacy_subcategory_entity'])?' WHERE parent_item_id='.(int)$parent:' WHERE id>0';
        $ids=array();$q=db_query('SELECT id FROM '.$table.$where.' AND id<>'.(int)$moving.' ORDER BY sort_order,id');while($r=db_fetch_array($q))$ids[]=(int)$r['id'];
        if($mode==='before'||$mode==='after'){$pos=array_search((int)$target,$ids,true);if($pos===false)$ids[]=(int)$moving;else array_splice($ids,$mode==='after'?$pos+1:$pos,0,array((int)$moving));}else$ids[]=(int)$moving;
        $n=10;foreach($ids as $sid){db_perform($table,array('sort_order'=>$n),'update','id='.(int)$sid);$n+=10;}
    }

    public static function move_group($id, $target_id, $mode)
    {
        if(!self::can('manage_groups'))throw new RuntimeException('Нет права изменять структуру каталога.');$id=self::id($id);$target_id=self::id($target_id,true);if(!in_array($mode,array('inside','before','after','root'),true))throw new InvalidArgumentException('Некорректный способ перемещения.');
        $g=self::decode_group($id);$cfg=self::config();$target=$target_id?self::decode_group($target_id):null;
        if($id===$target_id)throw new RuntimeException('Нельзя переместить папку в саму себя.');
        if((int)$g['entity_id']===(int)$cfg['legacy_category_entity']){
            if($mode==='inside')throw new RuntimeException('Штатная категория не превращается в подкатегорию перетаскиванием. Создайте подкатегорию и переместите товары.');
            if(($mode==='before'||$mode==='after')&&(!$target||(int)$target['entity_id']!==(int)$cfg['legacy_category_entity']))throw new RuntimeException('Категории можно переставлять только среди категорий верхнего уровня.');
            self::reorder_native($g['entity_id'],0,$g['item_id'],$target?$target['item_id']:0,$mode);self::reset_groups_cache();return;
        }
        if($mode==='root')throw new RuntimeException('Подкатегория не может стать корневой без изменения штатной структуры.');
        $newParent=(int)$g['parent_item_id'];$targetItem=0;
        if($mode==='inside'){
            if(!$target||(int)$target['entity_id']!==(int)$cfg['legacy_category_entity'])throw new RuntimeException('Подкатегорию можно вложить только в категорию верхнего уровня.');$newParent=(int)$target['item_id'];
        }else{
            if(!$target||(int)$target['entity_id']!==(int)$cfg['legacy_subcategory_entity'])throw new RuntimeException('Подкатегории можно переставлять только относительно других подкатегорий.');$newParent=(int)$target['parent_item_id'];$targetItem=(int)$target['item_id'];
        }
        if($newParent!==(int)$g['parent_item_id']){
            if(!self::native_can($g['entity_id'],'update'))throw new RuntimeException('Нет штатного права перемещения подкатегории.');
            db_perform('app_entity_'.$g['entity_id'],array('parent_item_id'=>$newParent),'update','id='.(int)$g['item_id']);
            $cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];db_query("UPDATE app_entity_27 SET field_{$cf}='".$newParent."' WHERE field_{$sf}='".(int)$g['item_id']."'");
        }
        self::reorder_native($g['entity_id'],$newParent,$g['item_id'],$targetItem,$mode);self::reset_groups_cache();
    }

    public static function verify_products(array $ids)
    {
        $ids=array_values(array_unique(array_map('intval',$ids)));$ids=array_values(array_filter($ids,function($v){return $v>0;}));if(!$ids||count($ids)>500)throw new InvalidArgumentException('Выберите от 1 до 500 товаров.');
        $found=array();$q=db_query('SELECT e.id FROM app_entity_27 e WHERE e.id IN ('.implode(',',$ids).')'.self::access_sql());while($r=db_fetch_array($q))$found[(int)$r['id']]=true;if(count($found)!==count($ids))throw new RuntimeException('Часть выбранных товаров недоступна. Обновите список.');return $ids;
    }

    public static function move_products(array $ids, $group_id)
    {
        if(!self::can('move_products'))throw new RuntimeException('Нет права перемещать товары по папкам.');$ids=self::verify_products($ids);$group_id=self::id($group_id,true);$cfg=self::config();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];$cat=0;$sub=0;
        if($group_id){$g=self::decode_group($group_id);if((int)$g['entity_id']===(int)$cfg['legacy_category_entity'])$cat=(int)$g['item_id'];else{$sub=(int)$g['item_id'];$cat=(int)$g['parent_item_id'];}}
        db_query('START TRANSACTION');try{foreach($ids as $pid){$data=array('field_'.$cf=>$cat,'field_'.$sf=>$sub);if(self::table_column_exists('app_entity_27','date_updated'))$data['date_updated']=time();db_perform('app_entity_27',$data,'update','id='.(int)$pid);}db_query('COMMIT');}catch(Throwable $e){db_query('ROLLBACK');throw $e;}
    }

    public static function product_group($product_id, $row = null)
    {
        $cfg=self::config();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];if(!$row)$row=db_fetch_array(db_query('SELECT id,field_'.$cf.',field_'.$sf.' FROM app_entity_27 WHERE id='.(int)$product_id.' LIMIT 1'));if(!$row)return 0;
        $sub=(int)($row['field_'.$sf]??0);if($sub>0){$key=self::SUBGROUP_OFFSET+$sub;if(self::group_exists($key))return $key;}
        $cat=(int)($row['field_'.$cf]??0);if($cat>0&&self::group_exists($cat))return $cat;return 0;
    }

    public static function group_name($group_id)
    {
        if(!(int)$group_id)return 'Без группы';$groups=self::groups_flat();if(!isset($groups[(int)$group_id]))return 'Без группы';$g=$groups[(int)$group_id];if((int)$g['level']===1&&isset($groups[(int)$g['parent_id']]))return $groups[(int)$g['parent_id']]['name'].' / '.$g['name'];return $g['name'];
    }

    private static function migrate_shadow_groups()
    {
        global $app_user;$stats=array('legacy_tables'=>false,'groups'=>0,'products'=>0,'attributes'=>0,'dropped'=>false);
        if(!self::table_exists(self::TABLE_GROUPS) && !self::table_exists(self::TABLE_PRODUCT_GROUPS))return $stats;$stats['legacy_tables']=true;
        $cfg=self::config();$catE=(int)$cfg['legacy_category_entity'];$subE=(int)$cfg['legacy_subcategory_entity'];$catF=(int)$cfg['legacy_category_name_field'];$subF=(int)$cfg['legacy_subcategory_name_field'];$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];
        $old=array();if(self::table_exists(self::TABLE_GROUPS)){$q=db_query('SELECT * FROM '.self::TABLE_GROUPS.' ORDER BY parent_id,sort_order,id');while($r=db_fetch_array($q))$old[(int)$r['id']]=$r;}
        if(!self::table_exists(self::TABLE_GROUPS) && self::table_exists(self::TABLE_PRODUCT_GROUPS)){
            $c=db_fetch_array(db_query('SELECT COUNT(*) AS c FROM '.self::TABLE_PRODUCT_GROUPS));
            if((int)($c['c']??0)>0)throw new RuntimeException('Найдены старые назначения Felice Catalog без таблицы старых папок. Автоматическая миграция остановлена, таблица назначений не удалена.');
        }
        // Validate that custom-only folders can be represented by the native two-level structure before changing anything.
        foreach($old as $oid=>$r){$depth=0;$p=(int)$r['parent_id'];$seen=array();while($p&&isset($old[$p])&&!isset($seen[$p])){$seen[$p]=1;$depth++;$p=(int)$old[$p]['parent_id'];}if($depth>1)throw new RuntimeException('В старом Felice Catalog найдена папка глубже уровня «Категория → Подкатегория». Сначала упростите эту ветку; зеркальные таблицы оставлены без удаления.');}
        $map=array();
        foreach($old as $oid=>$r){
            $le=(int)($r['legacy_entity_id']??0);$li=(int)($r['legacy_item_id']??0);
            if($le===$catE&&$li){
                $native=db_fetch_array(db_query('SELECT * FROM app_entity_'.$catE.' WHERE id='.$li.' LIMIT 1'));
                if($native){
                    // If the Felice mirror was edited after the native category,
                    // preserve that last edit once. Otherwise native CRM wins.
                    $oldTime=(int)($r['updated_at']??0);$nativeTime=(int)($native['date_updated']??0);$oldName=trim((string)($r['name']??''));
                    if($oldName!=='' && $oldTime>$nativeTime && (string)($native['field_'.$catF]??'')!==$oldName)db_perform('app_entity_'.$catE,array('field_'.$catF=>$oldName,'date_updated'=>time()),'update','id='.$li);
                    $map[$oid]=self::group_key($catE,$li);continue;
                }
            }
            if($le===$subE&&$li){
                $native=db_fetch_array(db_query('SELECT * FROM app_entity_'.$subE.' WHERE id='.$li.' LIMIT 1'));
                if($native){
                    $oldTime=(int)($r['updated_at']??0);$nativeTime=(int)($native['date_updated']??0);$oldName=trim((string)($r['name']??''));
                    if($oldName!=='' && $oldTime>$nativeTime && (string)($native['field_'.$subF]??'')!==$oldName)db_perform('app_entity_'.$subE,array('field_'.$subF=>$oldName,'date_updated'=>time()),'update','id='.$li);
                    $map[$oid]=self::group_key($subE,$li);continue;
                }
            }
            $name=trim((string)$r['name']);if($name==='')$name='Группа #'.$oid;$parent=(int)$r['parent_id'];
            if($parent===0){$e=db_fetch_array(db_query("SELECT id FROM app_entity_{$catE} WHERE field_{$catF}='".db_input($name)."' LIMIT 1"));$iid=$e?(int)$e['id']:self::insert_native_group($catE,$name,0);$map[$oid]=self::group_key($catE,$iid);}
            else{if(!isset($map[$parent]))throw new RuntimeException('Не удалось сопоставить родительскую папку при миграции.');$pg=self::decode_group($map[$parent]);if((int)$pg['entity_id']!==$catE)throw new RuntimeException('Невозможно перенести третий уровень папок в штатный двухуровневый справочник.');$e=db_fetch_array(db_query("SELECT id FROM app_entity_{$subE} WHERE parent_item_id=".(int)$pg['item_id']." AND field_{$subF}='".db_input($name)."' LIMIT 1"));$iid=$e?(int)$e['id']:self::insert_native_group($subE,$name,(int)$pg['item_id']);$map[$oid]=self::group_key($subE,$iid);}
            $stats['groups']++;
        }
        if(self::table_exists(self::TABLE_PRODUCT_GROUPS)){
            $bad=0;$qcheck=db_query('SELECT group_id,COUNT(*) AS c FROM '.self::TABLE_PRODUCT_GROUPS.' GROUP BY group_id');while($rr=db_fetch_array($qcheck))if(!isset($map[(int)$rr['group_id']]))$bad+=(int)$rr['c'];
            if($bad>0)throw new RuntimeException('В старой таблице назначений найдено '.$bad.' записей со ссылкой на отсутствующую папку. Миграция остановлена, зеркальные таблицы не удалены.');
            $q=db_query('SELECT * FROM '.self::TABLE_PRODUCT_GROUPS);while($pg=db_fetch_array($q)){$oid=(int)$pg['group_id'];$pid=(int)$pg['product_id'];$p=db_fetch_array(db_query('SELECT id,date_updated,field_'.$cf.' AS c,field_'.$sf.' AS s FROM app_entity_27 WHERE id='.$pid.' LIMIT 1'));if(!$p)continue;$nativeValid=((int)$p['c']>0&&db_fetch_array(db_query('SELECT id FROM app_entity_'.$catE.' WHERE id='.(int)$p['c'].' LIMIT 1')));$useMirror=!$nativeValid||((int)($pg['updated_at']??0)>(int)($p['date_updated']??0));if(!$useMirror)continue;$g=self::decode_group($map[$oid]);$cat=((int)$g['entity_id']===$catE)?(int)$g['item_id']:(int)$g['parent_item_id'];$sub=((int)$g['entity_id']===$subE)?(int)$g['item_id']:0;db_perform('app_entity_27',array('field_'.$cf=>$cat,'field_'.$sf=>$sub),'update','id='.$pid);$stats['products']++;}
        }
        if(self::table_exists(self::TABLE_GROUP_ATTRIBUTES)){
            $bindings=array();$q=db_query('SELECT * FROM '.self::TABLE_GROUP_ATTRIBUTES);while($b=db_fetch_array($q))$bindings[]=$b;foreach($bindings as $b){$oldid=(int)$b['group_id'];if(!isset($map[$oldid]))continue;$newid=(int)$map[$oldid];if($newid===$oldid)continue;db_query('INSERT INTO '.self::TABLE_GROUP_ATTRIBUTES.' (group_id,attribute_id,required,inherit_to_children,sort_order) VALUES ('.$newid.','.(int)$b['attribute_id'].','.(int)$b['required'].','.(int)$b['inherit_to_children'].','.(int)$b['sort_order'].') ON DUPLICATE KEY UPDATE required=VALUES(required),inherit_to_children=VALUES(inherit_to_children),sort_order=LEAST(sort_order,VALUES(sort_order))');db_query('DELETE FROM '.self::TABLE_GROUP_ATTRIBUTES.' WHERE group_id='.$oldid.' AND attribute_id='.(int)$b['attribute_id']);$stats['attributes']++;}
        }
        if(self::table_exists(self::TABLE_PRODUCT_GROUPS))db_query('DROP TABLE `'.self::TABLE_PRODUCT_GROUPS.'`');if(self::table_exists(self::TABLE_GROUPS))db_query('DROP TABLE `'.self::TABLE_GROUPS.'`');$stats['dropped']=true;self::reset_groups_cache();return $stats;
    }

    private static function normalize_characteristic_name($value)
    {
        $v=trim(preg_replace('/\s+/u',' ',(string)$value));
        return function_exists('mb_strtolower')?mb_strtolower($v,'UTF-8'):strtolower($v);
    }

    private static function load_json_config($key)
    {
        $q=db_query("SELECT configuration_value FROM app_configuration WHERE configuration_name='".db_input($key)."' LIMIT 1");
        if($r=db_fetch_array($q)){
            $raw=json_decode((string)$r['configuration_value'],true);
            if(is_array($raw))return $raw;
        }
        return array();
    }

    private static function save_json_config($key,$value)
    {
        $json=json_encode($value,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);
        $q=db_query("SELECT configuration_name FROM app_configuration WHERE configuration_name='".db_input($key)."' LIMIT 1");
        if(db_fetch_array($q))db_perform('app_configuration',array('configuration_value'=>$json),'update',"configuration_name='".db_input($key)."'");
        else db_perform('app_configuration',array('configuration_name'=>$key,'configuration_value'=>$json));
    }

    private static function filter_order_overrides()
    {
        if(self::$filter_order_cache!==null)return self::$filter_order_cache;
        $raw=self::load_json_config(self::FILTER_ORDER_CONFIG_KEY);$out=array();
        foreach($raw as $gid=>$ids){
            if(!ctype_digit((string)$gid)||!is_array($ids))continue;$gid=(int)$gid;if($gid<1)continue;$seen=array();
            foreach($ids as $fid){if(!ctype_digit((string)$fid))continue;$fid=(int)$fid;if($fid<1||isset($seen[$fid]))continue;$seen[$fid]=1;$out[$gid][]=$fid;}
        }
        self::$filter_order_cache=$out;return $out;
    }

    private static function option_order_overrides()
    {
        if(self::$option_order_cache!==null)return self::$option_order_cache;
        $raw=self::load_json_config(self::OPTION_ORDER_CONFIG_KEY);$out=array();
        foreach($raw as $fid=>$ids){
            if(!ctype_digit((string)$fid)||!is_array($ids))continue;$fid=(int)$fid;if($fid<1)continue;$seen=array();
            foreach($ids as $oid){if(!ctype_digit((string)$oid))continue;$oid=(int)$oid;if($oid<1||isset($seen[$oid]))continue;$seen[$oid]=1;$out[$fid][]=$oid;}
        }
        self::$option_order_cache=$out;return $out;
    }

    private static function apply_filter_order($group_id,$rows)
    {
        $group_id=(int)$group_id;if($group_id<1||!is_array($rows)||count($rows)<2)return array_values((array)$rows);
        $cfg=self::filter_order_overrides();$custom=$cfg[$group_id]??array();if(!$custom)return array_values($rows);
        $rank=array();foreach($custom as $i=>$fid)$rank[(int)$fid]=$i;
        $base=array();foreach($rows as $i=>$row)$base[(int)($row['id']??$row['field_id']??0)]=$i;
        usort($rows,function($a,$b)use($rank,$base){$ai=(int)($a['id']??$a['field_id']??0);$bi=(int)($b['id']??$b['field_id']??0);$ar=array_key_exists($ai,$rank)?$rank[$ai]:100000+($base[$ai]??0);$br=array_key_exists($bi,$rank)?$rank[$bi]:100000+($base[$bi]??0);if($ar===$br)return 0;return $ar<$br?-1:1;});
        return array_values($rows);
    }

    public static function save_filter_order($group_id,$ids)
    {
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');
        $group_id=self::id($group_id);if(!self::group_exists($group_id))throw new RuntimeException('Группа не найдена.');if(!is_array($ids))throw new InvalidArgumentException('Некорректный порядок фильтров.');
        $effective=self::effective_attributes($group_id);$allowed=array();foreach($effective as $a)if(!empty($a['filterable']))$allowed[(int)$a['id']]=true;
        $clean=array();$seen=array();foreach($ids as $fid){if(!ctype_digit((string)$fid))continue;$fid=(int)$fid;if(!isset($allowed[$fid])||isset($seen[$fid]))continue;$seen[$fid]=1;$clean[]=$fid;}
        foreach($effective as $a){$fid=(int)$a['id'];if(!empty($a['filterable'])&&!isset($seen[$fid])){$seen[$fid]=1;$clean[]=$fid;}}
        $all=self::filter_order_overrides();if($clean)$all[$group_id]=$clean;else unset($all[$group_id]);self::save_json_config(self::FILTER_ORDER_CONFIG_KEY,$all);self::$filter_order_cache=null;
        self::audit('sort_filters',0,$group_id,array('order'=>$clean));return $clean;
    }

    public static function save_option_order($attribute_id,$ids)
    {
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');$attribute_id=self::id($attribute_id);if(!is_array($ids))throw new InvalidArgumentException('Некорректный порядок значений.');
        $field=self::fields(27)[$attribute_id]??null;$meta=$field?self::native_characteristic_type($field):null;if(!$field||!$meta||$meta['type']!=='list')throw new RuntimeException('Характеристика-список не найдена.');
        $raw=self::native_choices_raw($field);$allowed=array();foreach($raw as $o)$allowed[(int)$o['id']]=true;$clean=array();$seen=array();foreach($ids as $oid){if(!ctype_digit((string)$oid))continue;$oid=(int)$oid;if(!isset($allowed[$oid])||isset($seen[$oid]))continue;$seen[$oid]=1;$clean[]=$oid;}foreach($raw as $o){$oid=(int)$o['id'];if(!isset($seen[$oid])){$seen[$oid]=1;$clean[]=$oid;}}
        $all=self::option_order_overrides();if($clean)$all[$attribute_id]=$clean;else unset($all[$attribute_id]);self::save_json_config(self::OPTION_ORDER_CONFIG_KEY,$all);self::$option_order_cache=null;self::reset_fields_cache();self::audit('sort_attribute_values',0,0,array('field_id'=>$attribute_id,'order'=>$clean));return $clean;
    }

    private static function clear_option_order($attribute_id)
    {
        $attribute_id=(int)$attribute_id;$all=self::option_order_overrides();if(!isset($all[$attribute_id]))return;unset($all[$attribute_id]);self::save_json_config(self::OPTION_ORDER_CONFIG_KEY,$all);self::$option_order_cache=null;
    }

    private static function characteristic_bindings()
    {
        if(self::$characteristics_cache!==null)return self::$characteristics_cache;
        $out=array();
        $q=db_query("SELECT configuration_value FROM app_configuration WHERE configuration_name='".db_input(self::NATIVE_ATTR_CONFIG_KEY)."' LIMIT 1");
        if($r=db_fetch_array($q)){
            $raw=json_decode($r['configuration_value'],true);
            if(is_array($raw))foreach($raw as $gid=>$rows){
                if(!ctype_digit((string)$gid)||!is_array($rows))continue;$gid=(int)$gid;if($gid<1)continue;
                foreach($rows as $row){
                    if(!is_array($row)||empty($row['field_id'])||!ctype_digit((string)$row['field_id']))continue;
                    $fid=(int)$row['field_id'];if($fid<1)continue;
                    $out[$gid][$fid]=array(
                        'field_id'=>$fid,
                        'required'=>!empty($row['required'])?1:0,
                        'inherit_to_children'=>isset($row['inherit_to_children'])?(!empty($row['inherit_to_children'])?1:0):1,
                        'filterable'=>isset($row['filterable'])?(!empty($row['filterable'])?1:0):1,
                        'sort_order'=>(int)($row['sort_order']??0),
                    );
                }
            }
        }
        self::$characteristics_cache=$out;
        return $out;
    }

    private static function save_characteristic_bindings($map)
    {
        $clean=array();
        if(is_array($map))foreach($map as $gid=>$rows){
            $gid=(int)$gid;if($gid<1||!is_array($rows))continue;
            uasort($rows,function($a,$b){return ((int)($a['sort_order']??0))<=>((int)($b['sort_order']??0));});
            foreach($rows as $fid=>$row){
                $fid=(int)($row['field_id']??$fid);if($fid<1)continue;
                $clean[(string)$gid][]=array('field_id'=>$fid,'required'=>!empty($row['required'])?1:0,'inherit_to_children'=>!empty($row['inherit_to_children'])?1:0,'filterable'=>!empty($row['filterable'])?1:0,'sort_order'=>(int)($row['sort_order']??0));
            }
        }
        $value=json_encode($clean,JSON_UNESCAPED_UNICODE);
        $q=db_query("SELECT configuration_name FROM app_configuration WHERE configuration_name='".db_input(self::NATIVE_ATTR_CONFIG_KEY)."' LIMIT 1");
        if(db_fetch_array($q))db_perform('app_configuration',array('configuration_value'=>$value),'update',"configuration_name='".db_input(self::NATIVE_ATTR_CONFIG_KEY)."'");
        else db_perform('app_configuration',array('configuration_name'=>self::NATIVE_ATTR_CONFIG_KEY,'configuration_value'=>$value));
        self::$characteristics_cache=null;
    }

    private static function native_characteristic_type($field)
    {
        $t=(string)($field['type']??'');
        if(in_array($t,array('fieldtype_input','fieldtype_textarea'),true))return array('type'=>'text','multiple'=>false);
        if($t==='fieldtype_input_numeric')return array('type'=>'number','multiple'=>false);
        if(in_array($t,array('fieldtype_dropdown','fieldtype_radioboxes'),true))return array('type'=>'list','multiple'=>false);
        if(in_array($t,array('fieldtype_dropdown_multiple','fieldtype_checkboxes'),true))return array('type'=>'list','multiple'=>true);
        if($t==='fieldtype_boolean')return array('type'=>'bool','multiple'=>false);
        return null;
    }

    private static function reserved_characteristic_fields()
    {
        $c=self::config();$out=array();
        foreach(array('name_field','article_field','photo_field','manufacturer_field','price_field','stock_field_1','stock_field_2','stock1_onhand_field','stock1_reserved_field','stock2_onhand_field','stock2_reserved_field','legacy_category_field','legacy_subcategory_field') as $k){$v=(int)($c[$k]??0);if($v)$out[$v]=true;}
        return $out;
    }

    private static function native_field_cfg($field)
    {
        $out=array();
        try{
            if(class_exists('fields_types_cfg')){
                $cfg=new fields_types_cfg((string)($field['configuration']??''));
                foreach(array('use_global_list','suffix','prefix') as $k)$out[$k]=$cfg->get($k);
                return $out;
            }
        }catch(Throwable $e){}
        $j=json_decode((string)($field['configuration']??''),true);return is_array($j)?$j:array();
    }

    private static function native_choices_raw($field)
    {
        $out=array();$cfg=self::native_field_cfg($field);$list=(int)($cfg['use_global_list']??0);
        if($list>0 && self::table_exists('app_global_lists_choices')){
            $q=db_query('SELECT id,name FROM app_global_lists_choices WHERE lists_id='.$list.' ORDER BY sort_order,name,id');
        }elseif(self::table_exists('app_fields_choices')){
            $q=db_query('SELECT id,name FROM app_fields_choices WHERE fields_id='.(int)$field['id'].' ORDER BY sort_order,name,id');
        }else return $out;
        while($r=db_fetch_array($q))$out[]=array('id'=>(int)$r['id'],'value'=>(string)$r['name']);
        return $out;
    }

    private static function native_choices($field)
    {
        $out=self::native_choices_raw($field);$fid=(int)($field['id']??0);if($fid<1||count($out)<2)return $out;$cfg=self::option_order_overrides();$custom=$cfg[$fid]??array();if(!$custom)return $out;
        $rank=array();foreach($custom as $i=>$oid)$rank[(int)$oid]=$i;$base=array();foreach($out as $i=>$row)$base[(int)$row['id']]=$i;
        usort($out,function($a,$b)use($rank,$base){$ai=(int)$a['id'];$bi=(int)$b['id'];$ar=array_key_exists($ai,$rank)?$rank[$ai]:100000+($base[$ai]??0);$br=array_key_exists($bi,$rank)?$rank[$bi]:100000+($base[$bi]??0);if($ar===$br)return 0;return $ar<$br?-1:1;});return $out;
    }

    private static function native_characteristic_field($field_id)
    {
        $field_id=(int)$field_id;$fields=self::fields(27);if(!$field_id||!isset($fields[$field_id])||!self::visible($field_id))return null;
        $field=$fields[$field_id];$meta=self::native_characteristic_type($field);if(!$meta)return null;
        $cfg=self::native_field_cfg($field);$unit=trim(strip_tags((string)($cfg['suffix']??'')));
        $a=array('id'=>$field_id,'field_id'=>$field_id,'name'=>(string)$field['name'],'type'=>$meta['type'],'native_type'=>(string)$field['type'],'multiple'=>(bool)$meta['multiple'],'editable'=>self::editable($field_id),'unit'=>$unit,'options'=>array());
        if($meta['type']==='list')$a['options']=self::native_choices($field);
        return $a;
    }

    public static function attributes_all()
    {
        $out=array();$reserved=self::reserved_characteristic_fields();
        foreach(self::fields(27) as $fid=>$field){
            if(isset($reserved[(int)$fid]))continue;
            $a=self::native_characteristic_field($fid);if(!$a)continue;
            $out[(int)$fid]=$a;
        }
        uasort($out,function($a,$b){return strnatcasecmp($a['name'],$b['name']);});
        return $out;
    }

    public static function effective_attributes($group_id)
    {
        $group_id=(int)$group_id;if($group_id<=0)return array();$line=self::lineage($group_id);if(!$line)return array();
        $map=self::characteristic_bindings();$result=array();
        foreach($line as $gid){
            if(empty($map[$gid]))continue;
            foreach($map[$gid] as $fid=>$b){
                if($gid!==$group_id && empty($b['inherit_to_children']))continue;
                $a=self::native_characteristic_field($fid);if(!$a)continue;
                $a['required']=!empty($b['required']);$a['inherit_to_children']=!empty($b['inherit_to_children']);$a['filterable']=!empty($b['filterable']);$a['source_group_id']=$gid;$a['inherited']=$gid!==$group_id;$a['binding_sort']=(int)$b['sort_order'];$result[(int)$fid]=$a;
            }
        }
        uasort($result,function($a,$b){$x=(int)$a['binding_sort'];$y=(int)$b['binding_sort'];if($x===$y)return strnatcasecmp($a['name'],$b['name']);return $x<$y?-1:1;});
        return array_values($result);
    }

    public static function group_attribute_payload($group_id)
    {
        $group_id=self::id($group_id,true);$effective=self::effective_attributes($group_id);$filters=array();foreach($effective as $a)if(!empty($a['filterable']))$filters[]=$a;$filters=$group_id?self::apply_filter_order($group_id,$filters):$filters;$all=self::can('manage_attributes')?array_values(self::attributes_all()):array();$direct=array();
        if($group_id>0&&self::can('manage_attributes')){$map=self::characteristic_bindings();if(isset($map[$group_id]))foreach($map[$group_id] as $fid=>$b)$direct[(int)$fid]=array('required'=>!empty($b['required']),'inherit_to_children'=>!empty($b['inherit_to_children']),'filterable'=>!empty($b['filterable']),'sort_order'=>(int)$b['sort_order']);}
        return array('effective'=>$effective,'filters'=>$filters,'all'=>$all,'direct'=>$direct,'native'=>true);
    }

    public static function characteristics_management_payload($group_id=0)
    {
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');
        $group_id=self::id($group_id,true);if($group_id>0&&!self::group_exists($group_id))$group_id=0;
        $all=self::attributes_all();$fields=self::fields(27);$tabs=self::form_tabs(27);$bindings=self::characteristic_bindings();$effectiveById=array();
        if($group_id>0)foreach(self::effective_attributes($group_id) as $a)$effectiveById[(int)$a['id']]=$a;
        $rows=array();
        foreach($all as $fid=>$a){
            $fid=(int)$fid;$f=$fields[$fid]??array();$cfg=self::native_field_cfg($f);$assigned=array();
            foreach($bindings as $gid=>$set)if(isset($set[$fid]))$assigned[]=array('id'=>(int)$gid,'name'=>self::group_name((int)$gid),'required'=>!empty($set[$fid]['required']),'inherit_to_children'=>!empty($set[$fid]['inherit_to_children']),'filterable'=>!empty($set[$fid]['filterable']));
            $direct=($group_id>0&&isset($bindings[$group_id][$fid]))?$bindings[$group_id][$fid]:null;$eff=$effectiveById[$fid]??null;$tab=(int)($f['forms_tabs_id']??0);$notes=(string)($f['notes']??'');
            $a['form_tab_id']=$tab;$a['form_tab_name']=isset($tabs[$tab])?(string)$tabs[$tab]:'';$a['global_list_id']=(int)($cfg['use_global_list']??0);$a['created_by_felice']=(stripos($notes,'Felice Catalog')!==false);$a['assigned_groups']=$assigned;$a['assigned_count']=count($assigned);
            $a['direct_binding']=$direct?array('required'=>!empty($direct['required']),'inherit_to_children'=>!empty($direct['inherit_to_children']),'filterable'=>!empty($direct['filterable']),'sort_order'=>(int)($direct['sort_order']??0)):null;
            $a['effective_binding']=$eff?array('required'=>!empty($eff['required']),'inherit_to_children'=>!empty($eff['inherit_to_children']),'filterable'=>!empty($eff['filterable']),'source_group_id'=>(int)($eff['source_group_id']??0),'source_group_name'=>self::group_name((int)($eff['source_group_id']??0)),'inherited'=>!empty($eff['inherited'])):null;
            $rows[]=$a;
        }
        $filterOrder=array();if($group_id>0){$effective=self::effective_attributes($group_id);foreach($effective as $a)if(!empty($a['filterable']))$filterOrder[]=$a;$filterOrder=self::apply_filter_order($group_id,$filterOrder);}
        return array('all'=>$rows,'group_id'=>$group_id,'group_name'=>$group_id?self::group_name($group_id):'','filter_order'=>$filterOrder,'technical_tab'=>self::technical_data_tab(),'native'=>true);
    }

    private static function parse_option_lines($raw)
    {
        $out=array();$seen=array();
        foreach(preg_split('/\R/u',(string)$raw) as $v){$v=trim(preg_replace('/\s+/u',' ',$v));if($v==='')continue;$k=self::normalize_characteristic_name($v);if(isset($seen[$k]))continue;if((function_exists('mb_strlen')?mb_strlen($v,'UTF-8'):strlen($v))>120)throw new InvalidArgumentException('Значение списка длиннее 120 символов.');$seen[$k]=1;$out[]=$v;if(count($out)>300)throw new InvalidArgumentException('Допустимо до 300 значений списка.');}
        return $out;
    }

    private static function create_native_field_internal($name,$kind,$unit='',$options=array(),$global_list_id=0)
    {
        $kind=$kind==='list'?'list_single':$kind;
        $map=array('text'=>'fieldtype_input','number'=>'fieldtype_input_numeric','list_single'=>'fieldtype_dropdown','list_multi'=>'fieldtype_checkboxes','bool'=>'fieldtype_boolean');
        if(!isset($map[$kind]))throw new InvalidArgumentException('Некорректный тип характеристики.');
        if(!class_exists('entities')||!is_callable(array('entities','prepare_field')))throw new RuntimeException('Ядро CRM не предоставляет штатный механизм создания поля.');
        $tech=self::technical_data_tab();$tab=(int)($tech['id']??0);if(!$tab)throw new RuntimeException('В сущности 27 не найдена вкладка формы «Технические данные». Создайте её в настройках сущности и повторите операцию.');
        $native=$map[$kind];$fieldCfg=array();$global_list_id=(int)$global_list_id;
        if($global_list_id>0){if(!self::table_exists('app_global_lists')||!db_fetch_array(db_query('SELECT id FROM app_global_lists WHERE id='.$global_list_id.' LIMIT 1')))throw new InvalidArgumentException('Выбранный глобальный список не найден.');}
        if($kind==='text')$fieldCfg=array('width'=>'input-large','default_value'=>'','maxlength'=>'','is_unique'=>'0','unique_error_msg'=>'');
        elseif($kind==='number')$fieldCfg=array('width'=>'input-small','number_format'=>'2/.//*','is_unique'=>'0','unique_error_msg'=>'','default_value'=>'','prefix'=>'','suffix'=>$unit!==''?' '.$unit:'','display_prefix_suffix_in_form'=>'1','min_value'=>'','max_value'=>'','negative_number_color'=>'');
        elseif($kind==='bool')$fieldCfg=array('default_text'=>'','default_value'=>'false','width'=>'input-small','text_boolean_true'=>'','text_boolean_false'=>'');
        elseif($kind==='list_single')$fieldCfg=array('default_text'=>'','width'=>'input-medium','use_search'=>'1','use_global_list'=>(string)$global_list_id,'display_parent_name'=>'0','parent_name_separator'=>':');
        elseif($kind==='list_multi')$fieldCfg=array('display_as'=>'list-column-1','text_select_all'=>'','hide_field_if_empty'=>'1','use_global_list'=>(string)$global_list_id);
        $sort=0;if(class_exists('fields')&&is_callable(array('fields','get_last_sort_number')))try{$sort=(int)fields::get_last_sort_number($tab)+1;}catch(Throwable $e){}if(!$sort){$r=db_fetch_array(db_query('SELECT MAX(sort_order) AS m FROM app_fields WHERE forms_tabs_id='.$tab));$sort=(int)($r['m']??0)+1;}
        $data=array('forms_tabs_id'=>$tab,'name'=>$name,'type'=>$native,'short_name'=>'','notes'=>'Создано из Felice Catalog. Поле является штатным полем сущности 27.','is_heading'=>0,'is_required'=>0,'required_message'=>'','tooltip'=>'','tooltip_display_as'=>'','configuration'=>(class_exists('fields_types')&&is_callable(array('fields_types','prepare_configuration'))?fields_types::prepare_configuration($fieldCfg):json_encode($fieldCfg,JSON_UNESCAPED_UNICODE)),'entities_id'=>27,'sort_order'=>$sort);
        db_perform('app_fields',$data);$fid=(int)db_insert_id();if(!$fid)throw new RuntimeException('CRM не вернула ID нового поля.');
        try{entities::prepare_field(27,$fid,$native);if(class_exists('related_records')&&is_callable(array('related_records','prepare_entities_related_items_table')))related_records::prepare_entities_related_items_table(27,$fid);}catch(Throwable $e){throw new RuntimeException('Поле зарегистрировано как #'.$fid.', но CRM не смогла подготовить его колонку: '.$e->getMessage());}
        if(in_array($kind,array('list_single','list_multi'),true)&&$global_list_id===0){
            $n=10;foreach($options as $v){$row=array('fields_id'=>$fid,'parent_id'=>0,'name'=>$v,'is_default'=>0,'bg_color'=>'','sort_order'=>$n);if(self::table_column_exists('app_fields_choices','users'))$row['users']='';if(self::table_column_exists('app_fields_choices','value'))$row['value']='';db_perform('app_fields_choices',$row);$n+=10;}
        }
        self::reset_fields_cache();return $fid;
    }

    public static function create_attribute($data,$group_id)
    {
        global $app_user;if(!self::can('manage_attributes'))throw new RuntimeException('Нет права изменять характеристики.');if((int)($app_user['group_id']??-1)!==0)throw new RuntimeException('Создание нового штатного поля доступно только администратору CRM. Пользователь с правом характеристик может назначать уже существующие поля папкам.');$group_id=self::id($group_id,true);if($group_id>0&&!self::group_exists($group_id))throw new InvalidArgumentException('Выбранная группа для новой характеристики не найдена.');
        $name=trim(preg_replace('/\s+/u',' ',isset($data['name'])?(string)$data['name']:''));if($name===''||(function_exists('mb_strlen')?mb_strlen($name,'UTF-8'):strlen($name))>120)throw new InvalidArgumentException('Название характеристики: от 1 до 120 символов.');
        foreach(self::fields(27) as $f)if(self::normalize_characteristic_name($f['name']??'')===self::normalize_characteristic_name($name))throw new InvalidArgumentException('Штатное поле с таким названием уже существует. Найдите его в управлении характеристиками или штатных полях CRM.');
        $kind=isset($data['type'])?(string)$data['type']:'text';if($kind==='list')$kind='list_single';if(!in_array($kind,array('text','number','list_single','list_multi','bool'),true))throw new InvalidArgumentException('Некорректный тип характеристики.');
        $unit=trim((string)($data['unit']??''));if((function_exists('mb_strlen')?mb_strlen($unit,'UTF-8'):strlen($unit))>50)throw new InvalidArgumentException('Слишком длинная единица измерения.');
        $global=(int)($data['global_list_id']??0);$options=array();if(in_array($kind,array('list_single','list_multi'),true)&&$global===0){$options=self::parse_option_lines($data['options']??'');if(!$options)throw new InvalidArgumentException('Для списка добавьте хотя бы одно значение или выберите глобальный список.');}
        $fid=self::create_native_field_internal($name,$kind,$unit,$options,$global);if($group_id>0)self::bind_attribute($group_id,$fid,!empty($data['required']),isset($data['inherit'])?!empty($data['inherit']):true,isset($data['filterable'])?!empty($data['filterable']):true);self::audit('create_characteristic',0,0,array('field_id'=>$fid,'name'=>$name,'group_id'=>$group_id,'tab'=>'Технические данные'));return $fid;
    }

    public static function bind_attribute($group_id,$attribute_id,$required,$inherit,$filterable=true)
    {
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права изменять характеристики.');$group_id=self::id($group_id);$attribute_id=self::id($attribute_id);if(!self::group_exists($group_id))throw new RuntimeException('Группа не найдена.');$all=self::attributes_all();if(!isset($all[$attribute_id]))throw new RuntimeException('Штатное поле не подходит для характеристики или недоступно.');
        $map=self::characteristic_bindings();$max=0;if(isset($map[$group_id]))foreach($map[$group_id] as $b)$max=max($max,(int)$b['sort_order']);$map[$group_id][$attribute_id]=array('field_id'=>$attribute_id,'required'=>!empty($required)?1:0,'inherit_to_children'=>!empty($inherit)?1:0,'filterable'=>!empty($filterable)?1:0,'sort_order'=>isset($map[$group_id][$attribute_id])?(int)$map[$group_id][$attribute_id]['sort_order']:$max+10);self::save_characteristic_bindings($map);
    }

    public static function unbind_attribute($group_id,$attribute_id)
    {
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права изменять характеристики.');$group_id=self::id($group_id);$attribute_id=self::id($attribute_id);$map=self::characteristic_bindings();if(isset($map[$group_id][$attribute_id]))unset($map[$group_id][$attribute_id]);if(isset($map[$group_id])&&!$map[$group_id])unset($map[$group_id]);self::save_characteristic_bindings($map);
    }

    private static function characteristic_value_count($field_id)
    {
        $field_id=(int)$field_id;$table='app_entity_27';$column='field_'.$field_id;
        if($field_id<1||!self::table_exists($table)||!self::table_column_exists($table,$column))return 0;
        $q=db_query("SELECT COUNT(*) AS c FROM `{$table}` WHERE `{$column}` IS NOT NULL AND TRIM(CAST(`{$column}` AS CHAR))<>''");
        $r=db_fetch_array($q);return (int)($r['c']??0);
    }

    private static function characteristic_option_usage_count($field_id,$option_id,$multiple=false)
    {
        $field_id=(int)$field_id;$option_id=(int)$option_id;$table='app_entity_27';$column='field_'.$field_id;
        if($field_id<1||$option_id<1||!self::table_column_exists($table,$column))return 0;
        if($multiple)$where="FIND_IN_SET('".$option_id."',REPLACE(CAST(`{$column}` AS CHAR),' ',''))>0";
        else $where="CAST(`{$column}` AS CHAR)='".(int)$option_id."'";
        $r=db_fetch_array(db_query("SELECT COUNT(*) AS c FROM `{$table}` WHERE {$where}"));
        return (int)($r['c']??0);
    }

    public static function update_attribute_definition($data)
    {
        global $app_user;
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');
        if((int)($app_user['group_id']??-1)!==0)throw new RuntimeException('Редактирование штатного поля доступно только администратору CRM.');
        $fid=self::id($data['attribute_id']??0);$all=self::attributes_all();
        if(!$fid||!isset($all[$fid]))throw new RuntimeException('Характеристика не найдена или недоступна.');
        $fields=self::fields(27);$field=$fields[$fid]??null;if(!$field)throw new RuntimeException('Штатное поле не найдено.');
        $name=trim(preg_replace('/\s+/u',' ',(string)($data['name']??'')));
        if($name===''||(function_exists('mb_strlen')?mb_strlen($name,'UTF-8'):strlen($name))>120)throw new InvalidArgumentException('Название характеристики: от 1 до 120 символов.');
        foreach($fields as $otherId=>$f)if((int)$otherId!==$fid && self::normalize_characteristic_name($f['name']??'')===self::normalize_characteristic_name($name))throw new InvalidArgumentException('Поле с таким названием уже существует.');

        $meta=self::native_characteristic_type($field);$cfg=self::native_field_cfg($field);$global=(int)($cfg['use_global_list']??0);
        $preparedRows=null;$existing=array();$deleteIds=array();
        if($meta && $meta['type']==='list' && $global===0 && array_key_exists('options_json',$data)){
            $rows=json_decode((string)$data['options_json'],true);if(!is_array($rows))throw new InvalidArgumentException('Некорректный список значений характеристики.');if(count($rows)>300)throw new InvalidArgumentException('Допустимо до 300 значений списка.');
            foreach(self::native_choices($field) as $o)$existing[(int)$o['id']]=$o;
            $seenIds=array();$seenNames=array();$preparedRows=array();
            foreach($rows as $row){
                if(!is_array($row))continue;$oid=(int)($row['id']??0);$value=trim(preg_replace('/\s+/u',' ',(string)($row['value']??'')));if($value==='')continue;
                if((function_exists('mb_strlen')?mb_strlen($value,'UTF-8'):strlen($value))>120)throw new InvalidArgumentException('Значение списка длиннее 120 символов.');
                $nk=self::normalize_characteristic_name($value);if(isset($seenNames[$nk]))throw new InvalidArgumentException('Повторяющееся значение списка: '.$value);$seenNames[$nk]=true;
                if($oid>0){if(!isset($existing[$oid]))throw new InvalidArgumentException('Одно из значений списка больше не существует. Обновите окно.');if(isset($seenIds[$oid]))throw new InvalidArgumentException('Одно значение списка передано дважды.');$seenIds[$oid]=true;}
                $preparedRows[]=array('id'=>$oid,'value'=>$value);
            }
            foreach($existing as $oid=>$old)if(!isset($seenIds[$oid])){
                $used=self::characteristic_option_usage_count($fid,$oid,!empty($meta['multiple']));
                if($used>0)throw new RuntimeException('Нельзя удалить значение «'.$old['value'].'»: оно используется в '.$used.' товарах.');
                $deleteIds[]=(int)$oid;
            }
        }

        // All validation is complete before changing the native CRM field.
        db_perform('app_fields',array('name'=>$name),'update','id='.$fid.' AND entities_id=27');
        if(is_array($preparedRows)){
            $order=10;
            foreach($preparedRows as $row){
                $oid=(int)$row['id'];$value=$row['value'];
                if($oid>0)db_perform('app_fields_choices',array('name'=>$value,'sort_order'=>$order),'update','id='.$oid.' AND fields_id='.$fid);
                else{$new=array('fields_id'=>$fid,'parent_id'=>0,'name'=>$value,'is_default'=>0,'bg_color'=>'','sort_order'=>$order);if(self::table_column_exists('app_fields_choices','users'))$new['users']='';if(self::table_column_exists('app_fields_choices','value'))$new['value']='';db_perform('app_fields_choices',$new);}
                $order+=10;
            }
            foreach($deleteIds as $oid)db_query('DELETE FROM app_fields_choices WHERE id='.(int)$oid.' AND fields_id='.$fid);
            // The physical CRM list now follows the order submitted from the catalogue.
            // Drop an old catalogue-only override so newly created choice IDs cannot inherit stale positions.
            self::clear_option_order($fid);
        }
        self::reset_fields_cache();self::audit('edit_characteristic',0,0,array('field_id'=>$fid,'name'=>$name));
        return self::characteristics_management_payload(isset($data['group_id'])?$data['group_id']:0);
    }

    public static function attribute_delete_diagnostics($attribute_id)
    {
        global $app_user;
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');
        $fid=self::id($attribute_id);$all=self::attributes_all();if(!$fid||!isset($all[$fid]))throw new RuntimeException('Характеристика не найдена.');
        $fields=self::fields(27);$field=$fields[$fid]??array();$map=self::characteristic_bindings();$assigned=array();
        foreach($map as $gid=>$set)if(isset($set[$fid]))$assigned[]=array('id'=>(int)$gid,'name'=>self::group_name((int)$gid));
        $used=self::characteristic_value_count($fid);$created=(stripos((string)($field['notes']??''),'Felice Catalog')!==false);$isAdmin=((int)($app_user['group_id']??-1)===0);$reason='';
        if(!$isAdmin)$reason='Удаление штатного поля доступно только администратору CRM.';
        elseif(!$created)$reason='Это поле создано не Felice Catalog. Для безопасного физического удаления используйте штатную настройку полей CRM.';
        elseif($used>0)$reason='Поле заполнено в '.$used.' товарах. Сначала очистите или перенесите значения.';
        return array('id'=>$fid,'name'=>(string)$all[$fid]['name'],'value_count'=>$used,'assigned_groups'=>$assigned,'assigned_count'=>count($assigned),'created_by_felice'=>$created,'can_delete'=>($isAdmin&&$created&&$used===0),'reason'=>$reason,'confirmation'=>'УДАЛИТЬ #'.$fid);
    }

    public static function delete_attribute_definition($attribute_id,$confirmation)
    {
        global $app_user;
        if(!self::can('manage_attributes'))throw new RuntimeException('Нет права управлять характеристиками.');
        if((int)($app_user['group_id']??-1)!==0)throw new RuntimeException('Удаление штатного поля доступно только администратору CRM.');
        $d=self::attribute_delete_diagnostics($attribute_id);if(empty($d['can_delete']))throw new RuntimeException($d['reason']?:'Характеристику сейчас удалить нельзя.');
        if(!hash_equals((string)$d['confirmation'],trim((string)$confirmation)))throw new RuntimeException('Подтверждение удаления не совпало.');
        $fid=(int)$d['id'];$map=self::characteristic_bindings();foreach($map as $gid=>$set){if(isset($map[$gid][$fid]))unset($map[$gid][$fid]);if(isset($map[$gid])&&!$map[$gid])unset($map[$gid]);}self::save_characteristic_bindings($map);
        self::clear_option_order($fid);
        $orders=self::filter_order_overrides();$changed=false;foreach($orders as $gid=>$ids){$next=array_values(array_filter($ids,function($x)use($fid){return (int)$x!==$fid;}));if(count($next)!==count($ids)){$changed=true;if($next)$orders[$gid]=$next;else unset($orders[$gid]);}}if($changed){self::save_json_config(self::FILTER_ORDER_CONFIG_KEY,$orders);self::$filter_order_cache=null;}
        if(self::table_exists('app_fields_choices'))db_query('DELETE FROM app_fields_choices WHERE fields_id='.$fid);
        $column='field_'.$fid;if(self::table_column_exists('app_entity_27',$column))db_query('ALTER TABLE app_entity_27 DROP COLUMN `'.$column.'`');
        db_query('DELETE FROM app_fields WHERE id='.$fid.' AND entities_id=27');
        self::reset_fields_cache();self::$characteristics_cache=null;self::audit('delete_characteristic',0,0,array('field_id'=>$fid,'name'=>$d['name']));
        return array('deleted_id'=>$fid);
    }

    private static function native_value_payload($a,$row)
    {
        $fid=(int)$a['id'];$raw=isset($row['field_'.$fid])?(string)$row['field_'.$fid]:'';$a['value_text']='';$a['option_id']=0;$a['selected']=array();$a['display_value']=self::render_field($fid,$row);
        if($a['type']==='list'){
            $ids=array();foreach(preg_split('/\s*,\s*/',$raw,-1,PREG_SPLIT_NO_EMPTY) as $v)if(ctype_digit((string)$v))$ids[]=(int)$v;$ids=array_values(array_unique($ids));$a['selected']=$ids;$a['option_id']=$ids?(int)$ids[0]:0;
        }elseif($a['type']==='bool'){
            $l=strtolower(trim($raw));$a['value_text']=in_array($l,array('true','1'),true)?'1':(in_array($l,array('false','0'),true)?'0':'');
        }else $a['value_text']=$raw;
        return $a;
    }

    public static function product_row($product_id)
    {
        $cfg=self::config();$needed=array($cfg['name_field'],$cfg['article_field'],$cfg['photo_field'],$cfg['manufacturer_field'],$cfg['unit_field'],$cfg['price_field'],$cfg['stock1_onhand_field'],$cfg['stock1_reserved_field'],$cfg['stock2_onhand_field'],$cfg['stock2_reserved_field'],self::WAREHOUSE_PROGRAM_FIELD);$formula=self::formula_select($needed);$q=db_query('SELECT e.* '.$formula.' FROM app_entity_27 e WHERE e.id='.(int)$product_id.self::access_sql().' LIMIT 1');return db_fetch_array($q);
    }

    public static function product_card($product_id)
    {
        $product_id=self::id($product_id);$row=self::product_row($product_id);if(!$row)throw new RuntimeException('Товар недоступен.');$cfg=self::config();$gid=self::product_group($product_id,$row);$attrs=self::effective_attributes($gid);foreach($attrs as &$a)$a=self::native_value_payload($a,$row);unset($a);$stock=self::stock_values($row);$locations=self::inv_product_location_payload($product_id);
        return array('id'=>$product_id,'name'=>self::render_field($cfg['name_field'],$row),'article'=>self::render_field($cfg['article_field'],$row),'manufacturer'=>self::render_field($cfg['manufacturer_field'],$row),'price'=>self::render_field($cfg['price_field'],$row),'stock1'=>self::format_number($stock['stock1']),'stock2'=>self::format_number($stock['stock2']),'image'=>self::image_url($row),'group_id'=>$gid,'group_name'=>self::group_name($gid),'warehouse_program'=>self::warehouse_program_flag($row),'locations'=>$locations['locations'],'locations_available'=>$locations['locations_available'],'locations_warning'=>$locations['locations_warning'],'attributes'=>$attrs,'info_url'=>url_for('items/info','path=27-'.$product_id),'edit_url'=>url_for('items/form','path=27-'.$product_id.'&id='.$product_id));
    }

    private static function normalize_native_value_for_save($a,$value)
    {
        if($a['type']==='list'){
            $allowed=array();foreach($a['options'] as $o)$allowed[(int)$o['id']]=true;
            if(!empty($a['multiple'])){$vals=is_array($value)?$value:preg_split('/\s*,\s*/',(string)$value,-1,PREG_SPLIT_NO_EMPTY);$ids=array();foreach($vals as $v){if($v===''||$v===null)continue;if(!ctype_digit((string)$v)||!isset($allowed[(int)$v]))throw new InvalidArgumentException('Выбрано недопустимое значение характеристики «'.$a['name'].'».');$ids[(int)$v]=(int)$v;}return implode(',',array_values($ids));}
            $v=(string)$value;if($v==='')return '';if(!ctype_digit($v)||!isset($allowed[(int)$v]))throw new InvalidArgumentException('Выбрано недопустимое значение характеристики «'.$a['name'].'».');return (string)(int)$v;
        }
        if($a['type']==='bool'){$v=(string)$value;if($v==='')return '';if($v==='1')return 'true';if($v==='0')return 'false';throw new InvalidArgumentException('Некорректное значение Да/Нет.');}
        if($a['type']==='number'){$raw=str_replace(array(' ',"\xc2\xa0",','),array('','','.'),trim((string)$value));if($raw!==''&&!preg_match('/^-?\d+(?:\.\d{1,8})?$/D',$raw))throw new InvalidArgumentException('Характеристика «'.$a['name'].'» должна быть числом.');return $raw;}
        $text=trim((string)$value);if((function_exists('mb_strlen')?mb_strlen($text,'UTF-8'):strlen($text))>2000)throw new InvalidArgumentException('Слишком длинное значение «'.$a['name'].'».');return $text;
    }

    public static function save_product_values($product_id,$values)
    {
        if(!self::can('edit_attributes'))throw new RuntimeException('Нет права изменять характеристики товаров.');$product_id=self::id($product_id);self::verify_products(array($product_id));if(!is_array($values)||count($values)>200)throw new InvalidArgumentException('Некорректный набор характеристик.');$gid=self::product_group($product_id);$effective=self::effective_attributes($gid);$allowed=array();foreach($effective as $a)$allowed[(int)$a['id']]=$a;$data=array();
        foreach($values as $fid=>$value){$fid=self::id((string)$fid);if(!isset($allowed[$fid]))continue;$a=$allowed[$fid];if(empty($a['editable']))throw new RuntimeException('Штатное поле «'.$a['name'].'» доступно только для чтения.');$native=self::normalize_native_value_for_save($a,$value);if(!empty($a['required'])&&$native==='')throw new InvalidArgumentException('Заполните обязательную характеристику «'.$a['name'].'».');$data['field_'.$fid]=$native;}
        if(!$data)return;
        // Felice Catalog edits ordinary native columns of entity 27.  Do not call
        // items::update_by_id() from this AJAX endpoint: in Rukovoditel 3.7.2
        // that helper also enters notification/process code which expects a normal
        // items controller path.  From a plugin AJAX context it can produce PHP
        // warnings in includes/classes/items/items.php and corrupt the JSON reply.
        // Field/entity access has already been checked above; write only validated
        // field_ID values to the native entity row and keep standard update metadata.
        global $app_user;
        if(self::table_column_exists('app_entity_27','date_updated'))$data['date_updated']=time();
        if(self::table_column_exists('app_entity_27','updated_by'))$data['updated_by']=(int)($app_user['id']??0);
        db_query('START TRANSACTION');
        try{
            db_perform('app_entity_27',$data,'update','id='.(int)$product_id);
            db_query('COMMIT');
        }catch(Throwable $e){
            db_query('ROLLBACK');
            throw $e;
        }
        self::audit('edit_characteristics',$product_id,0,array('fields'=>array_keys($data)));
    }

    private static function bulk_value_signature($a,$row)
    {
        $v=self::native_value_payload($a,$row);
        if($a['type']==='list'){
            if(!empty($a['multiple'])){$x=array_map('intval',(array)$v['selected']);sort($x,SORT_NUMERIC);return 'm:'.implode(',',$x);}
            return 's:'.(int)$v['option_id'];
        }
        return 'v:'.(string)$v['value_text'];
    }

    public static function bulk_edit_payload($ids)
    {
        if(!is_array($ids))throw new InvalidArgumentException('Некорректный список товаров.');
        $ids=self::verify_products($ids);$rows=array();
        $q=db_query('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',$ids).')'.self::access_sql());
        while($r=db_fetch_array($q))$rows[(int)$r['id']]=$r;
        $common=null;$groups=array();$productPreview=array();
        foreach($ids as $pid){
            $r=$rows[$pid];$gid=self::product_group($pid,$r);$groups[$gid]=($groups[$gid]??0)+1;
            if(count($productPreview)<8){$cfg=self::config();$productPreview[]=array('id'=>$pid,'name'=>self::render_field($cfg['name_field'],$r),'article'=>self::render_field($cfg['article_field'],$r));}
            $emap=array();foreach(self::effective_attributes($gid) as $a)$emap[(int)$a['id']]=$a;
            if($common===null)$common=$emap;else{
                foreach(array_keys($common) as $fid){
                    if(!isset($emap[$fid])){unset($common[$fid]);continue;}
                    // Same native field, but preserve the strictest presentation rule.
                    $common[$fid]['required']=!empty($common[$fid]['required'])||!empty($emap[$fid]['required']);
                    $common[$fid]['filterable']=!empty($common[$fid]['filterable'])||!empty($emap[$fid]['filterable']);
                }
            }
        }
        if($common===null)$common=array();$attrs=array();
        foreach($common as $fid=>$a){
            $first=null;$firstPayload=null;$mixed=false;
            foreach($ids as $pid){$sig=self::bulk_value_signature($a,$rows[$pid]);if($first===null){$first=$sig;$firstPayload=self::native_value_payload($a,$rows[$pid]);}elseif($sig!==$first)$mixed=true;}
            $x=$firstPayload?:$a;$x['mixed']=$mixed;$attrs[]=$x;
        }
        uasort($attrs,function($a,$b){$x=(int)($a['binding_sort']??0);$y=(int)($b['binding_sort']??0);if($x===$y)return strnatcasecmp((string)$a['name'],(string)$b['name']);return $x<$y?-1:1;});
        $groupRows=array();foreach($groups as $gid=>$count)$groupRows[]=array('group_id'=>(int)$gid,'name'=>self::group_name((int)$gid),'count'=>(int)$count);
        return array('count'=>count($ids),'ids'=>$ids,'groups'=>$groupRows,'products'=>$productPreview,'attributes'=>array_values($attrs),'can_edit'=>self::can('edit_attributes'));
    }

    public static function bulk_save_product_values($ids,$values)
    {
        if(!self::can('edit_attributes'))throw new RuntimeException('Нет права массово изменять характеристики товаров.');
        if(!is_array($ids)||!is_array($values)||count($values)<1||count($values)>200)throw new InvalidArgumentException('Выберите товары и хотя бы одну характеристику.');
        $ids=self::verify_products($ids);$rows=array();$q=db_query('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',$ids).')'.self::access_sql());while($r=db_fetch_array($q))$rows[(int)$r['id']]=$r;
        $fieldValues=array();foreach($values as $fid=>$value){$fid=self::id((string)$fid);$fieldValues[$fid]=$value;}
        $updates=array();
        foreach($ids as $pid){
            $r=$rows[$pid];$gid=self::product_group($pid,$r);$allowed=array();foreach(self::effective_attributes($gid) as $a)$allowed[(int)$a['id']]=$a;$data=array();
            foreach($fieldValues as $fid=>$value){
                if(!isset($allowed[$fid]))throw new RuntimeException('Поле #'.$fid.' не является общей назначенной характеристикой для всех выбранных товаров. Обновите выделение.');
                $a=$allowed[$fid];if(empty($a['editable']))throw new RuntimeException('Штатное поле «'.$a['name'].'» доступно только для чтения.');
                $native=self::normalize_native_value_for_save($a,$value);if(!empty($a['required'])&&$native==='')throw new InvalidArgumentException('Нельзя очистить обязательную характеристику «'.$a['name'].'».');$data['field_'.$fid]=$native;
            }
            global $app_user;if(self::table_column_exists('app_entity_27','date_updated'))$data['date_updated']=time();if(self::table_column_exists('app_entity_27','updated_by'))$data['updated_by']=(int)($app_user['id']??0);$updates[$pid]=$data;
        }
        db_query('START TRANSACTION');try{foreach($updates as $pid=>$data)db_perform('app_entity_27',$data,'update','id='.(int)$pid);db_query('COMMIT');}catch(Throwable $e){db_query('ROLLBACK');throw $e;}
        self::audit('bulk_edit_characteristics',0,0,array('products'=>$ids,'fields'=>array_keys($fieldValues),'count'=>count($ids)));
        return array('updated'=>count($ids),'fields'=>count($fieldValues));
    }

    private static function report_entity_can_view($entity_id)
    {
        try { return self::native_can((int)$entity_id,'view'); }
        catch(Throwable $e) { return false; }
    }

    private static function report_access_sql($entity_id)
    {
        $entity_id=(int)$entity_id;
        return $entity_id?self::native_access_sql($entity_id):' AND 1=0';
    }

    private static function report_date_range($from,$to)
    {
        $out=array('from'=>0,'to'=>0);
        foreach(array('from','to') as $k){
            $v=trim((string)($k==='from'?$from:$to));
            if($v==='') continue;
            if(!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$v)) throw new InvalidArgumentException('Некорректная дата отчёта.');
            $ts=strtotime($v.' '.($k==='from'?'00:00:00':'23:59:59'));
            if(!$ts) throw new InvalidArgumentException('Некорректная дата отчёта.');
            $out[$k]=$ts;
        }
        if($out['from'] && $out['to'] && $out['from']>$out['to']) throw new InvalidArgumentException('Дата начала больше даты окончания.');
        return $out;
    }

    private static function report_choice_map($entity_id,$field_id)
    {
        $out=array();$fields=self::fields((int)$entity_id);$field_id=(int)$field_id;
        if(!isset($fields[$field_id])) return $out;
        $cfg=self::native_field_cfg($fields[$field_id]);$list=(int)($cfg['use_global_list']??0);
        if(!$list || !self::table_exists('app_global_lists_choices')) return $out;
        $q=db_query('SELECT id,name,bg_color,sort_order FROM app_global_lists_choices WHERE lists_id='.$list.' AND is_active=1 ORDER BY sort_order,id');
        while($r=db_fetch_array($q))$out[(int)$r['id']]=array('id'=>(int)$r['id'],'name'=>(string)$r['name'],'color'=>(string)$r['bg_color']);
        return $out;
    }

    private static function report_entity_heading_field($entity_id)
    {
        $entity_id=(int)$entity_id;$fields=self::fields($entity_id);
        foreach($fields as $f) if(!empty($f['is_heading']) && !empty($f['name'])) return (int)$f['id'];
        foreach($fields as $f) if(in_array((string)$f['type'],array('fieldtype_input','fieldtype_text_pattern_static'),true) && trim((string)$f['name'])!=='') return (int)$f['id'];
        return 0;
    }

    private static function report_entity_labels($entity_id,array $ids,$preferred_field=0)
    {
        $entity_id=(int)$entity_id;$clean=array();foreach($ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}if(!$clean)return array();
        $out=array();foreach($clean as $id)$out[$id]='#'.$id;
        if(!self::report_entity_can_view($entity_id)) return $out;
        $field=(int)$preferred_field;if(!$field || !self::field_exists($entity_id,$field))$field=self::report_entity_heading_field($entity_id);
        if(!$field)return $out;
        $q=db_query('SELECT e.id,e.field_'.$field.' AS v FROM app_entity_'.$entity_id.' e WHERE e.id IN ('.implode(',',array_values($clean)).')'.self::report_access_sql($entity_id));
        while($r=db_fetch_array($q)){$id=(int)$r['id'];$v=self::plain($r['v']??'');if($v!=='')$out[$id]=$v;}
        return $out;
    }

    private static function report_warehouse_options()
    {
        if(!self::report_entity_can_view(29) || !self::table_exists('app_entity_29'))return array();
        $out=array();$q=db_query('SELECT e.id,e.field_256 AS name FROM app_entity_29 e WHERE e.id>0'.self::report_access_sql(29).' ORDER BY e.field_256,e.id');
        while($r=db_fetch_array($q))$out[]=array('id'=>(int)$r['id'],'name'=>self::plain($r['name']??('#'.$r['id'])));return $out;
    }

    private static function report_native_product_fields($row)
    {
        $out=array();$skip=array('fieldtype_action','fieldtype_id','fieldtype_date_added','fieldtype_date_updated','fieldtype_created_by','fieldtype_parent_item_id','fieldtype_section','fieldtype_php_code','fieldtype_ajax_request','fieldtype_formula','fieldtype_mysql_query','fieldtype_related_records','fieldtype_items_by_query','fieldtype_subentity_form','fieldtype_process_button','fieldtype_image_ajax','fieldtype_attachments');
        $recommendedField=(int)(self::config()['recommended_products_field']??0);
        foreach(self::fields(27) as $fid=>$f){
            if((int)$fid===$recommendedField || trim((string)$f['name'])==='' || in_array((string)$f['type'],$skip,true) || !self::visible($fid))continue;
            $raw=isset($row['field_'.$fid])?(string)$row['field_'.$fid]:'';
            if(trim($raw)==='')continue;
            $value='';
            if(in_array((string)$f['type'],array('fieldtype_entity','fieldtype_entity_ajax'),true)){
                $cfg=self::native_field_cfg($f);$eid=(int)($cfg['entity_id']??0);$ids=array();foreach(preg_split('/\s*,\s*/',$raw,-1,PREG_SPLIT_NO_EMPTY) as $v)if(ctype_digit((string)$v))$ids[]=(int)$v;
                $labels=$eid?self::report_entity_labels($eid,$ids):array();$vals=array();foreach($ids as $id)$vals[]=$labels[$id]??('#'.$id);$value=implode(', ',$vals);
            }elseif(strpos((string)$f['type'],'date')!==false && ctype_digit(trim($raw)) && (int)$raw>0){$value=date('d.m.Y H:i',(int)$raw);}
            else{$value=self::render_field($fid,$row);if($value==='')$value=self::plain($raw);}
            if($value==='')continue;$out[]=array('field_id'=>(int)$fid,'name'=>(string)$f['name'],'value'=>$value,'type'=>(string)$f['type']);
            if(count($out)>=80)break;
        }
        return $out;
    }

    private static function recommended_field_id()
    {
        $fid=(int)(self::config()['recommended_products_field']??0);
        if($fid<1 || !self::field_exists(27,$fid))return 0;
        $fields=self::fields(27);$f=$fields[$fid]??null;
        if(!$f || (string)($f['type']??'')!=='fieldtype_entity_ajax')return 0;
        $cfg=json_decode((string)($f['configuration']??''),true);
        return is_array($cfg) && (int)($cfg['entity_id']??0)===27 ? $fid : 0;
    }

    private static function recommended_ids_from_row($row,$selfId=0)
    {
        $fid=self::recommended_field_id();if(!$fid||!is_array($row))return array();
        $raw=$row['field_'.$fid]??'';$parts=is_array($raw)?$raw:preg_split('/[^0-9]+/',(string)$raw,-1,PREG_SPLIT_NO_EMPTY);
        $out=array();foreach((array)$parts as $v){$id=(int)$v;if($id>0&&$id!==(int)$selfId)$out[$id]=$id;if(count($out)>=100)break;}
        return array_values($out);
    }

    private static function recommended_quantity_map($product_id,$ids)
    {
        $product_id=(int)$product_id;$clean=array();foreach((array)$ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}
        $out=array();if($product_id<1||!$clean||!self::table_exists(self::TABLE_RECOMMENDED_QTY))return $out;
        $q=db_query('SELECT related_product_id,quantity_per_unit FROM '.self::TABLE_RECOMMENDED_QTY.' WHERE product_id='.$product_id.' AND related_product_id IN ('.implode(',',array_values($clean)).')');
        while($r=db_fetch_array($q)){
            $id=(int)$r['related_product_id'];$raw=$r['quantity_per_unit'];
            if($raw===null||$raw==='')continue;$v=rtrim(rtrim(number_format((float)$raw,8,'.',''),'0'),'.');if($v!==''&&(float)$v>0)$out[$id]=$v;
        }
        return $out;
    }

    private static function normalize_recommended_quantity($raw)
    {
        if($raw===null)return null;if(!is_scalar($raw))throw new InvalidArgumentException('Некорректное количество рекомендуемого товара.');
        $s=str_replace(',','.',trim((string)$raw));if($s==='')return null;
        if(!preg_match('/^\d+(?:\.\d{1,8})?$/D',$s)||!is_finite((float)$s)||(float)$s<=0||(float)$s>999999999)throw new InvalidArgumentException('Количество рекомендуемого товара должно быть больше нуля, не более 8 знаков после запятой.');
        return rtrim(rtrim(number_format((float)$s,8,'.',''),'0'),'.');
    }

    private static function recommended_cards_by_ids($ids,$product_id=0)
    {
        $clean=array();foreach((array)$ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}if(!$clean)return array();
        $cfg=self::config();$name=(int)$cfg['name_field'];$article=(int)$cfg['article_field'];$qty=self::recommended_quantity_map((int)$product_id,array_values($clean));
        $rows=array();$q=db_query('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',array_values($clean)).')'.self::access_sql());
        while($r=db_fetch_array($q))$rows[(int)$r['id']]=$r;$out=array();
        foreach($clean as $id){if(!isset($rows[$id]))continue;$r=$rows[$id];$out[]=array('id'=>$id,'name'=>self::render_field($name,$r),'article'=>self::render_field($article,$r),'image'=>self::image_url($r),'warehouse_program'=>self::warehouse_program_flag($r),'quantity_per_unit'=>$qty[$id]??'');}
        return $out;
    }

    public static function recommended_payload($product_id)
    {
        $product_id=self::id($product_id);$row=self::product_row($product_id);if(!$row)throw new RuntimeException('Товар недоступен.');
        $fid=self::recommended_field_id();$ids=$fid?self::recommended_ids_from_row($row,$product_id):array();
        return array('field_id'=>$fid,'items'=>self::recommended_cards_by_ids($ids,$product_id),'can_edit'=>$fid>0&&self::can('edit_product')&&self::editable($fid),'quantity_supported'=>self::table_exists(self::TABLE_RECOMMENDED_QTY));
    }

    public static function recommended_search($product_id,$query)
    {
        $product_id=self::id($product_id);if(!self::product_row($product_id))throw new RuntimeException('Товар недоступен.');
        $query=trim((string)$query);if((function_exists('mb_strlen')?mb_strlen($query,'UTF-8'):strlen($query))>120)throw new InvalidArgumentException('Слишком длинный поиск.');
        $cfg=self::config();$nf=(int)$cfg['name_field'];$af=(int)$cfg['article_field'];$where=' WHERE e.id>0 AND e.id<>'.$product_id.self::access_sql();
        if($query!==''){$like=db_input('%'.str_replace(array('!','%','_'),array('!!','!%','!_'),$query).'%');$parts=array("e.field_{$nf} LIKE '{$like}' ESCAPE '!'","e.field_{$af} LIKE '{$like}' ESCAPE '!'");if(ctype_digit($query))$parts[]='e.id='.(int)$query;$where.=' AND ('.implode(' OR ',$parts).')';}
        $rows=array();$q=db_query('SELECT e.* FROM app_entity_27 e'.$where.' ORDER BY e.id DESC LIMIT 30');while($r=db_fetch_array($q))$rows[(int)$r['id']]=$r;
        $out=array();foreach($rows as $id=>$r)$out[]=array('id'=>$id,'name'=>self::render_field($nf,$r),'article'=>self::render_field($af,$r),'image'=>self::image_url($r),'warehouse_program'=>self::warehouse_program_flag($r));return $out;
    }

    public static function save_recommended_products($product_id,$items)
    {
        global $app_user;$product_id=self::id($product_id);if(!self::can('edit_product'))throw new RuntimeException('Нет права редактировать товар.');
        $fid=self::recommended_field_id();if(!$fid)throw new RuntimeException('Поле 27/912 «Рекомендуемые товары» не настроено.');if(!self::editable($fid))throw new RuntimeException('Поле рекомендуемых товаров доступно только для чтения.');
        self::verify_products(array($product_id));if(!is_array($items))throw new InvalidArgumentException('Некорректный список рекомендуемых товаров.');
        $clean=array();$quantities=array();
        foreach($items as $item){
            $id=0;$qty=null;
            if(is_array($item)){$id=(int)($item['id']??0);$qty=self::normalize_recommended_quantity($item['quantity_per_unit']??($item['quantity']??null));}
            else{$id=(int)$item;}
            if($id<1||$id===$product_id)continue;if(isset($clean[$id]))continue;$clean[$id]=$id;if($qty!==null)$quantities[$id]=$qty;
            if(count($clean)>100)throw new InvalidArgumentException('Можно указать не более 100 рекомендуемых товаров.');
        }
        if($clean)self::verify_products(array_values($clean));$data=array('field_'.$fid=>implode(',',array_values($clean)));
        if(self::table_column_exists('app_entity_27','date_updated'))$data['date_updated']=time();if(self::table_column_exists('app_entity_27','updated_by'))$data['updated_by']=(int)($app_user['id']??0);
        db_query('START TRANSACTION');
        try{
            db_perform('app_entity_27',$data,'update','id='.$product_id);
            if(self::table_exists(self::TABLE_RECOMMENDED_QTY)){
                db_query('DELETE FROM '.self::TABLE_RECOMMENDED_QTY.' WHERE product_id='.$product_id);
                foreach($quantities as $rid=>$qty)db_perform(self::TABLE_RECOMMENDED_QTY,array('product_id'=>$product_id,'related_product_id'=>(int)$rid,'quantity_per_unit'=>$qty,'updated_by'=>(int)($app_user['id']??0),'updated_at'=>time()));
            }
            db_query('COMMIT');
        }catch(Throwable $e){db_query('ROLLBACK');throw $e;}
        self::audit('edit_recommended_products',$product_id,0,array('field_id'=>$fid,'recommended_ids'=>array_values($clean),'quantity_per_unit'=>$quantities));
        return self::recommended_payload($product_id);
    }

    public static function product_workspace($product_id)
    {
        $product_id=self::id($product_id);$row=self::product_row($product_id);if(!$row)throw new RuntimeException('Товар недоступен.');$product=self::product_card($product_id);
        $orders=self::report_entity_can_view(36)&&self::report_entity_can_view(37);$movements=self::report_entity_can_view(30);$sales=$orders&&$movements;
        $reserve_qty=0.0;$reserve_orders=0;
        if($orders && self::field_exists(37,967)){
            $q=db_query("SELECT COALESCE(SUM(CAST(NULLIF(e.field_967,'') AS DECIMAL(30,8))),0) AS qty,COUNT(DISTINCT e.parent_item_id) AS orders FROM app_entity_37 e WHERE e.field_602='".$product_id."' AND CAST(IFNULL(NULLIF(e.field_967,''),'0') AS DECIMAL(30,8))>0".self::report_access_sql(37));
            if($r=db_fetch_array($q)){$reserve_qty=(float)$r['qty'];$reserve_orders=(int)$r['orders'];}
        }
        return array(
            'product'=>$product,
            'native_fields'=>self::report_native_product_fields($row),
            'report_permissions'=>array('orders'=>$orders,'movements'=>$movements,'sales'=>$sales),
            'warehouses'=>self::report_warehouse_options(),
            'order_statuses'=>array_values(self::report_choice_map(36,522)),
            'movement_types'=>array_values(self::report_choice_map(30,267)),
            'reserve_summary'=>array('quantity'=>self::format_number($reserve_qty),'orders'=>$reserve_orders),
            'recommended'=>self::recommended_payload($product_id),
        );
    }

    private static function report_fetch_orders(array $ids,$date,$status=0)
    {
        $clean=array();foreach($ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}if(!$clean)return array();
        $where=' WHERE e.id IN ('.implode(',',array_values($clean)).')';
        if(!empty($date['from']))$where.=' AND COALESCE(NULLIF(e.field_524,0),e.date_added)>='.(int)$date['from'];
        if(!empty($date['to']))$where.=' AND COALESCE(NULLIF(e.field_524,0),e.date_added)<='.(int)$date['to'];
        if((int)$status>0)$where.=' AND e.field_522='.(int)$status;
        $out=array();$q=db_query('SELECT e.id,e.date_added,e.field_522,e.field_524,e.field_528 FROM app_entity_36 e'.$where.self::report_access_sql(36));
        while($r=db_fetch_array($q))$out[(int)$r['id']]=$r;return $out;
    }

    private static function report_orders($product_id,$params)
    {
        if(!self::report_entity_can_view(36)||!self::report_entity_can_view(37))throw new RuntimeException('Нет доступа к заказам.');
        $date=self::report_date_range($params['from']??'',$params['to']??'');$status=isset($params['status'])?(int)$params['status']:0;$warehouse=isset($params['warehouse'])?(int)$params['warehouse']:0;$reserveOnly=!isset($params['reserve_only'])||!empty($params['reserve_only']);
        $where=" WHERE e.field_602='".(int)$product_id."'";if($reserveOnly)$where.=" AND CAST(IFNULL(NULLIF(e.field_967,''),'0') AS DECIMAL(30,8))>0";if($warehouse>0)$where.=' AND e.field_905='.(int)$warehouse;
        $lines=array();$orderIds=array();$warehouseIds=array();$q=db_query('SELECT e.id,e.parent_item_id,e.date_added,e.field_606,e.field_622,e.field_967,e.field_905,e.field_909,e.field_604 FROM app_entity_37 e'.$where.self::report_access_sql(37).' ORDER BY e.id DESC LIMIT 2000');
        while($r=db_fetch_array($q)){$lines[]=$r;$oid=(int)$r['parent_item_id'];if($oid)$orderIds[$oid]=$oid;$wid=(int)$r['field_905'];if($wid)$warehouseIds[$wid]=$wid;}
        $orders=self::report_fetch_orders(array_values($orderIds),$date,$status);$clientIds=array();foreach($orders as $o){$cid=(int)$o['field_528'];if($cid)$clientIds[$cid]=$cid;}$clients=self::report_entity_labels(33,array_values($clientIds),329);$warehouses=self::report_entity_labels(29,array_values($warehouseIds),256);$statuses=self::report_choice_map(36,522);
        $rows=array();$sumReserve=0.0;$sumQty=0.0;
        foreach($lines as $l){$oid=(int)$l['parent_item_id'];if(!isset($orders[$oid]))continue;$o=$orders[$oid];$qty=self::number($l['field_606'])??0.0;$res=self::number($l['field_967'])??0.0;$sumQty+=$qty;$sumReserve+=$res;$ts=(int)($o['field_524']?:$o['date_added']);$sid=(int)$o['field_522'];$cid=(int)$o['field_528'];$wid=(int)$l['field_905'];
            $rows[]=array('line_id'=>(int)$l['id'],'order_id'=>$oid,'order_url'=>url_for('items/info','path=36-'.$oid),'date'=>$ts?date('d.m.Y H:i',$ts):'','date_ts'=>$ts,'client'=>$clients[$cid]??($cid?'#'.$cid:''),'status'=>$statuses[$sid]['name']??($sid?'#'.$sid:''),'status_color'=>$statuses[$sid]['color']??'','quantity'=>self::format_number($qty),'reserve'=>self::format_number($res),'warehouse'=>$warehouses[$wid]??($wid?'#'.$wid:''),'reserve_until'=>(int)$l['field_909']?date('d.m.Y H:i',(int)$l['field_909']):'','sale_price'=>self::format_number(self::number($l['field_622'])));
        }
        usort($rows,function($a,$b){return $a['date_ts']===$b['date_ts']?($b['order_id']<=>$a['order_id']):($b['date_ts']<=>$a['date_ts']);});if(count($rows)>300)$rows=array_slice($rows,0,300);
        return array('rows'=>$rows,'summary'=>array('rows'=>count($rows),'quantity'=>self::format_number($sumQty),'reserve'=>self::format_number($sumReserve)));
    }

    private static function report_movement_base($product_id,$params,$salesOnly=false)
    {
        if(!self::report_entity_can_view(30))throw new RuntimeException('Нет доступа к движениям по складам.');$date=self::report_date_range($params['from']??'',$params['to']??'');$type=$salesOnly?5:(isset($params['type'])?(int)$params['type']:0);$warehouse=isset($params['warehouse'])?(int)$params['warehouse']:0;
        $where=" WHERE e.field_264='".(int)$product_id."'";if($type>0)$where.=' AND e.field_267='.(int)$type;if($date['from'])$where.=' AND COALESCE(NULLIF(e.field_277,0),e.date_added)>='.(int)$date['from'];if($date['to'])$where.=' AND COALESCE(NULLIF(e.field_277,0),e.date_added)<='.(int)$date['to'];if($warehouse>0)$where.=' AND (e.field_270='.(int)$warehouse.' OR e.field_271='.(int)$warehouse.')';
        $out=array();$q=db_query('SELECT e.id,e.date_added,e.field_265,e.field_266,e.field_267,e.field_270,e.field_271,e.field_277,e.field_279,e.field_954 FROM app_entity_30 e'.$where.self::report_access_sql(30).' ORDER BY COALESCE(NULLIF(e.field_277,0),e.date_added) DESC,e.id DESC LIMIT '.($salesOnly?8000:500));while($r=db_fetch_array($q))$out[(int)$r['id']]=$r;return $out;
    }

    private static function report_relation_map($table,$leftCol,$rightCol,array $ids)
    {
        if(!self::table_exists($table)||!$ids)return array();$clean=array();foreach($ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}if(!$clean)return array();$out=array();$q=db_query('SELECT '.$leftCol.' AS l,'.$rightCol.' AS r FROM '.$table.' WHERE '.$leftCol.' IN ('.implode(',',array_values($clean)).')');while($r=db_fetch_array($q)){$l=(int)$r['l'];$rr=(int)$r['r'];if($l&&$rr)$out[$l][]=$rr;}return $out;
    }

    private static function report_lines_by_ids(array $ids,$product_id)
    {
        if(!self::report_entity_can_view(37)||!$ids)return array();$clean=array();foreach($ids as $id){$id=(int)$id;if($id>0)$clean[$id]=$id;}if(!$clean)return array();$out=array();$q=db_query("SELECT e.id,e.parent_item_id,e.field_602,e.field_603,e.field_606,e.field_622,e.field_900 FROM app_entity_37 e WHERE e.id IN (".implode(',',array_values($clean)).") AND e.field_602='".(int)$product_id."'".self::report_access_sql(37));while($r=db_fetch_array($q))$out[(int)$r['id']]=$r;return $out;
    }

    private static function report_sales($product_id,$params)
    {
        if(!self::report_entity_can_view(36)||!self::report_entity_can_view(37)||!self::report_entity_can_view(30))throw new RuntimeException('Нет доступа к данным продаж.');
        $moves=self::report_movement_base($product_id,$params,true);if(!$moves)return array('rows'=>array(),'summary'=>array('quantity'=>'0','revenue'=>'0','cost'=>'0','profit'=>'0','margin'=>'0%','unlinked'=>0));$moveIds=array_keys($moves);$rel=self::report_relation_map('app_related_items_30_37','entity_30_items_id','entity_37_items_id',$moveIds);$lineIds=array();foreach($rel as $a)foreach($a as $id)$lineIds[$id]=$id;$lines=self::report_lines_by_ids(array_values($lineIds),$product_id);$orderIds=array();foreach($lines as $l)$orderIds[(int)$l['parent_item_id']]=(int)$l['parent_item_id'];$orders=self::report_fetch_orders(array_values($orderIds),array('from'=>0,'to'=>0),0);$clientIds=array();foreach($orders as $o){$cid=(int)$o['field_528'];if($cid)$clientIds[$cid]=$cid;}$clients=self::report_entity_labels(33,array_values($clientIds),329);$warehouseIds=array();foreach($moves as $m){$w=(int)$m['field_270'];if($w)$warehouseIds[$w]=$w;}$warehouses=self::report_entity_labels(29,array_values($warehouseIds),256);$statuses=self::report_choice_map(36,522);
        $agg=array();$unlinked=0;$totalQty=0.0;$totalRevenue=0.0;$totalCost=0.0;
        foreach($moves as $mid=>$m){$line=null;if(!empty($rel[$mid]))foreach($rel[$mid] as $lid)if(isset($lines[$lid])){$line=$lines[$lid];break;}if(!$line){$unlinked++;continue;}$oid=(int)$line['parent_item_id'];if(!isset($orders[$oid]))continue;$qty=self::number($m['field_265'])??0.0;$sale=self::number($line['field_622']);if($sale===null||$sale<=0)$sale=self::number($line['field_603'])??0.0;$costUnit=self::number($m['field_279']);if($costUnit===null||$costUnit<=0)$costUnit=self::number($m['field_266']);if($costUnit===null||$costUnit<=0)$costUnit=self::number($line['field_900'])??0.0;$revenue=$qty*$sale;$cost=$qty*$costUnit;$ts=(int)($m['field_277']?:$m['date_added']);$wid=(int)$m['field_270'];
            if(!isset($agg[$oid])){$o=$orders[$oid];$sid=(int)$o['field_522'];$cid=(int)$o['field_528'];$agg[$oid]=array('order_id'=>$oid,'order_url'=>url_for('items/info','path=36-'.$oid),'date_ts'=>$ts,'client'=>$clients[$cid]??($cid?'#'.$cid:''),'status'=>$statuses[$sid]['name']??($sid?'#'.$sid:''),'quantity'=>0.0,'revenue'=>0.0,'cost'=>0.0,'warehouses'=>array());}
            $agg[$oid]['date_ts']=max($agg[$oid]['date_ts'],$ts);$agg[$oid]['quantity']+=$qty;$agg[$oid]['revenue']+=$revenue;$agg[$oid]['cost']+=$cost;if($wid)$agg[$oid]['warehouses'][$wid]=$warehouses[$wid]??('#'.$wid);$totalQty+=$qty;$totalRevenue+=$revenue;$totalCost+=$cost;
        }
        $rows=array();foreach($agg as $a){$profit=$a['revenue']-$a['cost'];$margin=$a['revenue']!=0?($profit/$a['revenue']*100):0;$rows[]=array('order_id'=>$a['order_id'],'order_url'=>$a['order_url'],'date'=>$a['date_ts']?date('d.m.Y H:i',$a['date_ts']):'','date_ts'=>$a['date_ts'],'client'=>$a['client'],'status'=>$a['status'],'warehouse'=>implode(', ',array_values($a['warehouses'])),'quantity'=>self::format_number($a['quantity']),'revenue'=>self::format_number($a['revenue']),'cost'=>self::format_number($a['cost']),'profit'=>self::format_number($profit),'margin'=>number_format($margin,1,'.',' ').'%');}
        usort($rows,function($a,$b){return $b['date_ts']<=>$a['date_ts'];});if(count($rows)>300)$rows=array_slice($rows,0,300);$profit=$totalRevenue-$totalCost;$margin=$totalRevenue!=0?($profit/$totalRevenue*100):0;
        return array('rows'=>$rows,'summary'=>array('quantity'=>self::format_number($totalQty),'revenue'=>self::format_number($totalRevenue),'cost'=>self::format_number($totalCost),'profit'=>self::format_number($profit),'margin'=>number_format($margin,1,'.',' ').'%','unlinked'=>$unlinked));
    }

    private static function report_movements($product_id,$params)
    {
        $moves=self::report_movement_base($product_id,$params,false);if(!$moves)return array('rows'=>array(),'summary'=>array('rows'=>0,'in'=>'0','out'=>'0'));$ids=array_keys($moves);$types=self::report_choice_map(30,267);$warehouseIds=array();$clientIds=array();foreach($moves as $m){foreach(array('field_270','field_271') as $k){$w=(int)$m[$k];if($w)$warehouseIds[$w]=$w;}$c=(int)$m['field_954'];if($c)$clientIds[$c]=$c;}$warehouses=self::report_entity_labels(29,array_values($warehouseIds),256);$clients=self::report_entity_labels(33,array_values($clientIds),329);
        $lineRel=self::report_relation_map('app_related_items_30_37','entity_30_items_id','entity_37_items_id',$ids);$lineIds=array();foreach($lineRel as $a)foreach($a as $id)$lineIds[$id]=$id;$lines=self::report_lines_by_ids(array_values($lineIds),$product_id);$orderIds=array();foreach($lines as $l)$orderIds[(int)$l['parent_item_id']]=(int)$l['parent_item_id'];$orders=self::report_entity_can_view(36)?self::report_fetch_orders(array_values($orderIds),array('from'=>0,'to'=>0),0):array();$invoiceRel=self::report_entity_can_view(31)?self::report_relation_map('app_related_items_30_31','entity_30_items_id','entity_31_items_id',$ids):array();
        $rows=array();$sumIn=0.0;$sumOut=0.0;foreach($moves as $mid=>$m){$type=(int)$m['field_267'];$qty=self::number($m['field_265'])??0.0;if($type===4)$sumIn+=$qty;if($type===5)$sumOut+=$qty;$cost=self::number($type===5?$m['field_279']:$m['field_266']);if($cost===null||$cost<=0)$cost=self::number($m['field_266'])??0.0;$oid=0;if(!empty($lineRel[$mid]))foreach($lineRel[$mid] as $lid)if(isset($lines[$lid])){$candidate=(int)$lines[$lid]['parent_item_id'];if(isset($orders[$candidate])){$oid=$candidate;break;}}$iid=!empty($invoiceRel[$mid])?(int)$invoiceRel[$mid][0]:0;$ts=(int)($m['field_277']?:$m['date_added']);$cin=(int)$m['field_271'];$cout=(int)$m['field_270'];$cid=(int)$m['field_954'];
            $rows[]=array('movement_id'=>(int)$mid,'movement_url'=>url_for('items/info','path=30-'.$mid),'date'=>$ts?date('d.m.Y H:i',$ts):'','type'=>$types[$type]['name']??($type?'#'.$type:''),'type_color'=>$types[$type]['color']??'','quantity'=>self::format_number($qty),'from'=>$warehouses[$cout]??($cout?'#'.$cout:''),'to'=>$warehouses[$cin]??($cin?'#'.$cin:''),'cost_unit'=>self::format_number($cost),'amount'=>self::format_number($qty*$cost),'client'=>$clients[$cid]??($cid?'#'.$cid:''),'order_id'=>$oid,'order_url'=>$oid?url_for('items/info','path=36-'.$oid):'','invoice_id'=>$iid,'invoice_url'=>$iid?url_for('items/info','path=31-'.$iid):'');
        }
        return array('rows'=>$rows,'summary'=>array('rows'=>count($rows),'in'=>self::format_number($sumIn),'out'=>self::format_number($sumOut)));
    }

    public static function product_report($product_id,$report,$params=array())
    {
        $product_id=self::id($product_id);if(!self::product_row($product_id))throw new RuntimeException('Товар недоступен.');$report=(string)$report;
        if($report==='orders')return self::report_orders($product_id,$params);
        if($report==='sales')return self::report_sales($product_id,$params);
        if($report==='movements')return self::report_movements($product_id,$params);
        throw new InvalidArgumentException('Неизвестный отчёт товара.');
    }

    private static function parse_filters($raw,$group_id)
    {
        if($raw===''||$raw===null)return '';if(!is_string($raw)||strlen($raw)>30000)throw new InvalidArgumentException('Некорректные фильтры характеристик.');$data=json_decode($raw,true);if(!is_array($data)||count($data)>100)throw new InvalidArgumentException('Некорректные фильтры характеристик.');$effective=self::effective_attributes($group_id);$allowed=array();foreach($effective as $a)if(!empty($a['filterable']))$allowed[(int)$a['id']]=$a;
        // 0.9.9: an active quick filter is global until the user explicitly clears it.
        // Changing the selected catalog group must not silently disable a filter merely because
        // that characteristic is not assigned to the newly selected group's filter panel.
        $globallyFilterable=array();foreach(self::characteristic_bindings() as $rows)foreach($rows as $bid=>$binding)if(!empty($binding['filterable']))$globallyFilterable[(int)$bid]=true;
        foreach($data as $rawFid=>$unused){if(!ctype_digit((string)$rawFid))continue;$fid=(int)$rawFid;if(isset($allowed[$fid])||empty($globallyFilterable[$fid]))continue;$a=self::native_characteristic_field($fid);if($a){$a['filterable']=1;$allowed[$fid]=$a;}}$sql='';
        foreach($data as $fid=>$f){$fid=self::id((string)$fid);if(!isset($allowed[$fid])||!is_array($f))continue;$a=$allowed[$fid];$col='e.field_'.$fid;
            // 0.8.3: one compact selector for list/boolean filters.
            // Supported values: has:<id>, not:<id>, filled, empty. The old
            // 0.8.2 presence/option/value payload stays accepted for an already
            // open browser tab during an update.
            $trimmed='TRIM(COALESCE('.$col.",''))";
            $emptyExpr=($a['type']==='list')?'('.$trimmed."='' OR ".$trimmed."='0')":'('.$trimmed."='')";
            $choice=trim((string)($f['choice']??''));
            if($choice===''){
                $presence=(string)($f['presence']??'');
                if($presence==='empty')$choice='empty'; elseif($presence==='filled')$choice='filled';
            }
            if($choice==='empty'){$sql.=' AND '.$emptyExpr;continue;}
            if($choice==='filled'){$sql.=' AND NOT '.$emptyExpr;continue;}
            if($a['type']==='list'){
                $mode='has';$oid=0;
                if(preg_match('/^(has|not):(\d+)$/D',$choice,$m)){$mode=$m[1];$oid=(int)$m[2];}
                elseif(isset($f['option'])&&ctype_digit((string)$f['option']))$oid=(int)$f['option'];
                if(!$oid)continue;$ok=false;foreach($a['options'] as $o)if((int)$o['id']===$oid){$ok=true;break;}if(!$ok)continue;
                if(!empty($a['multiple'])){
                    $expr="FIND_IN_SET('".$oid."',REPLACE(COALESCE(".$col.",''),' ',''))>0";
                    $sql.=$mode==='not'?' AND NOT ('.$expr.')':' AND '.$expr;
                }else{
                    if($mode==='not')$sql.=" AND (COALESCE(".$col.",'')='' OR ".$col."<>'".$oid."')";
                    else $sql.=" AND ".$col."='".$oid."'";
                }
            }
            elseif($a['type']==='bool'){
                $mode='has';$v='';
                if(preg_match('/^(has|not):([01])$/D',$choice,$m)){$mode=$m[1];$v=$m[2];}
                elseif(isset($f['value']))$v=(string)$f['value'];
                if($v==='1')$expr="LOWER(COALESCE(".$col.",'')) IN ('true','1')";
                elseif($v==='0')$expr="LOWER(COALESCE(".$col.",'')) IN ('false','0')";
                else continue;
                $sql.=$mode==='not'?' AND NOT ('.$expr.')':' AND '.$expr;
            }
            elseif($a['type']==='number'){foreach(array('min'=>'>=','max'=>'<=') as $k=>$op){if(!isset($f[$k])||trim((string)$f[$k])==='')continue;$n=str_replace(',','.',trim((string)$f[$k]));if(!preg_match('/^-?\d+(?:\.\d+)?$/D',$n))throw new InvalidArgumentException('Некорректный числовой фильтр.');$sql.=' AND CAST('.$col.' AS DECIMAL(30,8)) '.$op.' '.(float)$n;}}
            else{$v=trim((string)($f['text']??''));if($v!==''){$like=db_input('%'.str_replace(array('!','%','_'),array('!!','!%','!_'),$v).'%');$sql.=" AND ".$col." LIKE '".$like."' ESCAPE '!'";}}
        }
        return $sql;
    }

    private static function legacy_type_compatible($old,$native)
    {
        $ot=(string)($old['type']??'text');$nt=(string)($native['type']??'');if($ot==='list')return $nt==='list';if($ot==='bool')return $nt==='bool';if($ot==='number')return $nt==='number';return $nt==='text';
    }

    private static function legacy_value_to_native($oldAttr,$oldValue,$nativeAttr,$oldOptions)
    {
        $type=(string)$oldAttr['type'];
        if($type==='list'){$label='';$oid=(int)($oldValue['option_id']??0);if($oid&&isset($oldOptions[$oid]))$label=$oldOptions[$oid];elseif(trim((string)($oldValue['value_text']??''))!=='')$label=(string)$oldValue['value_text'];if($label==='')return '';$want=self::normalize_characteristic_name($label);foreach($nativeAttr['options'] as $o)if(self::normalize_characteristic_name($o['value'])===$want)return (string)(int)$o['id'];throw new RuntimeException('В штатном поле «'.$nativeAttr['name'].'» отсутствует значение «'.$label.'».');}
        if($type==='bool')return ((string)($oldValue['value_text']??'')==='1')?'true':(((string)($oldValue['value_text']??'')==='0')?'false':'');
        return (string)($oldValue['value_text']??'');
    }

    private static function reusable_native_field_for_legacy($oldAttr,$oldOptions)
    {
        $candidates=array();foreach(self::attributes_all() as $a)if(self::normalize_characteristic_name($a['name'])===self::normalize_characteristic_name($oldAttr['name'])&&self::legacy_type_compatible($oldAttr,$a))$candidates[]=$a;if(count($candidates)!==1)return 0;$a=$candidates[0];
        if((string)$oldAttr['type']==='list'){$have=array();foreach($a['options'] as $o)$have[self::normalize_characteristic_name($o['value'])]=true;foreach($oldOptions as $v)if(!isset($have[self::normalize_characteristic_name($v)]))return 0;}
        $q=db_query('SELECT v.*,e.field_'.(int)$a['id'].' AS native_value FROM '.self::TABLE_PRODUCT_VALUES.' v LEFT JOIN app_entity_27 e ON e.id=v.product_id WHERE v.attribute_id='.(int)$oldAttr['id']);while($v=db_fetch_array($q)){$new=self::legacy_value_to_native($oldAttr,$v,$a,$oldOptions);$existing=(string)($v['native_value']??'');if($new!==''&&$existing!==''&&$new!==$existing)return 0;}
        return (int)$a['id'];
    }

    private static function migrate_legacy_attributes_to_native()
    {
        $stats=array('legacy_tables'=>false,'fields_reused'=>0,'fields_created'=>0,'values'=>0,'bindings'=>0,'dropped'=>false);
        $tables=array(self::TABLE_ATTRIBUTES,self::TABLE_ATTRIBUTE_OPTIONS,self::TABLE_GROUP_ATTRIBUTES,self::TABLE_PRODUCT_VALUES);$present=array();foreach($tables as $t)if(self::table_exists($t))$present[]=$t;if(!$present)return $stats;$stats['legacy_tables']=true;if(count($present)!==count($tables))throw new RuntimeException('Найден неполный комплект старых таблиц характеристик Felice Catalog. Автоматическое удаление остановлено: '.implode(', ',$present));
        $oldAttrs=array();$q=db_query('SELECT * FROM '.self::TABLE_ATTRIBUTES.' ORDER BY sort_order,name,id');while($r=db_fetch_array($q))$oldAttrs[(int)$r['id']]=$r;$oldOpts=array();$q=db_query('SELECT * FROM '.self::TABLE_ATTRIBUTE_OPTIONS.' ORDER BY attribute_id,sort_order,id');while($r=db_fetch_array($q))$oldOpts[(int)$r['attribute_id']][(int)$r['id']]=(string)$r['value'];
        $fieldMap=array();foreach($oldAttrs as $aid=>$old){$opts=$oldOpts[$aid]??array();$fid=self::reusable_native_field_for_legacy($old,$opts);if($fid){$stats['fields_reused']++;}else{$kind=(string)$old['type'];if($kind==='list')$kind='list_single';$name=(string)$old['name'];$same=false;foreach(self::fields(27) as $f)if(self::normalize_characteristic_name($f['name'])===self::normalize_characteristic_name($name)){$same=true;break;}if($same)$name.=' (Felice)';$fid=self::create_native_field_internal($name,$kind,(string)($old['unit']??''),array_values($opts),0);$stats['fields_created']++;}$fieldMap[$aid]=$fid;}
        $updates=array();$q=db_query('SELECT * FROM '.self::TABLE_PRODUCT_VALUES.' ORDER BY product_id,attribute_id');while($v=db_fetch_array($q)){$pid=(int)$v['product_id'];$aid=(int)$v['attribute_id'];if(!$pid||!isset($fieldMap[$aid])||!isset($oldAttrs[$aid]))continue;$native=self::native_characteristic_field($fieldMap[$aid]);if(!$native)throw new RuntimeException('Не удалось прочитать созданное штатное поле #'.$fieldMap[$aid].'.');$value=self::legacy_value_to_native($oldAttrs[$aid],$v,$native,$oldOpts[$aid]??array());if($value==='')continue;$updates[$pid]['field_'.$fieldMap[$aid]]=$value;}
        foreach($updates as $pid=>$data){$exists=db_fetch_array(db_query('SELECT id FROM app_entity_27 WHERE id='.(int)$pid.' LIMIT 1'));if(!$exists)continue;db_perform('app_entity_27',$data,'update','id='.(int)$pid);$stats['values']+=count($data);}
        $bindings=self::characteristic_bindings();$q=db_query('SELECT * FROM '.self::TABLE_GROUP_ATTRIBUTES.' ORDER BY group_id,sort_order,attribute_id');while($b=db_fetch_array($q)){$gid=(int)$b['group_id'];$aid=(int)$b['attribute_id'];if(!$gid||!isset($fieldMap[$aid])||!self::group_exists($gid))continue;$fid=$fieldMap[$aid];$bindings[$gid][$fid]=array('field_id'=>$fid,'required'=>!empty($b['required'])?1:0,'inherit_to_children'=>!empty($b['inherit_to_children'])?1:0,'filterable'=>!empty($oldAttrs[$aid]['filterable'])?1:0,'sort_order'=>(int)$b['sort_order']);$stats['bindings']++;}self::save_characteristic_bindings($bindings);
        db_query('DROP TABLE `'.self::TABLE_PRODUCT_VALUES.'`');db_query('DROP TABLE `'.self::TABLE_GROUP_ATTRIBUTES.'`');db_query('DROP TABLE `'.self::TABLE_ATTRIBUTE_OPTIONS.'`');db_query('DROP TABLE `'.self::TABLE_ATTRIBUTES.'`');$stats['dropped']=true;return $stats;
    }

    private static function tree_filter_counts($filter_where,$category_field,$subcategory_field)
    {
        $category_field=(int)$category_field;$subcategory_field=(int)$subcategory_field;
        $counts=array();$unassigned=0;$groups=self::groups_flat();
        $sql='SELECT e.field_'.$category_field.' AS c,e.field_'.$subcategory_field.' AS s,COUNT(*) AS n FROM app_entity_27 e'.$filter_where.' GROUP BY e.field_'.$category_field.',e.field_'.$subcategory_field;
        $q=db_query($sql);
        while($r=db_fetch_array($q)){
            $cat=(int)($r['c']??0);$sub=(int)($r['s']??0);$n=(int)($r['n']??0);if($n<1)continue;
            if($sub>0){
                $sg=self::SUBGROUP_OFFSET+$sub;$counts[$sg]=($counts[$sg]??0)+$n;
                if($cat>0)$counts[$cat]=($counts[$cat]??0)+$n;
                elseif(isset($groups[$sg])&&(int)$groups[$sg]['parent_id']>0){$pg=(int)$groups[$sg]['parent_id'];$counts[$pg]=($counts[$pg]??0)+$n;}
            }elseif($cat>0){$counts[$cat]=($counts[$cat]??0)+$n;}
            else{$unassigned+=$n;}
        }
        ksort($counts,SORT_NUMERIC);
        return array('groups'=>$counts,'unassigned'=>$unassigned);
    }

    private static function catalogue_search_tokens($query)
    {
        $query=trim((string)$query);if($query==='')return array();
        $query=str_replace(array('ё','Ё'),array('е','Е'),$query);
        $parts=preg_split('/[^\p{L}\p{N}]+/u',$query,-1,PREG_SPLIT_NO_EMPTY);$out=array();$seen=array();
        foreach($parts as $part){$part=trim((string)$part);if($part==='')continue;$key=function_exists('mb_strtolower')?mb_strtolower($part,'UTF-8'):strtolower($part);if(isset($seen[$key]))continue;$seen[$key]=1;$out[]=$part;if(count($out)>=12)break;}
        return $out;
    }

    private static function catalogue_search_sql($query)
    {
        $tokens=self::catalogue_search_tokens($query);if(!$tokens)return '';$cfg=self::config();$base=array();
        foreach(array('name_field','article_field','manufacturer_field') as $k){$fid=(int)($cfg[$k]??0);if($fid>0&&self::visible($fid))$base[$fid]=true;}

        // Search only characteristics that are actually assigned somewhere in the catalogue.
        // Build list-choice labels in two bulk queries instead of querying every field on every keypress.
        $bound=array();foreach(self::characteristic_bindings() as $set)foreach($set as $fid=>$b)$bound[(int)$fid]=true;
        $fields=self::fields(27);$attrs=array();$localListFields=array();$globalListFields=array();
        foreach(array_keys($bound) as $fid){
            // Field 247 has warehouse-aware exact address search below.
            if((int)$fid===247)continue;
            if(!isset($fields[$fid])||!self::visible($fid))continue;$field=$fields[$fid];$meta=self::native_characteristic_type($field);if(!$meta)continue;
            $attrs[$fid]=array('type'=>$meta['type'],'multiple'=>!empty($meta['multiple']),'options'=>array());
            if($meta['type']==='list'){$fcfg=self::native_field_cfg($field);$listId=(int)($fcfg['use_global_list']??0);if($listId>0)$globalListFields[$listId][]=$fid;else $localListFields[$fid]=true;}
        }
        if($localListFields&&self::table_exists('app_fields_choices')){
            $q=db_query('SELECT id,fields_id,name FROM app_fields_choices WHERE fields_id IN ('.implode(',',array_keys($localListFields)).')');
            while($r=db_fetch_array($q)){$fid=(int)$r['fields_id'];if(isset($attrs[$fid]))$attrs[$fid]['options'][(int)$r['id']]=(string)$r['name'];}
        }
        if($globalListFields&&self::table_exists('app_global_lists_choices')){
            $globalOptions=array();$q=db_query('SELECT id,lists_id,name FROM app_global_lists_choices WHERE lists_id IN ('.implode(',',array_keys($globalListFields)).')');
            while($r=db_fetch_array($q))$globalOptions[(int)$r['lists_id']][(int)$r['id']]=(string)$r['name'];
            foreach($globalListFields as $listId=>$fids)foreach($fids as $fid)$attrs[$fid]['options']=$globalOptions[(int)$listId]??array();
        }

        $groups=array();
        $addressSegments=self::inv_location_sql_segments();
        foreach($tokens as $token){
            $escaped='%'.str_replace(array('!','%','_'),array('!!','!%','!_'),$token).'%';$like=db_input($escaped);$parts=array();
            foreach(array_keys($base) as $fid)$parts[]='CAST(e.field_'.(int)$fid." AS CHAR) LIKE '".$like."' ESCAPE '!'";
            if($addressSegments && preg_match('/^[А-ЯЁа-яёA-Za-z]{1,3}[0-9]{1,6}$/uD',$token)){
                try{$address=self::inv_address($token);$pattern='(^|:[[:space:]]*|,[[:space:]]*)'.preg_quote($address,'~').'([[:space:]]*,|[[:space:]]*$)';foreach($addressSegments as $segment)$parts[]='('.$segment.' REGEXP '.self::inv_q($pattern).')';}catch(InvalidArgumentException $ignored){}
            }
            $norm=str_replace(array('ё','Ё'),array('е','Е'),self::normalize_characteristic_name($token));
            foreach($attrs as $fid=>$a){
                $col='e.field_'.(int)$fid;
                if($a['type']==='text'||$a['type']==='number'){$parts[]='CAST('.$col." AS CHAR) LIKE '".$like."' ESCAPE '!'";continue;}
                if($a['type']==='list'){
                    $ids=array();foreach($a['options'] as $oid=>$label){$label=str_replace(array('ё','Ё'),array('е','Е'),self::normalize_characteristic_name($label));if($norm!==''&&strpos($label,$norm)!==false)$ids[]=(int)$oid;}
                    if($ids){if(!empty($a['multiple'])){$sub=array();foreach($ids as $oid)$sub[]="FIND_IN_SET('".$oid."',REPLACE(COALESCE(".$col.",''),' ',''))>0";$parts[]='('.implode(' OR ',$sub).')';}else $parts[]=$col.' IN ('.implode(',',$ids).')';}
                    continue;
                }
                if($a['type']==='bool'){
                    $yes=in_array($norm,array('да','yes','true','1'),true);$no=in_array($norm,array('нет','no','false','0'),true);if($yes)$parts[]="LOWER(COALESCE(".$col.",'')) IN ('true','1')";elseif($no)$parts[]="LOWER(COALESCE(".$col.",'')) IN ('false','0')";
                }
            }
            if($parts)$groups[]='('.implode(' OR ',$parts).')';
        }
        return $groups?' AND '.implode(' AND ',$groups):'';
    }

    public static function products($params)
    {
        $cfg=self::config();$group=isset($params['group'])?self::id((string)$params['group'],true):0;$unassigned=!empty($params['unassigned']);$includeChildren=!empty($params['include_children']);if($group&&!self::group_exists($group))throw new RuntimeException('Группа не найдена.');
        $qtext=trim(isset($params['q'])?(string)$params['q']:'');if(strlen($qtext)>300)throw new InvalidArgumentException('Слишком длинный поиск.');$page=isset($params['page'])?max(1,min(100000,(int)$params['page'])):1;$per=60;$offset=($page-1)*$per;$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];

        // Build the active search/filter conditions separately from the selected tree branch.
        // The same global filter WHERE is reused to calculate which groups still contain matches.
        $filterWhere=' WHERE e.id>0'.self::access_sql();
        if($qtext!=='')$filterWhere.=self::catalogue_search_sql($qtext);
        $manufacturer=trim((string)($params['manufacturer']??''));if(strlen($manufacturer)>500)throw new InvalidArgumentException('Некорректный фильтр производителя.');$mf=(int)($cfg['manufacturer_field']??0);if($manufacturer!==''&&$mf&&self::visible($mf)){$mv=db_input($manufacturer);$filterWhere.=" AND (e.field_{$mf}='".$mv."' OR FIND_IN_SET('".$mv."',REPLACE(e.field_{$mf},' ',''))>0)";}
        $filterSql=self::parse_filters(isset($params['filters'])?$params['filters']:'',$group);$filterWhere.=$filterSql;

        $where=$filterWhere;
        if($unassigned)$where.=" AND (e.field_{$cf} IS NULL OR e.field_{$cf}='' OR e.field_{$cf}='0')";
        elseif($group){$g=self::decode_group($group);if((int)$g['entity_id']===(int)$cfg['legacy_category_entity']){$where.=" AND e.field_{$cf}='".(int)$g['item_id']."'";if(!$includeChildren)$where.=" AND (e.field_{$sf} IS NULL OR e.field_{$sf}='' OR e.field_{$sf}='0')";}else $where.=" AND e.field_{$sf}='".(int)$g['item_id']."'";}

        $prefs=self::user_preferences();$treeFilterActive=!empty($prefs['hide_empty_groups_on_filter'])&&($qtext!==''||$manufacturer!==''||$filterSql!=='');
        $treeMatchCounts=$treeFilterActive?self::tree_filter_counts($filterWhere,$cf,$sf):array('groups'=>array(),'unassigned'=>0);

        $cnt=db_fetch_array(db_query('SELECT COUNT(*) AS c FROM app_entity_27 e'.$where));$total=(int)($cnt['c']??0);
        $available=self::available_columns();$columnKeys=self::user_columns($available);$columns=self::public_columns($available,$columnKeys);
        $sort=(string)($params['sort']??'name');$dir=strtolower((string)($params['dir']??'asc'))==='desc'?'DESC':'ASC';if(!isset($available[$sort])||in_array($sort,array('photo','cart'),true))$sort='name';
        $sortExpr='e.field_'.(int)$cfg['name_field'];
        if($sort==='id'){
            $sortExpr='e.id';
        }
        elseif($sort==='locations'){
            $segments=self::inv_location_sql_segments();
            if($segments)$sortExpr="CONCAT_WS(' · ',".implode(',',array_map(function($s){return 'NULLIF('.$s.",'')";},$segments)).')';
        }
        elseif(isset($available[$sort]['warehouse_id'])){
            // Any warehouse can be sorted by the same live stock-minus-reserve
            // expression used by the historical Юг/Радуга columns.
            $sortExpr=self::warehouse_stock_sql((int)$available[$sort]['warehouse_id'],'e');
        }
        elseif(isset($available[$sort]['field_id'])){$fid=(int)$available[$sort]['field_id'];$sortExpr='e.field_'.$fid;if(($available[$sort]['kind']??'')==='number')$sortExpr='CAST(COALESCE(NULLIF(e.field_'.$fid.",''),'0') AS DECIMAL(30,8))";}
        $ids=array();$qi=db_query('SELECT e.id FROM app_entity_27 e'.$where.' ORDER BY '.$sortExpr.' '.$dir.',e.id '.$dir.' LIMIT '.$offset.','.$per);while($r=db_fetch_array($qi))$ids[]=(int)$r['id'];
        $rows=array();
        if($ids){
            $dynamicWarehouseIds=array();
            foreach($columnKeys as $key)if(isset($available[$key]['warehouse_id']) && !in_array($key,array('stock1','stock2'),true))$dynamicWarehouseIds[(int)$available[$key]['warehouse_id']]=(int)$available[$key]['warehouse_id'];
            $dynamicWarehouseStocks=$dynamicWarehouseIds?self::warehouse_stock_prefetch($ids,array_values($dynamicWarehouseIds)):array();
            $locations=in_array('locations',$columnKeys,true)?self::inv_addresses_prefetch($ids):array();
            $needed=array($cfg['name_field'],$cfg['article_field'],$cfg['photo_field'],$cfg['manufacturer_field'],$cfg['unit_field'],$cfg['price_field'],$cfg['stock1_onhand_field'],$cfg['stock1_reserved_field'],$cfg['stock2_onhand_field'],$cfg['stock2_reserved_field'],self::WAREHOUSE_PROGRAM_FIELD,$cf,$sf);
            foreach($columnKeys as $key)if(isset($available[$key]['field_id']))$needed[]=(int)$available[$key]['field_id'];
            $formula=self::formula_select($needed);
            $inlineFieldIds=array();foreach($columnKeys as $key)if(strpos((string)$key,'f_')===0&&isset($available[$key]['field_id']))$inlineFieldIds[(int)$available[$key]['field_id']]=true;
            $attrByGroup=array();$canInlineEdit=self::can('edit_attributes');
            $qr=db_query('SELECT e.* '.$formula.' FROM app_entity_27 e WHERE e.id IN ('.implode(',',$ids).')'.self::access_sql().' ORDER BY FIELD(e.id,'.implode(',',$ids).')');
            while($r=db_fetch_array($qr)){
                $pid=(int)$r['id'];$gid=self::product_group($pid,$r);$stock=self::stock_values($r);$unit=self::render_field($cfg['unit_field'],$r);$cells=array();
                if($inlineFieldIds&&!array_key_exists($gid,$attrByGroup)){
                    $attrByGroup[$gid]=array();
                    if($gid>0)foreach(self::effective_attributes($gid) as $ea){$efid=(int)$ea['id'];if(isset($inlineFieldIds[$efid]))$attrByGroup[$gid][$efid]=$ea;}
                }
                foreach($columnKeys as $key){
                    if(!isset($available[$key]))continue;$meta=$available[$key];
                    if($key==='id')$cells[$key]=array('kind'=>'number','text'=>(string)$pid);
                    elseif($key==='photo')$cells[$key]=array('kind'=>'image','src'=>self::image_url($r));
                    elseif($key==='name')$cells[$key]=array('kind'=>'text','text'=>self::render_field($cfg['name_field'],$r));
                    elseif($key==='article')$cells[$key]=array('kind'=>'text','text'=>self::render_field($cfg['article_field'],$r));
                    elseif($key==='manufacturer')$cells[$key]=array('kind'=>'text','text'=>self::render_field($cfg['manufacturer_field'],$r));
                    elseif($key==='price')$cells[$key]=array('kind'=>'number','text'=>self::render_field($cfg['price_field'],$r),'currency'=>'₽');
                    elseif($key==='stock1')$cells[$key]=array('kind'=>'number','text'=>self::format_number($stock['stock1']),'unit'=>$unit,'negative'=>$stock['stock1']!==null&&$stock['stock1']<0,'reserved'=>self::format_number($stock['reserved1']),'reserved_value'=>$stock['reserved1']);
                    elseif($key==='stock2')$cells[$key]=array('kind'=>'number','text'=>self::format_number($stock['stock2']),'unit'=>$unit,'negative'=>$stock['stock2']!==null&&$stock['stock2']<0,'reserved'=>self::format_number($stock['reserved2']),'reserved_value'=>$stock['reserved2']);
                    elseif(isset($meta['warehouse_id'])){
                        $wid=(int)$meta['warehouse_id'];$values=$dynamicWarehouseStocks[$pid][$wid]??array('free'=>0.0,'reserved'=>0.0);$free=(float)($values['free']??0.0);$reserved=(float)($values['reserved']??0.0);
                        $cells[$key]=array('kind'=>'number','text'=>self::format_number($free),'unit'=>$unit,'negative'=>$free<0,'reserved'=>self::format_number($reserved),'reserved_value'=>$reserved);
                    }
                    elseif($key==='locations')$cells[$key]=array('kind'=>'text','text'=>implode(' · ',array_map(function($a){return $a['warehouse'].': '.$a['address'];},$locations[$pid]??array())));
                    elseif($key==='cart'){$qty='';if(isset($_SESSION['tovar'])&&is_array($_SESSION['tovar'])&&isset($_SESSION['tovar'][$pid][3]))$qty=(string)$_SESSION['tovar'][$pid][3];$cells[$key]=array('kind'=>'cart','quantity'=>$qty);}
                    elseif(isset($meta['field_id'])){
                        $fid=(int)$meta['field_id'];$cells[$key]=self::generic_field_cell($fid,$r);
                        if(isset($attrByGroup[$gid])&&isset($attrByGroup[$gid][$fid])){
                            $ea=$attrByGroup[$gid][$fid];
                            $cells[$key]['inline_characteristic']=true;
                            $cells[$key]['inline_editable']=$canInlineEdit&&!empty($ea['editable']);
                            $cells[$key]['inline_field_id']=$fid;
                            $cells[$key]['inline_type']=(string)($ea['type']??'text');
                            $cells[$key]['inline_required']=!empty($ea['required']);
                        }
                    }else $cells[$key]=array('kind'=>'text','text'=>'');
                }
                $rows[]=array('id'=>$pid,'cells'=>$cells,'group_id'=>$gid,'warehouse_program'=>self::warehouse_program_flag($r));
            }
        }
        return array('rows'=>$rows,'columns'=>$columns,'page'=>$page,'pages'=>max(1,(int)ceil($total/$per)),'total'=>$total,'per_page'=>$per,'labels'=>self::column_labels(),'manufacturer_options'=>self::manufacturer_filter_options(),'sort'=>$sort,'dir'=>strtolower($dir),'tree_filter_active'=>$treeFilterActive,'tree_match_counts'=>$treeMatchCounts,'user_preferences'=>$prefs);
    }

    public static function table_column_exists($table,$column)
    {
        if(!preg_match('/^[a-zA-Z0-9_]+$/D',$table) || !preg_match('/^[a-zA-Z0-9_]+$/D',$column))return false;
        $q=db_query("SHOW COLUMNS FROM `".$table."` LIKE '".db_input($column)."'");
        return (bool)db_fetch_array($q);
    }

    private static function entity_name($entity_id)
    {
        $r=db_fetch_array(db_query('SELECT name FROM app_entities WHERE id='.(int)$entity_id.' LIMIT 1'));
        return $r?(string)$r['name']:'Сущность #'.(int)$entity_id;
    }

    public static function reference_fields_to_product()
    {
        $out=array();$seen=array();
        $q=db_query('SELECT * FROM app_fields ORDER BY entities_id,id');
        while($f=db_fetch_array($q)){
            // Only actual relation fields are references.  MySQL-query/formula
            // fields can also contain configuration.entity_id=27, but their
            // numeric result must never be mistaken for a product relation.
            $type=isset($f['type'])?(string)$f['type']:'';
            if(strpos($type,'fieldtype_entity')!==0)continue;
            $cfg=json_decode(isset($f['configuration'])?(string)$f['configuration']:'{}',true);if(!is_array($cfg))$cfg=array();
            if((int)($cfg['entity_id']??0)!==27)continue;
            $eid=(int)$f['entities_id'];$fid=(int)$f['id'];if($eid<=0||$fid<=0)continue;
            $table='app_entity_'.$eid;$column='field_'.$fid;if(!self::table_exists($table)||!self::table_column_exists($table,$column))continue;
            $key=$eid.':'.$fid;$seen[$key]=true;
            $out[]=array('entity_id'=>$eid,'entity_name'=>self::entity_name($eid),'field_id'=>$fid,'field_name'=>(string)$f['name'],'type'=>(string)$f['type']);
        }
        // Known Felice schema references are added defensively even if an old
        // export has incomplete field configuration.
        foreach(array(array(30,264),array(32,331),array(37,602)) as $pair){
            list($eid,$fid)=$pair;$key=$eid.':'.$fid;if(isset($seen[$key]))continue;
            $fields=self::fields($eid);if(!isset($fields[$fid]))continue;$table='app_entity_'.$eid;$column='field_'.$fid;
            if(!self::table_exists($table)||!self::table_column_exists($table,$column))continue;
            $out[]=array('entity_id'=>$eid,'entity_name'=>self::entity_name($eid),'field_id'=>$fid,'field_name'=>(string)$fields[$fid]['name'],'type'=>(string)$fields[$fid]['type']);
        }
        return $out;
    }

    private static function ref_where($field_id,$product_id)
    {
        $c='e.field_'.(int)$field_id;$p=(int)$product_id;
        return "(".$c."='".$p."' OR FIND_IN_SET('".$p."',REPLACE(".$c.",' ',''))>0)";
    }

    public static function safe_delete_entities()
    {
        $out=array();foreach(explode(',',(string)self::config()['safe_delete_entities']) as $v){$v=trim($v);if($v!==''&&ctype_digit($v))$out[(int)$v]=true;}return $out;
    }


    private static function invoice_norm($value)
    {
        $value=trim(preg_replace('/\s+/u',' ',str_replace(array('ё','Ё'),array('е','Е'),strip_tags((string)$value))));
        return function_exists('mb_strtolower')?mb_strtolower($value,'UTF-8'):strtolower($value);
    }

    private static function invoice_integration_meta()
    {
        static $meta=null;
        if($meta!==null)return $meta;
        $statusField=0;$unposted=0;$priceField=0;$typeField=0;$revisionValue=0;$fromField=0;$toField=0;
        $movementField=0;$receiptValue=0;$writeoffValue=0;
        $fields31=self::fields(31);
        if(isset($fields31[312]) && self::invoice_norm($fields31[312]['name']??'')==='проводка')$statusField=312;
        if(!$statusField){foreach($fields31 as $fid=>$field)if(self::invoice_norm($field['name']??'')==='проводка'){$statusField=(int)$fid;break;}}
        if($statusField){foreach(self::native_choices($fields31[$statusField]) as $choice)if(self::invoice_norm($choice['value']??'')==='не проведен'){$unposted=(int)$choice['id'];break;}}
        if(isset($fields31[303]) && self::invoice_norm($fields31[303]['name']??'')==='тип записи')$typeField=303;
        if(!$typeField){foreach($fields31 as $fid=>$field)if(self::invoice_norm($field['name']??'')==='тип записи'){$typeField=(int)$fid;break;}}
        if($typeField){foreach(self::native_choices($fields31[$typeField]) as $choice)if(self::invoice_norm($choice['value']??'')==='ревизия'){$revisionValue=(int)$choice['id'];break;}}
        if(isset($fields31[305]) && self::invoice_norm($fields31[305]['name']??'')==='со склада')$fromField=305;
        if(isset($fields31[306]) && self::invoice_norm($fields31[306]['name']??'')==='на склад')$toField=306;
        if(!$fromField||!$toField){foreach($fields31 as $fid=>$field){$n=self::invoice_norm($field['name']??'');if(!$fromField&&$n==='со склада')$fromField=(int)$fid;if(!$toField&&$n==='на склад')$toField=(int)$fid;}}
        $fields27=self::fields(27);
        if(isset($fields27[937]) && in_array((string)($fields27[937]['type']??''),array('fieldtype_input_numeric','fieldtype_formula','fieldtype_php_code','fieldtype_mysql_query'),true))$priceField=937;
        if(!$priceField){foreach($fields27 as $fid=>$field){$name=self::invoice_norm($field['name']??'');if(in_array($name,array('цена учет','цена учёт'),true)&&in_array((string)($field['type']??''),array('fieldtype_input_numeric','fieldtype_formula','fieldtype_php_code','fieldtype_mysql_query'),true)){$priceField=(int)$fid;break;}}}

        // 0.10.4: 32/338 is the explicit warehouse movement type.
        // Detect actual global-list option IDs by their labels; do not infer
        // direction from the sign of quantity.
        $fields32=self::fields(32);$candidates=array();
        if(isset($fields32[338]))$candidates[338]=$fields32[338];
        foreach($fields32 as $fid=>$field)if((int)$fid!==338)$candidates[(int)$fid]=$field;
        foreach($candidates as $fid=>$field){$rv=0;$wv=0;foreach(self::native_choices($field) as $choice){$n=self::invoice_norm($choice['value']??'');if(in_array($n,array('поступление','приход'),true))$rv=(int)$choice['id'];if(in_array($n,array('списание','расход'),true))$wv=(int)$choice['id'];}if($rv>0&&$wv>0){$movementField=(int)$fid;$receiptValue=$rv;$writeoffValue=$wv;break;}}

        $meta=array('status_field'=>$statusField,'unposted_value'=>$unposted,'price_field'=>$priceField,'type_field'=>$typeField,'revision_value'=>$revisionValue,'from_field'=>$fromField,'to_field'=>$toField,
            'movement_field'=>$movementField,'receipt_value'=>$receiptValue,'writeoff_value'=>$writeoffValue);
        return $meta;
    }

    public static function can_add_to_invoice()
    {
        global $app_user;
        if(!self::can_view()||empty($app_user['id']))return false;
        if((int)($app_user['group_id']??-1)!==0){$s31=users::get_entities_access_schema(31,(int)$app_user['group_id']);$s32=users::get_entities_access_schema(32,(int)$app_user['group_id']);$canView31=users::has_access('view',$s31)||users::has_access('view_assigned',$s31)||users::has_access('view_own',$s31);if(!$canView31||!users::has_access('create',$s32))return false;}
        $m=self::invoice_integration_meta();
        return !empty($m['status_field'])&&!empty($m['unposted_value'])&&!empty($m['price_field'])&&!empty($m['type_field'])&&!empty($m['revision_value'])&&!empty($m['from_field'])&&!empty($m['to_field'])&&!empty($m['movement_field'])&&!empty($m['receipt_value'])&&!empty($m['writeoff_value'])&&self::field_exists(32,331)&&self::field_exists(32,332)&&self::field_exists(32,333);
    }

    private static function invoice_type_map()
    {
        $out=array();$fields=self::fields(31);if(!isset($fields[303]))return $out;foreach(self::native_choices($fields[303]) as $c)$out[(int)$c['id']]=(string)$c['value'];return $out;
    }

    private static function invoice_warehouse_map($ids)
    {
        $ids=array_values(array_unique(array_filter(array_map('intval',(array)$ids))));$out=array();if(!$ids||!self::field_exists(29,256)||!self::native_can(29,'view'))return $out;$q=db_query('SELECT e.id,e.field_256 FROM app_entity_29 e WHERE e.id IN ('.implode(',',$ids).')'.self::native_access_sql(29));while($r=db_fetch_array($q))$out[(int)$r['id']]=trim(strip_tags((string)$r['field_256']));return $out;
    }

    private static function invoice_warehouses()
    {
        global $app_user;if(!self::field_exists(29,256)||!self::native_can(29,'view'))return array();$where=' WHERE e.id>0';if(self::field_exists(29,394))$where.=" AND (e.field_394='true' OR e.field_394='1' OR e.field_394=1)";if(self::field_exists(29,1036)&&self::field_exists(1,905)&&!empty($app_user['id'])){$u=db_fetch_array(db_query('SELECT field_905 FROM app_entity_1 WHERE id='.(int)$app_user['id'].' LIMIT 1'));$branch=(int)($u['field_905']??0);if($branch>0)$where.=' AND e.field_1036='.$branch;}$q=db_query('SELECT e.id,e.field_256 FROM app_entity_29 e'.$where.self::native_access_sql(29).' ORDER BY e.field_256,e.id');$out=array();while($r=db_fetch_array($q)){$id=(int)$r['id'];$out[$id]=trim(strip_tags((string)$r['field_256']));}return $out;
    }

    private static function invoice_revision_document_rows($warehouse_id=0,$limit=20,$action='')
    {
        $m=self::invoice_integration_meta();$warehouse_id=(int)$warehouse_id;$limit=max(1,min(50,(int)$limit));$action=trim((string)$action);if($action!==''&&!in_array($action,array('add','writeoff'),true))return array();
        $status=(int)$m['status_field'];$unposted=(int)$m['unposted_value'];$type=(int)$m['type_field'];$revision=(int)$m['revision_value'];$from=(int)$m['from_field'];$to=(int)$m['to_field'];if(!$status||!$unposted||!$type||!$revision||!$from||!$to)return array();
        $warehouses=self::invoice_warehouses();if(!$warehouses)return array();$ids=array_keys($warehouses);$where=' WHERE e.id>0 AND e.field_'.$status.'='.$unposted.' AND e.field_'.$type.'='.$revision;
        if($warehouse_id>0){if(!isset($warehouses[$warehouse_id]))return array();if($action==='add')$where.=' AND e.field_'.$to.'='.$warehouse_id;elseif($action==='writeoff')$where.=' AND e.field_'.$from.'='.$warehouse_id;else $where.=' AND (e.field_'.$from.'='.$warehouse_id.' OR e.field_'.$to.'='.$warehouse_id.')';}
        else{$idSql=implode(',',array_map('intval',$ids));$where.=' AND (e.field_'.$from.' IN ('.$idSql.') OR e.field_'.$to.' IN ('.$idSql.'))';}
        $sql='SELECT e.id,e.date_added,e.field_304,e.field_'.$from.' AS from_warehouse_id,e.field_'.$to.' AS to_warehouse_id FROM app_entity_31 e'.$where.self::native_access_sql(31).' ORDER BY e.date_added DESC,e.id DESC LIMIT '.$limit;
        $rows=array();$q=db_query($sql);while($r=db_fetch_array($q)){$id=(int)$r['id'];$fw=(int)$r['from_warehouse_id'];$tw=(int)$r['to_warehouse_id'];$created=(int)($r['date_added']??0);$docDate=(int)($r['field_304']??0);$parts=array();if($created>0)$parts[]='создана '.date('d.m.Y H:i',$created);if($docDate>0&&$docDate!==$created)$parts[]='документ '.date('d.m.Y H:i',$docDate);if($fw>0)$parts[]='списание: '.($warehouses[$fw]??('#'.$fw));if($tw>0)$parts[]='приход: '.($warehouses[$tw]??('#'.$tw));$rows[]=array('id'=>$id,'number'=>$id,'from_warehouse_id'=>$fw,'to_warehouse_id'=>$tw,'label'=>'Накладная №'.$id,'details'=>implode(' · ',$parts),'recommended'=>false);}
        if($rows)$rows[0]['recommended']=true;return $rows;
    }

    public static function invoice_revision_documents($warehouse_id,$action='')
    {
        if(!self::can_add_to_invoice())throw new RuntimeException('Нет доступа к ревизионным накладным либо не настроено поле 32/338 «Тип движения по складу».');$warehouse_id=self::id($warehouse_id);$action=trim((string)$action);if(!in_array($action,array('add','writeoff'),true))throw new InvalidArgumentException('Сначала выберите операцию: поступление или списание.');$warehouses=self::invoice_warehouses();if(!isset($warehouses[$warehouse_id]))throw new RuntimeException('Выбранный склад недоступен.');return array('rows'=>self::invoice_revision_document_rows($warehouse_id,30,$action),'warehouse_id'=>$warehouse_id,'warehouse'=>$warehouses[$warehouse_id],'action'=>$action);
    }

    public static function invoice_revision_prepare($product_id)
    {
        if(!self::can_add_to_invoice())throw new RuntimeException('Нет доступа к ревизионным накладным либо для 32/338 не найдены значения «Поступление» и «Списание».');$product_id=self::id($product_id);$product=db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$product_id.self::native_access_sql(27).' LIMIT 1'));if(!$product)throw new RuntimeException('Товар не найден или недоступен.');$cfg=self::config();$name=trim(strip_tags((string)($product['field_'.(int)$cfg['name_field']]??'')));$article=trim(strip_tags((string)($product['field_'.(int)$cfg['article_field']]??'')));$price=self::invoice_product_accounting_price($product,(int)self::invoice_integration_meta()['price_field']);$unit='';$uf=(int)($cfg['unit_field']??0);if($uf&&self::field_exists(27,$uf))$unit=trim(strip_tags((string)self::render_field($uf,$product)));$warehouses=self::invoice_warehouses();if(!$warehouses)throw new RuntimeException('Нет доступных активных складов.');$latest=self::invoice_revision_document_rows(0,1,'');$warehouseId=(int)array_key_first($warehouses);if($latest){$fw=(int)($latest[0]['from_warehouse_id']??0);$tw=(int)($latest[0]['to_warehouse_id']??0);if(isset($warehouses[$fw]))$warehouseId=$fw;elseif(isset($warehouses[$tw]))$warehouseId=$tw;}$whRows=array();foreach($warehouses as $id=>$label)$whRows[]=array('id'=>(int)$id,'name'=>$label);return array('product'=>array('id'=>$product_id,'name'=>$name,'article'=>$article,'unit'=>$unit,'accounting_price'=>$price),'warehouses'=>$whRows,'warehouse_id'=>$warehouseId,'documents'=>array(),'document_id'=>0);
    }

    public static function invoice_search($query)
    {
        if(!self::can_add_to_invoice())throw new RuntimeException('Нет доступа к добавлению товаров в накладные либо не найдены служебные поля сущностей 31/32.');$q=trim((string)$query);if($q==='')return array('rows'=>array());if(!preg_match('/^[0-9]{1,10}$/D',$q))throw new InvalidArgumentException('Номер накладной должен содержать только цифры.');$rows=array();foreach(self::invoice_revision_document_rows(0,50,'') as $r)if(strpos((string)$r['number'],$q)!==false)$rows[]=$r;return array('rows'=>array_slice($rows,0,20));
    }

    private static function invoice_product_accounting_price($row,$fieldId)
    {
        $fieldId=(int)$fieldId;$fields=self::fields(27);if(!$fieldId||!isset($fields[$fieldId]))return null;$field=$fields[$fieldId];$raw=$row['field_'.$fieldId]??null;if(in_array((string)$field['type'],array('fieldtype_formula','fieldtype_php_code','fieldtype_mysql_query'),true)&&class_exists('fields_types')&&is_callable(array('fields_types','output'))){$level=ob_get_level();ob_start();try{$raw=fields_types::output(array('class'=>$field['type'],'value'=>$raw,'field'=>$field,'item'=>$row,'is_export'=>true,'path'=>'27-'.(int)$row['id']));}finally{while(ob_get_level()>$level){$noise=ob_get_clean();if(trim($noise)!=='')error_log('Felice Catalog invoice price output: '.substr(strip_tags($noise),0,500));}}}return self::number($raw);
    }

    private static function invoice_sync_values_index($line_id,array $data)
    {
        $line_id=(int)$line_id;if($line_id<=0||!self::table_exists('app_entity_32_values'))return;db_query('DELETE FROM app_entity_32_values WHERE items_id='.$line_id);foreach(array(331,335,336,338) as $fid){$key='field_'.$fid;if(!array_key_exists($key,$data))continue;foreach(explode(',',(string)$data[$key]) as $raw){$raw=trim($raw);if($raw===''||!ctype_digit($raw))continue;$value=(int)$raw;if($value<=0)continue;db_perform('app_entity_32_values',array('items_id'=>$line_id,'fields_id'=>$fid,'value'=>$value));}}
    }

    private static function invoice_insert_line(array $data)
    {
        foreach(self::fields(32) as $fid=>$field){$key='field_'.(int)$fid;if(array_key_exists($key,$data)||!self::table_column_exists('app_entity_32',$key))continue;$type=(string)($field['type']??'');$data[$key]=in_array($type,array('fieldtype_dropdown','fieldtype_radioboxes','fieldtype_users','fieldtype_date','fieldtype_date_time'),true)?'0':'';}db_perform('app_entity_32',$data);$id=(int)db_insert_id();if($id<=0)throw new RuntimeException('CRM не вернула ID созданной позиции накладной.');self::invoice_sync_values_index($id,$data);return $id;
    }

    private static function invoice_revision_process_action()
    {
        if(!self::table_exists('app_ext_processes')||!self::table_exists('app_ext_processes_actions'))return null;$process=null;$q=db_query('SELECT * FROM app_ext_processes WHERE entities_id=31 AND is_active=1 ORDER BY id');while($r=db_fetch_array($q)){if(self::invoice_norm($r['name']??'')==='провести ревизию'||self::invoice_norm($r['button_title']??'')==='провести ревизию'){$process=$r;break;}}if(!$process)return null;$a=db_fetch_array(db_query("SELECT * FROM app_ext_processes_actions WHERE process_id=".(int)$process['id']." AND is_active=1 AND type='runphp_item_entity_31' ORDER BY sort_order,id LIMIT 1"));return $a?array('process'=>$process,'action'=>$a):null;
    }

    private static function ensure_invoice_revision_process_safe()
    {
        $pa=self::invoice_revision_process_action();if(!$pa)throw new RuntimeException('Не найден активный процесс «Провести Ревизию» с PHP-действием.');$a=$pa['action'];$settings=json_decode((string)$a['settings'],true);if(!is_array($settings)||!isset($settings['php_code']))throw new RuntimeException('Не удалось прочитать PHP-код процесса «Провести Ревизию».');$code=(string)$settings['php_code'];if(strpos($code,'FELICE_REVISION_SAFE_V2')!==false)return array('process_id'=>(int)$pa['process']['id'],'action_id'=>(int)$a['id'],'patched'=>false);
        foreach(array('app_entity_32','field_331','field_332','field_333','field_267','items::insert(30','app_related_items_30_31') as $needle)if(strpos($code,$needle)===false)throw new RuntimeException('Процесс «Провести Ревизию» отличается от проверенной схемы. Автоматическое исправление 0.10.4 не применено.');
        $m=self::invoice_integration_meta();$receipt=(int)$m['receipt_value'];$writeoff=(int)$m['writeoff_value'];if(!$receipt||!$writeoff)throw new RuntimeException('Не найдены значения «Поступление» и «Списание» поля 32/'.(int)$m['movement_field'].'.');
        $safeCode="// FELICE_REVISION_SAFE_V2\r\n// Направление определяется полем позиции 32/338. Количество всегда положительное.\r\n// Дата движения — текущее время проведения.\r\n".
            "\$item_id = [id];\r\n\$filial = [311];\r\n\$dt = time();\r\n\$in = [306];\r\n\$out = [305];\r\n\$receipt_type = ".$receipt.";\r\n\$writeoff_type = ".$writeoff.";\r\n\r\n".
            "\$check_pos = db_query('select * from app_entity_32 where parent_item_id=' . (int)\$item_id);\r\nforeach (\$check_pos as \$key => \$value) {\r\n    \$name = (int)\$value['field_331'];\r\n    \$catg = \$value['field_335'];\r\n    \$catg_sub = \$value['field_336'];\r\n    \$dv_type = (int)\$value['field_338'];\r\n    \$kol = abs((float)\$value['field_332']);\r\n    \$price1 = (float)\$value['field_333'];\r\n    \$price2 = (float)\$value['field_337'];\r\n    \$itog = (float)\$value['field_339'];\r\n    \$art = \$value['field_879'];\r\n    if (\$name <= 0 || \$kol <= 0) { continue; }\r\n    \$skl_in = 0; \$skl_out = 0;\r\n    if (\$dv_type === \$receipt_type) { \$skl_in = (int)\$in; }\r\n    elseif (\$dv_type === \$writeoff_type) { \$skl_out = (int)\$out; }\r\n    else { throw new RuntimeException('В позиции накладной №' . (int)\$value['id'] . ' не указан корректный тип движения (поле 338).'); }\r\n    \$product_type = 0;\r\n    \$product_row = db_fetch_array(db_query('select field_234 from app_entity_27 where id=' . \$name . ' limit 1'));\r\n    if (\$product_row) { \$product_type = (int)\$product_row['field_234']; }\r\n    \$data = [\r\n        'field_277' => \$dt,\r\n        'field_276' => \$filial,\r\n        'field_264' => \$name,\r\n        'field_267' => \$dv_type,\r\n        'field_270' => \$skl_out,\r\n        'field_271' => \$skl_in,\r\n        'field_265' => \$kol,\r\n        'field_266' => \$price1,\r\n        'field_284' => \$price2,\r\n        'field_268' => \$itog,\r\n        'field_285' => \$product_type,\r\n        'field_282' => \$catg,\r\n        'field_283' => \$catg_sub,\r\n        'field_711' => \$art,\r\n        'field_906' => 7,\r\n    ];\r\n    \$dv_id = items::insert(30, \$data);\r\n    db_query('insert into app_related_items_30_31 (entity_31_items_id, entity_30_items_id) values (' . (int)\$item_id . ', ' . (int)\$dv_id . ')');\r\n}\r\n";
        $settings['php_code']=$safeCode;db_perform('app_ext_processes_actions',array('settings'=>json_encode($settings,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES)),'update','id='.(int)$a['id']);self::audit('revision_process_patch_v2',0,0,array('process_id'=>(int)$pa['process']['id'],'action_id'=>(int)$a['id'],'movement_field'=>(int)$m['movement_field'],'receipt_value'=>$receipt,'writeoff_value'=>$writeoff,'date_source'=>'time()'));return array('process_id'=>(int)$pa['process']['id'],'action_id'=>(int)$a['id'],'patched'=>true);
    }

    public static function invoice_add_product($document_id,$product_id,$action='',$warehouse_id=0,$quantity=0)
    {
        global $app_user;if(!self::can_add_to_invoice())throw new RuntimeException('Нет доступа к добавлению товаров в накладные или не настроено поле 32/338 «Тип движения по складу».');$document_id=self::id($document_id);$product_id=self::id($product_id);$warehouse_id=self::id($warehouse_id);$action=trim((string)$action);if(!in_array($action,array('add','writeoff'),true))throw new InvalidArgumentException('Выберите операцию: поступление или списание.');$quantity=self::number($quantity);if($quantity===null||$quantity<=0||$quantity>999999999)throw new InvalidArgumentException('Укажите количество больше нуля.');$meta=self::invoice_integration_meta();$warehouses=self::invoice_warehouses();if(!isset($warehouses[$warehouse_id]))throw new RuntimeException('Выбранный склад недоступен.');$movementType=$action==='add'?(int)$meta['receipt_value']:(int)$meta['writeoff_value'];if($movementType<=0)throw new RuntimeException('Не найдено значение типа движения для выбранной операции.');
        $lockName='felice_catalog_invoice_'.$document_id;$lockedOk=false;$stage='lock';try{$locked=db_fetch_array(db_query("SELECT GET_LOCK('".db_input($lockName)."',3) AS acquired"));if(empty($locked['acquired']))throw new RuntimeException('Накладная сейчас изменяется другим пользователем. Повторите ещё раз.');$lockedOk=true;$stage='document';$doc=db_fetch_array(db_query('SELECT e.* FROM app_entity_31 e WHERE e.id='.$document_id.self::native_access_sql(31).' LIMIT 1'));if(!$doc)throw new RuntimeException('Накладная №'.$document_id.' не найдена или недоступна.');$statusField=(int)$meta['status_field'];$unposted=(int)$meta['unposted_value'];if((int)($doc['field_'.$statusField]??0)!==$unposted)throw new RuntimeException('Накладная №'.$document_id.' уже проведена. Добавление товара запрещено.');if((int)($doc['field_'.(int)$meta['type_field']]??0)!==(int)$meta['revision_value'])throw new RuntimeException('Накладная №'.$document_id.' не является документом типа «Ревизия».');$from=(int)($doc['field_'.(int)$meta['from_field']]??0);$to=(int)($doc['field_'.(int)$meta['to_field']]??0);if($action==='writeoff'&&$from!==$warehouse_id)throw new RuntimeException('Для списания выбранный склад должен совпадать с полем «Со склада» ревизии.');if($action==='add'&&$to!==$warehouse_id)throw new RuntimeException('Для поступления выбранный склад должен совпадать с полем «На склад» ревизии.');
            $stage='inventory_guard';self::inv_guard_products([$product_id],[$warehouse_id]);$stage='process';$process=self::ensure_invoice_revision_process_safe();self::inv_guard_patch_revision();$stage='product';$product=db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$product_id.self::native_access_sql(27).' LIMIT 1'));if(!$product)throw new RuntimeException('Товар не найден или недоступен.');$stage='duplicate';$existing=db_fetch_array(db_query('SELECT id FROM app_entity_32 WHERE parent_item_id='.$document_id.' AND field_331='.(int)$product_id.' LIMIT 1'));if($existing)throw new RuntimeException('Этот товар уже есть в накладной №'.$document_id.'. Измените существующую строку либо удалите её и добавьте заново.');$stage='price';$price=self::invoice_product_accounting_price($product,(int)$meta['price_field']);if($price===null||$price<0)throw new RuntimeException('У товара не заполнена корректная учётная цена (поле 27/'.(int)$meta['price_field'].').');
            $stage='insert';$qty=abs($quantity);$amount=$qty*$price;$data=array('parent_item_id'=>$document_id,'date_added'=>time(),'date_updated'=>0,'created_by'=>(int)$app_user['id'],'field_331'=>(string)$product_id,'field_332'=>rtrim(rtrim(number_format(round($qty,8),8,'.',''),'0'),'.'),'field_333'=>number_format(round($price,8),8,'.',''),'field_'.(int)$meta['movement_field']=>(string)$movementType);if(self::field_exists(32,339))$data['field_339']=number_format(round($amount,8),8,'.','');foreach(array(335=>233,336=>237,879=>236) as $toField=>$fromField){if(self::field_exists(32,$toField)&&self::field_exists(27,$fromField))$data['field_'.$toField]=(string)($product['field_'.$fromField]??'');}$id=self::invoice_insert_line($data);
            $stage='verify';$saved=db_fetch_array(db_query('SELECT id,parent_item_id,field_331,field_332,field_333,field_'.(int)$meta['movement_field'].' AS movement_type FROM app_entity_32 WHERE id='.(int)$id.' LIMIT 1'));if(!$saved||(int)$saved['parent_item_id']!==$document_id||(int)$saved['field_331']!==$product_id)throw new RuntimeException('Не удалось подтвердить созданную позицию накладной.');$savedQty=self::number($saved['field_332']??null);if($savedQty===null||abs($savedQty-$qty)>0.0000001)throw new RuntimeException('CRM изменила количество при сохранении позиции. Проверьте накладную.');$savedPrice=self::number($saved['field_333']??null);if($savedPrice===null||abs($savedPrice-$price)>0.0000001)throw new RuntimeException('CRM изменила учётную цену при сохранении позиции. Проверьте накладную.');if((int)($saved['movement_type']??0)!==$movementType)throw new RuntimeException('CRM не сохранила тип движения позиции. Проверьте поле 32/'.(int)$meta['movement_field'].'.');
            $stage='audit';$name=trim(strip_tags((string)($product['field_'.(int)self::config()['name_field']]??'')));$actionLabel=$action==='writeoff'?'Списание недостачи':'Поступление излишка';self::audit('add_revision_line',$product_id,0,array('document_id'=>$document_id,'line_id'=>$id,'action'=>$action,'movement_type'=>$movementType,'movement_field'=>(int)$meta['movement_field'],'warehouse_id'=>$warehouse_id,'warehouse'=>$warehouses[$warehouse_id],'quantity'=>$qty,'price'=>$price,'process_patch'=>$process));$whereText=$action==='writeoff'?'со склада':'на склад';return array('line_id'=>$id,'document_id'=>$document_id,'product_id'=>$product_id,'product_name'=>$name,'action'=>$action,'action_label'=>$actionLabel,'movement_type'=>$movementType,'warehouse_id'=>$warehouse_id,'warehouse'=>$warehouses[$warehouse_id],'quantity'=>$qty,'accounting_price'=>$price,'document_url'=>url_for('items/info','path=31-'.$document_id),'message'=>$actionLabel.': '.self::format_number($qty).' '.$whereText.' «'.$warehouses[$warehouse_id].'». Товар добавлен в ревизию №'.$document_id.' по учётной цене '.self::format_number($price).' ₽.');
        }catch(RuntimeException $e){throw $e;}catch(Throwable $e){$code='FCINV-'.strtoupper(preg_replace('/[^a-z0-9]+/i','-',(string)$stage));error_log('Felice Catalog invoice_add_product '.$code.' document='.$document_id.' product='.$product_id.': '.$e->getMessage().' in '.$e->getFile().':'.$e->getLine());throw new RuntimeException('Не удалось добавить товар в накладную. Код ошибки '.$code.'. Подробности записаны в журнал PHP.');}finally{if($lockedOk)db_query("SELECT RELEASE_LOCK('".db_input($lockName)."')");}
    }

    public static function product_delete_diagnostics($product_id)
    {
        $product_id=self::id($product_id);$row=self::product_row($product_id);if(!$row)throw new RuntimeException('Товар недоступен.');
        $cfg=self::config();$name=self::render_field($cfg['name_field'],$row);$article=self::render_field($cfg['article_field'],$row);
        $safe=self::safe_delete_entities();$refs=array();$total=0;$movement=0;$blocking=0;$safeCount=0;
        foreach(self::reference_fields_to_product() as $rf){
            $eid=(int)$rf['entity_id'];$fid=(int)$rf['field_id'];
            $r=db_fetch_array(db_query('SELECT COUNT(*) AS c FROM app_entity_'.$eid.' e WHERE '.self::ref_where($fid,$product_id)));
            $count=(int)($r['c']??0);if(!$count)continue;
            $isSafe=isset($safe[$eid]) && $eid!==27;
            if($eid===30&&$fid===264)$movement+=$count;
            if($isSafe)$safeCount+=$count;else $blocking+=$count;
            $total+=$count;$refs[]=array('entity_id'=>$eid,'entity_name'=>$rf['entity_name'],'field_id'=>$fid,'field_name'=>$rf['field_name'],'count'=>$count,'can_cascade'=>$isSafe);
        }
        return array('product_id'=>$product_id,'name'=>$name,'article'=>$article,'references'=>$refs,'total_references'=>$total,
            'movement_count'=>$movement,'cascade_count'=>$safeCount,'blocking_count'=>$blocking,
            'can_delete'=>self::can('delete_product'),'can_replace'=>self::can('replace_product'),'can_delete_linked'=>self::can('delete_linked_records'));
    }

    public static function replacement_search($query,$exclude_id=0)
    {
        $cfg=self::config();$query=trim((string)$query);if((function_exists('mb_strlen')?mb_strlen($query,'UTF-8'):strlen($query))<2)return array();
        if(strlen($query)>200)throw new InvalidArgumentException('Слишком длинный поиск.');$exclude_id=(int)$exclude_id;
        $like=db_input('%'.str_replace(array('!','%','_'),array('!!','!%','!_'),$query).'%');$parts=array();
        foreach(array($cfg['name_field'],$cfg['article_field']) as $fid)if($fid&&self::visible($fid))$parts[]='e.field_'.(int)$fid." LIKE '".$like."' ESCAPE '!'";
        if(!$parts)return array();$sql='SELECT e.* FROM app_entity_27 e WHERE e.id>0'.($exclude_id?' AND e.id<>'.$exclude_id:'').' AND ('.implode(' OR ',$parts).')'.self::access_sql().' ORDER BY e.field_'.(int)$cfg['name_field'].',e.id LIMIT 30';
        $out=array();$q=db_query($sql);while($r=db_fetch_array($q))$out[]=array('id'=>(int)$r['id'],'name'=>self::render_field($cfg['name_field'],$r),'article'=>self::render_field($cfg['article_field'],$r));return $out;
    }

    private static function replace_token_list($raw,$old,$new)
    {
        $parts=explode(',',(string)$raw);$out=array();$seen=array();
        foreach($parts as $part){$v=trim($part);if($v==='')continue;if(ctype_digit($v)&&(int)$v===(int)$old)$v=(string)(int)$new;if(!isset($seen[$v])){$seen[$v]=true;$out[]=$v;}}
        return implode(',',$out);
    }

    private static function cleanup_catalog_product($product_id)
    {
        // Characteristic values are ordinary fields of entity 27 since 0.5.0.
        // Recommendation quantities are module metadata and must be removed explicitly.
        $product_id=(int)$product_id;
        if($product_id>0&&self::table_exists(self::TABLE_RECOMMENDED_QTY))db_query('DELETE FROM '.self::TABLE_RECOMMENDED_QTY.' WHERE product_id='.$product_id.' OR related_product_id='.$product_id);
    }

    private static function audit($action,$product_id,$replacement_id,$details)
    {
        global $app_user;if(!self::table_exists(self::TABLE_AUDIT))return;
        db_perform(self::TABLE_AUDIT,array('user_id'=>(int)($app_user['id']??0),'action'=>(string)$action,'product_id'=>(int)$product_id,'replacement_id'=>(int)$replacement_id,
            'details'=>json_encode($details,JSON_UNESCAPED_UNICODE),'created_at'=>time()));
    }

    private static function replace_references($old,$new)
    {
        $changed=array();
        foreach(self::reference_fields_to_product() as $rf){
            $eid=(int)$rf['entity_id'];$fid=(int)$rf['field_id'];$field='field_'.$fid;$count=0;
            $q=db_query('SELECT e.id,e.'.$field.' AS v FROM app_entity_'.$eid.' e WHERE '.self::ref_where($fid,$old));
            while($r=db_fetch_array($q)){
                $value=self::replace_token_list($r['v'],$old,$new);db_perform('app_entity_'.$eid,array($field=>$value),'update','id='.(int)$r['id']);$count++;
            }
            if($count)$changed[]=array('entity_id'=>$eid,'field_id'=>$fid,'count'=>$count);
        }
        return $changed;
    }

    private static function cascade_linked_records($product_id)
    {
        $safe=self::safe_delete_entities();$diag=self::product_delete_diagnostics($product_id);
        if($diag['blocking_count']>0)throw new RuntimeException('Есть связанные записи вне разрешённого списка каскадного удаления. Используйте замену товара.');
        $idsByEntity=array();
        foreach(self::reference_fields_to_product() as $rf){
            $eid=(int)$rf['entity_id'];if($eid===27||!isset($safe[$eid]))continue;$fid=(int)$rf['field_id'];
            $q=db_query('SELECT e.id FROM app_entity_'.$eid.' e WHERE '.self::ref_where($fid,$product_id));
            while($r=db_fetch_array($q))$idsByEntity[$eid][(int)$r['id']]=true;
        }
        $deleted=array();
        foreach($idsByEntity as $eid=>$ids){
            foreach(array_keys($ids) as $id){items::delete((int)$eid,(int)$id);}
            $deleted[]=array('entity_id'=>(int)$eid,'count'=>count($ids));
        }
        return $deleted;
    }

    public static function delete_product_action($product_id,$mode,$replacement_id=0,$confirmation='')
    {
        $product_id=self::id($product_id);if(!self::can('delete_product'))throw new RuntimeException('Нет права удалять товары через Felice Catalog.');
        self::inv_guard_products([$product_id]);$diag=self::product_delete_diagnostics($product_id);$mode=(string)$mode;
        if($mode==='simple'){
            if($diag['total_references']>0)throw new RuntimeException('Товар используется в связанных записях. Сначала выберите замену или режим удаления связанных записей.');
            if($confirmation!=='DELETE')throw new RuntimeException('Удаление не подтверждено.');
            self::cleanup_catalog_product($product_id);items::delete(27,$product_id);self::audit('delete_product',$product_id,0,$diag);return array('deleted'=>true);
        }
        if($mode==='replace'){
            if(!self::can('replace_product'))throw new RuntimeException('Нет права заменять товар в связанных записях.');
            $replacement_id=self::id($replacement_id);if($replacement_id===$product_id)throw new InvalidArgumentException('Нельзя заменить товар самим собой.');self::verify_products(array($replacement_id));self::inv_guard_products([$replacement_id]);
            if($confirmation!=='REPLACE')throw new RuntimeException('Замена не подтверждена.');
            $changed=self::replace_references($product_id,$replacement_id);self::cleanup_catalog_product($product_id);items::delete(27,$product_id);
            self::audit('replace_and_delete_product',$product_id,$replacement_id,array('diagnostics'=>$diag,'changed'=>$changed));return array('deleted'=>true,'replacement_id'=>$replacement_id,'changed'=>$changed);
        }
        if($mode==='cascade'){
            if(!self::can('delete_linked_records'))throw new RuntimeException('Нет права удалять связанные записи.');
            if($confirmation!=='УДАЛИТЬ')throw new RuntimeException('Для опасного удаления введите слово «УДАЛИТЬ».');
            $deleted=self::cascade_linked_records($product_id);self::cleanup_catalog_product($product_id);items::delete(27,$product_id);
            self::audit('cascade_delete_product',$product_id,0,array('diagnostics'=>$diag,'deleted'=>$deleted));return array('deleted'=>true,'deleted_links'=>$deleted);
        }
        throw new InvalidArgumentException('Некорректный режим удаления.');
    }

    public static function import_legacy()
    {
        // Backward-compatible setup action from 0.1-0.3. There is nothing to
        // import anymore: the native CRM directories are read live on every load.
        if(!self::installed())throw new RuntimeException('Сначала создайте / проверьте таблицы Felice Catalog.');
        return array('categories'=>0,'subcategories'=>0,'products'=>0,'skipped'=>0,'native'=>true);
    }


    private static function new_site_sync_token()
    {
        try { return bin2hex(random_bytes(32)); }
        catch (Throwable $e) {
            if(function_exists('openssl_random_pseudo_bytes')){
                $b=openssl_random_pseudo_bytes(32);if($b!==false)return bin2hex($b);
            }
        }
        throw new RuntimeException('PHP не смог создать криптографический токен синхронизации.');
    }

    public static function regenerate_site_sync_token()
    {
        global $app_user;
        if(empty($app_user['id']) || (int)$app_user['group_id']!==0) throw new RuntimeException('Только администратор может менять токен синхронизации сайта.');
        $cfg=self::config();$cfg['site_sync_token']=self::new_site_sync_token();$cfg['site_sync_enabled']=1;$cfg['site_sync_max_ids']=500;$cfg['version']=7;
        db_perform('app_configuration',array('configuration_value'=>json_encode($cfg,JSON_UNESCAPED_UNICODE)),'update',"configuration_name='".db_input(self::CONFIG_KEY)."'");
        self::$config_cache=null;return self::config()['site_sync_token'];
    }

    private static function site_sync_root_dir()
    {
        return dirname(__DIR__, 3);
    }

    public static function site_sync_root_endpoint_path()
    {
        return self::site_sync_root_dir() . '/felice_catalog_sync.php';
    }

    private static function site_sync_root_endpoint_source()
    {
        return dirname(__DIR__) . '/endpoint/felice_catalog_sync.php';
    }

    public static function site_sync_endpoint_status()
    {
        $path=self::site_sync_root_endpoint_path();
        if(!is_file($path)) return array('installed'=>false,'ours'=>false,'writable'=>is_writable(dirname($path)),'path'=>$path,'message'=>'Публичный endpoint ещё не установлен в корне CRM.');
        $head=(string)@file_get_contents($path,false,null,0,4096);
        $ours=strpos($head,'FELICE_CATALOG_PUBLIC_BRIDGE')!==false;
        return array('installed'=>$ours,'ours'=>$ours,'writable'=>is_writable($path)||is_writable(dirname($path)),'path'=>$path,'message'=>$ours?'Endpoint установлен.':'Файл felice_catalog_sync.php уже существует, но не принадлежит Felice Catalog.');
    }

    public static function install_site_sync_endpoint()
    {
        global $app_user;
        if(empty($app_user['id']) || (int)$app_user['group_id']!==0) throw new RuntimeException('Только администратор может устанавливать endpoint синхронизации.');
        $src=self::site_sync_root_endpoint_source();$dst=self::site_sync_root_endpoint_path();
        if(!is_file($src)) throw new RuntimeException('В комплекте Felice Catalog отсутствует шаблон публичного endpoint. Переустановите модуль целиком.');
        if(is_file($dst)){
            $head=(string)@file_get_contents($dst,false,null,0,4096);
            if(strpos($head,'FELICE_CATALOG_PUBLIC_BRIDGE')===false) throw new RuntimeException('В корне CRM уже есть чужой felice_catalog_sync.php. Felice Catalog не будет его перезаписывать.');
        }
        $body=(string)file_get_contents($src);
        $tmp=$dst.'.tmp.'.getmypid();
        if(@file_put_contents($tmp,$body,LOCK_EX)===false) throw new RuntimeException('Нет прав записи в корень CRM. Скопируйте вручную plugins/felice_catalog/endpoint/felice_catalog_sync.php в корень CRM с именем felice_catalog_sync.php.');
        @chmod($tmp,0644);
        if(!@rename($tmp,$dst)){@unlink($tmp);throw new RuntimeException('Не удалось установить endpoint в корень CRM. Скопируйте его вручную из plugins/felice_catalog/endpoint/.');}
        clearstatcache(true,$dst);
        $st=self::site_sync_endpoint_status();if(empty($st['installed']))throw new RuntimeException('Endpoint скопирован, но проверка маркера не пройдена.');
        return $st;
    }

    public static function site_sync_endpoint_url()
    {
        $https=!empty($_SERVER['HTTPS']) && strtolower((string)$_SERVER['HTTPS'])!=='off';
        if(!$https && isset($_SERVER['HTTP_X_FORWARDED_PROTO']))$https=strtolower(trim(explode(',',(string)$_SERVER['HTTP_X_FORWARDED_PROTO'])[0]))==='https';
        $scheme=$https?'https':'http';$host=preg_replace('/[^A-Za-z0-9.:-]/','',(string)($_SERVER['HTTP_HOST']??''));
        if($host==='')return 'felice_catalog_sync.php';
        $script=str_replace('\\','/',(string)($_SERVER['SCRIPT_NAME']??'/index.php'));$base=rtrim(dirname($script),'/');if($base==='.'||$base==='/')$base='';
        return $scheme.'://'.$host.$base.'/felice_catalog_sync.php';
    }

    public static function site_sync_authorized($token)
    {
        $cfg=self::config();if(empty($cfg['site_sync_enabled']))return false;$saved=(string)($cfg['site_sync_token']??'');
        return $saved!=='' && is_string($token) && strlen($token)===strlen($saved) && hash_equals($saved,$token);
    }

    private static function site_sync_group_image_field($entity_id)
    {
        $cfg=self::config();
        if((int)$entity_id===(int)$cfg['legacy_category_entity'])return (int)($cfg['category_image_field']??0);
        if((int)$entity_id===(int)$cfg['legacy_subcategory_entity'])return (int)($cfg['subcategory_image_field']??0);
        return 0;
    }

    public static function site_sync_group_image($group_id,$include_path=false)
    {
        $group_id=self::id($group_id);$g=self::decode_group($group_id);$fid=self::site_sync_group_image_field((int)$g['entity_id']);
        $empty=array('present'=>false,'field_id'=>$fid,'hash'=>'','filename'=>'','mime'=>'','bytes'=>0,'state'=>$fid?'empty':'not_configured');
        if(!$fid)return $empty;
        $fields=self::fields((int)$g['entity_id']);if(!isset($fields[$fid])||!in_array((string)$fields[$fid]['type'],array('fieldtype_image','fieldtype_image_ajax'),true)){$empty['state']='unavailable';return $empty;}
        $raw=(string)($g['row']['field_'.$fid]??'');$filename='';foreach(explode(',',$raw) as $candidate){$candidate=trim($candidate);if($candidate!==''){$filename=$candidate;break;}}
        if($filename==='')return $empty;
        if(strlen($filename)>1000||!class_exists('attachments')||!is_callable(array('attachments','parse_filename'))){$empty['state']='unavailable';return $empty;}
        try{$file=attachments::parse_filename($filename);}catch(Throwable $e){$empty['state']='unavailable';return $empty;}
        $path=(string)($file['file_path']??'');if($path===''||!is_file($path)||empty($file['is_image'])){$empty['state']='unavailable';return $empty;}
        $bytes=(int)@filesize($path);if($bytes<1||$bytes>15728640){$empty['state']='unavailable';return $empty;}
        $mime='';$gi=@getimagesize($path);if(is_array($gi)&&!empty($gi['mime']))$mime=strtolower((string)$gi['mime']);
        if(!in_array($mime,array('image/jpeg','image/png','image/gif','image/webp','image/bmp'),true)){$empty['state']='unavailable';return $empty;}
        $out=array('present'=>true,'field_id'=>$fid,'hash'=>(string)@hash_file('sha256',$path),'filename'=>(string)($file['name']??$filename),'mime'=>$mime,'bytes'=>$bytes,'state'=>'present');
        if($include_path)$out['file_path']=$path;
        return $out;
    }

    private static function site_sync_groups_raw()
    {
        $cfg=self::config();$out=array();$catE=(int)$cfg['legacy_category_entity'];$catF=(int)$cfg['legacy_category_name_field'];$subE=(int)$cfg['legacy_subcategory_entity'];$subF=(int)$cfg['legacy_subcategory_name_field'];
        $order=self::table_column_exists('app_entity_'.$catE,'sort_order')?'sort_order,':'';$q=db_query('SELECT * FROM app_entity_'.$catE.' WHERE id>0 ORDER BY '.$order.'field_'.$catF.',id');
        while($r=db_fetch_array($q)){$iid=(int)$r['id'];$gid=self::group_key($catE,$iid);$st=self::group_site_export_state($gid);if(!empty($st['excluded']))continue;$out[$gid]=array('group_id'=>$gid,'entity_id'=>$catE,'item_id'=>$iid,'parent_group_id'=>0,'name'=>self::plain($r['field_'.$catF]??''),'level'=>0,'sort_order'=>(int)($r['sort_order']??0),'image'=>self::site_sync_group_image($gid,false));}
        $order=self::table_column_exists('app_entity_'.$subE,'sort_order')?'sort_order,':'';$q=db_query('SELECT * FROM app_entity_'.$subE.' WHERE id>0 ORDER BY parent_item_id,'.$order.'field_'.$subF.',id');
        while($r=db_fetch_array($q)){$parent=(int)$r['parent_item_id'];if(!isset($out[$parent]))continue;$iid=(int)$r['id'];$gid=self::group_key($subE,$iid);$st=self::group_site_export_state($gid);if(!empty($st['excluded']))continue;$out[$gid]=array('group_id'=>$gid,'entity_id'=>$subE,'item_id'=>$iid,'parent_group_id'=>$parent,'name'=>self::plain($r['field_'.$subF]??''),'level'=>1,'sort_order'=>(int)($r['sort_order']??0),'image'=>self::site_sync_group_image($gid,false));}
        return $out;
    }

    private static function site_sync_field_meta($field_id)
    {
        $field_id=(int)$field_id;$fields=self::fields(27);if(!$field_id||!isset($fields[$field_id]))return null;$f=$fields[$field_id];$meta=self::native_characteristic_type($f);if(!$meta)return null;
        $cfg=self::native_field_cfg($f);$unit=trim(strip_tags((string)($cfg['suffix']??'')));$options=array();if($meta['type']==='list')$options=self::native_choices($f);
        return array('field_id'=>$field_id,'name'=>(string)$f['name'],'type'=>$meta['type'],'native_type'=>(string)$f['type'],'multiple'=>!empty($meta['multiple']),'unit'=>$unit,'options'=>$options);
    }

    private static function site_sync_effective_map($group_id,$groups,$bindings)
    {
        $group_id=(int)$group_id;if($group_id<=0||!isset($groups[$group_id]))return array();$line=array();$g=$groups[$group_id];if((int)$g['level']===1 && isset($groups[(int)$g['parent_group_id']]))$line[]=(int)$g['parent_group_id'];$line[]=$group_id;$result=array();
        foreach($line as $gid){if(empty($bindings[$gid]))continue;foreach($bindings[$gid] as $fid=>$b){if($gid!==$group_id && empty($b['inherit_to_children']))continue;$m=self::site_sync_field_meta($fid);if(!$m)continue;$m['required']=!empty($b['required']);$m['filterable']=!empty($b['filterable']);$m['inherit_to_children']=!empty($b['inherit_to_children']);$m['source_group_id']=$gid;$m['inherited']=$gid!==$group_id;$m['sort_order']=(int)($b['sort_order']??0);$result[(int)$fid]=$m;}}
        $orders=self::filter_order_overrides();$custom=$orders[$group_id]??array();if($custom){$rank=array();foreach($custom as $i=>$fid)$rank[(int)$fid]=($i+1)*10;foreach($result as $fid=>&$m)if(!empty($m['filterable'])&&isset($rank[(int)$fid]))$m['sort_order']=$rank[(int)$fid];unset($m);}
        uasort($result,function($a,$b){$x=(int)$a['sort_order'];$y=(int)$b['sort_order'];if($x===$y)return strnatcasecmp($a['name'],$b['name']);return $x<$y?-1:1;});return $result;
    }

    public static function site_sync_schema()
    {
        $groups=self::site_sync_groups_raw();$bindings=self::characteristic_bindings();$fields=array();$rows=array();
        foreach($groups as $gid=>$g){$effective=self::site_sync_effective_map($gid,$groups,$bindings);$list=array();foreach($effective as $fid=>$m){$fields[(int)$fid]=array('field_id'=>(int)$fid,'name'=>$m['name'],'type'=>$m['type'],'native_type'=>$m['native_type'],'multiple'=>!empty($m['multiple']),'unit'=>$m['unit'],'options'=>$m['options']);$list[]=array('field_id'=>(int)$fid,'filterable'=>!empty($m['filterable']),'required'=>!empty($m['required']),'sort_order'=>(int)$m['sort_order'],'source_group_id'=>(int)$m['source_group_id'],'inherited'=>!empty($m['inherited']));}
            $path=$g['name'];if((int)$g['level']===1 && isset($groups[(int)$g['parent_group_id']]))$path=$groups[(int)$g['parent_group_id']]['name'].' / '.$g['name'];$row=$g;$row['path']=$path;$row['fields']=$list;$rows[]=$row;}
        ksort($fields,SORT_NUMERIC);$payload=array('api'=>'felice_catalog_native_features','api_version'=>1,'catalog_version'=>self::VERSION,'groups'=>$rows,'fields'=>array_values($fields));$payload['schema_hash']=hash('sha256',json_encode(array('groups'=>$rows,'fields'=>array_values($fields)),JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES));$payload['generated_at']=time();return $payload;
    }

    private static function site_sync_values_for_field($meta,$row)
    {
        $fid=(int)$meta['field_id'];$raw=isset($row['field_'.$fid])?(string)$row['field_'.$fid]:'';$values=array();
        if($meta['type']==='list'){
            $map=array();foreach($meta['options'] as $o)$map[(int)$o['id']]=(string)$o['value'];
            foreach(preg_split('/\s*,\s*/',$raw,-1,PREG_SPLIT_NO_EMPTY) as $v){
                $v=trim((string)$v);if($v===''||$v==='0')continue; // 0 = штатное «не выбрано»
                if(ctype_digit($v)){
                    $id=(int)$v;if($id>0&&isset($map[$id])){$label=trim(self::plain($map[$id]));if($label!==''&&$label!=='0')$values[]=$label;}
                    continue;
                }
                $label=trim(self::plain($v));if($label!==''&&$label!=='0')$values[]=$label;
            }
        }
        elseif($meta['type']==='bool'){$l=strtolower(trim($raw));if(in_array($l,array('true','1'),true))$values[]='Да';elseif(in_array($l,array('false','0'),true))$values[]='Нет';}
        else{$v=self::plain($raw);if($v!==''&&$v!=='—'&&$v!=='-'){$unit=trim((string)($meta['unit']??''));if($meta['type']==='number'&&$unit!==''&&substr($v,-strlen($unit))!==$unit)$v.=' '.$unit;$values[]=$v;}}
        $seen=array();$out=array();foreach($values as $v){$v=trim(preg_replace('/\\s+/u',' ',(string)$v));if($v==='')continue;$k=function_exists('mb_strtolower')?mb_strtolower($v,'UTF-8'):strtolower($v);if(isset($seen[$k]))continue;$seen[$k]=true;$out[]=$v;}return $out;
    }

    public static function site_sync_products($ids)
    {
        if(!is_array($ids))throw new InvalidArgumentException('Некорректный список товаров.');$max=(int)(self::config()['site_sync_max_ids']??500);$max=max(1,min(500,$max));$clean=array();foreach($ids as $id){if((is_int($id)||is_string($id))&&ctype_digit((string)$id)&&(int)$id>0)$clean[(int)$id]=(int)$id;if(count($clean)>$max)throw new InvalidArgumentException('За один запрос допускается до '.$max.' товаров.');}$ids=array_values($clean);if(!$ids)return array('products'=>array(),'missing'=>array());
        $cfg=self::config();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];$groups=self::site_sync_groups_raw();$bindings=self::characteristic_bindings();$rows=array();$q=db_query('SELECT * FROM app_entity_27 WHERE id IN ('.implode(',',$ids).')');while($r=db_fetch_array($q))$rows[(int)$r['id']]=$r;$products=array();$missing=array();
        foreach($ids as $pid){if(!isset($rows[$pid])){$missing[]=$pid;continue;}$r=$rows[$pid];$cat=(int)($r['field_'.$cf]??0);$sub=(int)($r['field_'.$sf]??0);$gid=0;if($sub>0){$sk=self::SUBGROUP_OFFSET+$sub;if(isset($groups[$sk]))$gid=$sk;}if(!$gid&&$cat>0&&isset($groups[$cat]))$gid=$cat;$effective=$gid?self::site_sync_effective_map($gid,$groups,$bindings):array();$features=array();foreach($effective as $fid=>$m){$features[]=array('field_id'=>(int)$fid,'key'=>'field_'.(int)$fid,'name'=>$m['name'],'type'=>$m['type'],'multiple'=>!empty($m['multiple']),'unit'=>$m['unit'],'filterable'=>!empty($m['filterable']),'required'=>!empty($m['required']),'sort_order'=>(int)$m['sort_order'],'present'=>true,'values'=>self::site_sync_values_for_field($m,$r));}
            $path='';if($gid&&isset($groups[$gid])){$path=$groups[$gid]['name'];if((int)$groups[$gid]['level']===1&&isset($groups[(int)$groups[$gid]['parent_group_id']]))$path=$groups[(int)$groups[$gid]['parent_group_id']]['name'].' / '.$path;}$products[(string)$pid]=array('ruk_id'=>$pid,'group_id'=>$gid,'category_id'=>$cat,'subcategory_id'=>$sub,'group_path'=>$path,'complete'=>true,'features'=>$features);}
        return array('api'=>'felice_catalog_native_features','api_version'=>1,'catalog_version'=>self::VERSION,'products'=>$products,'missing'=>$missing,'generated_at'=>time());
    }

}
