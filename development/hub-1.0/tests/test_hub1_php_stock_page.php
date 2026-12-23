<?php
/** Isolated no-CRM, no-network security tests for stock movement continuation. */
require_once __DIR__.'/../overlay/felice_hub/modules/agent/actions/hub1_stock_page_lib.php';
function must($v,string $why):void {if(!$v)throw new RuntimeException($why);}
$uid=77;$job=987;$csrf='0123456789abcdef0123456789abcdef0123456789abcdef';$secret=str_repeat('b',64);$hash=str_repeat('a',64);
$case=['action'=>['proposal'=>['strategy_review'=>['hub1_inventory_history'=>[
    'schema'=>'felice.hub1.stock_history_ui.v1','source'=>'app_entity_30','read_only'=>true,
    'can_execute'=>false,'scope_hash'=>$hash,'warehouse_filter'=>['yug','raduga'],
    'product_filter'=>['27'],'periods'=>[['from'=>'2026-09-01','to'=>'2026-09-30']]
]]]]];
$good=felice_hub1_history_signature($uid,$job,$hash,100,$secret);
$scope=felice_hub1_history_scope($case,$uid,$job,100,$good,$secret);
must($scope['period']['from']==='2026-09-01','period preserved');
must($scope['warehouses']===['yug','raduga'],'warehouses preserved');
must($scope['products']===['27'],'product IDs preserved');
foreach([
    [77,987,101,$good,$secret],[77,988,100,$good,$secret],[77,987,100,$good,$csrf],
] as $t){
    $blocked=false;
    try{felice_hub1_history_scope($case,...$t);}catch(DomainException $e){$blocked=true;}
    must($blocked,'invalid cursor, owner or csrf must fail');
}
$bad=$case;$bad['action']['proposal']['strategy_review']['hub1_inventory_history']['product_filter']=['abc'];
try{felice_hub1_history_scope($bad,$uid,$job,100,$good,$csrf);throw new RuntimeException('non-numeric product filter accepted');}
catch(DomainException $e){}
$bad=$case;$bad['action']['proposal']['strategy_review']['hub1_inventory_history']['periods']=[['from'=>'2025-01-01','to'=>'2025-01-31']];
try{felice_hub1_history_scope($bad,$uid,$job,100,$good,$csrf);throw new RuntimeException('out-of-scope period accepted');}
catch(DomainException $e){}
$long=$case;
$long['action']['proposal']['strategy_review']['hub1_inventory_history']['periods']=[['from'=>'2026-09-01','to'=>'2026-12-10']];
$longScope=felice_hub1_history_scope($long,$uid,$job,100,$good,$secret);
must($longScope['period']['to']==='2026-12-10','inventory history accepts period longer than 93 days');
$long['action']['proposal']['strategy_review']['hub1_inventory_history']['periods']=[['from'=>'2026-09-01','to'=>'2027-09-02']];
$blocked=false;
try{felice_hub1_history_scope($long,$uid,$job,100,$good,$secret);}catch(DomainException $e){$blocked=true;}
must($blocked,'period longer than 366 days must still be rejected');
$queries=[];
$query=static function(string $sql)use(&$queries):array {
    $queries[]=$sql;
    if(str_contains($sql,'FROM app_entity_29'))return [['id'=>15,'field_256'=>'ЮГ'],['id'=>18,'field_256'=>'Радуга'],['id'=>20,'field_256'=>'Третий склад']];
    if(str_contains($sql,'FROM app_configuration'))return [['configuration_value'=>'Asia/Yekaterinburg']];
    if(str_contains($sql,'FROM app_entity_30 m')){
        $ids=range(101,151);$rows=[];
        foreach($ids as $i)$rows[]=['id'=>$i,'field_264'=>'27','field_265'=>'3','field_267'=>'5',
            'field_270'=>'15','field_271'=>null,'field_277'=>1788195600,
            'field_906'=>'150','field_711'=>'<script>evil()</script>','field_235'=>'Петля мебельная',
            'field_236'=>'A27','field_246'=>'1','field_399'=>'шт','unit_name'=>'шт'];
        return $rows;
    }
    if(str_contains($sql,'FROM app_related_items_30_31'))return [['entity_30_items_id'=>101,'entity_31_items_id'=>771]];
    if(str_contains($sql,'FROM app_related_items_30_36'))return [['entity_30_items_id'=>101,'entity_36_items_id'=>702]];
    throw new RuntimeException('Unexpected SQL: '.$sql);
};
$result=felice_hub1_stock_source($scope,100,$query,50);
must(count($result['rows'])===50,'server page must contain 50 rows');
must($result['has_more']===true&&$result['next_after_id']===150,'cursor advances only returned rows');
must($result['rows'][0]['from']==='ЮГ','warehouse from actual entity 29');
must($result['rows'][0]['article']==='<script>evil()</script>','raw text stays data');
must($result['rows'][0]['invoices']===['771']&&$result['rows'][0]['orders']===['702'],'native document links');
$statement=implode(' ', $queries);
must(str_contains($statement,'m.id>100'),'strict SQL keyset pagination');
must(str_contains($statement,'m.field_264 IN (27)'),'original product filter applied');
must(str_contains($statement,'m.field_270 IN (15,18)')&&str_contains($statement,'m.field_271 IN (15,18)'),'warehouse filters from CRM IDs');
must(!preg_match('/\b(UPDATE|DELETE|INSERT|REPLACE|DROP|ALTER|TRUNCATE)\b/i',$statement),'all operations must be SELECT');
echo "History server-page tests: OK (case owner, HMAC cursor, warehouses, product, links, 50 rows, SELECT-only)\n";