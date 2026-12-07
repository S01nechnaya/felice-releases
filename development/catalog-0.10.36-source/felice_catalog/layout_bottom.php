<?php
if (empty($app_user['id'])) return;
require_once('plugins/felice_catalog/includes/catalog.php');
// The SQL backstop emits the same marker even for native CRM operations.
?>
<script>
(function($){
    var last='',lastAt=0;
    function warn(raw){
        raw=String(raw||'');if(raw.indexOf('FC_INV_LOCK:')<0)return;
        var m=raw.match(/FC_INV_LOCK:[^<\n\r]{0,240}?(?:№|&#8470;|#)\s*(\d+)/i);
        var message=m?'Движение запрещено: товар находится на инвентаризации № '+m[1]+'.':'Складская операция запрещена: действует блокировка инвентаризации.';
        if(message===last&&Date.now()-lastAt<3000)return;last=message;lastAt=Date.now();
        window.alert(message+'\nПродолжить операцию нельзя. Обратитесь к ответственному за инвентаризацию.');
    }
    if($)$(document).ajaxComplete(function(ev,xhr){try{warn(xhr.responseText);}catch(e){}});
    function initial(){if(document.body)warn(document.body.innerText||'');}
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initial);else initial();
})(window.jQuery);
</script>
<?php
$fc_can_view = felice_catalog::can_view();
$fc_warehouse_program_ids = felice_catalog::warehouse_program_ids();

// Menu replacement remains permission-bound, while the warehouse-program marker
// is global for every logged-in user who can see the referenced product.
$fc_cfg = felice_catalog::config();
$fc_mode = isset($fc_cfg['menu_mode']) ? (string)$fc_cfg['menu_mode'] : 'native';
$fc_catalog_url = url_for('felice_catalog/catalog/index');
$fc_native_url = url_for('items/items','path=27&fc_native=1');
$fc_module = isset($_GET['module']) ? (string)$_GET['module'] : '';
$fc_path = isset($_GET['path']) && is_string($_GET['path']) ? $_GET['path'] : '';
$fc_is_native_list = ($fc_module === 'items/items' && preg_match('~^27(?:$|-)~',$fc_path));
$fc_bypass = !empty($_GET['fc_native']);

// Native product cards use the same warehouse-specific locations as the catalog.
if ($fc_can_view && $fc_module === 'items/info' && preg_match('~(?:^|/)27-[1-9][0-9]*$~D',$fc_path)) {
    require(__DIR__ . '/includes/product_locations.php');
}

// Native mode means the existing system item “Номенклатура” becomes the catalog launcher.
// The small bypass parameter intentionally keeps the original list reachable from the catalog.
if ($fc_can_view && $fc_mode === 'native' && $fc_is_native_list && !$fc_bypass):
?>
<script>
(function(){var u=<?php echo json_encode($fc_catalog_url,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);?>;if(location.href!==u)location.replace(u);})();
</script>
<?php return; endif; ?>

<style>
.fc-warehouse-program-marker{display:inline-flex!important;align-items:center;justify-content:center;color:#249b4a!important;font-size:10px!important;line-height:1!important;margin-right:5px!important;vertical-align:1px!important;white-space:nowrap!important;text-decoration:none!important}
.fc-warehouse-program-marker .fa{color:#249b4a!important;font-size:10px!important}
.fc-warehouse-program-marker.fc-wp-title{font-size:11px!important;margin-right:7px!important;vertical-align:2px!important}
</style>
<script>
(function(){
    var raw=<?php echo json_encode(array_values($fc_warehouse_program_ids),JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);?>, ids=Object.create(null), timer=0;
    for(var i=0;i<raw.length;i++)ids[String(raw[i])]=true;
    function has(id){return !!ids[String(parseInt(id,10)||0)];}
    function icon(titleClass){
        var s=document.createElement('span');s.className='fc-warehouse-program-marker'+(titleClass?' fc-wp-title':'');
        s.setAttribute('title','Складская программа');s.setAttribute('aria-label','Складская программа');
        s.setAttribute('data-fc-wp-marker','1');s.innerHTML='<i class="fa fa-cube" aria-hidden="true"></i>';return s;
    }
    function mark(el,titleClass){if(!el||el.querySelector(':scope > [data-fc-wp-marker="1"]'))return;el.insertBefore(icon(!!titleClass),el.firstChild);}
    function productFromHref(a){
        try{var u=new URL(a.href,location.href),p=u.searchParams.get('path')||'',m=p.match(/(?:^|\/)27-(\d+)(?:$|\/)/);return m?parseInt(m[1],10):0}catch(e){return 0}
    }
    function scan(){
        timer=0;
        var links=document.querySelectorAll('a[href]');
        for(var i=0;i<links.length;i++){var id=productFromHref(links[i]);if(id&&has(id))mark(links[i],false);}
        var rows=document.querySelectorAll('[data-product-id],[data-product]');
        for(i=0;i<rows.length;i++){
            var r=rows[i],rid=parseInt(r.getAttribute('data-product-id')||r.getAttribute('data-product')||'0',10)||0;if(!has(rid))continue;
            var n=r.querySelector('.fc-name-cell .fc-copy-text,.zakup-name,.avk-name,#avk-cart-view strong,[data-felice-product-name]');
            if(!n && r.matches('[data-felice-product-id]'))n=r;
            if(n)mark(n,false);
        }
        var named=document.querySelectorAll('[data-felice-product-id]');
        for(i=0;i<named.length;i++){var nid=parseInt(named[i].getAttribute('data-felice-product-id')||'0',10)||0;if(has(nid))mark(named[i],named[i].classList.contains('fc-card-title')||named[i].classList.contains('fc-work-title'));}
        // Native entity-27 info/edit pages may have a plain heading rather than a product link.
        try{var here=new URL(location.href),path=here.searchParams.get('path')||'',mm=path.match(/(?:^|\/)27-(\d+)(?:$|\/)/);if(mm&&has(mm[1])){var h=document.querySelector('.page-title,.portlet-title .caption,h1.page-title,h2.page-title');if(h)mark(h,true);}}catch(e){}
    }
    function queue(){if(timer)return;timer=setTimeout(scan,40);}
    window.FeliceWarehouseProgram={has:has,refresh:queue};
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',scan);else scan();
    if(window.MutationObserver){new MutationObserver(queue).observe(document.documentElement,{childList:true,subtree:true});}
})();
</script>

<script>
(function($){
    if(!$) return;
    var canView=<?php echo $fc_can_view?'true':'false';?>;
    if(!canView) return;
    var mode=<?php echo json_encode($fc_mode);?>,
        catalogUrl=<?php echo json_encode($fc_catalog_url,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES);?>;

    function query(a){
        try{return new URL(a.href,location.href).searchParams;}catch(e){return null;}
    }
    function isNativeCatalogAnchor(a){
        var q=query(a); if(!q) return false;
        var p=q.get('path')||'';
        return q.get('module')==='items/items' && (p==='27' || p.indexOf('27-')===0) && !q.get('fc_native');
    }
    function isFeliceAnchor(a){
        var q=query(a); return !!(q && q.get('module')==='felice_catalog/catalog/index');
    }
    function apply(){
        var anchors=document.querySelectorAll('a[href]'), nativeAnchor=null, feliceAnchor=null;
        for(var i=0;i<anchors.length;i++){
            if(!nativeAnchor && isNativeCatalogAnchor(anchors[i])) nativeAnchor=anchors[i];
            if(!feliceAnchor && isFeliceAnchor(anchors[i])) feliceAnchor=anchors[i];
        }
        if(mode==='native'){
            for(i=0;i<anchors.length;i++) if(isNativeCatalogAnchor(anchors[i])) anchors[i].href=catalogUrl;
            return;
        }
        if(!nativeAnchor || !feliceAnchor || mode==='end') return;
        var n=$(nativeAnchor).closest('li')[0], f=$(feliceAnchor).closest('li')[0];
        if(!n || !f || n===f || !n.parentNode) return;
        if(mode==='before') n.parentNode.insertBefore(f,n);
        if(mode==='after') n.parentNode.insertBefore(f,n.nextSibling);
    }
    $(apply); setTimeout(apply,250); setTimeout(apply,900);
})(window.jQuery);
</script>

<?php if($fc_can_view && $fc_is_native_list && $fc_bypass): ?>
<style>#fc-native-launch{position:fixed;right:22px;bottom:24px;z-index:1015;background:#b9272f;color:#fff;border:0;border-radius:8px;padding:11px 16px;font-weight:600;box-shadow:0 4px 16px rgba(0,0,0,.22)}#fc-native-launch:hover{background:#991e25;color:#fff}@media(max-width:620px){#fc-native-launch{right:10px;bottom:12px}}</style>
<a id="fc-native-launch" href="<?php echo htmlspecialchars($fc_catalog_url,ENT_QUOTES,'UTF-8');?>"><i class="fa fa-folder-open"></i>&nbsp; Каталог Felice</a>
<?php endif; ?>
