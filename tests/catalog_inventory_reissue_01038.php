<?php
// Synthetic CRM tests. No production database or server involved.
error_reporting(E_ALL);
require_once __DIR__.'/../development/catalog-0.10.36-source/felice_catalog/includes/inventory.php';

class ResultSet { public array $rows; public function __construct(array $rows){$this->rows=$rows;} }
$GLOBALS['db']=[];
function db_query($sql){
    $db=&$GLOBALS['db'];
    $res=[];
    if(preg_match('/FROM app_felice_inventory_used WHERE inventory_id=(\d+)/',$sql,$m)){
        if(!empty($db['used'][(int)$m[1]]))$res=[['product_id'=>99]];
    }elseif(preg_match('/FROM app_entity_31 e WHERE e.id=(\d+)/',$sql,$m)){
        $v=$db['invoices'][(int)$m[1]]??null;if($v)$res=[$v];
    }elseif(preg_match('/FROM app_entity_32 WHERE parent_item_id=(\d+)/',$sql,$m)){
        foreach($db['lines'] as $line)if((int)$line['parent_item_id']===(int)$m[1]){$res=[['id'=>$line['id']]];break;}
    }elseif(preg_match('/FROM app_related_items_30_31 WHERE entity_31_items_id=(\d+)/',$sql,$m)){
        if(!empty($db['links'][(int)$m[1]]))$res=[['entity_30_items_id'=>1]];
    }elseif(preg_match('/FROM app_entity_32 WHERE id IN \(([^)]+)\)/',$sql,$m)){
        foreach(explode(',',$m[1]) as $id)if(isset($db['lines'][(int)$id])){$res=[['id'=>(int)$id]];break;}
    }elseif(preg_match('/FROM app_felice_catalog_inventory WHERE revision_id=(\d+) AND id<>(\d+)/',$sql,$m)){
        if(!empty($db['other_revisions'][(int)$m[1]]))$res=[['id'=>$db['other_revisions'][(int)$m[1]]]];
    }elseif(preg_match('/FROM app_entity_27 e WHERE e.id=(\d+)/',$sql,$m)){
        $v=$db['products'][(int)$m[1]]??null;if($v)$res=[$v];
    }elseif(preg_match('/FROM app_entity_32 WHERE id=(\d+)/',$sql,$m)){
        $v=$db['lines'][(int)$m[1]]??null;if($v)$res=[$v];
    }else{throw new RuntimeException("UNEXPECTED QUERY ".$sql);}
    return new ResultSet($res);
}
function db_fetch_array($result){ return array_shift($result->rows)?:false; }
function db_perform($table,$data,$mode=null,$where=null){
    if($table!=='app_felice_catalog_inventory_rows')throw new RuntimeException('Unexpected write to '.$table);
    preg_match('/inventory_id=(\d+) AND product_id=(\d+)/',$where,$m);
    $pid=(int)($m[2]??0);
    $GLOBALS['db']['rows'][$pid]=array_merge($GLOBALS['db']['rows'][$pid],$data);
    $GLOBALS['db']['writes'][]=['table'=>$table,'product'=>$pid,'data'=>$data];
}
class InventoryReissueTest {
    use felice_catalog_inventory { inv_reissue_specs as private; }
    public const INV_MUTEX='app_felice_inventory_mutex';
    public const INV_USED='app_felice_inventory_used';
    public const TABLE_AUDIT='app_felice_audit';
    public static array $locks=[];
    public static bool $failSecond=false;
    public static function specs($rows){return self::inv_reissue_specs($rows);}
    private static function inv_assert($permission='inventory_view'){}
    private static function inv_guard_assert(){}
    private static function id($n,$optional=false){$n=(int)$n;if($n<=0&&!$optional)throw new RuntimeException('invalid ID');return $n;}
    private static function inv_load($id,$lock=false){
        $d=$GLOBALS['db']['doc'];
        if($id!==$d['id'])throw new RuntimeException('document missing');
        return [$d,array_values($GLOBALS['db']['rows'])];
    }
    private static function inv_version($d,$v){if((int)$d['version']!==$v)throw new RuntimeException('stale version');}
    private static function inv_lock($key,$callback){self::$locks[]=$key;return $callback();}
    private static function inv_transaction($callback){
        $copy=unserialize(serialize($GLOBALS['db']));
        try{return $callback();}
        catch(Throwable $e){$GLOBALS['db']=$copy;throw $e;}
    }
    private static function inv_guard_mutex(){}
    private static function inv_assert_partial_revision_process($r){}
    private static function inv_require_innodb($tables){}
    private static function table_exists($table){return false;}
    private static function invoice_integration_meta(){return [
        'status_field'=>312,'unposted_value'=>2,'type_field'=>303,
        'revision_value'=>55,'from_field'=>305,'to_field'=>306
    ];}
    private static function native_can($id,$action){return true;}
    private static function native_access_sql($id){return '';}
    private static function inv_native_revision($revision,$warehouse,$lock=false){
        $db=$GLOBALS['db'];$target=$db['invoices'][$revision]??null;
        if(!$target||$target['field_312']!==2||$target['field_303']!==55||
           $target['field_305']!==$warehouse||$target['field_306']!==$warehouse)
            throw new RuntimeException('Target invoice invalid');
        foreach($db['lines'] as $line)if($line['parent_item_id']===$revision)throw new RuntimeException('Target invoice nonempty');
        return self::invoice_integration_meta();
    }
    private static function inv_guard_patch_revision(){return true;}
    private static function inv_ledger($ids,$wh){
        return array_intersect_key($GLOBALS['db']['ledger'],array_fill_keys($ids,true));
    }
    private static function access_sql(){return '';}
    private static function field_exists($entity,$field){return $entity===32&&$field===339;}
    private static function inv_user(){return 1;}
    private static function invoice_insert_line($data){
        $db=&$GLOBALS['db'];$db['attempts']++;
        if(self::$failSecond&&$db['attempts']===2)throw new RuntimeException('simulated insert failure');
        $id=++$db['last_id'];
        $db['lines'][$id]=array_merge(['id'=>$id],$data);
        $db['writes'][]=['table'=>'app_entity_32','product'=>$data['field_331']];
        return $id;
    }
    private static function inv_touch($d,$extra=[]){
        $GLOBALS['db']['doc']=array_merge($d,$extra,['version'=>$d['version']+1,'updated_at'=>1800000000]);
    }
    private static function audit($action,$pid,$fid,$data){$GLOBALS['db']['events'][]=[$action,$data];}
    public static function inv_detail($id,$for_print=false){
        return ['document'=>$GLOBALS['db']['doc'],'rows'=>array_values($GLOBALS['db']['rows'])];
    }
}
function row($pid,$fact,$book,$cost,$line){
    return ['inventory_id'=>20,'product_id'=>$pid,'position'=>$pid,'fact_qty'=>$fact,
        'book_qty'=>$book,'delta'=>$fact===null?null:(string)((int)$fact-(int)$book),
        'revision_line_id'=>$line,'unit_cost'=>$cost,'ledger_sig'=>'sig'.$pid,
        'address'=>'А1','weight_g'=>'4.8','counted_at'=>$fact===null?0:1700000000];
}
function setupDB(){
    $rows=[11=>row(11,'12','10','32.50000000',101),12=>row(12,'8','10','25.00000000',102),
           13=>row(13,'10','10',null,null),14=>row(14,null,'2',null,null)];
    $GLOBALS['db']=[
        'doc'=>['id'=>20,'status'=>'prepared','revision_id'=>2710,'warehouse_id'=>306,'version'=>5,
             'approved_by'=>9,'approved_at'=>1700000000,'created_at'=>1690000000],
        'rows'=>$rows,'invoices'=>[
            2710=>['id'=>2710,'field_312'=>2,'field_303'=>55,'field_305'=>306,'field_306'=>306],
            2801=>['id'=>2801,'field_312'=>2,'field_303'=>55,'field_305'=>306,'field_306'=>306]],
        'products'=>[
            11=>['id'=>11],12=>['id'=>12]],
        'ledger'=>array_combine([11,12,13,14],array_map(fn($id)=>['qty'=>(string)[11=>10,12=>10,13=>10,14=>2][$id],'sig'=>'sig'.$id],[11,12,13,14])),
        'lines'=>[],'links'=>[],'used'=>[],'other_revisions'=>[],
        'writes'=>[],'events'=>[],'attempts'=>0,'last_id'=>9000
    ];
    InventoryReissueTest::$locks=[];InventoryReissueTest::$failSecond=false;
}
function test($ok,$label){if(!$ok)throw new RuntimeException('FAILED: '.$label);echo "PASS $label\n";}
function denied($messagePart,$action){
    $before=unserialize(serialize($GLOBALS['db']));
    $err=null;
    try{$action();}catch(Throwable $e){$err=$e;}
    test($err instanceof Throwable&&str_contains($err->getMessage(),$messagePart),'block: '.$messagePart);
    test($GLOBALS['db']===$before,'no DB writes on rejected request: '.$messagePart);
}
setupDB();
$specs=InventoryReissueTest::specs(array_values($GLOBALS['db']['rows']));
test(count($specs)===2&&$specs[0]['movement_type']===4&&$specs[1]['movement_type']===5,'surplus & shortage directions preserved');
test($specs[0]['unit_cost']==='32.50000000'&&$specs[1]['unit_cost']==='25.00000000','approved cost retained');
$result=InventoryReissueTest::inv_reissue(20,5,2710);
test($result['restored_lines']===2,'recreated exactly two native lines');
test(count($GLOBALS['db']['lines'])===2,'no duplicates or zero/uncounted invoice lines');
test($GLOBALS['db']['doc']['revision_id']===2710&&$GLOBALS['db']['doc']['status']==='prepared','same invoice remains prepared');
test($GLOBALS['db']['doc']['approved_by']===9&&$GLOBALS['db']['doc']['approved_at']===1700000000,'approval metadata retained');
test($GLOBALS['db']['rows'][14]['fact_qty']===null,'uncounted row stays NULL');
test($GLOBALS['db']['rows'][11]['address']==='А1'&&$GLOBALS['db']['rows'][11]['weight_g']==='4.8','address & weight unchanged');
test($GLOBALS['db']['rows'][11]['revision_line_id']>9000&&$GLOBALS['db']['rows'][12]['revision_line_id']>9000,'relinked to new native line IDs');
test(!array_diff(array_unique(array_column($GLOBALS['db']['writes'],'table')),['app_entity_32','app_felice_catalog_inventory_rows']),'no product/native address/stock mutation');
test(InventoryReissueTest::$locks===['inventory_wh_306','invoice_2710'],'locks warehouse then invoice');
denied('stale version',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
$result=InventoryReissueTest::inv_reissue(20,5,2801);
test($GLOBALS['db']['doc']['revision_id']===2801,'new invoice linked without changing old native document');
test(InventoryReissueTest::$locks===['inventory_wh_306','invoice_2710','invoice_2801'],'multiple invoice locks sorted');
setupDB();
$GLOBALS['db']['links'][2710]=[998];
denied('связанные складские движения',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
$GLOBALS['db']['used'][20]=[11];
denied('зарегистрированы складские движения',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
$GLOBALS['db']['invoices'][2710]['field_312']=3;
denied('уже проведена',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
$GLOBALS['db']['lines'][101]=['id'=>101,'parent_item_id'=>2710];
denied('ещё есть строки',fn()=>InventoryReissueTest::inv_reissue(20,5,2801));
setupDB();
$GLOBALS['db']['lines'][101]=['id'=>101,'parent_item_id'=>9999];
denied('первоначальные строки',fn()=>InventoryReissueTest::inv_reissue(20,5,2801));
setupDB();
$GLOBALS['db']['other_revisions'][2801]=55;
denied('привязана к другой ведомости',fn()=>InventoryReissueTest::inv_reissue(20,5,2801));
setupDB();
$GLOBALS['db']['lines'][300]=['id'=>300,'parent_item_id'=>2801];
denied('Target invoice nonempty',fn()=>InventoryReissueTest::inv_reissue(20,5,2801));
setupDB();
$GLOBALS['db']['ledger'][11]['sig']='moved';
denied('изменились складские движения',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
$GLOBALS['db']['rows'][11]['unit_cost']=null;
denied('зафиксированная учётная цена',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
setupDB();
InventoryReissueTest::$failSecond=true;
denied('simulated insert failure',fn()=>InventoryReissueTest::inv_reissue(20,5,2710));
echo "PASS ALL revision reissue regression tests\n";
