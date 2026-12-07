<?php
/** Database backstop for physical stock movements. No changes to core CRM files. */
trait felice_catalog_inventory_guard
{
    const INV_MUTEX='app_felice_catalog_inv_mutex';
    const INV_USED='app_felice_catalog_inv_used';
    private static $inv_guard_ready=null;
    private static function inv_guard_specs() {
        return ['fc_inv_30_bi'=>['app_entity_30','INSERT'],'fc_inv_30_bu'=>['app_entity_30','UPDATE'],'fc_inv_30_bd'=>['app_entity_30','DELETE']];
    }
    public static function inv_guard_installed() {
        if(self::$inv_guard_ready!==null)return self::$inv_guard_ready;
        foreach([self::INV_MUTEX,self::INV_USED] as $t)if(!self::table_exists($t))return self::$inv_guard_ready=false;
        $m=db_fetch_array(db_query('SELECT id FROM '.self::INV_MUTEX.' WHERE id=1'));if(!$m)return self::$inv_guard_ready=false;
        $spec=self::inv_guard_specs();$found=[];
        foreach(self::inv_rows("SELECT TRIGGER_NAME,EVENT_OBJECT_TABLE,EVENT_MANIPULATION,ACTION_TIMING,ACTION_STATEMENT FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA=DATABASE() AND TRIGGER_NAME IN ('".implode("','",array_keys($spec))."')") as $r){
            $n=$r['TRIGGER_NAME'];if(isset($spec[$n])&&[$r['EVENT_OBJECT_TABLE'],$r['EVENT_MANIPULATION']]===$spec[$n]&&$r['ACTION_TIMING']==='BEFORE'&&strpos($r['ACTION_STATEMENT'],'FC_INV_LOCK:')!==false)$found[$n]=true;
        }
        return self::$inv_guard_ready=count($found)===count($spec);
    }
    private static function inv_guard_install() {
        self::inv_require_innodb([self::INV_DOC,self::INV_ROW,self::TABLE_AUDIT,'app_entity_30']);
        foreach([264,265,267,270,271] as $f)if(!self::table_column_exists('app_entity_30','field_'.$f))throw new RuntimeException('Не найдены поля журнала 30. Защита не установлена.');
        db_query('CREATE TABLE IF NOT EXISTS '.self::INV_MUTEX.' (id INT NOT NULL PRIMARY KEY) ENGINE=InnoDB');
        db_query('INSERT IGNORE INTO '.self::INV_MUTEX.' (id) VALUES (1)');
        db_query('CREATE TABLE IF NOT EXISTS '.self::INV_USED.' (inventory_id INT UNSIGNED NOT NULL,product_id INT NOT NULL,PRIMARY KEY(inventory_id,product_id)) ENGINE=InnoDB');
        self::inv_require_innodb([self::INV_MUTEX,self::INV_USED]);
        $check=function($r,$allow){
            $doc=self::INV_DOC;$rows=self::INV_ROW;$used=self::INV_USED;
            $sql="SET v_doc=0; SET v_allowed=0;\n SELECT d.id INTO v_doc FROM $doc d JOIN $rows r ON r.inventory_id=d.id WHERE d.status IN ('draft','prepared') AND r.product_id=CAST(COALESCE(NULLIF($r.field_264,''),'0') AS UNSIGNED) AND (d.warehouse_id=CAST(COALESCE(NULLIF($r.field_270,''),'0') AS UNSIGNED) OR d.warehouse_id=CAST(COALESCE(NULLIF($r.field_271,''),'0') AS UNSIGNED) OR (COALESCE(NULLIF($r.field_270,''),'0')='0' AND COALESCE(NULLIF($r.field_271,''),'0')='0')) ORDER BY d.id LIMIT 1 FOR UPDATE;\n IF v_doc>0 THEN\n";
            if($allow)$sql.=" IF COALESCE(@fc_inventory_revision,0)>0 THEN\n SELECT 1 INTO v_allowed FROM $doc d JOIN $rows r ON r.inventory_id=d.id WHERE d.id=v_doc AND d.status='prepared' AND d.revision_id=@fc_inventory_revision AND r.product_id=CAST($r.field_264 AS UNSIGNED) AND r.revision_line_id IS NOT NULL AND r.fact_qty IS NOT NULL AND r.fact_qty<>r.book_qty AND CAST($r.field_265 AS DECIMAL(30,8))=ABS(r.fact_qty-r.book_qty) AND ((r.fact_qty>r.book_qty AND $r.field_267=4 AND $r.field_271=d.warehouse_id AND COALESCE(NULLIF($r.field_270,''),'0')='0') OR (r.fact_qty<r.book_qty AND $r.field_267=5 AND $r.field_270=d.warehouse_id AND COALESCE(NULLIF($r.field_271,''),'0')='0')) AND NOT EXISTS (SELECT 1 FROM $used u WHERE u.inventory_id=d.id AND u.product_id=r.product_id) LIMIT 1 FOR UPDATE;\n END IF;\n";
            $sql.=" IF v_allowed=0 THEN SET v_message=CONCAT('FC_INV_LOCK: Инвентаризация №',v_doc,'. Движение товара запрещено.'); SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT=v_message; END IF;\n";
            if($allow)$sql.=" INSERT INTO $used (inventory_id,product_id) VALUES (v_doc,CAST($r.field_264 AS UNSIGNED));\n";
            return $sql." END IF;\n";
        };
        foreach(self::inv_guard_specs() as $name=>[$table,$event]) {
            $body="BEGIN DECLARE v_mutex INT DEFAULT 0; DECLARE v_doc INT DEFAULT 0; DECLARE v_allowed INT DEFAULT 0; DECLARE v_message VARCHAR(128); DECLARE CONTINUE HANDLER FOR NOT FOUND SET v_allowed=v_allowed;\n";
            // Lock acquisition precedes the current (not snapshot) read of the document rows.
            $body.='SELECT id INTO v_mutex FROM '.self::INV_MUTEX." WHERE id=1 FOR UPDATE; IF v_mutex<>1 THEN SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT='FC_INV_LOCK: Защита инвентаризации не готова'; END IF;\n";
            if($event==='INSERT')$body.=$check('NEW',true);
            elseif($event==='DELETE')$body.=$check('OLD',false);
            else {
                $changes=[];foreach([264,265,267,270,271] as $f)$changes[]="NOT (OLD.field_$f <=> NEW.field_$f)";
                $body.='IF '.implode(' OR ',$changes)." THEN\n".$check('OLD',false).$check('NEW',false)." END IF;\n";
            }
            $body.='END';
            db_query("CREATE TRIGGER IF NOT EXISTS `$name` BEFORE $event ON `$table` FOR EACH ROW $body");
        }
        self::$inv_guard_ready=null;
        if(!self::inv_guard_installed())throw new RuntimeException('Не установлены все три защитных триггера. Инвентаризация недоступна до исправления прав TRIGGER или структуры БД.');
        // Do not change an unrecognised native process. A discrepancy can be approved only with the guarded known process.
        self::inv_guard_patch_revision();
        self::inv_guard_patch_native_posting();
    }
    private static function inv_guard_assert() {
        if(!self::inv_guard_installed())throw new RuntimeException('Защита складских движений не установлена. Обновите структуру модуля в настройках.');
    }
    private static function inv_guard_mutex() {
        self::inv_guard_assert();$r=db_fetch_array(db_query('SELECT id FROM '.self::INV_MUTEX.' WHERE id=1 FOR UPDATE'));if(!$r)throw new RuntimeException('Не удалось установить блокировку склада.');
    }
    private static function inv_guard_release_mutex() {
        if(self::table_exists(self::INV_MUTEX))db_query('SELECT id FROM '.self::INV_MUTEX.' WHERE id=1 FOR UPDATE');
    }
    /** Early rejection before any side effects in a known stock-operation process. Warehouse 0 means unknown. */
    public static function inv_guard_products($products,$warehouses=[]) {
        if(!self::table_exists(self::INV_DOC)||!self::table_exists(self::INV_ROW))return;
        $p=array_values(array_unique(array_filter(array_map('intval',(array)$products),function($v){return $v>0;})));if(!$p)return;
        $w=array_values(array_unique(array_filter(array_map('intval',(array)$warehouses),function($v){return $v>0;})));
        foreach(array_chunk($p,500) as $ids){$r=db_fetch_array(db_query('SELECT d.id FROM '.self::INV_DOC.' d JOIN '.self::INV_ROW.' r ON r.inventory_id=d.id WHERE d.status IN (\'draft\',\'prepared\') AND r.product_id IN ('.implode(',',$ids).')'.($w?' AND d.warehouse_id IN ('.implode(',',$w).')':'').' ORDER BY d.id LIMIT 1'));if($r)throw new RuntimeException('FC_INV_LOCK: Товар находится на инвентаризации №'.(int)$r['id'].'. Операция запрещена до завершения, отмены или удаления ведомости.');}
    }
    /** Native invoice/order preflight for integration in their existing process code. No role bypass. */
    public static function inv_guard_invoice($id) {
        $id=self::id($id);$d=db_fetch_array(db_query('SELECT field_305,field_306 FROM app_entity_31 WHERE id='.$id));if(!$d)throw new RuntimeException('Накладная не найдена.');
        $p=array_column(self::inv_rows('SELECT field_331 FROM app_entity_32 WHERE parent_item_id='.$id),'field_331');self::inv_guard_products($p,[$d['field_305'],$d['field_306']]);
    }
    public static function inv_guard_order($id) {
        $id=self::id($id);foreach(self::inv_rows('SELECT field_602,field_616 FROM app_entity_37 WHERE parent_item_id='.$id) as $r)self::inv_guard_products([$r['field_602']],[$r['field_616']]);
    }
    private static function inv_guard_patch_revision() {
        $p=self::invoice_revision_process_action();if(!$p)return false;
        $a=$p['action'];$s=json_decode((string)$a['settings'],true);if(!is_array($s)||!isset($s['php_code']))return false;
        $code=(string)$s['php_code'];if(strpos($code,'FELICE_INV_GUARD_V1')!==false)return true;
        if(strpos($code,'FELICE_REVISION_SAFE_V2')===false||strpos($code,'items::insert(30, $data)')===false||strpos($code,'app_related_items_30_31')===false)return false;
        $s['php_code']="// FELICE_INV_GUARD_V1\nrequire_once('plugins/felice_catalog/includes/catalog.php');\nfelice_catalog::inv_guard_revision_begin((int)[id]);\ntry {\n".$code."\n} finally { felice_catalog::inv_guard_revision_end(); }\n";
        // Original code remains verbatim inside the wrapper and in the audit backup.
        self::audit('inventory_guard_revision_patch',0,0,['action_id'=>(int)$a['id'],'original_settings'=>$a['settings']]);
        db_perform('app_ext_processes_actions',['settings'=>json_encode($s,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES)],'update','id='.(int)$a['id']);return true;
    }
    private static function inv_guard_patch_native_posting() {
        if(!self::table_exists('app_ext_processes')||!self::table_exists('app_ext_processes_actions'))return;
        $revision=self::invoice_revision_process_action();$revisionProcess=(int)($revision['process']['id']??0);
        $actions=self::inv_rows("SELECT p.id AS pid,p.entities_id AS entity_id,a.id AS aid,a.type,a.settings FROM app_ext_processes p JOIN app_ext_processes_actions a ON a.process_id=p.id WHERE p.is_active=1 AND a.is_active=1 AND p.entities_id IN (31,36) ORDER BY p.id,a.sort_order,a.id");
        foreach($actions as $a){
            $entity=(int)$a['entity_id'];if((int)$a['pid']===$revisionProcess||$a['type']!=='runphp_item_entity_'.$entity)continue;
            $s=json_decode((string)$a['settings'],true);if(!is_array($s)||!isset($s['php_code']))continue;$code=(string)$s['php_code'];
            if(strpos($code,'FELICE_INV_GUARD_')!==false||strpos($code,'[id]')===false||strpos($code,'<?')!==false||strpos($code,$entity===31?'app_entity_32':'app_entity_37')===false||!preg_match('/items\s*::\s*insert\s*\(\s*30\s*,/i',$code))continue;
            // Only the identified posting action is wrapped; unknown code is left untouched.
            $method=$entity===31?'inv_guard_invoice':'inv_guard_order';
            $s['php_code']="// FELICE_INV_GUARD_POSTING_V1\nrequire_once('plugins/felice_catalog/includes/catalog.php');\nfelice_catalog::".$method."((int)[id]);\n".$code;
            self::audit('inventory_guard_posting_patch',0,0,['process_id'=>(int)$a['pid'],'action_id'=>(int)$a['aid'],'original_settings'=>$a['settings']]);
            db_perform('app_ext_processes_actions',['settings'=>json_encode($s,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES)],'update','id='.(int)$a['aid']);
        }
    }
    public static function inv_guard_process_diagnostics() {
        if(!self::table_exists('app_ext_processes')||!self::table_exists('app_ext_processes_actions'))return [];
        $out=[];foreach(self::inv_rows("SELECT p.id AS pid,p.name,p.button_title,p.entities_id,a.id AS aid,a.type,a.settings FROM app_ext_processes p JOIN app_ext_processes_actions a ON a.process_id=p.id WHERE p.is_active=1 AND a.is_active=1 AND p.entities_id IN (31,36) AND a.type IN ('runphp_item_entity_31','runphp_item_entity_36') ORDER BY p.id,a.sort_order,a.id") as $a){
            $s=json_decode((string)$a['settings'],true);$code=(string)($s['php_code']??'');
            $has=strpos($code,'FELICE_INV_GUARD_')!==false;
            // A hint rather than a claim of exhaustive recognition.
            $candidate=$has||preg_match('/(?:app_entity_30|items\s*::\s*insert\s*\(\s*30\s*,)/i',$code);
            if($candidate)$out[]=['process_id'=>(int)$a['pid'],'action_id'=>(int)$a['aid'],'name'=>$a['name']?:$a['button_title'],'guarded'=>$has];
        }return $out;
    }
    public static function inv_guard_revision_begin($revision) {
        self::inv_guard_revision_end();$revision=self::id($revision);
        if(!self::table_exists(self::INV_DOC))return;
        $d=db_fetch_array(db_query('SELECT id,status,version FROM '.self::INV_DOC.' WHERE revision_id='.$revision));
        if(!$d){self::inv_guard_invoice($revision);return;}
        self::inv_guard_assert();
        if($d['status']!=='prepared')throw new RuntimeException('FC_INV_LOCK: Эта ревизия инвентаризации уже обработана. Повторное проведение запрещено.');
        self::inv_preflight($d['id'],$d['version']);
        if(db_fetch_array(db_query('SELECT product_id FROM '.self::INV_USED.' WHERE inventory_id='.(int)$d['id'].' LIMIT 1')))throw new RuntimeException('FC_INV_LOCK: Найдены ранее проведённые движения. Повтор запрещён; требуется проверка администратора.');
        db_query('SET @fc_inventory_revision='.$revision);
    }
    public static function inv_guard_revision_end() {db_query('SET @fc_inventory_revision=NULL');}
}
