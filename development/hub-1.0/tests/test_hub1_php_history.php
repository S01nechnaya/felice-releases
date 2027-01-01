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
// A full analytical read may still have more rows than the compact UI.
$sr['hub1_inventory_history']['limited_on_screen']=true;
$sr['hub1_inventory_history']['has_more_in_source']=false;
$sr['hub1_inventory_history']['pages']=[['has_more'=>false,'next_after_id'=>null,'complete_read'=>true]];
$sr['hub1_inventory_history']['display_next_after_id']=47;
ob_start();require $file;$hiddenOutput=ob_get_clean();
must(str_contains($hiddenOutput,'data-hub1-cursor="47"'),'display cursor must start immediately after visible rows');
must(str_contains($hiddenOutput,$hmac),'display cursor must be signed');
must(str_contains($hiddenOutput,'data-hub1-load="1"'),'hidden saved rows must be reachable');
must(!str_contains($hiddenOutput,'В CRM есть следующая порция'),'do not claim incomplete analytical read');
$sr=['hub1_inventory_history'=>['schema'=>'unknown','rows'=>$rows]];
ob_start();require $file;$none=ob_get_clean();
must($none==='','unrecognized history schema must not render');
echo "History PHP rendering: OK (47 movement rows, 3 display pages, read-only, XSS escaped)\n";

// Render the real staged management/project views with only the DB boundary
// replaced. The isolated copy cannot read production credentials or connect.
class Hub1RenderDb {
    function prepare($sql){
        must(str_starts_with($sql,'SELECT id,actor_user_id,payload_json FROM hub_agent_action_log'),
            'render must only read the proposal journal');
        return new Hub1RenderStmt();
    }
    function close(){}
}
class Hub1RenderStmt {
    function bind_param(string $types,&...$args){return true;}
    function execute(){return true;}
    function get_result(){return new class {
        function fetch_assoc():?array{return null;}
        function free(){}
    };}
    function close(){}
}
function renderManagementCase(string $file,array $case):string {
    $managementCase=$case;$managementExecution=[];$jobId=987;$csrf='fixture-csrf';
    $tabUrl=static fn($tab)=>'/agent?tab='.rawurlencode($tab);
    ob_start();require $file;return ob_get_clean();
}
function managementActionLocations(string $html):array {
    $details=[];$actions=[];
    preg_match_all('/<\/?details\b[^>]*>|<(?:input|div)\b[^>]*>/u',$html,$matches);
    foreach($matches[0] as $tag){
        if(str_starts_with($tag,'</details')){must(count($details)>0,'balanced details close');array_pop($details);}
        elseif(str_starts_with($tag,'<details')){
            $legacy=preg_match('/\bclass="[^"]*\bfelice-management-legacy\b/u',$tag)===1;
            if($legacy)must(!preg_match('/\bopen(?:\s|=|>)/u',$tag),'legacy details must start collapsed');
            $details[]=$legacy;
        }elseif(str_contains($tag,'name="agent_action"')&&preg_match('/\bvalue="([^"]+)"/u',$tag,$m)){
            $actions[$m[1]][]=in_array(true,$details,true);
        }elseif(str_contains($tag,'class="felice-management-message"')){
            must(!in_array(true,$details,true),'action feedback must remain visible after card refresh');
        }
    }
    must($details===[],'balanced details output');return $actions;
}
$renderRoot=sys_get_temp_dir().'/hub1-management-render-'.bin2hex(random_bytes(6));
$renderFiles=[
    'modules/agent/views/management_case.php','modules/agent/views/hub1_project_cards.php',
    'modules/agent/views/hub1_stock_history.php','classes/hub_v100/proposal_review.php',
    'classes/hub_v100/provider_preflight.php','classes/hub_v100/provider_read.php',
    'classes/hub_v100/direct_execution.php','classes/hub_v100/direct_effect.php',
];
try{
    foreach($renderFiles as $relative){
        $target=$renderRoot.'/felice_hub/'.$relative;
        if(!is_dir(dirname($target)))must(mkdir(dirname($target),0700,true),'create isolated render directory');
        must(copy($root.'/felice_hub/'.$relative,$target),'copy real staged renderer');
    }
    mkdir($renderRoot.'/felice_hub/classes/hub_v080',0700,true);
    file_put_contents($renderRoot.'/felice_hub/classes/hub_v080/db.php',
        '<?php final class FeliceHub080Db {public static function connect(){return new Hub1RenderDb();}}');
    $proposal=['schema'=>'felice.hub.proposal_draft.v1','source'=>'avito','account_id'=>7,
        'account_external_id'=>'avito7','object_id'=>'123','before'=>['title'=>'Кухня на заказ'],
        'after'=>['title'=>'Кухни на заказ'],'evidence_refs'=>['mgmt:evidence1'],
        'expected_kpi'=>'account_contacts','can_execute'=>false,'proposal_id'=>'hp1_1234567890abcdef1234'];
    $case=['id'=>88,'revision'=>2,'status'=>'accepted','can_manage'=>true,
        'scope'=>['domain'=>'avito','source'=>'avito','account_id'=>7,'account_external_id'=>'avito7'],
        'action'=>['decision'=>['comment'=>'Ранее согласовано <script>history</script>'],
            'proposal'=>['action'=>'Сохранённое общее поручение','action_type'=>'business_change',
                'verification_mode'=>'business_metrics','strategy_review'=>[
                    'schema'=>'felice.management.priorities.v1','headline'=>'Проверенные данные',
                    'priorities'=>[['action'=>'Уточнить заголовок','reason'=>'По данным объявления','hub1_proposal'=>$proposal]]]]]];
    $managementView=$renderRoot.'/felice_hub/modules/agent/views/management_case.php';
    $rendered=renderManagementCase($managementView,$case);$locations=managementActionLocations($rendered);
    must(($locations['hub1_proposal_decision']??[])===[false],'object approval must remain the primary form');
    foreach(['management_decision','management_manual_complete','management_recheck'] as $action)
        must(($locations[$action]??[])===[true],'prior case action must remain inside collapsed history: '.$action);
    must(substr_count($rendered,'class="felice-management-legacy"')===1,'one legacy history section');
    must(str_contains($rendered,'Статус поручения: Принято'),'prior decision status retained');
    must(str_contains($rendered,'&lt;script&gt;history&lt;/script&gt;'),'prior comment retained and escaped');
    $primary=explode('<details class="felice-management-legacy">',$rendered,2)[0];
    must(!str_contains($primary,'>Принято</span>'),'prior decision must not appear to approve the object');
    must(!str_contains($primary,'Кнопки решения относятся к поручению ниже.'),'no competing primary instruction');

    $legacy=$case;unset($legacy['action']['proposal']['strategy_review']['priorities'][0]['hub1_proposal']);
    $invalid=$case;$invalid['scope']['account_external_id']='foreign';
    foreach(['legacy'=>$legacy,'invalid object'=>$invalid] as $label=>$fixture){
        $rendered=renderManagementCase($managementView,$fixture);$locations=managementActionLocations($rendered);
        must(!str_contains($rendered,'class="felice-management-legacy"'),$label.' must retain its ordinary workflow');
        must(!isset($locations['hub1_proposal_decision']),$label.' must not gain an object approval');
        foreach(['management_decision','management_manual_complete','management_recheck'] as $action)
            must(($locations[$action]??[])===[false],$label.' must keep its case action: '.$action);
    }
    $completed=$case;$completed['status']='manual_completed';
    $completed['action']['manual_execution']=['occurred_on'=>'2026-12-10','comment'=>'Выполнили вручную'];
    $rendered=renderManagementCase($managementView,$completed);$locations=managementActionLocations($rendered);
    must(($locations['management_recheck']??[])===[true],'completed case can still be checked in history');
    must(!isset($locations['management_decision'])&&!isset($locations['management_manual_complete']),
        'completed case must retain its original action restrictions');
    must(str_contains($rendered,'10 декабря 2026')&&str_contains($rendered,'Выполнили вручную'),'manual history retained');
    $readonly=$case;$readonly['can_manage']=false;
    $locations=managementActionLocations(renderManagementCase($managementView,$readonly));
    must($locations===[],'read-only case must gain no actions');
    // A replacement/removal must not be labelled as an append. Use the same
    // real card renderer in its read-only mode; the separate native MariaDB
    // test covers the normal owned Direct question and primary decision form.
    $direct=$readonly;
    $direct['scope']=['domain'=>'direct','source'=>'yandex_direct','account_id'=>7,'account_external_id'=>'direct7'];
    $d=&$direct['action']['proposal']['strategy_review']['priorities'][0]['hub1_proposal'];
    $d['source']='yandex_direct';$d['account_external_id']='direct7';
    $d['before']=['negative_keywords'=>['первая фраза','прежняя <фраза>']];
    $d['after']=['negative_keywords'=>['первая фраза','замена']];
    unset($d);
    $rendered=renderManagementCase($managementView,$direct);
    must(str_contains($rendered,'прежняя &lt;фраза&gt;')&&str_contains($rendered,'замена'),'exact original and replacement displayed and escaped');
    must(!str_contains($rendered,'Добавить минус-фразу:'),'replacement must not be described as append');
    $direct['action']['proposal']['strategy_review']['priorities'][0]['hub1_proposal']['after']=
        ['negative_keywords'=>['первая фраза','прежняя <фраза>','новая фраза']];
    $rendered=renderManagementCase($managementView,$direct);
    must(str_contains($rendered,'Минус-фраз сейчас: 2')&&str_contains($rendered,'Добавить минус-фразу: новая фраза'),'exact append caption');
    must(substr_count($rendered,'прежняя &lt;фраза&gt;')===2,'both full lists must be shown');
    echo "Management PHP rendering: OK (one primary approval, legacy/invalid fallback, prior history, unchanged rights, exact Direct diff)\n";
}finally{
    if(is_dir($renderRoot)){
        $iterator=new RecursiveIteratorIterator(new RecursiveDirectoryIterator($renderRoot,FilesystemIterator::SKIP_DOTS),RecursiveIteratorIterator::CHILD_FIRST);
        foreach($iterator as $entry){if($entry->isDir())rmdir($entry->getPathname());else unlink($entry->getPathname());}
        rmdir($renderRoot);
    }
}
