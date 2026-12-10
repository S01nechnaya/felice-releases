<?php
// This is an isolated rendered-HTML test: no CRM, session, API, or production data.
$root=getenv('HUB1_CANDIDATE_DIR');
if(!is_string($root)||$root==='')throw new RuntimeException('Candidate required');
$file=$root.'/felice_hub/modules/agent/views/hub1_stock_history.php';
function felice080_e($x):string{return htmlspecialchars((string)$x,ENT_QUOTES|ENT_SUBSTITUTE,'UTF-8');}
function must($condition,$reason):void{if(!$condition)throw new RuntimeException($reason);}
$rows=[];
for($i=1;$i<=47;$i++){
    $rows[]=['movement_id'=>$i,'date'=>'10.12.2026','product'=>$i===1?'<script>alert(1)</script>':'Петля',
        'article'=>'SKU-27','operation'=>'Продажа','kind'=>'Списание','from'=>'ЮГ','to'=>'',
        'quantity'=>'2','unit'=>'шт','invoices'=>['42'],'orders'=>['80']];
}
$canAsk=true;$jobId=987;$csrf='0123456789abcdef0123456789abcdef0123456789abcdef';$app_user=['id'=>77];
$_SESSION=['felice_hub1_stock_paging_key'=>str_repeat('b',64)];
function url_for($name){return '/agent/index?route='.rawurlencode($name);}
$sr=['hub1_inventory_history'=>['schema'=>'felice.hub1.stock_history_ui.v1',
    'source'=>'app_entity_30','read_only'=>true,'can_execute'=>false,'rows'=>$rows,
    'has_more_in_source'=>true,'pages'=>[['has_more'=>true,'next_after_id'=>47]],
    'scope_hash'=>str_repeat('a',64),'periods'=>[['from'=>'2026-09-01','to'=>'2026-09-30']],
    'warehouse_filter'=>['yug'],'product_filter'=>['27']]];
ob_start();require $file;$output=ob_get_clean();
must(substr_count($output,'data-hub1-row="1"')===47,'All 47 original rows must exist');
must(substr_count($output,' hidden>')===27,'Only first 20 rows visible initially');
must(str_contains($output,'data-hub1-total="3"'),'3 local pages expected');
must(str_contains($output,'data-hub1-page="0"'),'first page default');
must(str_contains($output,'Предыдущая')&&str_contains($output,'Следующая'),'navigation controls expected');
must(str_contains($output,'&lt;script&gt;alert(1)&lt;/script&gt;'),'business text must be escaped');
must(!str_contains($output,'<script>alert(1)</script>'),'no source HTML execution');
must(!str_contains($output,'<form')&&!str_contains($output,'type="submit"'),'viewer must be read only');
must(str_contains($output,'после ID 47'),'the server continuation pointer must be shown');
must(str_contains($output,'data-hub1-load="1"'),'signed server continuation control must render for authorized case');
$hmac=hash_hmac('sha256','77|987|'.str_repeat('a',64).'|47',$_SESSION['felice_hub1_stock_paging_key']);
must(str_contains($output,$hmac),'server continuation must have cursor signature');
must(str_contains($output,'data-hub1-job="987"'),'continuation must be case-bound');
$sr=['hub1_inventory_history'=>['schema'=>'unknown','rows'=>$rows]];
ob_start();require $file;$none=ob_get_clean();
must($none==='','unrecognized history schema must not render');
echo "History PHP rendering: OK (47 movement rows, 3 display pages, read-only, XSS escaped)\n";