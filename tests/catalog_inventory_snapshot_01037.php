<?php
// Self-contained regression checks for Catalog 0.10.37 (no live CRM required).
error_reporting(E_ALL);
require_once __DIR__.'/../development/catalog-0.10.36-source/felice_catalog/includes/inventory.php';
$GLOBALS['fixture_inserts']=[];
function db_perform($table,$data,$mode=null,$where=null){$GLOBALS['fixture_inserts'][]=['table'=>$table,'data'=>$data];}
class SnapshotHarness {
    use felice_catalog_inventory {
        inv_check_ready as public checkReady;
        inv_defer_new_group_products as public defer;
        inv_late_group_count as public preview;
    }
    public static $products=[];
    public static $ledger=[];
    private static function inv_product_rows($id) {return self::$products;}
    private static function inv_selected_product_rows($ids) {return array_values(array_filter(self::$products,fn($p)=>in_array((int)$p['id'],$ids,true)));}
    private static function inv_ledger($ids,$warehouse) {return array_intersect_key(self::$ledger,array_fill_keys($ids,true));}
    private static function inv_native_address_for_warehouse($ids,$w) {return array_fill_keys($ids,'Б30');}
    private static function config() {return ['article_field'=>100,'name_field'=>101,'unit_field'=>102];}
    private static function render_field($field,$p){return (string)($p['field_'.$field]??'');}
    private static function audit($action,$pid,$fid,$data){}
}
function check($condition,$name){if(!$condition)throw new RuntimeException("FAIL: $name");echo "PASS $name\n";}
function product($id) {return ['id'=>$id,'field_100'=>'00'.$id,'field_101'=>'Товар '.$id,'field_102'=>'шт'];}
function row($id,$qty='5',$book='5') {
    return ['inventory_id'=>7,'product_id'=>$id,'position'=>1,'fact_qty'=>$qty,'delta'=>$qty===null?null:'0','book_qty'=>$book,'ledger_sig'=>'sig'.$id,'revision_line_id'=>null,'unit_cost'=>null,'address'=>'А1'];
}
$doc=['id'=>7,'group_id'=>10007,'warehouse_id'=>306,'status'=>'draft'];
SnapshotHarness::$products=[product(10),product(11)];
SnapshotHarness::$ledger=[10=>['qty'=>'5','sig'=>'sig10'],11=>['qty'=>'0','sig'=>'sig11']];
$old=[row(10)];
$add=SnapshotHarness::checkReady($doc,$old);
check(count($add)===1&&(int)$add[0]['id']===11,'late product does not block original');
check(SnapshotHarness::preview($doc,$old)===1,'preview reports one new subgroup product');
check(SnapshotHarness::defer($doc,$old,$add)===1,'one new item deferred');
$insert=$GLOBALS['fixture_inserts'][0]['data'];
check($insert['product_id']===11&&$insert['fact_qty']===null,'late item has null fact, never zero');
check($insert['book_qty']==='0'&&$insert['ledger_sig']==='sig11','new row has fresh stock signature');
check($insert['old_address']==='Б30'&&$insert['address']==='Б30','new row records current address without writing native product');
check($insert['counted_at']===0&&$insert['position']===2,'new row is uncounted after original rows');
check(count($GLOBALS['fixture_inserts'])===1,'no original item overwritten');
$exc=null;
try{SnapshotHarness::$products=[product(11)];SnapshotHarness::checkReady($doc,$old);}catch(Throwable $e){$exc=$e;}
check($exc instanceof RuntimeException&&strpos($exc->getMessage(),'Товар #10')!==false,'removed/reclassified original still blocks');
SnapshotHarness::$products=[product(10),product(11)];
SnapshotHarness::$ledger[10]=['qty'=>'4','sig'=>'changed'];
$exc=null;try{SnapshotHarness::checkReady($doc,$old);}catch(Throwable $e){$exc=$e;}
check($exc instanceof RuntimeException&&strpos($exc->getMessage(),'движения')!==false,'movement after snapshot still blocks');
SnapshotHarness::$ledger[10]=['qty'=>'5','sig'=>'sig10'];
$selectionDoc=$doc;$selectionDoc['group_id']=0;
check(SnapshotHarness::checkReady($selectionDoc,$old)===[],'explicit-products document never adds subgroup neighbours');
$exc=null;try{SnapshotHarness::checkReady($doc,[row(10,null)]);}catch(Throwable $e){$exc=$e;}
check($exc instanceof RuntimeException&&strpos($exc->getMessage(),'Нет пересчитанных')!==false,'all uncounted cannot be confirmed');
SnapshotHarness::$products=[product(10)];
check(SnapshotHarness::checkReady($doc,$old)===[],'unchanged original group succeeds with no extras');
check(SnapshotHarness::preview(['status'=>'completed','group_id'=>10007],$old)===0,'completed documents do not scan group again');
echo "12 snapshot checks passed\n";
