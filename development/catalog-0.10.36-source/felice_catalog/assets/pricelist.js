/* Felice Catalog 0.10.26. Product-by-product price selection; native table settings are not written. */
(function (window, $) {
    'use strict';
    if (!$ || window.FelicePriceList) return;
    var cfg, model, columns, groups, selectedProducts = {}, foundProducts = {}, manualSelectedProducts = {}, pickerFoundProducts = {}, pickerGroup = 0, pdfUrl = '', activeXhr = null;
    var searchTimer, generation = 0, busy = false, modalCleanup = null, errorsLoaded = false;
    function esc(v) { return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) { return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
    function req(op, data, isPost) {
        data = $.extend({op:op}, data || {});
        if (isPost) data.token = cfg.token;
        return $.ajax({url:cfg.api, type:isPost?'POST':'GET', dataType:'json', data:data});
    }
    function status(text, error) { $('#fc-price-status').text(text).toggleClass('error', !!error); }
    function errorText(xhr) { var text='Ошибка запроса.'; try { text=JSON.parse(xhr.responseText).message || text; } catch(e) {} return text; }
    function failed(xhr) { status(errorText(xhr), true); }
    function pdfMessage(d) { return d && d.message ? d.message : 'Не удалось подключить PDF-библиотеку. Откройте «Диагностика PDF».'; }
    function renderPdfDiagnostics(d) {
        d=d || {};
        $('#fc-price-runtime-alert').toggle(!d.available).text(pdfMessage(d));
        var lines=['Felice Catalog 0.10.26', 'PHP: '+(d.php_version || '—'), 'Статус: '+(d.code || '—'), pdfMessage(d)];
        if(d.loader)lines.push('Загрузчик: '+d.loader);
        if(d.version)lines.push('Версия Dompdf: '+d.version);
        if(d.diagnostic_id)lines.push('Код диагностики: '+d.diagnostic_id);
        if(d.checked && d.checked.length)lines.push('Проверенные файлы:\n'+d.checked.join('\n'));
        else if(!d.library_loaded)lines.push('Проверены штатные папки includes/libs/dompdf и plugins/ext/includes/libs/dompdf, вложенные версии, dompdf-* и Composer. Файлы автозагрузки не найдены.');
        $('#fc-price-diagnostics-text').text(lines.join('\n'));
    }
    function val(key, label, textarea) {
        return '<label class="fc-price-label" for="fc-price-'+key+'">'+esc(label)+'</label>'+(textarea?'<textarea':'<input type="text"')+' data-price-key="'+key+'" id="fc-price-'+key+'" '+(textarea?'rows="3"':'')+' '+(textarea?'>'+esc(model[key])+'</textarea>':'value="'+esc(model[key])+'">');
    }
    function check(key, label) { return '<label class="fc-price-check"><input type="checkbox" data-price-key="'+key+'" '+(model[key]?'checked':'')+'> '+esc(label)+'</label>'; }
    function currentOptions() {
        $('#fc-price-builder [data-price-key]').each(function () { var key=$(this).attr('data-price-key'); if(this.type==='radio' && !this.checked)return; model[key]=this.type==='checkbox'?this.checked:$(this).val(); });
        model.groups=[];
        $('#fc-price-groups [data-price-group]:checked').each(function () { model.groups.push(+$(this).attr('data-price-group')); });
        model.columns=[];
        $('#fc-price-cols .fc-price-col').each(function () { model.columns.push({key:$(this).attr('data-key'),label:$(this).find('.col-label').val(),weight:parseFloat($(this).find('.col-weight').val())}); });
        model.unique_ids=Object.keys(selectedProducts).map(Number);
        model.product_ids=Object.keys(manualSelectedProducts).map(Number);
        return model;
    }
    function setBusy(on, text) {
        busy=on;
        $('#fc-price-builder .fc-price-actions button:not(#fc-price-cancel)').prop('disabled',on);
        $('#fc-price-cancel').toggle(on); $('#fc-price-progress').toggleClass('active',on);
        if (text) status(text);
    }
    function groupList() {
        var chosen={}; (model.groups||[]).forEach(function(id){chosen[+id]=true;});
        var roots=groups.filter(function(g){return !+g.parent_id;});
        var html='';
        roots.forEach(function(root){
            [root].concat(groups.filter(function(g){return +g.parent_id===+root.id;})).forEach(function(g){
                html+='<div class="fc-price-group-row '+(+g.parent_id?'sub':'')+'" data-search="'+esc((root.name+' '+g.name).toLowerCase())+'"><label class="fc-price-check"><input type="checkbox" data-price-group="'+g.id+'" '+(chosen[g.id]?'checked':'')+'> '+esc(g.name)+'</label></div>';
            });
        });
        $('#fc-price-groups').html(html || '<div class="fc-price-small">Нет доступных категорий.</div>');
        groupState();
    }
    function manufacturerControls(meta) {
        meta=meta || {enabled:false,options:[]};
        var h='<div class="fc-price-manufacturer"><label class="fc-price-label" for="fc-price-manufacturer">Производитель</label>'+
            '<select id="fc-price-manufacturer" data-price-key="manufacturer" '+(!meta.enabled?'disabled':'')+'><option value="">Все производители</option>';
        (meta.options||[]).forEach(function(o){h+='<option value="'+esc(o.value)+'">'+esc(o.label)+'</option>';});
        h+='</select><div id="fc-price-manufacturer-modes" class="fc-price-manufacturer-modes" role="group" aria-label="Режим отбора товаров производителя">'+
            '<label class="fc-price-radio"><input type="radio" name="fc-price-manufacturer-mode" data-price-key="manufacturer_mode" value="all"> Все товары списком</label>'+
            '<label class="fc-price-radio"><input type="radio" name="fc-price-manufacturer-mode" data-price-key="manufacturer_mode" value="categories"> Только выбранные категории</label></div>'+
            '<p id="fc-price-manufacturer-help" class="fc-price-small" role="status" aria-live="polite"></p>';
        if(!meta.enabled)h+='<p class="fc-price-small">Поле производителя недоступно в настройках или по правам доступа.</p>';
        return h+'</div>';
    }
    function groupState() {
        var manufacturer=String($('#fc-price-manufacturer').val()||'');
        var filtered=manufacturer!=='';
        var flat=filtered && $('#fc-price-manufacturer-modes input:checked').val()==='all';
        var all=$('#fc-price-builder [data-price-key="all_categories"]').prop('checked');
        var locked=flat || (!filtered && all);
        $('#fc-price-manufacturer-modes').toggle(filtered).find('input').prop('disabled',!filtered);
        $('#fc-price-builder [data-price-key="all_categories"]').prop('disabled',filtered).closest('label').toggle(!filtered);
        $('#fc-price-groups input, #fc-price-builder [data-price-key="include_children"]').prop('disabled',locked);
        $('#fc-price-category-search, #fc-price-builder [data-price-key="unassigned"]').prop('disabled',flat);
        $('#fc-price-groups').css('opacity',locked?.55:1);
        $('#fc-price-builder [data-price-key="new_page_category"]').prop('disabled',flat);
        $('#fc-price-manufacturer-help').text(!filtered ? 'Без фильтра производителя: состав определяется категориями ниже.' : flat ?
            'Все доступные товары этого производителя, включая товары без категории. PDF — единый список без разбивки по категориям. Выбор папок ниже не применяется.' :
            'Отметьте категории ниже. В PDF попадут только товары выбранного производителя из этих категорий. Пустые разделы не выводятся.');
    }
    function renderColumns() {
        var html='', used={};
        model.columns.forEach(function(col,index){
            used[col.key]=true;
            html+='<div class="fc-price-col" data-key="'+esc(col.key)+'"><span class="rank">'+(index+1)+'</span><input class="col-label" aria-label="Заголовок колонки" maxlength="60" value="'+esc(col.label)+'"><input type="number" class="col-weight" aria-label="Относительная ширина" min="5" max="100" value="'+esc(col.weight)+'"><div class="fc-price-col-tools"><button type="button" data-col-move="-1" title="Выше">↑</button><button type="button" data-col-move="1" title="Ниже">↓</button><button type="button" data-col-remove title="Убрать" '+(col.key==='name'?'disabled':'')+'>×</button></div></div>';
        });
        $('#fc-price-cols').html(html);
        var options='<option value="">Добавить колонку…</option>';
        columns.forEach(function(col){if(!used[col.key])options+='<option value="'+esc(col.key)+'">'+esc(col.name)+(col.field_id?' · #'+col.field_id:'')+'</option>';});
        $('#fc-price-add-column').html(options);
    }
    function renderLogo() {
        $('#fc-price-logo-view').html(model.logo?'<img src="'+esc(model.logo)+'" alt="Логотип">':'<span class="fc-price-wordmark">'+esc(model.company)+'</span>');
    }
    function productRow(p, selected) {
        return '<div class="fc-price-product"><span class="photo">'+(p.image?'<img src="'+esc(p.image)+'" alt="">':'—')+'</span><span><span class="art">'+esc(p.article || ('ID '+p.id))+'</span><br>'+esc(p.name)+'</span><button type="button" '+(selected?'data-unique-remove':'data-unique-add')+'="'+p.id+'">'+(selected?'Убрать':'+')+'</button></div>';
    }
    function renderUnique() {
        var ids=Object.keys(selectedProducts), html=''; ids.forEach(function(id){html+=productRow(selectedProducts[id], true);});
        $('#fc-price-unique-list').html(html || '<p class="fc-price-small">Пока ничего не выбрано. Найдите и добавьте нужные товары справа.</p>');
        $('#fc-price-unique-count').text(ids.length);
    }
    function pickerGroupOptions() {
        var h='<option value="0">По выбранным категориям прайса</option>';
        groups.forEach(function(g){h+='<option value="'+g.id+'">'+(+g.parent_id?'— ':'')+esc(g.name)+'</option>';});
        return h;
    }
    function manualRow(p) {
        return '<div class="fc-price-product fc-price-manual-product"><span class="photo">'+(p.image?'<img src="'+esc(p.image)+'" alt="">':'—')+'</span><span><span class="art">'+esc(p.article || ('ID '+p.id))+'</span><br>'+esc(p.name)+'</span><button type="button" data-manual-remove="'+p.id+'">Убрать</button></div>';
    }
    function renderManual() {
        var ids=Object.keys(manualSelectedProducts),h='';
        ids.forEach(function(id){h+=manualRow(manualSelectedProducts[id]);});
        $('#fc-price-manual-list').html(h || '<p class="fc-price-small">Потоварный список пока пуст. Найдите товары справа и добавьте отмеченные.</p>');
        $('#fc-price-manual-count').text(ids.length);
        $('#fc-price-manual-mode').prop('checked',!!model.manual_products);
    }
    function pickerScope() {
        currentOptions();
        var scope={
            manufacturer:model.manufacturer||'', manufacturer_mode:model.manufacturer_mode||'all',
            all_categories:!!model.all_categories, include_children:!!model.include_children, unassigned:!!model.unassigned, groups:(model.groups||[]).slice(), positive_stock_only:!!model.positive_stock_only
        };
        if(pickerGroup>0){scope.all_categories=false;scope.groups=[pickerGroup];scope.include_children=true;scope.unassigned=false;if(scope.manufacturer && scope.manufacturer_mode==='all')scope.manufacturer_mode='categories';}
        return scope;
    }
    function pickerResultRow(p) {
        return '<label class="fc-price-picker-row"><input type="checkbox" data-picker-product="'+p.id+'"><span class="photo">'+(p.image?'<img src="'+esc(p.image)+'" alt="">':'—')+'</span><span><span class="art">'+esc(p.article || ('ID '+p.id))+'</span><br>'+esc(p.name)+'</span></label>';
    }
    function runPickerSearch() {
        clearTimeout(searchTimer);var q=$('#fc-price-manual-search').val()||'';
        if(!q.trim()){$('#fc-price-manual-results').html('<p class="fc-price-small">Введите, например: <b>ящик 450</b>.</p>');$('#fc-price-picker-count').text('');return;}
        searchTimer=setTimeout(function(){
            req('pricelist_product_search',{q:q,options:JSON.stringify(pickerScope())}).done(function(r){
                if($('#fc-price-manual-search').val()!==q)return;pickerFoundProducts={};var h='';
                (r.rows||[]).forEach(function(p){pickerFoundProducts[p.id]=p;h+=pickerResultRow(p);});
                $('#fc-price-manual-results').html(h||'<p class="fc-price-small">Товары не найдены.</p>');
                $('#fc-price-picker-count').text(r.total?'Найдено: '+r.total+(r.limited?' · показаны первые '+(r.rows||[]).length:''):'');
                $('#fc-price-picker-all').prop('checked',false).prop('disabled',!(r.rows||[]).length);
            }).fail(failed);
        },250);
    }
    function renderErrors(rows) {
        rows=rows||[];
        var h='<div class="fc-price-error-toolbar"><div><b>Журнал ошибок PDF</b><div class="fc-price-small">Технические подробности видит только администратор CRM. Новые ошибки сохраняются сюда автоматически.</div></div><button type="button" class="fc-btn" id="fc-price-errors-refresh"><i class="fa fa-refresh"></i> Обновить</button></div>';
        if(!rows.length){$('#fc-price-errors-list').html(h+'<div class="fc-price-box">Ошибок пока нет.</div>');return;}
        h+='<div class="fc-price-errors">';
        rows.forEach(function(e){
            var state=e.resolved?' resolved':'',stateText=e.resolved?'Решена':'Новая';
            h+='<details class="fc-price-error-item'+state+'" data-error-id="'+e.id+'"><summary><span class="fc-price-error-state">'+stateText+'</span><b>'+esc(e.code||('ID '+e.id))+'</b><span>'+esc(e.created_label||'')+'</span><span>'+esc(e.stage||'')+'</span><span class="fc-price-error-message">'+esc(e.message||'')+'</span></summary>'+
                '<div class="fc-price-error-detail"><div><b>Тип:</b> '+esc(e.type||'')+'</div><div><b>PHP:</b> '+esc(e.php_version||'')+'</div><div><b>Пользователь:</b> #'+esc(e.user_id||0)+'</div>'+
                '<div><b>Файл:</b> '+esc(e.file||'')+(e.line?' : '+esc(e.line):'')+'</div>'+
                '<div><b>Контекст:</b><pre>'+esc(e.context||'{}')+'</pre></div>'+
                '<div><b>Stack trace:</b><pre>'+esc(e.trace||'—')+'</pre></div>'+
                '<div class="fc-price-error-actions"><button type="button" class="fc-btn" data-error-resolve="'+e.id+'" data-resolved="'+(e.resolved?'0':'1')+'">'+(e.resolved?'Вернуть в новые':'Отметить решённой')+'</button><button type="button" class="fc-btn fc-price-error-delete" data-error-delete="'+e.id+'">Удалить</button></div></div></details>';
        });
        $('#fc-price-errors-list').html(h+'</div>');
    }
    function loadErrors(force) {
        if(!model || !model.__can_view_errors)return;
        if(errorsLoaded && !force)return;
        $('#fc-price-errors-list').html('<div class="fc-price-box"><i class="fa fa-spinner fa-spin"></i> Загружаю журнал…</div>');
        req('pricelist_errors',{limit:100}).done(function(r){errorsLoaded=true;renderErrors(r.errors||[]);}).fail(function(x){$('#fc-price-errors-list').html('<div class="fc-price-alert fc-price-error">'+esc(errorText(x))+'</div>');});
    }
    function build(payload) {
        model=payload.options; columns=payload.columns; groups=payload.groups; errorsLoaded=false; model.__can_view_errors=!!payload.can_view_errors;
        selectedProducts={};foundProducts={};manualSelectedProducts={};pickerFoundProducts={};
        (payload.unique_products||[]).forEach(function(p){selectedProducts[p.id]=p;});
        (payload.manual_products||[]).forEach(function(p){manualSelectedProducts[p.id]=p;});
        var context=cfg.context(); pickerGroup=context.group>0?+context.group:0;
        if(!payload.saved) {
            if(context.group>0){model.all_categories=false;model.groups=[+context.group];model.include_children=true;}
            else if(context.unassigned){model.all_categories=false;model.unassigned=true;}
        }
        var h='<div id="fc-price-builder"><div id="fc-price-scroll">'+(payload.warning?'<div class="fc-price-alert">'+esc(payload.warning)+'</div>':'')+
            '<div id="fc-price-runtime-alert" class="fc-price-alert fc-price-error" style="display:none"></div>'+
            '<details id="fc-price-diagnostics" class="fc-price-diagnostics"><summary>Диагностика PDF</summary><pre id="fc-price-diagnostics-text"></pre><button type="button" class="fc-btn" id="fc-price-diagnostics-refresh">Проверить повторно</button></details>'+
            '<div class="fc-price-tabs"><button type="button" data-price-tab="content" class="active">Категории и колонки</button><button type="button" data-price-tab="manual">Потоварный подбор</button><button type="button" data-price-tab="design">Оформление</button><button type="button" data-price-tab="unique">Уникальные предложения</button><button type="button" data-price-tab="preview">Просмотр PDF</button>'+(payload.can_view_errors?'<button type="button" data-price-tab="errors"><i class="fa fa-exclamation-triangle"></i> Ошибки</button>':'')+'</div>'+
            '<div class="fc-price-pane active" data-price-pane="content"><div class="fc-price-grid"><section><h4>Состав прайса</h4>'+manufacturerControls(payload.manufacturers)+check('all_categories','Все категории номенклатуры')+'<input id="fc-price-category-search" type="search" placeholder="Найти категорию"><div id="fc-price-groups" class="fc-price-groups"></div>'+check('include_children','Включать подкатегории выбранных папок')+check('unassigned','Включить товары без категории')+check('positive_stock_only','Только товары с положительным свободным остатком')+'<p class="fc-price-small">Проверяется свободный остаток после резервов: товар проходит фильтр, если на складе Юг или Радуга остаток больше нуля. Настройка действует для всех способов подбора.</p>'+val('search','Поиск товара в составе прайса')+'<p class="fc-price-small">Поиск по названию, артикулу или ID. Активные фильтры рабочего каталога не влияют на этот прайс. Выгружаются все подходящие позиции, не только текущая страница.</p></section>'+
            '<section><h4>Колонки PDF</h4><div class="fc-price-col-head"><span></span><span>Заголовок</span><span>Ширина</span><span>Порядок</span></div><div id="fc-price-cols" class="fc-price-cols"></div><div class="fc-price-add-col"><select id="fc-price-add-column"></select><button type="button" class="fc-btn" id="fc-price-add-col-btn">Добавить</button></div><p class="fc-price-small">Ширины задаются относительными числами: 40 занимает вдвое больше места, чем 20. До 12 колонок, включая фотографии и штатные характеристики. Цена по умолчанию — поле оптовой цены. Настройки рабочего каталога не меняются.</p>'+
            '<div class="fc-price-options"><div><label class="fc-price-label">Страница</label><select data-price-key="orientation"><option value="auto">Автоматически</option><option value="portrait">A4, книжная</option><option value="landscape">A4, альбомная</option></select></div><div><label class="fc-price-label">Шрифт, пт</label><input type="number" data-price-key="font_size" min="8" max="12" value="'+model.font_size+'"></div><div><label class="fc-price-label">Фото, мм</label><input type="number" data-price-key="image_mm" min="12" max="30" value="'+model.image_mm+'"></div></div>'+check('new_page_category','Каждый раздел с новой страницы')+'<p class="fc-price-small">Один PDF — до '+payload.max_rows+' товаров. При превышении лимита экспорт остановится, а не обрежет список.</p></section></div></div>'+
            '<div class="fc-price-pane" data-price-pane="manual"><div class="fc-price-grid"><section><h4>Товары в прайсе: <span id="fc-price-manual-count">0</span></h4><label class="fc-price-check fc-price-manual-mode"><input type="checkbox" id="fc-price-manual-mode" data-price-key="manual_products" '+(model.manual_products?'checked':'')+'> Использовать только выбранные товары</label><p class="fc-price-small">Когда режим включён, в PDF попадут только товары из этого списка. Категории используются для удобного поиска и группировки, остальной функционал прайса остаётся без изменений.</p><div id="fc-price-manual-list" class="fc-price-unique-list"></div></section><section><h4>Найти и добавить товары</h4><label class="fc-price-label" for="fc-price-picker-group">Категория поиска</label><select id="fc-price-picker-group">'+pickerGroupOptions()+'</select><label class="fc-price-label" for="fc-price-manual-search">Поиск</label><input type="search" id="fc-price-manual-search" placeholder="Например: ящик 450"><div class="fc-price-picker-toolbar"><label class="fc-price-check"><input type="checkbox" id="fc-price-picker-all" disabled> Выбрать все найденные</label><span id="fc-price-picker-count" class="fc-price-small"></span><button type="button" class="fc-btn fc-btn-red" id="fc-price-picker-add">Добавить отмеченные в прайс</button></div><div id="fc-price-manual-results" class="fc-price-find-results"><p class="fc-price-small">Введите, например: <b>ящик 450</b>. Поиск учитывает все слова и выполняется внутри выбранной категории.</p></div></section></div></div>'+
            '<div class="fc-price-pane" data-price-pane="design"><div class="fc-price-grid"><section><h4>Логотип и контакты</h4>'+val('company','Компания')+'<div class="fc-price-brand-preview" id="fc-price-logo-view"></div><input type="file" id="fc-price-logo-file" accept="image/png,image/jpeg"><button type="button" class="fc-btn" id="fc-price-logo-clear" style="margin-top:8px">Без изображения логотипа</button><p class="fc-price-small">PNG/JPG. Изображение уменьшается без обрезки. Пока файл не загружен, используется текстовое название компании.</p>'+val('website','Сайт')+val('phones','Телефоны')+val('address','Адрес')+val('email','Электронная почта')+val('hours','Режим работы')+'</section><section><h4>Заголовок и условия</h4>'+val('title','Название прайса')+val('subtitle','Подзаголовок')+check('show_date','Печатать дату выгрузки')+val('note','Примечание в конце прайса',true)+'<label class="fc-price-label">Пустая, нулевая или отрицательная цена</label><select data-price-key="empty_price"><option value="quote">Показывать «По запросу»</option><option value="blank">Оставить пустым</option></select><div class="fc-price-alert">Контакты предварительно заполнены по сайту felice.ru. Перед отправкой клиенту проверьте их. Изменение контактов здесь не меняет реквизиты CRM.</div><p class="fc-price-small">Оформление: тёмный стально-синий, красные акценты, повторяющаяся шапка и заголовки таблицы, номера страниц. Логотип и фотографии включаются в PDF; внешний сервер для просмотра не нужен.</p></section></div></div>'+
            '<div class="fc-price-pane" data-price-pane="unique"><div class="fc-price-grid"><section><h4>Выбрано: <span id="fc-price-unique-count">0</span></h4>'+val('unique_label','Подпись плашки')+val('unique_text','Дополнительный текст о предложениях',true)+check('unique_first','Показывать отмеченные товары первыми в своём разделе')+'<p class="fc-price-small">Выделение не меняет цену и не означает скидку. Отметки действуют только в вашем шаблоне прайса. Товары, не соответствующие производителю, категориям или поиску, в PDF не добавляются.</p><div id="fc-price-unique-list" class="fc-price-unique-list"></div></section><section><h4>Добавить предложение</h4><input type="search" id="fc-price-product-search" placeholder="Артикул, наименование или ID"><div id="fc-price-find-results" class="fc-price-find-results"><p class="fc-price-small">Введите запрос для поиска по номенклатуре.</p></div></section></div></div>'+
            '<div class="fc-price-pane" data-price-pane="preview"><p class="fc-price-small">Кнопка «Просмотр PDF» формирует настоящий PDF с текущими настройками. После изменения настроек сформируйте просмотр заново.</p><div id="fc-price-pdf-view"><div class="fc-price-box">PDF ещё не сформирован.</div></div></div>'+
            (payload.can_view_errors?'<div class="fc-price-pane" data-price-pane="errors"><div id="fc-price-errors-list"><div class="fc-price-box">Откройте вкладку, чтобы загрузить журнал.</div></div></div>':'')+
            '</div><div class="fc-price-actions"><span class="fc-price-status" id="fc-price-status" role="status" aria-live="polite"></span><button type="button" class="fc-btn" id="fc-price-save">Сохранить настройки</button><button type="button" class="fc-btn" id="fc-price-preview">Просмотр PDF</button><button type="button" class="fc-btn fc-btn-red" id="fc-price-download"><i class="fa fa-file-pdf-o"></i> Скачать PDF</button><button type="button" class="fc-btn" id="fc-price-cancel" style="display:none">Отменить запрос</button></div><div class="fc-price-progress" id="fc-price-progress"><span></span></div></div>';
        cfg.openModal('Прайс-лист номенклатуры · PDF',h,true);
        mountPriceModal();
        bindEvents();
        $('#fc-price-manufacturer').val(model.manufacturer || '');
        $('#fc-price-manufacturer-modes input[value="'+(model.manufacturer_mode==='categories'?'categories':'all')+'"]').prop('checked',true);
        $('#fc-price-builder select[data-price-key="orientation"]').val(model.orientation);
        $('#fc-price-builder select[data-price-key="empty_price"]').val(model.empty_price);
        groupList();renderColumns();renderUnique();renderManual();$('#fc-price-picker-group').val(String(pickerGroup));renderLogo();renderPdfDiagnostics(payload.pdf_diagnostics || {available:payload.pdf_available});setBusy(false);status('Настройки сохраняются для вашей учётной записи.');
    }
    function tab(name) { $('#fc-price-builder [data-price-tab]').removeClass('active').filter('[data-price-tab="'+name+'"]').addClass('active'); $('#fc-price-builder [data-price-pane]').removeClass('active').filter('[data-price-pane="'+name+'"]').addClass('active'); $('#fc-price-scroll').scrollTop(0); if(name==='errors')loadErrors(false); }
    function generate(download) {
        if(busy)return;
        var options=currentOptions(), mine=++generation;
        // Snapshot the settings; editing the form cannot change a running request.
        var serialized=JSON.stringify(options);
        setBusy(true,'Проверяю состав и доступ к товарам…');
        activeXhr=req('pricelist_check',{options:serialized},true).done(function (r) {
            if(mine!==generation)return;
            renderPdfDiagnostics(r.pdf_diagnostics || {available:r.pdf_available});
            if(!r.pdf_available){setBusy(false);status(pdfMessage(r.pdf_diagnostics),true);$('#fc-price-diagnostics').prop('open',true);activeXhr=null;return;}
            setBusy(true,'Формируется PDF: '+r.total+' позиций. Фотографии включаются в документ.');
            var xhr=new XMLHttpRequest();activeXhr=xhr;xhr.open('POST',cfg.pdf,true);xhr.responseType='blob';
            xhr.setRequestHeader('Content-Type','application/x-www-form-urlencoded;charset=UTF-8');
            xhr.setRequestHeader('X-Requested-With','XMLHttpRequest');
            xhr.onload=function(){
                if(mine!==generation)return;
                setBusy(false);activeXhr=null;
                var type=(xhr.getResponseHeader('Content-Type')||'').toLowerCase();
                if(xhr.status>=200&&xhr.status<300&&type.indexOf('application/pdf')>=0){
                    if(pdfUrl)URL.revokeObjectURL(pdfUrl);pdfUrl=URL.createObjectURL(xhr.response);
                    $('#fc-price-pdf-view').html('<iframe title="Прайс-лист PDF" class="fc-price-preview-frame" src="'+pdfUrl+'"></iframe>');
                    if(download){var a=document.createElement('a');a.href=pdfUrl;var m=(xhr.getResponseHeader('Content-Disposition')||'').match(/filename="([^"]+)"/);a.download=m?m[1]:'Felice_Price.pdf';document.body.appendChild(a);a.click();a.remove();}
                    else tab('preview');
                    var missing=+xhr.getResponseHeader('X-Felice-Image-Warnings')||0;
                    var warnCode=(xhr.getResponseHeader('X-Felice-Image-Warning-Code')||'').trim();
                    status('PDF готов. Позиций: '+(+xhr.getResponseHeader('X-Felice-Rows')||r.total)+(missing?'. Фото не включены для '+missing+' изображений. Подробности сохранены во вкладке «Ошибки»'+(warnCode?' (код '+warnCode+')':'')+'.':''),missing>0);
                }else{var reader=new FileReader();reader.onload=function(){if(mine!==generation)return;var msg='Не удалось получить PDF. Проверьте вкладку «Ошибки».';try{msg=JSON.parse(reader.result).message||msg;}catch(e){if(xhr.status===504)msg='Сервер прервал выгрузку (504). Уменьшите число категорий или отключите фотографии.';}status(msg,true);};reader.readAsText(xhr.response);}
            };
            xhr.onerror=function(){if(mine===generation){setBusy(false);status('Ошибка соединения при формировании PDF.',true);activeXhr=null;}};
            xhr.send('token='+encodeURIComponent(cfg.token)+'&options='+encodeURIComponent(serialized));
        }).fail(function(x){if(mine===generation){setBusy(false);failed(x);activeXhr=null;}});
    }
    function mountPriceModal() {
        if(modalCleanup)modalCleanup();
        var modal=$('#fc-price-builder').closest('.fc-modal')[0];
        if(!modal)return;
        var head=modal.querySelector('.fc-modal-head');
        if(!head)return;
        var styleBefore=modal.getAttribute('style'), tabBefore=head.getAttribute('tabindex'), titleBefore=head.getAttribute('title');
        var drag=null, frame=0, viewport=window.visualViewport;
        modal.classList.add('fc-price-modal'); modal.scrollTop=0;
        head.setAttribute('tabindex','0'); head.setAttribute('title','Перетащите за заголовок. Стрелки — перемещение, Home — по центру.');
        var hint=document.createElement('span'); hint.className='fc-price-drag-hint'; hint.textContent='Перетащите за заголовок';
        var centerButton=document.createElement('button'); centerButton.type='button';centerButton.className='fc-price-center';
        centerButton.textContent='По центру';centerButton.title='Вернуть окно в центр экрана';
        var closeButton=head.querySelector('#fc-modal-close');
        head.insertBefore(hint,closeButton);head.insertBefore(centerButton,closeButton);
        function bounds() {
            return {x:viewport?viewport.offsetLeft:0, y:viewport?viewport.offsetTop:0,
                w:viewport?viewport.width:window.innerWidth, h:viewport?viewport.height:window.innerHeight};
        }
        function place(x,y) {
            var b=bounds(),r=modal.getBoundingClientRect(),margin=8;
            x=Math.max(b.x+margin,Math.min(x,b.x+Math.max(margin,b.w-r.width-margin)));
            y=Math.max(b.y+margin,Math.min(y,b.y+Math.max(margin,b.h-r.height-margin)));
            modal.style.left=Math.round(x)+'px';modal.style.top=Math.round(y)+'px';
        }
        function center() {
            var b=bounds(),r=modal.getBoundingClientRect();
            place(b.x+(b.w-r.width)/2,b.y+(b.h-r.height)/2);
        }
        function constrain() {var r=modal.getBoundingClientRect();place(r.left,r.top);}
        function stop() {
            var old=drag;drag=null;modal.classList.remove('fc-price-dragging');
            if(old && head.hasPointerCapture && head.hasPointerCapture(old.id))head.releasePointerCapture(old.id);
        }
        function start(e) {
            if(e.button!==0 || e.isPrimary===false || $(e.target).closest('button,a,input,select,textarea').length)return;
            var r=modal.getBoundingClientRect();
            drag={id:e.pointerId,x:e.clientX,y:e.clientY,left:r.left,top:r.top};
            head.setPointerCapture(e.pointerId);modal.classList.add('fc-price-dragging');e.preventDefault();
        }
        function move(e) {if(drag && e.pointerId===drag.id){place(drag.left+e.clientX-drag.x,drag.top+e.clientY-drag.y);e.preventDefault();}}
        function end(e) {if(drag && (e.pointerId===drag.id || e.type==='blur'))stop();}
        function keyboard(e) {
            if(e.target!==head)return;
            var r=modal.getBoundingClientRect(),step=e.shiftKey?40:10;
            if(e.key==='Home'){center();e.preventDefault();}
            else if(e.key==='ArrowLeft'){place(r.left-step,r.top);e.preventDefault();}
            else if(e.key==='ArrowRight'){place(r.left+step,r.top);e.preventDefault();}
            else if(e.key==='ArrowUp'){place(r.left,r.top-step);e.preventDefault();}
            else if(e.key==='ArrowDown'){place(r.left,r.top+step);e.preventDefault();}
        }
        function doubleClick(e) {if(!$(e.target).closest('button,a,input,select,textarea').length)center();}
        function resize() {stop();if(frame)window.cancelAnimationFrame(frame);frame=window.requestAnimationFrame(function(){frame=0;constrain();});}
        head.addEventListener('pointerdown',start);head.addEventListener('pointermove',move);
        head.addEventListener('pointerup',end);head.addEventListener('pointercancel',end);head.addEventListener('lostpointercapture',end);
        head.addEventListener('keydown',keyboard);head.addEventListener('dblclick',doubleClick);
        centerButton.addEventListener('click',center);window.addEventListener('resize',resize);window.addEventListener('blur',end);
        if(viewport){viewport.addEventListener('resize',resize);viewport.addEventListener('scroll',resize);}
        center();
        modalCleanup=function(){
            stop();if(frame)window.cancelAnimationFrame(frame);
            head.removeEventListener('pointerdown',start);head.removeEventListener('pointermove',move);
            head.removeEventListener('pointerup',end);head.removeEventListener('pointercancel',end);head.removeEventListener('lostpointercapture',end);
            head.removeEventListener('keydown',keyboard);head.removeEventListener('dblclick',doubleClick);
            centerButton.removeEventListener('click',center);window.removeEventListener('resize',resize);window.removeEventListener('blur',end);
            if(viewport){viewport.removeEventListener('resize',resize);viewport.removeEventListener('scroll',resize);}
            hint.remove();centerButton.remove();modal.classList.remove('fc-price-modal','fc-price-dragging');
            if(styleBefore===null)modal.removeAttribute('style');else modal.setAttribute('style',styleBefore);
            if(tabBefore===null)head.removeAttribute('tabindex');else head.setAttribute('tabindex',tabBefore);
            if(titleBefore===null)head.removeAttribute('title');else head.setAttribute('title',titleBefore);
        };
    }
    function fileLogo(file) {
        if(!file || !/^image\/(png|jpeg)$/.test(file.type)){status('Выберите PNG или JPG.',true);return;}
        if(file.size>8*1024*1024){status('Логотип: не более 8 МБ.',true);return;}
        var source=URL.createObjectURL(file), img=new Image();
        img.onload=function(){
            URL.revokeObjectURL(source);
            var scale=Math.min(1,420/img.width,170/img.height), canvas=document.createElement('canvas');
            canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale));
            var ctx=canvas.getContext('2d');ctx.drawImage(img,0,0,canvas.width,canvas.height);var data=canvas.toDataURL('image/png');
            if(data.length>41000){ctx.globalCompositeOperation='destination-over';ctx.fillStyle='#ffffff';ctx.fillRect(0,0,canvas.width,canvas.height);data=canvas.toDataURL('image/jpeg',.82);}
            if(data.length>41000){status('Слишком детализированный логотип. Используйте более простое изображение.',true);return;}
            model.logo=data;renderLogo();status('Логотип загружен в шаблон. Нажмите «Сохранить настройки», чтобы сохранить его.');
        };
        img.onerror=function(){URL.revokeObjectURL(source);status('Не удалось прочитать логотип.',true);};img.src=source;
    }
    window.FelicePriceList={
        init:function(options){cfg=options;},
        close:function(){if(modalCleanup){modalCleanup();modalCleanup=null;}generation++;clearTimeout(searchTimer);if(activeXhr)activeXhr.abort();activeXhr=null;busy=false;if(pdfUrl){URL.revokeObjectURL(pdfUrl);pdfUrl='';}},
        open:function(){
            if(busy){cfg.toast('Формирование PDF ещё выполняется.',false);return;}
            req('pricelist_options').done(build).fail(function(x){cfg.toast(errorText(x),true);});
        }
    };
    function bindEvents() {
        // The catalog modal stops click bubbling before document. Delegate inside
        // this builder, AFTER openModal has created it, not on document/body.
        // A separate namespace prevents duplicate handlers on rebinding and does
        // not remove events belonging to the rest of the catalog.
        var $root = $('#fc-price-builder');
        $root.off('.fcPriceList').on('click.fcPriceList','[data-price-tab]',function(){tab($(this).attr('data-price-tab'));})
        .on('change.fcPriceList','[data-price-key="all_categories"], [data-price-key="manufacturer"], [data-price-key="manufacturer_mode"]',groupState)
        .on('input.fcPriceList','#fc-price-category-search',function(){var q=this.value.toLowerCase();$('#fc-price-groups .fc-price-group-row').each(function(){$(this).toggle($(this).attr('data-search').indexOf(q)>=0);});})
        .on('click.fcPriceList','#fc-price-add-col-btn',function(){currentOptions();var key=$('#fc-price-add-column').val(),col=columns.filter(function(c){return c.key===key;})[0];if(!col)return;if(model.columns.length>=12){status('В одном прайсе не более 12 колонок.',true);return;}model.columns.push({key:key,label:col.name,weight:col.weight});renderColumns();})
        .on('click.fcPriceList','#fc-price-cols [data-col-move]',function(){currentOptions();var i=$(this).closest('.fc-price-col').index(),j=i+(+$(this).attr('data-col-move'));if(j<0||j>=model.columns.length)return;var tmp=model.columns[i];model.columns[i]=model.columns[j];model.columns[j]=tmp;renderColumns();})
        .on('click.fcPriceList','#fc-price-cols [data-col-remove]',function(){currentOptions();var i=$(this).closest('.fc-price-col').index();if(model.columns[i].key!=='name'){model.columns.splice(i,1);renderColumns();}})
        .on('input.fcPriceList','#fc-price-company',function(){model.company=this.value;renderLogo();})
        .on('change.fcPriceList','#fc-price-logo-file',function(){fileLogo(this.files[0]);})
        .on('click.fcPriceList','#fc-price-logo-clear',function(){model.logo='';$('#fc-price-logo-file').val('');renderLogo();})
        .on('click.fcPriceList','#fc-price-save',function(){if(busy)return;setBusy(true,'Сохраняю настройки…');activeXhr=req('pricelist_save',{options:JSON.stringify(currentOptions())},true).done(function(){status('Настройки прайса сохранены.');}).fail(failed).always(function(){setBusy(false);});})
        .on('click.fcPriceList','#fc-price-diagnostics-refresh',function(){
            var button=$(this);button.prop('disabled',true);
            req('pricelist_diagnostics').done(function(r){renderPdfDiagnostics(r.pdf_diagnostics);}).fail(failed).always(function(){button.prop('disabled',false);});
        })
        .on('click.fcPriceList','#fc-price-errors-refresh',function(){errorsLoaded=false;loadErrors(true);})
        .on('click.fcPriceList','[data-error-resolve]',function(){var b=$(this),id=+b.attr('data-error-resolve'),resolved=+b.attr('data-resolved');b.prop('disabled',true);req('pricelist_error_resolve',{id:id,resolved:resolved},true).done(function(){errorsLoaded=false;loadErrors(true);}).fail(failed).always(function(){b.prop('disabled',false);});})
        .on('click.fcPriceList','[data-error-delete]',function(){var b=$(this),id=+b.attr('data-error-delete');if(!window.confirm('Удалить эту запись диагностики?'))return;b.prop('disabled',true);req('pricelist_error_delete',{id:id},true).done(function(){errorsLoaded=false;loadErrors(true);}).fail(failed).always(function(){b.prop('disabled',false);});})
        .on('click.fcPriceList','#fc-price-preview',function(){generate(false);})
        .on('click.fcPriceList','#fc-price-download',function(){generate(true);})
        .on('click.fcPriceList','#fc-price-cancel',function(){generation++;if(activeXhr)activeXhr.abort();activeXhr=null;setBusy(false);status('Получение результата отменено. Сервер может завершить уже начатое формирование.');})
        .on('change.fcPriceList','#fc-price-picker-group',function(){pickerGroup=+this.value||0;runPickerSearch();})
        .on('input.fcPriceList','#fc-price-manual-search',runPickerSearch)
        .on('change.fcPriceList','#fc-price-picker-all',function(){$('#fc-price-manual-results [data-picker-product]').prop('checked',this.checked);})
        .on('click.fcPriceList','#fc-price-picker-add',function(){
            var added=0;$('#fc-price-manual-results [data-picker-product]:checked').each(function(){var id=+$(this).attr('data-picker-product');if(!manualSelectedProducts[id]&&pickerFoundProducts[id]){if(Object.keys(manualSelectedProducts).length>=1500)return false;manualSelectedProducts[id]=pickerFoundProducts[id];added++;}});
            if(!added){status('Отметьте товары для добавления.',true);return;}
            model.manual_products=true;$('#fc-price-manual-mode').prop('checked',true);renderManual();status('Добавлено в потоварный состав: '+added+'. Всего: '+Object.keys(manualSelectedProducts).length+'.');
        })
        .on('click.fcPriceList','[data-manual-remove]',function(){var id=+$(this).attr('data-manual-remove');delete manualSelectedProducts[id];renderManual();status('Товар удалён из потоварного состава.');})
        .on('change.fcPriceList','#fc-price-manual-mode',function(){model.manual_products=this.checked;if(this.checked&&!Object.keys(manualSelectedProducts).length)status('Добавьте хотя бы один товар в потоварный состав.',true);else status(this.checked?'В PDF будут только выбранные товары.':'Используется обычный состав по категориям и фильтрам.');})
        .on('input.fcPriceList','#fc-price-product-search',function(){
            clearTimeout(searchTimer);var q=this.value;
            if(!q.trim()){$('#fc-price-find-results').html('');return;}
            searchTimer=setTimeout(function(){req('pricelist_search',{q:q,positive_stock_only:currentOptions().positive_stock_only?1:0}).done(function(r){if($('#fc-price-product-search').val()!==q)return;var h='';foundProducts={};(r.rows||[]).forEach(function(p){foundProducts[p.id]=p;h+=productRow(p,!!selectedProducts[p.id]);});$('#fc-price-find-results').html(h||'<p class="fc-price-small">Товары не найдены.</p>');}).fail(failed);},250);
        })
        .on('click.fcPriceList','[data-unique-add]',function(){var id=+$(this).attr('data-unique-add');if(Object.keys(selectedProducts).length>=200){status('Не более 200 выделенных предложений.',true);return;}if(foundProducts[id])selectedProducts[id]=foundProducts[id];$(this).attr('data-unique-remove',id).removeAttr('data-unique-add').text('Убрать');renderUnique();})
        .on('click.fcPriceList','[data-unique-remove]',function(){var id=+$(this).attr('data-unique-remove');delete selectedProducts[id];$('#fc-price-find-results [data-unique-remove="'+id+'"]').attr('data-unique-add',id).removeAttr('data-unique-remove').text('+');renderUnique();});
    }
    $(window).on('beforeunload',function(){if(pdfUrl)URL.revokeObjectURL(pdfUrl);});
})(window, window.jQuery);
