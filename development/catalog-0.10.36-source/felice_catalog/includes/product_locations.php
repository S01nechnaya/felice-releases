<?php
// Included by the plugin layout hook only on a native product information page.
if (empty($app_user['id']) || !class_exists('felice_catalog') || empty($fc_can_view)
    || ($fc_module ?? '') !== 'items/info'
    || !preg_match('~(?:^|/)27-([1-9][0-9]*)$~D', $fc_path ?? '', $fc_location_match)) return;
$fc_location_data = felice_catalog::inv_product_location_payload($fc_location_match[1]);
if (empty($fc_location_data['locations_available'])) return;
$fc_location_h = static function ($value) { return htmlspecialchars((string)$value, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8'); };
?>
<style>
#fc-native-locations{margin:12px 0 16px;padding:14px 16px;background:#fff;border:1px solid #dfe4e8;border-radius:7px;color:#28313b}
#fc-native-locations .fc-location-head{display:flex;align-items:center;justify-content:space-between;gap:12px}
#fc-native-locations h3{font-size:16px;font-weight:600;margin:0}
#fc-native-locations button{border:1px solid #cbd1d6;border-radius:5px;padding:5px 10px;background:#fff;color:#52606b}
#fc-native-locations button:disabled{opacity:.5}
#fc-native-locations .fc-location-row{display:flex;gap:16px;align-items:baseline;padding-top:9px;overflow-wrap:anywhere}
#fc-native-locations .fc-location-warehouse{flex:0 1 180px;color:#66717b}
#fc-native-locations .fc-location-address{font-weight:600;flex:1}
#fc-native-locations .fc-location-empty,#fc-native-locations .fc-location-error{font-size:12px;margin-top:9px;color:#66717b}
#fc-native-locations .fc-location-error{color:#a51f2c}
#fc-native-locations[hidden],#fc-native-locations [hidden]{display:none!important}
@media(max-width:620px){#fc-native-locations{padding:12px}#fc-native-locations .fc-location-warehouse{flex-basis:110px}}
</style>
<section id="fc-native-locations" data-product-id="<?=(int)$fc_location_data['product_id']?>" aria-labelledby="fc-native-location-title" hidden>
    <div class="fc-location-head"><h3 id="fc-native-location-title">Ячейки хранения</h3><button type="button" data-location-refresh aria-label="Обновить ячейки хранения">Обновить</button></div>
    <div data-location-rows aria-live="polite">
        <?php foreach ($fc_location_data['locations'] as $fc_location): ?>
        <div class="fc-location-row"><span class="fc-location-warehouse"><?=$fc_location_h($fc_location['warehouse'])?></span><span class="fc-location-address"><?=$fc_location_h($fc_location['address'])?></span></div>
        <?php endforeach; ?>
        <?php if (!empty($fc_location_data['locations_warning'])): ?><div class="fc-location-error"><?=$fc_location_h($fc_location_data['locations_warning'])?></div>
        <?php elseif (!$fc_location_data['locations']): ?><div class="fc-location-empty">Ячейки пока не назначены. Они появятся после подтверждения ведомости.</div><?php endif; ?>
    </div>
    <div class="fc-location-error" data-location-error role="status" hidden></div>
</section>
<script>
(function ($) {
    'use strict';
    var block = document.getElementById('fc-native-locations');
    if (!block) return;
    var productId = Number(block.getAttribute('data-product-id')),
        api = <?=json_encode(url_for('felice_catalog/catalog/api'), JSON_UNESCAPED_SLASHES | JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT)?>,
        rows = block.querySelector('[data-location-rows]'),
        button = block.querySelector('[data-location-refresh]'),
        error = block.querySelector('[data-location-error]'), busy = false, lastRefresh = 0;
    function mount() {
        var content = document.querySelector('.page-content');
        if (content && !content.contains(block)) {
            var anchor = content.querySelector('.page-bar,.page-title');
            while (anchor && anchor.parentNode !== content) anchor = anchor.parentNode;
            content.insertBefore(block, anchor ? anchor.nextSibling : content.firstChild);
        }
        block.hidden = false;
    }
    function render(data) {
        rows.textContent = '';
        block.hidden = data.locations_available !== true;
        if (block.hidden) return;
        if (typeof data.locations_warning === 'string' && data.locations_warning) {
            var warning = document.createElement('div'); warning.className = 'fc-location-error';
            warning.textContent = data.locations_warning; rows.appendChild(warning); return;
        }
        var locations = Array.isArray(data.locations) ? data.locations : [];
        locations.forEach(function (location) {
            var row = document.createElement('div'), warehouse = document.createElement('span'), address = document.createElement('span');
            row.className = 'fc-location-row'; warehouse.className = 'fc-location-warehouse'; address.className = 'fc-location-address';
            warehouse.textContent = String(location.warehouse || ''); address.textContent = String(location.address || '');
            row.appendChild(warehouse); row.appendChild(address); rows.appendChild(row);
        });
        if (!locations.length) {
            var empty = document.createElement('div'); empty.className = 'fc-location-empty';
            empty.textContent = 'Ячейки пока не назначены. Они появятся после подтверждения ведомости.'; rows.appendChild(empty);
        }
    }
    function refresh() {
        if (!$ || busy || !document.documentElement.contains(block)) return;
        busy = true; button.disabled = true; lastRefresh = Date.now(); error.hidden = true;
        $.getJSON(api, {op:'product_locations', id:productId}).done(function (data) {
            if (!data || Number(data.product_id) !== productId) {
                error.textContent = 'Не удалось обновить ячейки. Повторите обновление.'; error.hidden = false; return;
            }
            render(data);
        }).fail(function (xhr) {
            if (xhr.status === 403 || xhr.status === 404) { rows.textContent = ''; block.hidden = true; return; }
            error.textContent = 'Не удалось обновить ячейки. Показаны ранее загруженные данные.'; error.hidden = false;
        }).always(function () { busy = false; button.disabled = false; });
    }
    button.addEventListener('click', refresh);
    window.addEventListener('focus', function () { if (Date.now() - lastRefresh >= 1200) refresh(); });
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount); else mount();
})(window.jQuery);
</script>
