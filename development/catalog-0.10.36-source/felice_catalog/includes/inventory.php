<?php
/** Inventory documents and warehouse addresses. Uses the existing CRM ledger and revision lines. */
trait felice_catalog_inventory
{
    const INV_DOC='app_felice_catalog_inventory';
    const INV_ROW='app_felice_catalog_inventory_rows';
    const INV_ADDR='app_felice_catalog_locations';
    const INV_LIMIT=5000;
    const INV_WEIGHT_FIELD=717;

    private static $inv_ready=null;
    public static function inv_installed()
    {
        if(self::$inv_ready!==null)return self::$inv_ready;
        foreach ([self::INV_DOC,self::INV_ROW] as $t) if (!self::table_exists($t)) return self::$inv_ready=false;
        foreach (['inventory_view','inventory_count','inventory_approve'] as $k) if (!self::table_column_exists(self::TABLE_ACCESS,$k)) return self::$inv_ready=false;
        foreach(['unit_cost','weight_g','mass_g','weight_base_raw','weight_storage_unit'] as $k)if(!self::table_column_exists(self::INV_ROW,$k))return self::$inv_ready=false;
        if(!self::table_column_exists(self::INV_DOC,'source_inventory_id'))return self::$inv_ready=false;
        return self::$inv_ready=true;
    }
    private static function inv_install()
    {
        foreach (['inventory_view','inventory_count','inventory_approve'] as $k) {
            if (!self::table_column_exists(self::TABLE_ACCESS,$k)) db_query('ALTER TABLE '.self::TABLE_ACCESS.' ADD COLUMN `'.$k.'` TINYINT(1) NOT NULL DEFAULT 0');
        }
        db_query('CREATE TABLE IF NOT EXISTS '.self::INV_DOC." (
          id INT UNSIGNED NOT NULL AUTO_INCREMENT, warehouse_id INT NOT NULL, group_id INT NOT NULL,
          warehouse_name VARCHAR(255) NOT NULL, group_name VARCHAR(500) NOT NULL, note VARCHAR(1000) NOT NULL DEFAULT '',
          status VARCHAR(20) NOT NULL DEFAULT 'draft', version INT UNSIGNED NOT NULL DEFAULT 1,
          created_by INT NOT NULL, created_at INT NOT NULL, updated_by INT NOT NULL, updated_at INT NOT NULL,
          approved_by INT NOT NULL DEFAULT 0, approved_at INT NOT NULL DEFAULT 0, revision_id INT NULL,
          source_inventory_id INT UNSIGNED NULL,
          PRIMARY KEY(id), UNIQUE KEY native_revision(revision_id), KEY warehouse_status(warehouse_id,status), KEY source_inventory(source_inventory_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci");
        db_query('CREATE TABLE IF NOT EXISTS '.self::INV_ROW." (
          inventory_id INT UNSIGNED NOT NULL, product_id INT NOT NULL, position INT NOT NULL,
          article TEXT NOT NULL, name TEXT NOT NULL, unit VARCHAR(255) NOT NULL,
          book_qty DECIMAL(30,8) NOT NULL, ledger_sig VARCHAR(100) NOT NULL,
          fact_qty DECIMAL(30,8) NULL, old_address VARCHAR(255) NOT NULL DEFAULT '', address VARCHAR(255) NOT NULL DEFAULT '',
          note VARCHAR(500) NOT NULL DEFAULT '', revision_line_id INT NULL, unit_cost DECIMAL(30,8) NULL,
          weight_g DECIMAL(16,5) NULL, mass_g DECIMAL(16,5) NULL, weight_base_raw TEXT NULL, weight_storage_unit VARCHAR(2) NOT NULL DEFAULT '',
          counted_by INT NOT NULL DEFAULT 0, counted_at INT NOT NULL DEFAULT 0,
          PRIMARY KEY(inventory_id,product_id), KEY product_inventory(product_id,inventory_id), KEY document_position(inventory_id,position)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci");
        // Current storage addresses live in native product field 247.
        // INV_ADDR is retained only as a source for the one-time migration.
        if(!self::table_column_exists(self::INV_ROW,'unit_cost')) {
            db_query('ALTER TABLE '.self::INV_ROW.' ADD COLUMN unit_cost DECIMAL(30,8) NULL');
            // Recover legacy valuations only from matching stored revision lines, never today's prices.
            $ok=self::table_exists('app_entity_32');foreach(['parent_item_id','field_331','field_332','field_333','field_338'] as $c)if($ok&&!self::table_column_exists('app_entity_32',$c))$ok=false;
            if($ok)db_query('UPDATE '.self::INV_ROW.' r JOIN '.self::INV_DOC.' d ON d.id=r.inventory_id JOIN app_entity_32 l ON l.id=r.revision_line_id AND l.parent_item_id=d.revision_id SET r.unit_cost=CAST(l.field_333 AS DECIMAL(30,8)) WHERE d.status IN (\'prepared\',\'completed\') AND r.fact_qty IS NOT NULL AND r.fact_qty<>r.book_qty AND l.field_331=r.product_id AND l.field_332 REGEXP \'^[0-9]+([.][0-9]+)?$\' AND CAST(l.field_332 AS DECIMAL(30,8))=ABS(r.fact_qty-r.book_qty) AND l.field_338=IF(r.fact_qty<r.book_qty,5,4) AND l.field_333 REGEXP \'^[0-9]+([.][0-9]+)?$\' AND CAST(l.field_333 AS DECIMAL(30,8))>0 AND CAST(l.field_333 AS DECIMAL(30,8))<=1000000000000000');
        }
        // No weight is inferred for historical rows. Migration is additive and idempotent.
        foreach(['weight_g'=>'DECIMAL(16,5) NULL','mass_g'=>'DECIMAL(16,5) NULL','weight_base_raw'=>'TEXT NULL','weight_storage_unit'=>"VARCHAR(2) NOT NULL DEFAULT ''"] as $col=>$ddl)if(!self::table_column_exists(self::INV_ROW,$col))db_query('ALTER TABLE '.self::INV_ROW.' ADD COLUMN '.$col.' '.$ddl);
        // NULL fact_qty already stores the uncounted state. Only the continuation
        // relation is new; existing document/row history is never rewritten.
        if(!self::table_column_exists(self::INV_DOC,'source_inventory_id'))db_query('ALTER TABLE '.self::INV_DOC.' ADD COLUMN source_inventory_id INT UNSIGNED NULL');
        if(!db_fetch_array(db_query('SHOW INDEX FROM '.self::INV_DOC." WHERE Key_name='source_inventory'")))db_query('ALTER TABLE '.self::INV_DOC.' ADD KEY source_inventory(source_inventory_id)');
        self::$inv_ready=null;
    }
    public static function inv_can($permission='inventory_view')
    {
        return self::can_view() && self::can('inventory_view') && self::can($permission);
    }
    private static function inv_assert($permission='inventory_view')
    {
        if (!self::inv_can($permission)) throw new RuntimeException('Нет доступа к инвентаризации или к выбранному действию.');
        if (!self::inv_installed()) throw new RuntimeException('Администратор должен обновить структуру Felice Catalog в настройках.');
        $c=self::config();
        foreach (['name_field','article_field','unit_field'] as $k) {if(empty($c[$k])||!self::field_exists(27,(int)$c[$k]))throw new RuntimeException('Не настроены обязательные поля номенклатуры: наименование, артикул, единица измерения.');if(!self::visible((int)$c[$k]))throw new RuntimeException('Нет доступа к обязательным полям номенклатуры.');}
    }
    private static function inv_q($s) {return "'".db_input((string)$s)."'";}
    private static function inv_rows($sql) { $out=[];$q=db_query($sql);while($r=db_fetch_array($q))$out[]=$r;return $out; }
    private static function inv_user() {global $app_user;return (int)$app_user['id'];}
    private static function inv_text($s,$max) {
        if (!is_string($s)) throw new InvalidArgumentException('Некорректный текст.');
        $s=trim($s);if (!preg_match('//u',$s)||preg_match('/[\x00-\x08\x0B\x0C\x0E-\x1F]/',$s)||strlen($s)>$max*4||preg_match('/^.{'.($max+1).',}$/us',$s)) throw new InvalidArgumentException('Слишком длинный или некорректный текст.');return $s;
    }
    // A blank value is not counted. A literal zero is a completed count.
    public static function inv_quantity($raw) {
        if (!is_string($raw) && !is_int($raw)) throw new InvalidArgumentException('Количество должно быть числом.');
        $raw=str_replace(',','.',trim((string)$raw));if($raw==='')return null;
        if(!preg_match('/^\d{1,14}(?:\.\d{1,8})?$/D',$raw))throw new InvalidArgumentException('Количество: неотрицательное число, до 8 знаков после запятой.');
        return $raw;
    }
    // The weighing UI uses grams. The native field's storage unit is configured by an administrator.
    public static function inv_weight_schema() {
        $f=self::fields(27)[self::INV_WEIGHT_FIELD]??null;
        return $f&&in_array((string)$f['type'],['fieldtype_input_numeric','fieldtype_input'],true)&&self::table_column_exists('app_entity_27','field_'.self::INV_WEIGHT_FIELD);
    }
    private static function inv_weight_unit() {
        $u=self::config()['inventory_weight_storage_unit']??'';
        return in_array($u,['g','kg'],true)?$u:'';
    }
    private static function inv_weight_read() {return self::inv_weight_schema()&&self::visible(self::INV_WEIGHT_FIELD);}
    public static function inv_weight_piece($unit) {return (bool)preg_match('/^(шт\.?|штука|штуки|штук|pcs\.?|pc\.?|pieces?)$/iu',trim(self::plain($unit)));}
    // Fixed-point grams at 10^-5 g; 1e9 grams and 1e9 pieces are generous operational limits.
    public static function inv_weight_scaled($raw,$digits=5,$max=100000000000000) {
        if(!is_string($raw)&&!is_int($raw))throw new InvalidArgumentException('Вес и масса должны быть числами.');
        $s=str_replace(',','.',trim((string)$raw));if($s==='')return null;
        if(!preg_match('/^\d{1,10}(?:\.\d{1,'.$digits.'})?$/D',$s))throw new InvalidArgumentException('Вес/масса: неотрицательное число, до '.$digits.' знаков после запятой.');
        $p=explode('.',$s,2);$n=(int)$p[0]*(10**$digits)+(int)str_pad($p[1]??'', $digits,'0');
        if($n>$max)throw new InvalidArgumentException('Масса слишком велика.');return $n;
    }
    public static function inv_weight_format($n,$digits=5) {
        if($n===null)return null;$scale=10**$digits;$frac=rtrim(str_pad((string)($n%$scale),$digits,'0',STR_PAD_LEFT),'0');return (string)intdiv($n,$scale).($frac!==''?'.'.$frac:'');
    }
    public static function inv_native_weight_scaled($raw,$u) {
        if($raw===null)return null;$s=trim(str_replace(',','.',(string)$raw));if(strpos($s,'.')!==false)$s=rtrim(rtrim($s,'0'),'.');
        try{$v=self::inv_weight_scaled($s,$u==='kg'?8:5);return $v!==null&&$v>0?$v:null;}catch(InvalidArgumentException $e){return null;}
    }
    public static function inv_weight_count($weight,$mass) {
        if($weight===null||$weight<=0||$mass===null)throw new InvalidArgumentException('Для расчёта количества укажите положительный вес одной штуки и массу партии (нетто).');
        $q=intdiv($mass,$weight);$rem=$mass%$weight;if($rem*2>=$weight)$q++;
        if($q>1000000000)throw new InvalidArgumentException('Расчётное количество превышает 1 млрд шт. Проверьте единицы.');return (string)$q;
    }
    private static function inv_weight_payload($d,&$rows) {
        $read=self::inv_weight_read();$u=$read?self::inv_weight_unit():'';$draft=$d['status']==='draft';$canCount=$draft&&self::inv_can('inventory_count');$native=[];$ids=[];
        if($draft&&$u){foreach($rows as $r)if($r['weight_storage_unit']===''&&self::inv_weight_piece($r['unit']))$ids[]=(int)$r['product_id'];
            foreach(array_chunk($ids,500) as $batch)foreach(self::inv_rows('SELECT e.id,e.field_717 AS weight_raw FROM app_entity_27 e WHERE e.id IN ('.implode(',',$batch).')'.self::access_sql()) as $p)$native[(int)$p['id']]=$p['weight_raw'];}
        $history=false;
        foreach($rows as &$r){$piece=self::inv_weight_piece($r['unit']);$r['weight_piece']=$piece;$r['weight_editable']=false;
            if(!$read){unset($r['weight_g'],$r['mass_g'],$r['weight_base_raw'],$r['weight_storage_unit']);continue;}
            $stored=$r['weight_storage_unit']!=='';$history=$history||$stored;
            if($stored){$r['weight_g']=$r['weight_g']===null?null:self::inv_decimal($r['weight_g']);$r['mass_g']=$r['mass_g']===null?null:self::inv_decimal($r['mass_g']);}
            elseif($draft&&$u&&$piece&&array_key_exists((int)$r['product_id'],$native)){$r['weight_base_raw']=$native[(int)$r['product_id']];$r['weight_storage_unit']=$u;$r['weight_g']=self::inv_weight_format(self::inv_native_weight_scaled($r['weight_base_raw'],$u));}
            $r['weight_editable']=$draft&&$piece&&$u!==''&&$r['weight_storage_unit']===$u&&$canCount;
            // Existing staged results remain visible after a settings change; do not reinterpret them.
            if(!$draft)unset($r['weight_base_raw']);
        }unset($r);
        return ['visible'=>$read&&($u!==''||$history),'configured'=>$u!=='','storage_unit'=>$u,'schema'=>$read];
    }
    private static function inv_save_weight($old,$edit,&$qty) {
        $changed=isset($edit['weight_touched'])&&$edit['weight_touched']===true;
        if(!$changed){
            if($old['mass_g']!==null){$calculated=self::inv_weight_count(self::inv_weight_scaled(self::inv_decimal($old['weight_g'])),self::inv_weight_scaled(self::inv_decimal($old['mass_g'])));if($qty===null||self::inv_decimal($qty)!==$calculated)throw new InvalidArgumentException('Для ручного ввода количества сначала очистите массу партии.');}
            return '';
        }
        if(!self::inv_weight_read()||!self::inv_weight_piece($old['unit']))throw new RuntimeException('Нет доступа к взвешиванию этого товара.');
        $u=self::inv_weight_unit();if(!$u||($edit['weight_storage_unit']??'')!==$u||($old['weight_storage_unit']!==''&&$old['weight_storage_unit']!==$u))throw new RuntimeException('Единица хранения поля 717 изменилась или не настроена. Обновите страницу.');
        $weight=self::inv_weight_scaled($edit['weight_g']??'');$mass=self::inv_weight_scaled($edit['mass_g']??'');
        if($weight===0)throw new InvalidArgumentException('Вес одной штуки должен быть больше нуля. Неизвестный вес оставьте пустым.');
        if($mass!==null){$calculated=self::inv_weight_count($weight,$mass);if($qty===null||self::inv_decimal($qty)!==$calculated)throw new InvalidArgumentException('Количество не соответствует расчёту по весу. Обновите расчёт.');$qty=$calculated;}
        if($weight===null&&$mass===null)return ",weight_g=NULL,mass_g=NULL,weight_base_raw=NULL,weight_storage_unit=''";
        $base=$old['weight_base_raw'];
        if($old['weight_storage_unit']===''){
            $p=db_fetch_array(db_query('SELECT e.field_717 AS weight_raw FROM app_entity_27 e WHERE e.id='.(int)$old['product_id'].self::access_sql().' FOR UPDATE'));
            if(!$p||!array_key_exists('weight_base_raw',$edit)||$edit['weight_base_raw']!==$p['weight_raw'])throw new RuntimeException('Вес товара #'.(int)$old['product_id'].' изменился. Обновите ведомость.');$base=$p['weight_raw'];
        }
        return ',weight_g='.($weight===null?'NULL':self::inv_q(self::inv_weight_format($weight))).',mass_g='.($mass===null?'NULL':self::inv_q(self::inv_weight_format($mass))).',weight_base_raw='.($base===null?'NULL':self::inv_q($base)).',weight_storage_unit='.self::inv_q($u);
    }
    private static function inv_apply_weights($d,$rows) {
        $staged=array_values(array_filter($rows,function($r){return $r['fact_qty']!==null&&$r['weight_storage_unit']!==''&&$r['weight_g']!==null;}));if(!$staged)return;
        if(!self::inv_weight_read())throw new RuntimeException('Нет доступа к полю 717 для проверки измерений.');
        $u=self::inv_weight_unit();if(!$u)throw new RuntimeException('Настройте единицу хранения веса поля 717.');
        self::inv_require_innodb(['app_entity_27',self::INV_DOC,self::INV_ROW,self::TABLE_AUDIT]);
        usort($staged,function($a,$b){return (int)$a['product_id']<=>(int)$b['product_id'];});
        foreach($staged as $r){$pid=(int)$r['product_id'];if($r['weight_storage_unit']!==$u||!self::inv_weight_piece($r['unit']))throw new RuntimeException('Настройка веса или единица товара #'.$pid.' изменилась.');
            $weight=self::inv_weight_scaled(self::inv_decimal($r['weight_g']));if($r['mass_g']!==null&&self::inv_weight_count($weight,self::inv_weight_scaled(self::inv_decimal($r['mass_g'])))!==self::inv_decimal($r['fact_qty']))throw new RuntimeException('Количество по весу товара #'.$pid.' не совпадает.');
            $p=db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$pid.self::access_sql().' FOR UPDATE'));
            if(!$p)throw new RuntimeException('Товар #'.$pid.' недоступен.');
            if(!self::inv_weight_piece(self::render_field((int)self::config()['unit_field'],$p)))throw new RuntimeException('Товар #'.$pid.' больше не учитывается в штуках.');
            $current=self::inv_native_weight_scaled($p['field_717'],$u);
            if($current===$weight)continue;
            if($p['field_717']!==$r['weight_base_raw'])throw new RuntimeException('Вес товара #'.$pid.' был изменён в карточке или другой ведомости. Сверьте данные, очистите вес и массу в ведомости, сохраните и внесите измерения заново.');
            if(!self::editable(self::INV_WEIGHT_FIELD)||!self::native_can(27,'update'))throw new RuntimeException('У подтверждающего нет штатных прав изменить поле 717.');
            $native=self::inv_weight_format($weight,$u==='kg'?8:5);$data=['field_717'=>$native];
            if(self::table_column_exists('app_entity_27','date_updated'))$data['date_updated']=time();if(self::table_column_exists('app_entity_27','updated_by'))$data['updated_by']=self::inv_user();
            db_perform('app_entity_27',$data,'update','id='.$pid);
            $saved=db_fetch_array(db_query('SELECT field_717 AS weight_raw FROM app_entity_27 WHERE id='.$pid));if(!$saved||self::inv_native_weight_scaled($saved['weight_raw'],$u)!==$weight)throw new RuntimeException('Поле 717 не сохранило точный вес товара #'.$pid.'. Проверьте тип и точность поля.');
            self::audit('inventory_weight_update',$pid,0,['inventory_id'=>(int)$d['id'],'field_id'=>717,'old'=>$p['field_717'],'new'=>$native,'storage_unit'=>$u,'weight_g'=>self::inv_weight_format($weight)]);
        }
    }
    public static function inv_address($raw) {
        $raw=self::inv_text($raw,255);if($raw==='')return '';
        // Normalize separators, not letters: an unsupported letter must remain
        // invalid rather than turn into another rack (for example ß1 -> SS1).
        $upper=strtoupper(strtr($raw,array_combine(preg_split('//u','абвгдеёжзийклмнопрстуфхцчшщъыьэюя',-1,PREG_SPLIT_NO_EMPTY),preg_split('//u','АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ',-1,PREG_SPLIT_NO_EMPTY))));
        $parts=preg_split('/[^\p{L}\p{N}]+/u',$upper,-1,PREG_SPLIT_NO_EMPTY);$out=[];
        foreach($parts as $p){if(!preg_match('/^([А-ЯЁA-Z]{1,3})([0-9]{1,6})$/uD',$p,$m)||(int)$m[2]<1)throw new InvalidArgumentException('Ячейка: буква и номер, например Б3. Несколько ячеек — через запятую.');$out[$m[1].(int)$m[2]]=true;}
        if(count($out)>10)throw new InvalidArgumentException('Не более 10 разных ячеек на товар.');
        return implode(',',array_keys($out));
    }
    public static function inv_article_compare($a,$b) {
        $aa=trim($a['article']);$bb=trim($b['article']);
        if(($aa==='')!==($bb===''))return $aa===''?1:-1;
        $c=strnatcasecmp($aa,$bb);if(!$c)$c=strnatcasecmp($a['name'],$b['name']);return $c?:((int)$a['product_id']<=>(int)$b['product_id']);
    }
    private static function inv_decimal($s) {
        $s=(string)$s;$s=trim($s);$negative=strpos($s,'-')===0;if($negative)$s=substr($s,1);if(strpos($s,'.')!==false)$s=rtrim(rtrim($s,'0'),'.');$s=ltrim($s,'0');if($s===''||$s==='.')return '0';if($s[0]==='.')$s='0'.$s;return ($negative?'-':'').$s;
    }
    private static function inv_warehouses() {return self::invoice_warehouses();}
    private static function inv_groups() {
        $c=self::config();if(!self::native_can((int)$c['legacy_category_entity'],'view')||!self::native_can((int)$c['legacy_subcategory_entity'],'view'))return [];
        return self::groups_flat();
    }
    private static function inv_scope($group) {
        $groups=self::inv_groups();if(!isset($groups[$group]))throw new RuntimeException('Группа недоступна.');$g=$groups[$group];$c=self::config();$cf=(int)$c['legacy_category_field'];$sf=(int)$c['legacy_subcategory_field'];
        if(!$cf||!$sf||!self::field_exists(27,$cf)||!self::field_exists(27,$sf))throw new RuntimeException('Не настроены поля групп товаров.');
        return (int)$g['level']===1?'e.field_'.$sf.'='.(int)$g['item_id']:'e.field_'.$cf.'='.(int)$g['item_id'];
    }
    private static function inv_product_rows($group) {
        $where=self::inv_scope($group);$all=db_fetch_array(db_query('SELECT COUNT(*) AS n FROM app_entity_27 e WHERE '.$where));
        if((int)$all['n']>self::INV_LIMIT)throw new RuntimeException('Слишком большая группа. Создайте документы по подгруппам (до '.self::INV_LIMIT.' позиций).');
        $rows=self::inv_rows('SELECT e.* FROM app_entity_27 e WHERE '.$where.self::access_sql());
        $groups=self::inv_groups();$c=self::config();$sf=(int)$c['legacy_subcategory_field'];foreach($rows as $r){$sub=(int)($r['field_'.$sf]??0);if($sub>0&&!isset($groups[self::SUBGROUP_OFFSET+$sub]))throw new RuntimeException('В группе есть недоступная или отсутствующая подгруппа. Создание неполной ведомости запрещено.');}
        if(count($rows)!==(int)$all['n'])throw new RuntimeException('Нет полного доступа к товарам группы. Создание неполной ведомости запрещено.');
        return $rows;
    }
    // Selection uses the existing document rows. group_id=0 is the explicit-products scope;
    // it never means the whole catalog, and no new table or field is needed.
    private static function inv_selection_ids($raw) {
        if(!is_string($raw)||strlen($raw)>80000)throw new InvalidArgumentException('Некорректный список товаров.');
        $ids=json_decode($raw);if(json_last_error()!==JSON_ERROR_NONE||!is_array($ids)||!$ids||count($ids)>self::INV_LIMIT)throw new InvalidArgumentException('Выберите от 1 до '.self::INV_LIMIT.' товаров.');
        $out=[];foreach($ids as $v){$id=self::id($v);if(isset($out[$id]))throw new InvalidArgumentException('Товар повторяется в списке.');$out[$id]=$id;}
        return array_values($out);
    }
    // Keep the same native product and folder visibility for the picker, creation and
    // later access. Ungrouped products are valid; an inaccessible assigned folder is not.
    private static function inv_selection_group_sql() {
        $c=self::config();$cf=(int)$c['legacy_category_field'];$sf=(int)$c['legacy_subcategory_field'];
        if(!$cf||!$sf||!self::field_exists(27,$cf)||!self::field_exists(27,$sf))throw new RuntimeException('Не настроены поля групп товаров.');
        $cats=[];$subs=[];foreach(self::inv_groups() as $g){if((int)$g['level']===0)$cats[]=(int)$g['item_id'];else $subs[]=(int)$g['item_id'];}
        $sql='';foreach([$cf=>$cats,$sf=>$subs] as $f=>$ids)$sql.=' AND (COALESCE(NULLIF(e.field_'.$f.",''),'0')='0'".($ids?' OR e.field_'.$f.' IN ('.implode(',',$ids).')':'').')';
        return $sql;
    }
    private static function inv_selected_product_rows(array $ids) {
        if(!$ids||count($ids)>self::INV_LIMIT)throw new InvalidArgumentException('Выберите от 1 до '.self::INV_LIMIT.' товаров.');
        $out=[];$scope=self::access_sql().self::inv_selection_group_sql();
        foreach(array_chunk($ids,500) as $batch)foreach(self::inv_rows('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',array_map('intval',$batch)).')'.$scope) as $p)$out[(int)$p['id']]=$p;
        if(count($out)!==count($ids))throw new RuntimeException('Часть выбранных товаров или их групп недоступна либо удалена. Обновите выбор.');
        return array_values($out);
    }
    private static function inv_document_scope_sql($alias='d') {
        $groups=array_map('intval',array_keys(self::inv_groups()));
        // Exclude an entire mixed selection if even one of its products is unavailable.
        // e is deliberately local to the nested query, as required by native CRM ACL SQL.
        $selection=$alias.'.group_id=0 AND EXISTS (SELECT 1 FROM '.self::INV_ROW.' ir WHERE ir.inventory_id='.$alias.'.id) AND NOT EXISTS (SELECT 1 FROM '.self::INV_ROW.' ir WHERE ir.inventory_id='.$alias.'.id AND NOT EXISTS (SELECT e.id FROM app_entity_27 e WHERE e.id=ir.product_id'.self::access_sql().self::inv_selection_group_sql().'))';
        return '(('.$selection.')'.($groups?' OR '.$alias.'.group_id IN ('.implode(',',$groups).')':'').')';
    }
    public static function inv_products($query='',$page=1,$ids=null,$warehouse=0) {
        self::inv_assert('inventory_count');$query=self::inv_text($query,200);$page=self::id($page);if($page>100000)throw new InvalidArgumentException('Некорректная страница.');
        $warehouse=self::id($warehouse,true);if($warehouse&&!isset(self::inv_warehouses()[$warehouse]))throw new RuntimeException('Склад недоступен.');
        $c=self::config();$more=false;
        if($ids!==null){$products=self::inv_selected_product_rows(self::inv_selection_ids($ids));$page=1;}
        else{
            $where='e.id>0'.self::access_sql().self::inv_selection_group_sql();$searchFields=[];$order=[];
            // Do not infer a hidden field's value through matching or result order.
            foreach(['article_field','name_field'] as $key){$f=(int)$c[$key];if(!self::visible($f)||!self::field_exists(27,$f)||!self::table_column_exists('app_entity_27','field_'.$f))continue;$col='e.field_'.$f;$searchFields[]=$col;if($key==='article_field')$order[]='(TRIM(COALESCE('.$col.",''))='')";$order[]=$col;}
            if($query!==''){
                $like=self::inv_q('%'.strtr($query,['!'=>'!!','%'=>'!%','_'=>'!_']).'%');$parts=[];
                foreach($searchFields as $col)$parts[]=$col.' LIKE '.$like." ESCAPE '!'";
                if(preg_match('/^#?([0-9]{1,10})$/D',$query,$m)&&(int)$m[1]>0&&(int)$m[1]<=2147483647)$parts[]='e.id='.(int)$m[1];
                $where.=' AND ('.($parts?implode(' OR ',$parts):'0=1').')';
            }
            $order[]='e.id';$products=self::inv_rows('SELECT e.* FROM app_entity_27 e WHERE '.$where.' ORDER BY '.implode(',',$order).' LIMIT '.(($page-1)*50).',51');
            $more=count($products)>50;$products=array_slice($products,0,50);
        }
        $out=[];foreach($products as $p){$out[]=['id'=>(int)$p['id'],'article'=>self::render_field($c['article_field'],$p),'name'=>self::render_field($c['name_field'],$p),'unit'=>self::render_field($c['unit_field'],$p),'group_name'=>self::group_name(self::product_group((int)$p['id'],$p))];}
        return ['products'=>$out,'page'=>$page,'more'=>$more];
    }
    // Same receipt/write-off semantics as warehouse_stock_prefetch(), without subtracting reserves.
    // Fingerprint also detects net-zero movements and edits to movement quantities/directions.
    private static function inv_ledger($ids,$warehouse) {
        foreach([264,265,267,270,271] as $f)if(!self::field_exists(30,$f)||!self::table_column_exists('app_entity_30','field_'.$f))throw new RuntimeException('Не настроен журнал складских движений CRM.');
        $out=[];foreach($ids as $pid)$out[(int)$pid]=['qty'=>'0','sig'=>'0:0:0:0'];
        foreach(array_chunk($ids,500) as $batch){
            $p=implode(',',array_map('intval',$batch));$w=(int)$warehouse;
            $sql="SELECT CAST(e.field_264 AS UNSIGNED) AS pid, SUM(CASE WHEN e.field_267=4 THEN CAST(e.field_265 AS DECIMAL(30,8)) ELSE -CAST(e.field_265 AS DECIMAL(30,8)) END) AS qty, COUNT(*) AS n, MAX(e.id) AS last_id, SUM(CRC32(CONCAT_WS(':',e.id,e.field_264,e.field_265,e.field_267,e.field_270,e.field_271))) AS checksum, SUM(CASE WHEN e.field_265 IS NULL OR TRIM(e.field_265) NOT REGEXP '^-?[0-9]+([.][0-9]+)?$' THEN 1 ELSE 0 END) AS invalid FROM app_entity_30 e WHERE CAST(e.field_264 AS UNSIGNED) IN ($p) AND ((e.field_267=4 AND e.field_271=$w) OR (e.field_267=5 AND e.field_270=$w)) GROUP BY CAST(e.field_264 AS UNSIGNED)";
            foreach(self::inv_rows($sql) as $r){if((int)$r['invalid']>0||$r['qty']===null)throw new RuntimeException('Некорректное количество в журнале движений товара #'.(int)$r['pid'].'. Проверьте движения.');$out[(int)$r['pid']]=['qty'=>self::inv_decimal($r['qty']),'sig'=>$r['n'].':'.$r['last_id'].':'.$r['checksum'].':0'];}
        }return $out;
    }
    private static function inv_access_doc($d,$rows) {
        if(!isset(self::inv_warehouses()[(int)$d['warehouse_id']]))throw new RuntimeException('Склад документа недоступен.');
        $ids=array_map('intval',array_column($rows,'product_id'));
        if((int)$d['group_id']===0){self::inv_selected_product_rows($ids);return;}
        if(!isset(self::inv_groups()[(int)$d['group_id']]))throw new RuntimeException('Группа документа недоступна.');
        global $app_user;if((int)($app_user['group_id']??-1)===0)return;
        foreach(array_chunk($ids,500) as $chunk)self::verify_products($chunk);
    }
    private static function inv_load($id,$lock=false) {
        $id=self::id($id);$d=db_fetch_array(db_query('SELECT * FROM '.self::INV_DOC.' WHERE id='.$id.($lock?' FOR UPDATE':'')));if(!$d)throw new RuntimeException('Документ не найден.');
        $rows=self::inv_rows('SELECT *, (fact_qty-book_qty) AS delta FROM '.self::INV_ROW.' WHERE inventory_id='.$id.' ORDER BY position');self::inv_access_doc($d,$rows);$d['selection_mode']=(int)$d['group_id']===0?'products':'group';return [$d,$rows];
    }
    private static function inv_transaction($callback) {
        db_query('START TRANSACTION');try{$r=$callback();db_query('COMMIT');return $r;}catch(Throwable $e){db_query('ROLLBACK');throw $e;}
    }
    private static function inv_lock($key,$callback) {
        $key=self::inv_q('felice_catalog_'.$key);$r=db_fetch_array(db_query('SELECT GET_LOCK('.$key.',5) AS acquired'));if(empty($r['acquired']))throw new RuntimeException('Операция уже выполняется другим пользователем.');
        try{return $callback();}finally{db_query('SELECT RELEASE_LOCK('.$key.')');}
    }
    private static function inv_touch($d,$extra=[]) {
        db_perform(self::INV_DOC,array_merge(['version'=>(int)$d['version']+1,'updated_by'=>self::inv_user(),'updated_at'=>time()],$extra),'update','id='.(int)$d['id']);
    }
    private static function inv_version($d,$v) {if((int)$d['version']!==self::id($v))throw new RuntimeException('Документ изменён другим сотрудником. Обновите страницу.');}
    private static function inv_can_delete_doc($d,$rows) {
        if(!self::inv_can('inventory_approve')||!in_array($d['status'],['draft','cancelled'],true)||!empty($d['approved_at'])||!empty($d['approved_by'])||!empty($d['revision_id']))return false;
        foreach($rows as $r)if(!empty($r['revision_line_id']))return false;
        return true; // The mutation also checks addresses, consumed movements and version under lock.
    }
    private static function inv_finance_allowed() {
        $f=(int)self::invoice_integration_meta()['price_field'];
        return $f>0&&self::inv_can('inventory_approve')&&self::visible($f);
    }
    private static function inv_empty_finance() {return ['shortage'=>0.0,'surplus'=>0.0,'net'=>0.0,'missing'=>0,'differences'=>0];}
    private static function inv_finance_sum(&$a,$b) {foreach(['shortage','surplus','missing','differences'] as $k)$a[$k]+=$b[$k];$a['shortage']=round($a['shortage'],2);$a['surplus']=round($a['surplus'],2);$a['net']=round($a['surplus']-$a['shortage'],2);}
    private static function inv_finance($d,&$rows,$preview=false) {
        $sum=self::inv_empty_finance();$allowed=self::inv_finance_allowed();$prices=[];
        if($allowed&&$preview&&$d['status']==='draft'){
            $ids=[];foreach($rows as $r)if($r['delta']!==null&&self::inv_decimal($r['delta'])!=='0')$ids[]=(int)$r['product_id'];
            $f=(int)self::invoice_integration_meta()['price_field'];
            foreach(array_chunk($ids,500) as $batch)foreach(self::inv_rows('SELECT e.* FROM app_entity_27 e WHERE e.id IN ('.implode(',',$batch).')'.self::access_sql()) as $p){try{$v=self::invoice_product_accounting_price($p,$f);if($v!==null&&is_finite($v)&&$v>0)$prices[(int)$p['id']]=number_format($v,8,'.','');}catch(Throwable $ex){error_log('Felice inventory: cannot value product '.(int)$p['id']);}}
        }
        foreach($rows as &$r){$cost=$r['unit_cost']??null;unset($r['unit_cost']);if(!$allowed)continue;$delta=$r['delta'];if($delta===null||self::inv_decimal($delta)==='0'){$r['valuation_price']=null;$r['valuation_amount']=$delta===null?null:0;continue;}
            $sum['differences']++;if($d['status']==='draft')$cost=$prices[(int)$r['product_id']]??null;
            $r['valuation_price']=null;$r['valuation_amount']=null;
            if($cost===null||!is_numeric($cost)||(float)$cost<=0){$sum['missing']++;continue;}
            $amount=round((float)$delta*(float)$cost,2,PHP_ROUND_HALF_UP);$r['valuation_price']=$cost;$r['valuation_amount']=$amount;
            if($amount<0)$sum['shortage']+=abs($amount);else $sum['surplus']+=$amount;
        }unset($r);$sum['shortage']=round($sum['shortage'],2);$sum['surplus']=round($sum['surplus'],2);$sum['net']=round($sum['surplus']-$sum['shortage'],2);
        return $allowed?$sum:null;
    }
    public static function inv_options() {
        self::inv_assert();$out=[];foreach(self::inv_groups() as $id=>$g){$out[]=['id'=>(int)$id,'name'=>$g['name'],'path'=>self::group_name($id),'parent_id'=>(int)$g['parent_id'],'level'=>(int)$g['level']];}
        return ['groups'=>$out,'warehouses'=>self::inv_warehouses(),'count'=>self::inv_can('inventory_count'),'approve'=>self::inv_can('inventory_approve'),'finance'=>self::inv_finance_allowed(),'guard_ready'=>self::inv_guard_installed(),'selection_limit'=>self::INV_LIMIT,'product_page_size'=>50];
    }
    public static function inv_list($page=1,$warehouse=0) {
        self::inv_assert();$page=max(1,min(100000,(int)$page));$w=array_keys(self::inv_warehouses());$warehouse=self::id($warehouse,true);if($warehouse){if(!in_array($warehouse,$w,true))throw new RuntimeException('Склад недоступен.');$w=[$warehouse];}if(!$w)return ['documents'=>[],'more'=>false];$scope=self::inv_document_scope_sql();
        $docs=self::inv_rows('SELECT d.*, (SELECT COUNT(*) FROM '.self::INV_ROW.' r WHERE r.inventory_id=d.id) AS total, (SELECT COUNT(*) FROM '.self::INV_ROW.' r WHERE r.inventory_id=d.id AND r.fact_qty IS NOT NULL) AS counted FROM '.self::INV_DOC.' d WHERE warehouse_id IN ('.implode(',',array_map('intval',$w)).') AND '.$scope.' ORDER BY id DESC LIMIT '.(($page-1)*50).',51');
        $more=count($docs)>50;$out=[];foreach(array_slice($docs,0,50) as $d){try{[$loaded,$rows]=self::inv_load($d['id']);$d=array_merge($d,$loaded);$d['source_inventory_id']=self::inv_visible_source($d);$d['total']=count($rows);$d['counted']=count(self::inv_counted_rows($rows));$d['not_counted']=$d['total']-$d['counted'];$d['can_delete']=self::inv_can_delete_doc($d,$rows);$d['finance']=in_array($d['status'],['prepared','completed'],true)?self::inv_finance($d,$rows):null;$out[]=$d;}catch(RuntimeException $e){continue;}}return ['documents'=>$out,'more'=>$more];
    }
    private static function inv_report_members($c,$s,$groups) {
        $out=[];if(isset($groups[$c]))$out[]=$c;$sub=self::SUBGROUP_OFFSET+$s;if($s>0&&isset($groups[$sub]))$out[]=$sub;return $out;
    }
    // Each item's most recent completed count, in the current group and the same warehouse.
    // Full coverage date = oldest of these dates; uncounted/new items invalidate full coverage.
    public static function inv_reports($warehouse=0,$days=90,$months=2) {
        self::inv_assert();$warehouses=self::inv_warehouses();$groups=self::inv_groups();$warehouse=self::id($warehouse,true);if($warehouse&&!isset($warehouses[$warehouse]))throw new RuntimeException('Склад недоступен.');
        if($warehouse)$warehouses=[$warehouse=>$warehouses[$warehouse]];
        $days=(int)$days;if(!in_array($days,[30,90,365,0],true))$days=90;$months=(int)$months;if(!in_array($months,[1,2,3,6],true))$months=2;
        $today=new DateTimeImmutable('today');$month=$today->modify('first day of this month')->modify('-'.$months.' months');$threshold=$month->setDate((int)$month->format('Y'),(int)$month->format('n'),min((int)$today->format('j'),(int)$month->format('t')))->getTimestamp();
        $result=['coverage'=>[],'overdue'=>[],'threshold'=>$threshold,'finance'=>self::inv_finance_allowed()?self::inv_empty_finance():null,'completed_documents'=>0,'valued_documents'=>0,'incomplete_documents'=>0];if(!$warehouses)return $result;
        $cfg=self::config();$cf=(int)$cfg['legacy_category_field'];$sf=(int)$cfg['legacy_subcategory_field'];if(!$cf||!$sf||!self::field_exists(27,$cf)||!self::field_exists(27,$sf))throw new RuntimeException('Не настроены поля групп товаров.');
        $select='e.field_'.$cf.' AS cat_id,e.field_'.$sf.' AS sub_id';$all=[];$restricted=[];
        foreach(self::inv_rows('SELECT '.$select.',COUNT(*) AS n FROM app_entity_27 e GROUP BY e.field_'.$cf.',e.field_'.$sf) as $r){$c=(int)$r['cat_id'];$s=(int)$r['sub_id'];if($s>0&&!isset($groups[self::SUBGROUP_OFFSET+$s]))$restricted[$c]=true;foreach(self::inv_report_members($c,$s,$groups) as $g)$all[$g]=($all[$g]??0)+(int)$r['n'];}
        $members=[];$visible=[];foreach(self::inv_rows('SELECT e.id,'.$select.' FROM app_entity_27 e WHERE e.id>0'.self::access_sql()) as $r){$pid=(int)$r['id'];$visible[$pid]=true;foreach(self::inv_report_members((int)$r['cat_id'],(int)$r['sub_id'],$groups) as $g)$members[$g][]=$pid;}
        $wsql=implode(',',array_map('intval',array_keys($warehouses)));$docScope=self::inv_document_scope_sql();
        $last=[];foreach(self::inv_rows('SELECT d.warehouse_id,r.product_id,MAX(d.updated_at) AS last_at FROM '.self::INV_DOC.' d JOIN '.self::INV_ROW." r ON r.inventory_id=d.id WHERE d.status='completed' AND r.fact_qty IS NOT NULL AND d.warehouse_id IN (".$wsql.') AND '.$docScope.' GROUP BY d.warehouse_id,r.product_id') as $r){$pid=(int)$r['product_id'];if(isset($visible[$pid]))$last[(int)$r['warehouse_id']][$pid]=(int)$r['last_at'];}
        foreach($warehouses as $w=>$wn){$result['coverage'][$w]=[];foreach($groups as $g=>$item){$n=count($members[$g]??[]);if(!$n||$n!==($all[$g]??0)||isset($restricted[$g]))continue;$covered=0;$oldest=PHP_INT_MAX;foreach($members[$g] as $pid){$t=$last[$w][$pid]??0;if($t>0){$covered++;$oldest=min($oldest,$t);}}$at=$covered===$n?$oldest:0;$r=['group_id'=>(int)$g,'group_name'=>self::group_name($g),'warehouse_id'=>(int)$w,'warehouse_name'=>$wn,'total'=>$n,'covered'=>$covered,'last_at'=>$at,'overdue'=>!$at||$at<$threshold];$result['coverage'][$w][$g]=$r;if($r['overdue'])$result['overdue'][]=$r;}}
        usort($result['overdue'],function($a,$b){return ($a['last_at']<=>$b['last_at'])?:strnatcasecmp($a['group_name'],$b['group_name']);});
        // Aggregate only authorized completed documents. No draft/cancelled/prepared totals.
        if($result['finance']!==null){$since=$days?$today->modify('-'.($days-1).' days')->getTimestamp():0;
            foreach(self::inv_rows('SELECT d.id FROM '.self::INV_DOC." d WHERE d.status='completed' AND d.warehouse_id IN (".$wsql.') AND '.$docScope.' AND d.updated_at>='.$since.' ORDER BY d.id') as $x){try{[$d,$rows]=self::inv_load($x['id']);if($d['status']!=='completed')continue;$f=self::inv_finance($d,$rows);self::inv_finance_sum($result['finance'],$f);$result['completed_documents']++;if($f['missing'])$result['incomplete_documents']++;else $result['valued_documents']++;}catch(RuntimeException $ex){continue;}}
        }
        return $result;
    }
    public static function inv_create($group,$warehouse,$note='',$mode='group',$product_ids='[]') {
        self::inv_assert('inventory_count');self::inv_guard_assert();
        if(!is_string($mode)||!in_array($mode,['group','products'],true))throw new InvalidArgumentException('Выберите инвентаризацию группы или отдельных товаров.');
        $selected=$mode==='products'?self::inv_selection_ids($product_ids):[];$group=$mode==='products'?0:self::id($group);$warehouse=self::id($warehouse);$wh=self::inv_warehouses();if(!isset($wh[$warehouse]))throw new RuntimeException('Склад недоступен.');$note=self::inv_text($note,1000);
        self::inv_require_innodb([self::INV_DOC,self::INV_ROW,self::INV_MUTEX,self::TABLE_AUDIT]);
        return self::inv_lock('inventory_wh_'.$warehouse,function()use($group,$warehouse,$wh,$note,$mode,$selected){return self::inv_transaction(function()use($group,$warehouse,$wh,$note,$mode,$selected){
            self::inv_guard_mutex();$products=$mode==='products'?self::inv_selected_product_rows($selected):self::inv_product_rows($group);if(!$products)throw new RuntimeException('В группе нет товаров.');
            return self::inv_insert_document($products,$group,$warehouse,$wh[$warehouse],$mode==='products'?'Отдельные товары':self::group_name($group),$note);
        });});
    }
    // Caller owns the warehouse lock, transaction and movement mutex. Both ordinary
    // creation and continuation capture CURRENT stock/addresses under those locks.
    private static function inv_insert_document($products,$group,$warehouse,$warehouse_name,$group_name,$note,$source=0) {
        $ids=array_map('intval',array_column($products,'id'));if(!$ids||count($ids)>self::INV_LIMIT)throw new RuntimeException('Некорректный состав новой ведомости.');
        $overlap=db_fetch_array(db_query('SELECT d.id FROM '.self::INV_DOC.' d JOIN '.self::INV_ROW.' r ON r.inventory_id=d.id WHERE d.warehouse_id='.(int)$warehouse." AND d.status IN ('draft','prepared') AND r.product_id IN (".implode(',',$ids).') LIMIT 1'));
        if($overlap)throw new RuntimeException('Часть товаров уже включена в незавершённую инвентаризацию этого склада.');
        $ledger=self::inv_ledger($ids,$warehouse);$addresses=self::inv_native_address_for_warehouse($ids,$warehouse);
        $c=self::config();$rows=[];foreach($products as $p){$pid=(int)$p['id'];$addr=$addresses[$pid]??'';$rows[]=['product_id'=>$pid,'article'=>self::render_field($c['article_field'],$p),'name'=>self::render_field($c['name_field'],$p),'unit'=>self::render_field($c['unit_field'],$p),'book_qty'=>$ledger[$pid]['qty'],'ledger_sig'=>$ledger[$pid]['sig'],'old_address'=>$addr,'address'=>$addr];}
        usort($rows,[self::class,'inv_article_compare']);$t=time();$u=self::inv_user();
        $data=['warehouse_id'=>$warehouse,'warehouse_name'=>$warehouse_name,'group_id'=>$group,'group_name'=>$group_name,'note'=>$note,'created_by'=>$u,'created_at'=>$t,'updated_by'=>$u,'updated_at'=>$t];if($source)$data['source_inventory_id']=(int)$source;
        db_perform(self::INV_DOC,$data);$id=(int)db_insert_id();if($id<1)throw new RuntimeException('Не удалось создать документ.');
        foreach($rows as $i=>$r)db_perform(self::INV_ROW,array_merge($r,['inventory_id'=>$id,'position'=>$i+1]));
        self::audit('inventory_create',0,0,['inventory_id'=>$id,'warehouse'=>$warehouse,'group'=>$group,'mode'=>$group?'group':'products','source_inventory_id'=>(int)$source,'positions'=>count($rows)]);return $id;
    }
    private static function inv_counted_rows($rows) {
        return array_values(array_filter($rows,function($r){return $r['fact_qty']!==null;}));
    }
    private static function inv_remaining_ids($rows) {
        $ids=[];foreach($rows as $r)if($r['fact_qty']===null)$ids[]=(int)$r['product_id'];return $ids;
    }
    private static function inv_visible_source($d) {
        $source=(int)($d['source_inventory_id']??0);if(!$source)return 0;
        try{self::inv_load($source);return $source;}catch(RuntimeException $e){return 0;}
    }
    private static function inv_remaining_links($d,$rows) {
        $result=['not_counted'=>count(self::inv_remaining_ids($rows)),'can_create_remaining'=>false,'remaining_inventory_id'=>0,'source_inventory_id'=>self::inv_visible_source($d)];
        if($d['status']!=='completed'||!$result['not_counted'])return $result;
        $children=self::inv_rows('SELECT id FROM '.self::INV_DOC.' WHERE source_inventory_id='.(int)$d['id']." AND status<>'cancelled' ORDER BY id LIMIT 2");
        if(!$children){$result['can_create_remaining']=self::inv_can('inventory_count');return $result;}
        if(count($children)===1){try{self::inv_load($children[0]['id']);$result['remaining_inventory_id']=(int)$children[0]['id'];}catch(RuntimeException $e){/* Do not disclose an inaccessible continuation. */}}
        return $result;
    }
    public static function inv_create_remaining($id,$version) {
        self::inv_assert('inventory_count');self::inv_guard_assert();$id=self::id($id);$version=self::id($version);[$initial,]=self::inv_load($id);$warehouse=(int)$initial['warehouse_id'];
        self::inv_require_innodb([self::INV_DOC,self::INV_ROW,self::INV_MUTEX,self::TABLE_AUDIT]);
        return self::inv_lock('inventory_wh_'.$warehouse,function()use($id,$version,$warehouse){return self::inv_transaction(function()use($id,$version,$warehouse){
            self::inv_guard_mutex();[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);
            if($d['status']!=='completed')throw new RuntimeException('Сначала завершите исходную ведомость. Если создана ревизия, проведите её и проверьте проведение.');
            $ids=self::inv_remaining_ids($rows);if(!$ids)throw new RuntimeException('В этой ведомости нет товаров с отметкой «Не посчитано».');
            $children=self::inv_rows('SELECT id FROM '.self::INV_DOC.' WHERE source_inventory_id='.$id." AND status<>'cancelled' ORDER BY id LIMIT 2 FOR UPDATE");
            if(count($children)>1)throw new RuntimeException('Найдено несколько продолжений ведомости. Требуется проверка связей администратором.');
            if($children){
                [$child,$childRows]=self::inv_load($children[0]['id'],true);$a=$ids;$b=array_map('intval',array_column($childRows,'product_id'));sort($a);sort($b);
                if((int)$child['warehouse_id']!==$warehouse||(int)$child['group_id']!==0||$a!==$b)throw new RuntimeException('Состав связанной ведомости изменился. Требуется проверка администратора.');
                return ['id'=>(int)$child['id'],'existing'=>true];
            }
            $products=self::inv_selected_product_rows($ids);$wh=self::inv_warehouses();
            $newId=self::inv_insert_document($products,0,$warehouse,$wh[$warehouse],'Отдельные товары','Непосчитанные товары из предыдущей ведомости.',$id);
            // Never touch the completed source: its count date, version, results
            // and finance remain the historical record of that count.
            return ['id'=>$newId,'existing'=>false];
        });});
    }
    // Read-only preview: additions will be appended as uncounted on approval.
    // The historical original row set is never silently rewritten on page load.
    private static function inv_late_group_count($d,$rows) {
        if($d['status']!=='draft'||(int)$d['group_id']===0)return 0;
        try{
            $current=self::inv_product_rows((int)$d['group_id']);
            $original=array_fill_keys(array_map('intval',array_column($rows,'product_id')),true);
            $n=0;foreach($current as $p)if(!isset($original[(int)$p['id']]))$n++;
            return $n;
        }catch(RuntimeException $ex){return null;}
    }
    public static function inv_detail($id,$for_print=false) {
        self::inv_assert();[$d,$rows]=self::inv_load($id);$approve=self::inv_can('inventory_approve');$finance=self::inv_finance($d,$rows,true);$weight=self::inv_weight_payload($d,$rows);
        foreach($rows as &$r){$r['not_counted']=$r['fact_qty']===null;unset($r['ledger_sig']);foreach(['book_qty','fact_qty','delta'] as $k)if($r[$k]!==null)$r[$k]=self::inv_decimal($r[$k]);if(!$approve&&$d['status']==='draft'){if(!$for_print)unset($r['book_qty']);unset($r['delta']);}}unset($r);
        $d['revision_url']=!empty($d['revision_id'])&&self::native_can(31,'view')?url_for('items/info','path=31-'.(int)$d['revision_id']):'';
        $links=self::inv_remaining_links($d,$rows);$d['source_inventory_id']=$links['source_inventory_id'];
        return array_merge(['document'=>$d,'rows'=>$rows,'count'=>self::inv_can('inventory_count'),'approve'=>$approve,'can_transfer'=>$approve&&self::can_add_to_invoice(),'can_delete'=>self::inv_can_delete_doc($d,$rows),'finance'=>$finance,'weight'=>$weight,'guard_ready'=>self::inv_guard_installed(),'new_group_products'=>self::inv_late_group_count($d,$rows)],$links);
    }
    public static function inv_save($id,$version,$raw) {
        self::inv_assert('inventory_count');if(!is_string($raw)||strlen($raw)>4000000||!is_array($edits=json_decode($raw,true))||count($edits)>self::INV_LIMIT)throw new InvalidArgumentException('Некорректный список результатов.');
        self::inv_transaction(function()use($id,$version,$edits){[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);if($d['status']!=='draft')throw new RuntimeException('Документ закрыт для редактирования.');$allowed=array_column($rows,null,'product_id');$seen=[];
            foreach($edits as $r){
                if(!is_array($r))throw new InvalidArgumentException('Некорректная строка.');$pid=self::id($r['product_id']??0);if(!isset($allowed[$pid]))throw new InvalidArgumentException('Товар отсутствует в документе.');if(isset($seen[$pid]))throw new InvalidArgumentException('Повтор товара в списке результатов.');$seen[$pid]=true;
                if(array_key_exists('not_counted',$r)&&!is_bool($r['not_counted']))throw new InvalidArgumentException('Признак «Не посчитано» должен быть логическим значением.');
                $qty=($r['not_counted']??false)?null:self::inv_quantity($r['fact_qty']??'');$addr=self::inv_address($r['address']??'');$note=self::inv_text($r['note']??'',500);
                // A cleared/explicitly uncounted row cannot retain a previous weighing
                // result that would later restore its quantity or update native 717.
                $weightSet=$qty===null?",weight_g=NULL,mass_g=NULL,weight_base_raw=NULL,weight_storage_unit=''":self::inv_save_weight($allowed[$pid],$r,$qty);
                $set='fact_qty='.($qty===null?'NULL':self::inv_q($qty)).',address='.self::inv_q($addr).',note='.self::inv_q($note).',counted_by='.($qty===null?0:self::inv_user()).',counted_at='.($qty===null?0:time()).$weightSet;db_query('UPDATE '.self::INV_ROW.' SET '.$set.' WHERE inventory_id='.(int)$d['id'].' AND product_id='.$pid);
            }
            self::inv_touch($d);self::audit('inventory_save',0,0,['inventory_id'=>(int)$d['id'],'positions'=>count($edits)]);
        });return self::inv_detail($id);
    }
    private static function inv_check_ready($d,$rows) {
        if(!self::inv_counted_rows($rows))throw new RuntimeException('Нет пересчитанных товаров. Введите факт хотя бы для одной позиции; 0 означает, что товар пересчитан и отсутствует.');
        foreach($rows as $r){if($r['fact_qty']===null){if($r['delta']!==null||$r['revision_line_id']!==null||$r['unit_cost']!==null)throw new RuntimeException('У непосчитанного товара #'.$r['product_id'].' обнаружена коррекция. Требуется проверка администратора.');continue;}if((float)$r['fact_qty']>0&&$r['address']==='')throw new RuntimeException('Укажите ячейку для товара #'.$r['product_id'].'.');}
        $b=array_map('intval',array_column($rows,'product_id'));sort($b);
        $newProducts=[];
        if((int)$d['group_id']===0){
            // The explicit list is fixed at creation; moving a selected product between
            // accessible folders neither adds its neighbours nor invalidates this count.
            self::inv_selected_product_rows($b);
        }else{
            // The original rows are the historical inventory snapshot. A newly added
            // group member is NOT automatically counted as zero and must not prevent
            // approval of the products that were present when the document was created.
            $products=self::inv_product_rows((int)$d['group_id']);
            $original=array_fill_keys($b,true);
            $visibleNow=[];
            foreach($products as $p){
                $pid=(int)$p['id'];$visibleNow[$pid]=true;
                if(!isset($original[$pid]))$newProducts[]=$p;
            }
            foreach($b as $pid)if(!isset($visibleNow[$pid]))
                throw new RuntimeException('Товар #'.$pid.' из исходной ведомости больше не относится к выбранной группе или недоступен. Проверьте его карточку; автоматическое исключение пересчитанного товара запрещено.');
        }
        // Check the old rows against their ORIGINAL stock signatures before appending
        // new uncounted rows. A real movement on a counted product must still block.
        $ledger=self::inv_ledger($b,(int)$d['warehouse_id']);foreach($rows as $r){$l=$ledger[(int)$r['product_id']];if($l['qty']!==self::inv_decimal($r['book_qty'])||$l['sig']!==$r['ledger_sig'])throw new RuntimeException('После создания ведомости изменились складские движения товара #'.$r['product_id'].'. Коррекция заблокирована. Отмените документ и повторите пересчёт после остановки движений.');}
        return $newProducts;
    }
    // Called in the SAME transaction and warehouse/movement lock as approval.
    // These are group members not present in the document's original product IDs.
    // Only the existing inventory rows table is extended; no product stock changes.
    private static function inv_defer_new_group_products($d,$rows,$products) {
        if(!$products)return 0;
        if(count($rows)+count($products)>self::INV_LIMIT)
            throw new RuntimeException('После создания ведомости в группу добавлено слишком много товаров: общий состав превышает лимит '.self::INV_LIMIT.'. Требуется разделить пересчёт; существующие результаты сохранены.');
        $ids=array_map('intval',array_column($products,'id'));
        $warehouse=(int)$d['warehouse_id'];
        $ledger=self::inv_ledger($ids,$warehouse);
        $addresses=self::inv_native_address_for_warehouse($ids,$warehouse);
        $cfg=self::config();$position=0;
        foreach($rows as $r)$position=max($position,(int)$r['position']);
        foreach($products as $p){
            $pid=(int)$p['id'];$addr=$addresses[$pid]??'';
            db_perform(self::INV_ROW,[
                'inventory_id'=>(int)$d['id'],'product_id'=>$pid,'position'=>++$position,
                'article'=>self::render_field($cfg['article_field'],$p),
                'name'=>self::render_field($cfg['name_field'],$p),
                'unit'=>self::render_field($cfg['unit_field'],$p),
                'book_qty'=>$ledger[$pid]['qty'],'ledger_sig'=>$ledger[$pid]['sig'],
                'old_address'=>$addr,'address'=>$addr,'fact_qty'=>null,
                'note'=>'Добавлен в группу после создания ведомости. Не посчитано.',
                'counted_by'=>0,'counted_at'=>0
            ]);
        }
        self::audit('inventory_defer_new_products',0,0,[
            'inventory_id'=>(int)$d['id'],'warehouse_id'=>$warehouse,'positions'=>count($products)
        ]);
        return count($products);
    }
    private static function inv_apply_addresses($d,$rows) {
        self::inv_native_apply_addresses($d,self::inv_counted_rows($rows));
    }
    public static function inv_cancel($id,$version) {
        self::inv_assert('inventory_approve');self::inv_transaction(function()use($id,$version){self::inv_guard_release_mutex();[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);if($d['status']!=='draft')throw new RuntimeException('Можно отменить только незавершённый документ до передачи в ревизию.');self::inv_touch($d,['status'=>'cancelled']);self::audit('inventory_cancel',0,0,['inventory_id'=>(int)$d['id']]);});return self::inv_detail($id);
    }
    public static function inv_delete($id,$version) {
        self::inv_assert('inventory_approve');
        self::inv_require_innodb([self::INV_DOC,self::INV_ROW,self::TABLE_AUDIT]);
        self::inv_transaction(function()use($id,$version){
            self::inv_guard_release_mutex();[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);
            if(!in_array($d['status'],['draft','cancelled'],true)||!empty($d['approved_at'])||!empty($d['approved_by'])||!empty($d['revision_id']))throw new RuntimeException('Удалять можно только неподтверждённые ведомости.');
            foreach($rows as $r)if(!empty($r['revision_line_id']))throw new RuntimeException('Есть позиции штатной ревизии. Удаление запрещено.');
            $id=(int)$d['id'];
            if(self::table_exists(self::INV_ADDR)&&db_fetch_array(db_query('SELECT product_id FROM '.self::INV_ADDR.' WHERE inventory_id='.$id.' LIMIT 1')))throw new RuntimeException('Ведомость связана с действующими адресами. Удаление запрещено.');
            if(self::table_exists(self::INV_USED)&&db_fetch_array(db_query('SELECT product_id FROM '.self::INV_USED.' WHERE inventory_id='.$id.' LIMIT 1')))throw new RuntimeException('Есть проведённые движения. Удаление запрещено.');
            self::audit('inventory_delete',0,0,['inventory_id'=>$id,'warehouse_id'=>(int)$d['warehouse_id'],'group_id'=>(int)$d['group_id'],'status'=>$d['status'],'positions'=>count($rows)]);
            db_query('DELETE FROM '.self::INV_ROW.' WHERE inventory_id='.$id);db_query('DELETE FROM '.self::INV_DOC.' WHERE id='.$id);
        });return ['deleted'=>true];
    }
    private static function inv_native_revision($revision,$warehouse,$lock=false) {
        if(!self::can_add_to_invoice()||!self::native_can(31,'update'))throw new RuntimeException('Нет прав для подготовки штатной ревизии.');
        $m=self::invoice_integration_meta();if((int)$m['movement_field']!==338||(int)$m['receipt_value']!==4||(int)$m['writeoff_value']!==5||(int)$m['from_field']!==305||(int)$m['to_field']!==306)throw new RuntimeException('Схема штатной ревизии не совпадает с проверенным журналом движений.');
        if(!self::visible((int)$m['price_field']))throw new RuntimeException('Нет доступа к учётной цене товара.');
        if(!self::table_exists('app_related_items_30_31'))throw new RuntimeException('Не найдена связь ревизии со складскими движениями.');
        $p=self::invoice_revision_process_action();$settings=$p?json_decode($p['action']['settings'],true):null;if(!is_array($settings)||strpos((string)($settings['php_code']??''),'FELICE_REVISION_SAFE_V2')===false)throw new RuntimeException('Штатный процесс «Провести Ревизию» не содержит проверенного механизма FELICE_REVISION_SAFE_V2. Администратор должен проверить процесс. Автоматическое изменение процесса не выполняется.');
        $doc=db_fetch_array(db_query('SELECT e.* FROM app_entity_31 e WHERE e.id='.(int)$revision.self::native_access_sql(31).($lock?' FOR UPDATE':'')));
        if(!$doc||(int)$doc['field_'.$m['type_field']]!==(int)$m['revision_value']||(int)$doc['field_'.$m['status_field']]!==(int)$m['unposted_value']||(int)$doc['field_'.$m['from_field']]!==$warehouse||(int)$doc['field_'.$m['to_field']]!==$warehouse)throw new RuntimeException('Нужна доступная непроведённая накладная типа «Ревизия», в обоих полях склада указан выбранный склад.');
        if(db_fetch_array(db_query('SELECT id FROM app_entity_32 WHERE parent_item_id='.(int)$revision.' LIMIT 1')))throw new RuntimeException('Накладная должна быть пустой. Создайте отдельную ревизию для этой инвентаризации.');
        if(self::table_exists('app_related_items_30_31')&&db_fetch_array(db_query('SELECT entity_30_items_id FROM app_related_items_30_31 WHERE entity_31_items_id='.(int)$revision.' LIMIT 1')))throw new RuntimeException('Накладная уже связана со складскими движениями.');return $m;
    }
    private static function inv_require_innodb($tables) {
        foreach($tables as $t){$r=db_fetch_array(db_query('SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='.self::inv_q($t)));if(!$r||strtolower((string)$r['ENGINE'])!=='innodb')throw new RuntimeException('Для атомарной операции требуется InnoDB: '.$t);}
    }
    public static function inv_partial_revision_ready() {
        $p=self::invoice_revision_process_action();$settings=$p?json_decode((string)$p['action']['settings'],true):null;
        return is_array($settings)&&strpos((string)($settings['php_code']??''),'FELICE_REVISION_PARTIAL_V1')!==false;
    }
    private static function inv_assert_partial_revision_process($rows) {
        if(!self::inv_remaining_ids($rows))return;
        if(!self::inv_partial_revision_ready())throw new RuntimeException('Для ревизии с непосчитанными товарами обновите PHP-действие процесса «Провести Ревизию» кодом FELICE_REVISION_COMPLETE_V7.txt из архива 0.10.36. Текущая операция остановлена до записи изменений.');
    }
    public static function inv_approve($id,$version,$revision=0) {
        self::inv_assert('inventory_approve');self::inv_guard_assert();$revision=self::id($revision,true);$id=self::id($id);[$initial,]=self::inv_load($id);$warehouse=(int)$initial['warehouse_id'];
        $run=function()use($id,$version,$revision){return self::inv_transaction(function()use($id,$version,$revision){self::inv_guard_mutex();[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);if($d['status']!=='draft')throw new RuntimeException('Документ уже обработан.');
            $added=self::inv_check_ready($d,$rows);
            // Defer late group members atomically. They become fact_qty=NULL and
            // can be picked up by the already existing "create uncounted" flow.
            if($added){self::inv_defer_new_group_products($d,$rows,$added);[$d,$rows]=self::inv_load($id,true);}
            $counted=self::inv_counted_rows($rows);$diff=array_values(array_filter($counted,function($r){return $r['delta']!==null&&self::inv_decimal($r['delta'])!=='0';}));
            if($diff&&!$revision)throw new RuntimeException('Есть расхождения. Укажите номер отдельной пустой штатной ревизии.');if(!$diff&&$revision)throw new RuntimeException('Расхождений нет, накладная не требуется.');
            if($diff)self::inv_assert_partial_revision_process($rows);
            if($diff){$tables=[self::INV_DOC,self::INV_ROW,'app_entity_27',self::TABLE_AUDIT,'app_entity_31','app_entity_32'];if(self::table_exists('app_entity_32_values'))$tables[]='app_entity_32_values';self::inv_require_innodb($tables);$m=self::inv_native_revision($revision,(int)$d['warehouse_id'],true);if(!self::inv_guard_patch_revision())throw new RuntimeException('Защищённый процесс проведения ревизии не настроен. Обратитесь к администратору.');
                if(db_fetch_array(db_query('SELECT id FROM '.self::INV_DOC.' WHERE revision_id='.$revision.' LIMIT 1')))throw new RuntimeException('Ревизия уже привязана к другому документу.');
                $dataRows=[];foreach($diff as $r){$pid=(int)$r['product_id'];$p=db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$pid.self::access_sql()));if(!$p)throw new RuntimeException('Товар недоступен.');$price=self::invoice_product_accounting_price($p,(int)$m['price_field']);if($price===null||$price<0||!is_finite($price))throw new RuntimeException('Нет корректной учётной цены товара #'.$pid.'.');$delta=self::inv_decimal($r['delta']);$qty=ltrim($delta,'-');if((float)$qty>999999999)throw new RuntimeException('Слишком большое расхождение товара #'.$pid.'.');$data=['parent_item_id'=>$revision,'date_added'=>time(),'date_updated'=>0,'created_by'=>self::inv_user(),'field_331'=>(string)$pid,'field_332'=>$qty,'field_333'=>number_format($price,8,'.',''),'field_338'=>$delta[0]==='-'?5:4];if(self::field_exists(32,339))$data['field_339']=number_format((float)$qty*$price,8,'.','');foreach([335=>233,336=>237,879=>236] as $to=>$from)if(self::field_exists(32,$to)&&self::field_exists(27,$from))$data['field_'.$to]=(string)($p['field_'.$from]??'');$dataRows[]=$data;}
                foreach($dataRows as $data){$lid=self::invoice_insert_line($data);$saved=db_fetch_array(db_query('SELECT * FROM app_entity_32 WHERE id='.$lid.' LIMIT 1'));if(!$saved||(int)$saved['parent_item_id']!==$revision||(int)$saved['field_331']!==(int)$data['field_331']||self::inv_decimal($saved['field_332'])!==self::inv_decimal($data['field_332'])||(int)$saved['field_338']!==(int)$data['field_338']||abs((float)$saved['field_333']-(float)$data['field_333'])>0.0000001)throw new RuntimeException('Не подтверждена запись строки ревизии.');db_perform(self::INV_ROW,['revision_line_id'=>$lid,'unit_cost'=>$data['field_333']],'update','inventory_id='.(int)$d['id'].' AND product_id='.(int)$data['field_331']);}
            }
            self::inv_apply_weights($d,$counted);self::inv_apply_addresses($d,$counted);$extra=['status'=>$diff?'prepared':'completed','approved_by'=>self::inv_user(),'approved_at'=>time()];if($diff)$extra['revision_id']=$revision;self::inv_touch($d,$extra);self::audit('inventory_approve',0,0,['inventory_id'=>(int)$d['id'],'revision_id'=>$revision,'differences'=>count($diff),'counted'=>count($counted),'not_counted'=>count($rows)-count($counted),'new_group_products'=>count($added)]);
        });};
        self::inv_lock('inventory_wh_'.$warehouse,function()use($run,$revision){if($revision)return self::inv_lock('invoice_'.$revision,$run);return $run();});return self::inv_detail($id);
    }
    // Revision recovery: rebuild deleted NATIVE invoice lines without starting inventory
    // over, repricing counted goods, reapplying warehouse addresses or writing stock.
    // The existing prepared inventory remains approved and its rows are immutable.
    private static function inv_reissue_specs($rows) {
        $specs=[];$counted=0;$oldIds=[];
        foreach($rows as $r){
            $pid=(int)$r['product_id'];
            if($r['fact_qty']===null){
                if($r['revision_line_id']!==null||$r['unit_cost']!==null)
                    throw new RuntimeException('У непосчитанного товара #'.$pid.' обнаружены данные ревизии. Требуется проверка администратора.');
                continue;
            }
            $counted++;$delta=self::inv_decimal($r['delta']);
            if($delta==='0'){
                if($r['revision_line_id']!==null||$r['unit_cost']!==null)
                    throw new RuntimeException('У товара #'.$pid.' без расхождения найдена строка ревизии. Требуется проверка администратора.');
                continue;
            }
            $lid=(int)$r['revision_line_id'];if($lid<1)
                throw new RuntimeException('У товара #'.$pid.' отсутствует связь с первоначальной строкой ревизии. Требуется проверка администратора.');
            $raw=trim((string)($r['unit_cost']??''));
            if(!preg_match('/^\d{1,22}(?:\.\d{1,8})?$/D',$raw))
                throw new RuntimeException('У товара #'.$pid.' отсутствует достоверная зафиксированная учётная цена. Новую цену брать нельзя.');
            $qty=ltrim($delta,'-');
            if((float)$qty<=0||(float)$qty>999999999)
                throw new RuntimeException('Некорректное расхождение товара #'.$pid.'.');
            if(isset($oldIds[$lid]))throw new RuntimeException('Повторная связь на строку ревизии №'.$lid.'.');
            $oldIds[$lid]=true;
            $specs[]=['product_id'=>$pid,'old_line_id'=>$lid,'quantity'=>$qty,
                'movement_type'=>$delta[0]==='-'?5:4,'unit_cost'=>$raw];
        }
        if(!$counted||!$specs)
            throw new RuntimeException('В подготовленной ведомости нет подтверждённых расхождений для повторной ревизии.');
        return $specs;
    }
    public static function inv_reissue($id,$version,$revision) {
        self::inv_assert('inventory_approve');self::inv_guard_assert();
        $id=self::id($id);$version=self::id($version);$revision=self::id($revision);
        [$initial,]=self::inv_load($id);
        if($initial['status']!=='prepared'||!(int)$initial['revision_id'])
            throw new RuntimeException('Вернуть к подготовке можно только ведомость в состоянии «Ожидает проведения».');
        $warehouse=(int)$initial['warehouse_id'];$previous=(int)$initial['revision_id'];
        // Match invoice process GET_LOCK names; lock both in ascending order to
        // avoid simultaneous reissue to the same target under a different inventory.
        $lockIds=array_values(array_unique([$previous,$revision]));sort($lockIds,SORT_NUMERIC);
        $run=function()use($id,$version,$revision,$previous,$warehouse){
            return self::inv_transaction(function()use($id,$version,$revision,$previous,$warehouse){
                self::inv_guard_mutex();
                [$d,$rows]=self::inv_load($id,true);
                self::inv_version($d,$version);
                if($d['status']!=='prepared'||(int)$d['revision_id']!==$previous)
                    throw new RuntimeException('Состояние ведомости изменилось. Обновите страницу.');
                self::inv_assert_partial_revision_process($rows);
                $specs=self::inv_reissue_specs($rows);
                self::inv_require_innodb([self::INV_DOC,self::INV_ROW,self::INV_MUTEX,self::INV_USED,
                    self::TABLE_AUDIT,'app_entity_27','app_entity_31','app_entity_32','app_related_items_30_31']);
                if(self::table_exists('app_entity_32_values'))self::inv_require_innodb(['app_entity_32_values']);
                if(db_fetch_array(db_query('SELECT product_id FROM '.self::INV_USED.' WHERE inventory_id='.$id.' LIMIT 1')))
                    throw new RuntimeException('По ведомости уже зарегистрированы складские движения. Повторное проведение запрещено.');
                $m=self::invoice_integration_meta();
                if(!self::native_can(31,'view')||!(int)$m['status_field']||!(int)$m['unposted_value']||
                    !(int)$m['type_field']||!(int)$m['revision_value']||!(int)$m['from_field']||!(int)$m['to_field'])
                    throw new RuntimeException('Не удалось проверить статус, тип и склады штатной ревизии.');
                $old=db_fetch_array(db_query('SELECT e.* FROM app_entity_31 e WHERE e.id='.$previous.self::native_access_sql(31).' FOR UPDATE'));
                if(!$old||(int)$old['field_'.$m['status_field']]!==(int)$m['unposted_value']||
                    (int)$old['field_'.$m['type_field']]!==(int)$m['revision_value']||
                    (int)$old['field_'.$m['from_field']]!==$warehouse||
                    (int)$old['field_'.$m['to_field']]!==$warehouse)
                    throw new RuntimeException('Исходная ревизия №'.$previous.' уже проведена, изменила реквизиты или недоступна. Восстановление запрещено.');
                if(db_fetch_array(db_query('SELECT id FROM app_entity_32 WHERE parent_item_id='.$previous.' LIMIT 1')))
                    throw new RuntimeException('В прежней ревизии №'.$previous.' ещё есть строки. Для безопасного повторного заполнения она должна быть полностью пустой.');
                if(db_fetch_array(db_query('SELECT entity_30_items_id FROM app_related_items_30_31 WHERE entity_31_items_id='.$previous.' LIMIT 1')))
                    throw new RuntimeException('У прежней ревизии №'.$previous.' есть связанные складские движения. Восстановление запрещено.');
                // Even if someone has manually moved an original line to another
                // invoice, do not overwrite or orphan the corresponding reference.
                foreach(array_chunk(array_column($specs,'old_line_id'),400) as $oldIds)
                    if(db_fetch_array(db_query('SELECT id FROM app_entity_32 WHERE id IN ('.implode(',',array_map('intval',$oldIds)).') LIMIT 1')))
                        throw new RuntimeException('Некоторые первоначальные строки ревизии ещё существуют в CRM. Требуется проверка администратора.');
                $assigned=db_fetch_array(db_query('SELECT id FROM '.self::INV_DOC.' WHERE revision_id='.$revision.' AND id<>'.$id.' LIMIT 1'));
                if($assigned)throw new RuntimeException('Выбранная ревизия уже привязана к другой ведомости.');
                // Requires an unposted, empty, same-warehouse revision. No auto-delete
                // of existing native invoice lines or historical movement records.
                $meta=self::inv_native_revision($revision,$warehouse,true);
                if(!self::inv_guard_patch_revision())
                    throw new RuntimeException('Защищённый процесс проведения ревизии не настроен.');
                // Recheck the ORIGINAL stock signature, but do not require the
                // subgroup to remain unchanged since the count was approved.
                $ids=array_map('intval',array_column($rows,'product_id'));
                $ledger=self::inv_ledger($ids,$warehouse);
                foreach($rows as $r){
                    $pid=(int)$r['product_id'];$l=$ledger[$pid]??null;
                    if(!$l||$l['qty']!==self::inv_decimal($r['book_qty'])||$l['sig']!==$r['ledger_sig'])
                        throw new RuntimeException('По товару #'.$pid.' изменились складские движения после начала инвентаризации. Восстановление остановлено.');
                }
                $created=0;
                foreach($specs as $s){
                    $pid=(int)$s['product_id'];
                    $p=db_fetch_array(db_query('SELECT e.* FROM app_entity_27 e WHERE e.id='.$pid.self::access_sql().' FOR UPDATE'));
                    if(!$p)throw new RuntimeException('Товар #'.$pid.' стал недоступен. Строки ревизии не созданы.');
                    $data=['parent_item_id'=>$revision,'date_added'=>time(),'date_updated'=>0,'created_by'=>self::inv_user(),
                        'field_331'=>(string)$pid,'field_332'=>$s['quantity'],
                        // Must reuse the approved (historical) cost, not today's 27/937.
                        'field_333'=>$s['unit_cost'],'field_338'=>$s['movement_type']];
                    if(self::field_exists(32,339))
                        $data['field_339']=number_format((float)$s['quantity']*(float)$s['unit_cost'],8,'.','');
                    foreach([335=>233,336=>237,879=>236] as $to=>$from)
                        if(self::field_exists(32,$to)&&self::field_exists(27,$from))
                            $data['field_'.$to]=(string)($p['field_'.$from]??'');
                    $newId=self::invoice_insert_line($data);
                    $saved=db_fetch_array(db_query('SELECT * FROM app_entity_32 WHERE id='.$newId.' LIMIT 1'));
                    if(!$saved||(int)$saved['parent_item_id']!==$revision||(int)$saved['field_331']!==$pid||
                        self::inv_decimal($saved['field_332'])!==self::inv_decimal($s['quantity'])||
                        (int)$saved['field_338']!==(int)$s['movement_type']||
                        self::inv_decimal($saved['field_333'])!==self::inv_decimal($s['unit_cost']))
                        throw new RuntimeException('Не подтверждена повторная запись строки ревизии для товара #'.$pid.'.');
                    db_perform(self::INV_ROW,['revision_line_id'=>$newId],'update',
                        'inventory_id='.$id.' AND product_id='.$pid);
                    $created++;
                }
                self::inv_touch($d,['revision_id'=>$revision]);
                self::audit('inventory_revision_reissue',0,0,
                    ['inventory_id'=>$id,'previous_revision_id'=>$previous,
                     'revision_id'=>$revision,'restored_lines'=>$created]);
                return $created;
            });
        };
        $acquire=function($n)use(&$acquire,$lockIds,$run){
            if($n>=count($lockIds))return $run();
            return self::inv_lock('invoice_'.$lockIds[$n],function()use(&$acquire,$n){return $acquire($n+1);});
        };
        $created=self::inv_lock('inventory_wh_'.$warehouse,function()use($acquire){return $acquire(0);});
        $detail=self::inv_detail($id);
        $detail['restored_lines']=$created;
        return $detail;
    }
    public static function inv_preflight($id,$version) {
        self::inv_assert('inventory_approve');self::inv_guard_assert();[$d,$rows]=self::inv_load($id);self::inv_version($d,$version);
        if($d['status']!=='prepared'||!$d['revision_id'])throw new RuntimeException('Документ не ожидает проведения.');
        self::inv_check_ready($d,$rows);self::inv_assert_partial_revision_process($rows);$rid=(int)$d['revision_id'];$w=(int)$d['warehouse_id'];$m=self::invoice_integration_meta();
        if(!self::native_can(31,'view')||!$m['status_field']||!$m['unposted_value']||!$m['type_field']||!$m['from_field']||!$m['to_field'])throw new RuntimeException('Нет доступа к проверке ревизии.');
        $native=db_fetch_array(db_query('SELECT e.* FROM app_entity_31 e WHERE e.id='.$rid.self::native_access_sql(31)));
        if(!$native||(int)$native['field_'.$m['status_field']]!==(int)$m['unposted_value']||(int)$native['field_'.$m['type_field']]!==(int)$m['revision_value']||(int)$native['field_'.$m['from_field']]!==$w||(int)$native['field_'.$m['to_field']]!==$w)throw new RuntimeException('Реквизиты непроведённой ревизии изменились. Не проводите накладную.');
        $expected=[];foreach(self::inv_counted_rows($rows) as $r){$delta=self::inv_decimal($r['delta']);if($delta!=='0')$expected[(int)$r['revision_line_id']]=[(int)$r['product_id'],$delta[0]==='-'?5:4,ltrim($delta,'-')];}
        foreach(self::inv_rows('SELECT * FROM app_entity_32 WHERE parent_item_id='.$rid) as $r){$i=(int)$r['id'];if(!isset($expected[$i])||$expected[$i]!==[(int)$r['field_331'],(int)$r['field_338'],self::inv_decimal($r['field_332'])])throw new RuntimeException('Позиции ревизии изменились. Не проводите накладную.');unset($expected[$i]);}
        if($expected)throw new RuntimeException('Часть строк ревизии отсутствует. Не проводите накладную.');
        return ['ready'=>true,'message'=>'Движения и строки ревизии соответствуют ведомости. Можно провести её в CRM. Остальные движения по товарам ведомости заблокированы до завершения.'];
    }
    public static function inv_finish($id,$version) {
        self::inv_assert('inventory_approve');self::inv_transaction(function()use($id,$version){self::inv_guard_release_mutex();[$d,$rows]=self::inv_load($id,true);self::inv_version($d,$version);if($d['status']!=='prepared'||!$d['revision_id'])throw new RuntimeException('Документ не ожидает проведения.');$rid=(int)$d['revision_id'];$m=self::invoice_integration_meta();if(!self::native_can(31,'view')||!$m['status_field']||!$m['unposted_value']||!self::table_exists('app_related_items_30_31'))throw new RuntimeException('Нет доступа к проверке проведения.');$native=db_fetch_array(db_query('SELECT e.* FROM app_entity_31 e WHERE e.id='.$rid.self::native_access_sql(31)));if(!$native||(int)$native['field_'.$m['status_field']]===(int)$m['unposted_value']||(int)$native['field_'.$m['status_field']]<=0)throw new RuntimeException('Ревизия ещё не проведена.');
            $expected=[];foreach(self::inv_counted_rows($rows) as $r){$delta=self::inv_decimal($r['delta']);if($delta!=='0')$expected[(int)$r['product_id']]=[$delta[0]==='-'?5:4,ltrim($delta,'-')];}
            $mov=self::inv_rows('SELECT m.* FROM app_related_items_30_31 rel JOIN app_entity_30 m ON m.id=rel.entity_30_items_id WHERE rel.entity_31_items_id='.$rid);$w=(int)$d['warehouse_id'];foreach($mov as $r){$p=(int)$r['field_264'];$type=(int)$r['field_267'];if(!isset($expected[$p])||$expected[$p][0]!==$type||$expected[$p][1]!==self::inv_decimal($r['field_265'])||($type===4?(int)$r['field_271']:(int)$r['field_270'])!==$w)throw new RuntimeException('Проведённые движения не совпадают с инвентаризацией. Нужна проверка администратора.');unset($expected[$p]);}if($expected)throw new RuntimeException('Не все движения ревизии найдены.');self::inv_touch($d,['status'=>'completed']);self::audit('inventory_complete',0,0,['inventory_id'=>(int)$d['id'],'revision_id'=>$rid]);});return self::inv_detail($id);
    }
    private static function inv_addresses_prefetch($ids) {
        return self::inv_native_addresses_prefetch($ids);
    }
    // Only visible warehouse segments participate in address search and sorting.
    // Exact token boundaries keep a search for А22 from matching А220.
    private static function inv_location_sql_segments() {
        if(!self::inv_can()||!self::inv_installed()||!self::visible(247)||!self::inv_location_schema()['ready'])return [];
        $segments=[];$warehouses=self::inv_warehouses();ksort($warehouses,SORT_NUMERIC);
        if(!$warehouses)return [];$names=self::inv_location_warehouse_names();
        $cell='[А-ЯЁA-Z]{1,3}[0-9]{1,6}';
        foreach($warehouses as $warehouse=>$name){
            $name=self::inv_location_label($name);
            if($name===''||preg_match('/[:;\r\n]/u',$name))continue;
            try{if(self::inv_location_label_id($name,$names)!==(int)$warehouse)continue;}catch(Throwable $e){continue;}
            $pattern='(^|[;\r\n])[[:space:]]*'.preg_quote($name,'~').'[[:space:]]*:[[:space:]]*'.$cell.
                '(?:[[:space:]]*,[[:space:]]*'.$cell.')*(?=[[:space:]]*(?:[;\r\n]|$))';
            $segments[]='REGEXP_SUBSTR(COALESCE(e.field_247,\'\'),'.self::inv_q($pattern).')';
        }
        return $segments;
    }
    // One read-only source for the sidebar, full catalog card and native CRM card.
    // Current locations are published by inv_approve(), never by saving a draft.
    public static function inv_product_location_payload($product_id) {
        $p=self::id($product_id);
        $result=['product_id'=>$p,'locations_available'=>false,'locations'=>[],'locations_warning'=>''];
        if(!self::inv_can()||!self::inv_installed()||!self::visible(247)||!self::inv_location_schema()['ready'])return $result;
        $visible=db_fetch_array(db_query('SELECT e.id,e.field_247 FROM app_entity_27 e WHERE e.id='.$p.self::access_sql()));
        if(!$visible)return $result;
        $result['locations_available']=true;
        try{$map=self::inv_location_readable_map($visible['field_247'],self::inv_location_warehouse_names());}
        catch(Throwable $e){$result['locations_warning']='Проверьте родное поле 247: '.$e->getMessage();return $result;}
        $allowed=self::inv_warehouses();
        foreach($map as $warehouse=>$address)if(isset($allowed[$warehouse]))$result['locations'][]=['warehouse'=>$allowed[$warehouse],'address'=>$address];
        return $result;
    }
    public static function inv_product_addresses($product_id) {
        if(!self::inv_can()||!self::inv_installed())return [];
        return self::inv_product_location_payload($product_id)['locations'];
    }
}
