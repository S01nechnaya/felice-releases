<?php
/** FELICE HUB 1.0 — only existing CRM stock records, no writes. */
if (!function_exists('felice_hub1_history_signature')) {
    function felice_hub1_history_signature(int $uid,int $job,string $scopeHash,int $cursor,string $secret):string {
        return hash_hmac('sha256',implode('|',[$uid,$job,$scopeHash,$cursor]),$secret);
    }
}
if (!function_exists('felice_hub1_history_scope')) {
    function felice_hub1_history_scope(array $case,int $uid,int $job,int $cursor,string $signature,string $secret):array {
        if($uid<=0||$job<=0||$cursor<=0||$cursor>PHP_INT_MAX||$secret==='')throw new DomainException('Неверные параметры страницы.');
        $history=$case['action']['proposal']['strategy_review']['hub1_inventory_history']??null;
        if(!is_array($history)||($history['schema']??'')!=='felice.hub1.stock_history_ui.v1'||
            ($history['source']??'')!=='app_entity_30'||empty($history['read_only'])||!empty($history['can_execute'])){
            throw new DomainException('Сохранённая история склада для этого вопроса недоступна.');
        }
        $scopeHash=$history['scope_hash']??null;
        if(!is_string($scopeHash)||!preg_match('/^[a-f0-9]{64}$/D',$scopeHash))throw new DomainException('Привязка истории не найдена.');
        $periods=$history['periods']??null;
        if(!is_array($periods)||count($periods)!==1||!is_array($periods[0]))throw new DomainException('Для продолжения выберите один период.');
        $period=$periods[0];
        foreach(['from','to'] as $name){
            if(!is_string($period[$name]??null)||!preg_match('/^\d{4}-\d{2}-\d{2}$/D',$period[$name]))throw new DomainException('Дата периода некорректна.');
            $x=DateTimeImmutable::createFromFormat('!Y-m-d',$period[$name]);
            if(!$x||$x->format('Y-m-d')!==$period[$name])throw new DomainException('Неверная дата периода.');
        }
        if($period['from']<'2026-09-01'||$period['from']>$period['to']||
            (new DateTimeImmutable($period['from']))->diff(new DateTimeImmutable($period['to']))->days>365){
            throw new DomainException('Выбранный период недопустим.');
        }
        $warehouses=$history['warehouse_filter']??null;
        if(!is_array($warehouses)||!$warehouses||count($warehouses)>10)throw new DomainException('Склад не выбран.');
        $ids=[];foreach($warehouses as $w){
            if(!is_string($w)&&!is_int($w))throw new DomainException('Склад указан неверно.');
            $w=trim((string)$w);
            if($w===''||strlen($w)>80)throw new DomainException('Склад указан неверно.');
            $ids[]=$w;
        }
        $products=$history['product_filter']??[];
        if(!is_array($products)||count($products)>100)throw new DomainException('Неверная выборка товаров.');
        $clean=[];foreach($products as $p){
            $p=(string)$p;
            if(!preg_match('/^[1-9][0-9]{0,15}$/D',$p))throw new DomainException('Товар должен иметь ID CRM.');
            $clean[]=$p;
        }
        $expected=felice_hub1_history_signature($uid,$job,$scopeHash,$cursor,$secret);
        if(!preg_match('/^[a-f0-9]{64}$/D',$signature)||!hash_equals($expected,$signature))throw new DomainException('Подпись страницы истории недействительна.');
        return ['period'=>$period,'warehouses'=>array_values(array_unique($ids)),
            'products'=>array_values(array_unique($clean)),'scope_hash'=>$scopeHash];
    }
}
if(!function_exists('felice_hub1_stock_source')){
    /** $query must return an array of associative source rows for read-only SELECT. */
    function felice_hub1_stock_source(array $scope,int $cursor,callable $query,int $limit=50):array {
        if($cursor<=0||$limit<1||$limit>100)throw new DomainException('Неверная страница.');
        $selected=$scope['warehouses'];$period=$scope['period'];$products=$scope['products'];
        // Bounded small dictionaries, never speculative IDs or secondary ledgers.
        $whRows=$query('SELECT id,field_256 FROM app_entity_29 ORDER BY id LIMIT 200');
        if(count($whRows)>=200)throw new RuntimeException('Не удалось получить список складов CRM.');
        $want=array_map(static function($x){$value=trim((string)$x);$k=function_exists('mb_strtolower')?mb_strtolower($value,'UTF-8'):strtolower($value);return ['yug'=>'юг','raduga'=>'радуга','ЮГ'=>'юг','Юг'=>'юг','Радуга'=>'радуга'][$k]??$k;},$selected);
        $found=[];$names=[];
        foreach($whRows as $r){
            $id=(int)($r['id']??0);$name=trim((string)($r['field_256']??''));
            if($id<=0||$name==='')continue;
            $names[$id]=$name;
            $norm=function_exists('mb_strtolower')?mb_strtolower($name,'UTF-8'):strtolower($name);
            $norm=['ЮГ'=>'юг','Юг'=>'юг','Радуга'=>'радуга'][$norm]??$norm;
            if(in_array($norm,$want,true)||in_array((string)$id,$want,true))$found[]=$id;
        }
        if(count(array_unique($found))!==count($found))$found=array_values(array_unique($found));
        if(!$found||count($found)>50)throw new DomainException('Указанные склады не найдены в сущности 29.');
        $conf=$query("SELECT configuration_value FROM app_configuration WHERE configuration_name='CFG_APP_TIMEZONE' LIMIT 2");
        $zoneName=(string)($conf[0]['configuration_value']??'Asia/Yekaterinburg');
        try{$tz=new DateTimeZone($zoneName);}catch(Throwable $e){$tz=new DateTimeZone('Asia/Yekaterinburg');}
        $start=(new DateTimeImmutable($period['from'].' 00:00:00',$tz))->getTimestamp();
        $end=(new DateTimeImmutable($period['to'].' 00:00:00',$tz))->modify('+1 day')->getTimestamp();
        $w=implode(',',array_map('intval',$found));
        $filter=$products?' AND m.field_264 IN ('.implode(',',array_map('intval',$products)).')':'';
        $max=$limit+1;
        $sql='SELECT m.id,m.field_264,m.field_265,m.field_267,m.field_270,m.field_271,m.field_277,m.field_906,m.field_711,'.
             'p.field_235,p.field_236,p.field_246,p.field_399,u.name AS unit_name '.
             'FROM app_entity_30 m LEFT JOIN app_entity_27 p ON p.id=m.field_264 '.
             'LEFT JOIN app_global_lists_choices u ON u.id=p.field_246 '.
             'WHERE m.field_277>='.$start.' AND m.field_277<'.$end.
             ' AND (m.field_270 IN ('.$w.') OR m.field_271 IN ('.$w.'))'.
             $filter.' AND m.id>'.$cursor.' ORDER BY m.id LIMIT '.$max;
        $raw=$query($sql);
        if(!is_array($raw))throw new RuntimeException('Не удалось прочитать движения склада.');
        $more=count($raw)>$limit;
        $raw=array_slice($raw,0,$limit);
        $result=[];$last=$cursor;
        $types=['4'=>'Поступление','5'=>'Списание','6'=>'Перемещение','7'=>'Ревизия','145'=>'Резервирование'];
        $operations=['150'=>'Продажа','153'=>'Поступление от поставщика','156'=>'Расформирование','397'=>'Возврат клиента'];
        foreach($raw as $r){
            $id=(int)($r['id']??0);
            if($id<=$last)throw new RuntimeException('Нарушена последовательность ID движений.');
            $last=$id;
            $stamp=(int)($r['field_277']??0);
            $from=(int)($r['field_270']??0);$to=(int)($r['field_271']??0);
            $typ=(string)($r['field_267']??'');$op=(string)($r['field_906']??'');
            $name=trim((string)($r['field_235']??$r['field_264']??''));
            $article=trim((string)($r['field_711']??'')) ?: trim((string)($r['field_236']??''));
            $qty=trim((string)($r['field_265']??''));
            $unit=trim((string)($r['unit_name']??'')) ?: trim((string)($r['field_399']??''));
            $result[]=['movement_id'=>$id,'date'=>(new DateTimeImmutable('@'.$stamp))->setTimezone($tz)->format('d.m.Y'),
                'product'=>$name,'article'=>$article,'operation'=>$operations[$op]??$op,
                'kind'=>$types[$typ]??$typ,'from'=>$names[$from]??($from?(string)$from:''),
                'to'=>$names[$to]??($to?(string)$to:''),'quantity'=>$qty,'unit'=>$unit,'invoices'=>[],'orders'=>[]];
        }
        if($result){
            $mid=implode(',',array_map(static fn($r)=>(int)$r['movement_id'],$result));
            foreach([['app_related_items_30_31','entity_31_items_id','invoices'],
                     ['app_related_items_30_36','entity_36_items_id','orders']] as [$table,$column,$key]){
                try{
                    $links=$query('SELECT entity_30_items_id,'.$column.' FROM '.$table.
                        ' WHERE entity_30_items_id IN ('.$mid.') ORDER BY entity_30_items_id LIMIT 501');
                    if(count($links)>=501)continue;
                    $index=[];foreach($links as $r){$rid=(int)($r['entity_30_items_id']??0);$value=(int)($r[$column]??0);
                        if($rid>0&&$value>0)$index[$rid][(string)$value]=(string)$value;}
                    foreach($result as &$item){$item[$key]=array_slice(array_values($index[$item['movement_id']]??[]),0,5);}unset($item);
                }catch(Throwable $e){ /* Broken optional relation must not hide the source movement. */ }
            }
        }
        return ['schema'=>'felice.hub1.stock_history_page.v1','source'=>'app_entity_30','rows'=>$result,
            'has_more'=>$more,'next_after_id'=>$more?$last:null,'read_only'=>true];
    }
}