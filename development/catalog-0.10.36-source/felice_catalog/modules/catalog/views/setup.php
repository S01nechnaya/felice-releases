<?php
if (empty($app_user['id']) || (int)$app_user['group_id'] !== 0) return;
$h=static function($v){return htmlspecialchars((string)$v,ENT_QUOTES,'UTF-8');};
$selectField=static function($name,$value,$fields,$allowZero=true)use($h){
    echo '<select class="form-control" name="cfg['.$h($name).']">';
    if($allowZero)echo '<option value="0">— не использовать —</option>';
    foreach($fields as $id=>$f)echo '<option value="'.(int)$id.'"'.((int)$id===(int)$value?' selected':'').'>'.$h($f['name']).' · #'.(int)$id.' · '.$h($f['type']).'</option>';
    echo '</select>';
};
?>
<style>
.fc-setup{max-width:1280px;margin:18px auto;background:#fff;border:1px solid #e1e4e8;border-radius:10px;padding:24px;box-shadow:0 3px 18px rgba(0,0,0,.05)}
.fc-setup h2{margin-top:0;color:#9f2028}.fc-setup section{border-top:1px solid #eceff2;padding:18px 0}.fc-setup .grid{display:grid;grid-template-columns:1fr 1fr;gap:14px 18px}.fc-setup .grid3{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px 14px}.fc-setup label{font-weight:600;display:block;margin-bottom:5px}.fc-setup .note{padding:12px 14px;background:#fff8f8;border-left:4px solid #b9272f}.fc-setup .info{padding:12px 14px;background:#f6f8fa;border-left:4px solid #7d8790}.fc-setup .buttons{display:flex;gap:10px;flex-wrap:wrap}.fc-setup .btn-felice{background:#b9272f;color:#fff}.fc-setup .btn-felice:hover{background:#991e25;color:#fff}.fc-setup .stockbox{border:1px solid #e4e7e9;border-radius:8px;padding:12px}.fc-setup .stockbox h4{margin:0 0 10px}.fc-access{width:100%;border-collapse:collapse;font-size:12px}.fc-access th,.fc-access td{border:1px solid #e3e6e8;padding:7px;text-align:center}.fc-access th:first-child,.fc-access td:first-child{text-align:left;min-width:180px}.fc-access th{background:#f7f8f9;vertical-align:bottom}.fc-access .perm-title{writing-mode:vertical-rl;transform:rotate(180deg);max-height:150px;white-space:nowrap;margin:auto}.fc-help{font-size:12px;color:#6f7780;margin-top:4px}.fc-setup input[type=text],.fc-setup select{width:100%}@media(max-width:860px){.fc-setup{padding:14px}.fc-setup .grid,.fc-setup .grid3{grid-template-columns:1fr}.fc-access{display:block;overflow:auto}}
</style>
<div class="fc-setup">
<h2><i class="fa fa-folder-open"></i> Felice Catalog <?php echo $h(felice_catalog::VERSION);?></h2>
<p>Интерфейс номенклатуры 27: штатное дерево категорий CRM в виде папок, характеристики, фильтры, складские остатки, контекстные действия и собственные права. Файлы ядра CRM не заменяются.</p>
<section>
<h3>Обновления каталога</h3>
<p>Обновления через GitHub доступны в общем центре FELICE Control начиная с версии 0.9.78.1. В нём выберите «Каталог» → «Проверить обновление». Пакет проверяется перед установкой; установка запускается администратором.</p>
<?php if(is_file('plugins/felice_hub/modules/control_center/actions/index.php')):?><p><a class="btn btn-felice" href="<?=$h(url_for('felice_hub/control_center/index'))?>"><i class="fa fa-refresh"></i> Открыть центр обновлений</a></p><?php endif;?>
</section>
<?php if($felice_catalog_setup_error):?><div class="alert alert-danger"><?php echo $h($felice_catalog_setup_error);?></div><?php endif;?>
<?php if($felice_catalog_setup_success):?><div class="alert alert-success"><?php echo $h($felice_catalog_setup_success);?>
<?php $treeStats=is_array($felice_catalog_migration_stats)?($felice_catalog_migration_stats['tree']??null):null;$charStats=is_array($felice_catalog_migration_stats)?($felice_catalog_migration_stats['characteristics']??null):null;?>
<?php if(is_array($treeStats) && !empty($treeStats['legacy_tables'])):?><br>Дерево: создано штатных папок <?php echo (int)$treeStats['groups'];?>; перенесено назначений товаров <?php echo (int)$treeStats['products'];?>; старые зеркальные таблицы категорий: <b><?php echo !empty($treeStats['dropped'])?'удалены':'не удалены';?></b>.<?php endif;?>
<?php if(is_array($charStats) && !empty($charStats['legacy_tables'])):?><br>Характеристики: использовано существующих штатных полей <?php echo (int)$charStats['fields_reused'];?>; создано штатных полей <?php echo (int)$charStats['fields_created'];?>; перенесено значений <?php echo (int)$charStats['values'];?>; привязок к папкам <?php echo (int)$charStats['bindings'];?>; старые таблицы характеристик: <b><?php echo !empty($charStats['dropped'])?'удалены':'не удалены';?></b>.<?php endif;?>
</div><?php endif;?>

<section>
<h3>1. Единый источник данных CRM</h3>
<p>Состояние структуры Felice Catalog 0.10.38: <b><?php echo $felice_catalog_setup_installed?'готов':'требуется обновление';?></b>.</p>
<div class="note"><b>Felice Catalog 0.10.0 не хранит ни собственные категории, ни собственные значения характеристик.</b><br>Категории = штатные сущности 25/26 и поля 27/233, 27/237.<br>Характеристики = обычные штатные поля сущности 27. Значения записываются непосредственно в <code>field_ID</code> товара непосредственно в штатную колонку <code>field_ID</code> сущности 27 с проверкой прав Felice Catalog и штатных прав поля. Поэтому эти же значения видны в карточке CRM, XML-экспорте, API и могут использоваться синхронизацией сайта.</div>
<p class="info">При обновлении с 0.1–0.4 модуль сначала переносит старые папки в штатные категории, затем преобразует старые характеристики Felice в штатные поля 27, переносит значения товаров и только после успешного переноса удаляет шесть старых зеркальных таблиц Felice. Таблицы собственных прав и аудита остаются: они не дублируют бизнес-данные CRM.</p>
<form method="post" onsubmit="return confirm('Перед проверкой структуры сделана резервная копия БД? Продолжить?');"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="install"><button class="btn btn-felice" type="submit"><i class="fa fa-database"></i> Обновить / проверить структуру 0.10.38</button></form>
</section>

<section>
<h3>Инвентаризация и адресное хранение</h3>
<p>Структура: <b><?php echo felice_catalog::inv_installed()?'готова':'требуется обновление в разделе 1';?></b>. Новые права находятся в матрице доступа. По умолчанию доступны только администратору. Защита движений: <b><?php echo felice_catalog::inv_guard_installed()?'триггеры установлены':'требуется обновление структуры';?></b>. Коррекция выполняется штатной ревизией; физические остатки напрямую не перезаписываются.</p>
<p class="info">При подтверждении инвентаризации ячейки пересчитанных товаров на выбранном складе заменяются значениями из ведомости. Прежний формат записи не мешает сохранению. Адреса других складов и строки «Не посчитано» сохраняются.</p>
<p class="info">Строки «Не посчитано» сохраняются без корректировки. После завершения ведомости по ним можно создать продолжение. Обработчик частичной ревизии: <b><?=felice_catalog::inv_partial_revision_ready()?'готов':'требуется обновить'?></b>. Для ревизий с расхождениями и пропущенными строками замените PHP-код существующего процесса «Провести Ревизию» (сущность «Накладные по складам») содержимым <code>FELICE_REVISION_COMPLETE_V7.txt</code> из архива. Название процесса сохраняется.</p>
<?php if(felice_catalog::inv_guard_installed()): $fc_guard_processes=felice_catalog::inv_guard_process_diagnostics(); ?>
<p class="info">Три триггера защищают журнал движений (создание, изменение, удаление). Предварительная проверка автоматически добавляется только в распознанные PHP-действия проведения. Для остальных процессов нужна отдельная проверка до любых изменений статуса, денег или остатков.</p>
<?php if($fc_guard_processes): ?><table class="table table-bordered table-condensed"><thead><tr><th>Процесс / действие</th><th>Предварительная проверка</th></tr></thead><tbody><?php foreach($fc_guard_processes as $g): ?><tr><td><?=$h($g['name'])?> (#<?=$g['process_id']?> / #<?=$g['action_id']?>)</td><td><?=$g['guarded']?'Добавлена':'Требуется проверка администратора'?></td></tr><?php endforeach;?></tbody></table><?php else: ?><p class="info">Распознанные PHP-действия проведения не найдены. Проверьте штатные процессы до эксплуатации.</p><?php endif; ?>
<?php endif; ?>
</section>

<section>
<h3>Ячейки в штатном поле товара</h3>
<?php $fc_location_schema=felice_catalog::inv_location_schema();$fc_location_ready=!empty($fc_location_schema['ready']); ?>
<div id="fc-location-migration">
<p>Основной источник ячеек — <b>Номенклатура 27, поле 247<?=!empty($fc_location_schema['field_name'])?' «'.$h($fc_location_schema['field_name']).'»':''?></b>. Карточки товаров читают это поле. В конструкторе отчётов выбирайте поле 247.</p>
<p class="info">Формат значения: <b>ЮГ: А22; Радуга: Б3</b>. Новые подтверждения инвентаризации записывают адрес в родное поле товара. Для ранее подтверждённых ведомостей перенесите уже сохранённые ячейки кнопкой ниже. Проведённые ревизии остаются проведёнными, новая инвентаризация не требуется.</p>
<p class="<?=$fc_location_ready?'info':'note'?>"><?=$h($fc_location_schema['message']??'Проверка поля 247 не завершена.')?></p>
<div class="buttons">
<button type="button" class="btn btn-default" data-location-preview<?=$fc_location_ready?'':' disabled'?>>Проверить перенос</button>
<button type="button" class="btn btn-felice" data-location-migrate<?=$fc_location_ready?'':' disabled'?>>Перенести ячейки в поле 247</button>
<button type="button" class="btn btn-default" data-location-retry hidden>Продолжить после ошибки</button>
</div>
<p class="fc-help">Проверка показывает будущие изменения. Отличающиеся заполненные значения поля 247 сохраняются и показываются как конфликты. Чтобы оставить родное значение, проверьте его формат «Склад: Ячейка» и нажмите «Оставить поле 247» в строке товара. Для значения без склада, например «А22», сначала укажите склад в карточке товара, затем повторите проверку.</p>
<div class="fc-location-notice" data-location-notice role="status" aria-live="polite" hidden></div>
<div class="fc-location-progress" data-location-progress aria-live="polite" hidden></div>
<div class="fc-location-results" data-location-results hidden></div>
</div>
<style>
#fc-location-migration [hidden]{display:none!important}
#fc-location-migration .buttons{margin:12px 0}
#fc-location-migration .fc-location-notice{padding:10px 12px;margin:12px 0;border:1px solid #d8e2e8;border-radius:5px;background:#f4f8fa}
#fc-location-migration .fc-location-notice.is-error{background:#fff0f0;border-color:#e8bfc3;color:#98212c}
#fc-location-migration .fc-location-progress{font-size:13px;margin:10px 0;font-variant-numeric:tabular-nums}
#fc-location-migration .fc-location-results{max-height:480px;overflow:auto;border:1px solid #dfe4e8;margin-top:12px}
#fc-location-migration table{width:100%;border-collapse:collapse;min-width:650px;font-size:12px}
#fc-location-migration th,#fc-location-migration td{border-bottom:1px solid #e4e8eb;padding:9px 10px;vertical-align:top;text-align:left;overflow-wrap:anywhere;white-space:pre-wrap}
#fc-location-migration th{position:sticky;top:0;background:#f5f7f8;z-index:1;white-space:normal}
#fc-location-migration .fc-location-conflict,#fc-location-migration .fc-location-error{background:#fff7e6}
#fc-location-migration .fc-location-row-message{margin-top:5px;color:#66717b}
#fc-location-migration .fc-location-row-action{margin-top:7px}
#fc-location-migration .fc-location-table-note{padding:9px 10px;background:#f7f9fa;color:#66717b;font-size:12px}
</style>
<script>
(function($){
 'use strict';
 var host=$('#fc-location-migration');if(!host.length)return;
 var api=<?=json_encode(url_for('felice_catalog/catalog/api'),JSON_HEX_TAG|JSON_HEX_AMP|JSON_HEX_APOS|JSON_HEX_QUOT|JSON_UNESCAPED_SLASHES)?>,
     productBase=<?=json_encode(url_for('items/info','path=27-'),JSON_HEX_TAG|JSON_HEX_AMP|JSON_HEX_APOS|JSON_HEX_QUOT|JSON_UNESCAPED_SLASHES)?>,
     token=<?=json_encode($_SESSION['felice_catalog_token']??'',JSON_HEX_TAG|JSON_HEX_AMP|JSON_HEX_APOS|JSON_HEX_QUOT)?>,
     ready=<?=$fc_location_ready?'true':'false'?>;
 var busy=false,paused=false,mode='',cursor=0,sequence=0,records={},order=[],globalErrors=[],totals={processed:0,updated:0,unchanged:0,skipped:0,ready:0};
 var labels={ready:'Готово к переносу',same:'Уже совпадает',updated:'Записано в поле 247',unchanged:'Уже совпадает',conflict:'Конфликт',error:'Ошибка',kept:'Оставлено поле 247'};
 function escapeHtml(value){return String(value==null?'':value).replace(/[&<>"']/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
 function integer(value){return typeof value==='number'&&isFinite(value)&&Math.floor(value)===value&&value>=0}
 function attention(row){return row.status==='conflict'||row.status==='error'}
 function notice(text,error){host.find('[data-location-notice]').text(text).toggleClass('is-error',!!error).prop('hidden',false)}
 function controls(value){busy=value;host.find('[data-location-preview],[data-location-migrate],[data-location-keep]').prop('disabled',busy||!ready);host.find('[data-location-retry]').prop('hidden',!paused).prop('disabled',busy||!ready)}
 function summary(){var pending=order.filter(function(key){return attention(records[key])}).length+globalErrors.length;host.find('[data-location-progress]').text('Обработано: '+totals.processed+' · '+(mode==='preview'?'Готово к переносу: '+totals.ready:'Записано: '+totals.updated)+' · Уже совпадает: '+totals.unchanged+' · Требуют внимания: '+pending).prop('hidden',false);return pending}
 function render(){
  var normal=0,omitted=0,rows=[];order.forEach(function(key){var row=records[key];if(!attention(row)&&normal++>=100){omitted++;return}rows.push(row)});
  var html='<table><thead><tr><th>Товар</th><th>Сейчас в поле 247</th><th>Адрес для переноса</th><th>Результат</th></tr></thead><tbody>';
  rows.forEach(function(row){var pid=Number(row.product_id),status=Object.prototype.hasOwnProperty.call(labels,row.status)?row.status:'error';html+='<tr class="fc-location-'+status+'"><td><a target="_blank" rel="noopener" href="'+escapeHtml(productBase+pid)+'">#'+pid+' ↗</a></td><td>'+escapeHtml(row.current||'—')+'</td><td>'+escapeHtml(row.proposed||'—')+'</td><td>'+escapeHtml(labels[status])+(row.message?'<div class="fc-location-row-message">'+escapeHtml(row.message)+'</div>':'')+(status==='conflict'&&typeof row.current==='string'&&row.current.trim()!==''?'<div class="fc-location-row-action"><button type="button" class="btn btn-default btn-xs" data-location-keep="'+pid+'" '+(busy?'disabled':'')+'>Оставить поле 247</button></div>':'')+'</td></tr>'});
  globalErrors.forEach(function(message){html+='<tr class="fc-location-error"><td colspan="4">'+escapeHtml(message)+'</td></tr>'});
  if(!rows.length&&!globalErrors.length)html+='<tr><td colspan="4">Сохранённых ячеек для переноса нет.</td></tr>';
  html+='</tbody></table>'+(omitted?'<div class="fc-location-table-note">Показаны первые 100 строк без ошибок и все строки, требующие внимания. Скрыто обычных строк: '+omitted+'.</div>':'');host.find('[data-location-results]').html(html).prop('hidden',false);summary();
 }
 function storeRow(row){var key=String(row.product_id);if(!Object.prototype.hasOwnProperty.call(records,key))order.push(key);records[key]={product_id:row.product_id,current:row.current==null?'':String(row.current),proposed:row.proposed==null?'':String(row.proposed),status:String(row.status||'error'),message:row.message==null?'':String(row.message)}}
 function accept(data,after){
  if(!data||!integer(data.processed)||!integer(data.updated)||!integer(data.unchanged)||!integer(data.skipped)||!integer(data.next_after)||typeof data.has_more!=='boolean'||!Array.isArray(data.rows)||!Array.isArray(data.errors)||data.next_after<after||(data.has_more&&data.next_after<=after))throw new Error('Сервер вернул неполный результат. Продолжите с последней обработанной порции.');
  data.rows.forEach(function(row){if(!row||!integer(row.product_id)||!row.product_id||!Object.prototype.hasOwnProperty.call(labels,row.status))throw new Error('Сервер вернул некорректную строку. Повторите порцию.')});
  totals.processed+=data.processed;totals.updated+=data.updated;totals.unchanged+=data.unchanged;totals.skipped+=data.skipped;
  data.rows.forEach(function(row){storeRow(row);if(row.status==='ready')totals.ready++});
  data.errors.forEach(function(error){var pid=Number(error&&error.product_id),text=String(error&&error.message||'Не удалось обработать запись.');if(integer(pid)&&pid>0){var row=records[String(pid)]||{product_id:pid,current:'',proposed:''};if(row.status!=='conflict')row.status='error';row.message=text;storeRow(row)}else globalErrors.push(text)});
  cursor=data.next_after;render();return data.has_more;
 }
 function pause(message){paused=true;controls(false);notice(message+' Нажмите «Продолжить после ошибки».',true)}
 function requestBatch(run){
  if(!busy||run!==sequence)return;var after=cursor,op=mode==='preview'?'inventory_locations_preview':'inventory_locations_migrate';
  var request=mode==='preview'?$.getJSON(api,{op:op,after:after}):$.ajax({url:api,type:'POST',dataType:'json',data:{op:op,after:after,token:token}});
  request.done(function(data){if(run!==sequence)return;var more;try{more=accept(data,after)}catch(error){pause(error.message);return}if(more){notice(mode==='preview'?'Проверяем следующую порцию товаров…':'Переносим следующую порцию товаров…');setTimeout(function(){requestBatch(run)},0);return}paused=false;controls(false);var pending=summary();notice(mode==='preview'?'Проверка завершена. '+(pending?'Есть строки, требующие внимания.':'Можно перенести ячейки в поле 247.'):'Перенос завершён'+(pending?' частично. Разберите строки, требующие внимания.':'. Поле 247 доступно в карточках товаров и отчётах.'),pending>0)}).fail(function(xhr){if(run!==sequence)return;var text=xhr.responseJSON&&xhr.responseJSON.message||'Не удалось получить результат порции. Уже подтверждённые изменения сохранены.';pause(text)});
 }
 function start(nextMode){if(busy||!ready)return;mode=nextMode;cursor=0;paused=false;sequence++;records={};order=[];globalErrors=[];totals={processed:0,updated:0,unchanged:0,skipped:0,ready:0};host.find('[data-location-results]').empty().prop('hidden',true);controls(true);summary();notice(mode==='preview'?'Проверяем ячейки и заполнение поля 247…':'Переносим сохранённые ячейки в поле 247…');requestBatch(sequence)}
 host.on('click','[data-location-preview]',function(){start('preview')});
 host.on('click','[data-location-migrate]',function(){start('migrate')});
 host.on('click','[data-location-retry]',function(){if(busy||!ready||!paused)return;paused=false;controls(true);notice(mode==='preview'?'Продолжаем проверку…':'Продолжаем перенос…');requestBatch(sequence)});
 host.on('click','[data-location-keep]',function(){
  if(busy||!ready)return;var pid=Number($(this).attr('data-location-keep')),row=records[String(pid)];if(!row||row.status!=='conflict')return;
  controls(true);notice('Проверяем родное значение товара #'+pid+'…');
  $.ajax({url:api,type:'POST',dataType:'json',data:{op:'inventory_locations_keep_native',product_id:pid,expected_current:row.current,token:token}}).done(function(data){if(!data||Number(data.product_id)!==pid||data.status!=='kept'){notice('Не получено подтверждение для товара #'+pid+'. Повторите проверку переноса.',true);return}row.status='kept';row.message=String(data.message||'Родное значение сохранено.');render();notice(row.message)}).fail(function(xhr){notice(xhr.responseJSON&&xhr.responseJSON.message||'Не удалось подтвердить родное значение. Повторите действие.',true)}).always(function(){controls(false)});
 });
})(jQuery);
</script>
</section>

<section>
<h3>2. Поля, названия колонок и остатки</h3>
<p class="info">Здесь администратор задаёт источники и стандартные названия. Каждый пользователь может настроить видимость и порядок колонок прямо в каталоге: правой кнопкой мыши по строке заголовков таблицы. Там же размещается колонка «Корзина».</p>
<form method="post">
<input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="save">
<input type="hidden" name="cfg[product_entity]" value="27"><input type="hidden" name="cfg[legacy_category_entity]" value="25"><input type="hidden" name="cfg[legacy_category_name_field]" value="220"><input type="hidden" name="cfg[legacy_subcategory_entity]" value="26"><input type="hidden" name="cfg[legacy_subcategory_name_field]" value="224">
<div class="grid">
<div><label>Наименование</label><?php $selectField('name_field',$felice_catalog_setup_cfg['name_field'],$felice_catalog_setup_fields,false);?><div class="fc-help">Заголовок колонки:</div><input class="form-control" type="text" name="cfg[label_name]" value="<?php echo $h($felice_catalog_setup_cfg['label_name']);?>"></div>
<div><label>Артикул</label><?php $selectField('article_field',$felice_catalog_setup_cfg['article_field'],$felice_catalog_setup_fields);?><div class="fc-help">Заголовок колонки:</div><input class="form-control" type="text" name="cfg[label_article]" value="<?php echo $h($felice_catalog_setup_cfg['label_article']);?>"></div>
<div><label>Фото</label><?php $selectField('photo_field',$felice_catalog_setup_cfg['photo_field'],$felice_catalog_setup_fields);?></div>
<div><label>Изображение категории (сущность 25)</label><?php $selectField('category_image_field',$felice_catalog_setup_cfg['category_image_field'],$felice_catalog_setup_category_image_fields);?><div class="fc-help">Используется штатное поле изображения категории. Для вашей схемы автоматически определяется 25/1094. Оно передаётся в OpenCart как изображение категории.</div></div>
<div><label>Изображение подкатегории (сущность 26)</label><?php $selectField('subcategory_image_field',$felice_catalog_setup_cfg['subcategory_image_field'],$felice_catalog_setup_subcategory_image_fields);?><div class="fc-help">Для вашей схемы автоматически определяется штатное поле 26/1095. Если поле не выбрано, изображение OpenCart не меняется.</div></div>
<div><label>Производитель</label><?php $selectField('manufacturer_field',$felice_catalog_setup_cfg['manufacturer_field'],$felice_catalog_setup_fields);?><div class="fc-help">Заголовок колонки:</div><input class="form-control" type="text" name="cfg[label_manufacturer]" value="<?php echo $h($felice_catalog_setup_cfg['label_manufacturer']);?>"></div>
<div><label>Инвентаризация — единица поля 717 «Вес»</label><select class="form-control" name="cfg[inventory_weight_storage_unit]"><?php foreach([''=>'Не настроено (взвешивание отключено)','g'=>'Граммы (г)','kg'=>'Килограммы (кг)'] as $wu=>$caption):?><option value="<?=$h($wu)?>" <?=($felice_catalog_setup_cfg['inventory_weight_storage_unit']??'')===$wu?'selected':''?>><?=$h($caption)?></option><?php endforeach;?></select><div class="fc-help">Поле 27/717: <?=felice_catalog::inv_weight_schema()?'найдено':'не найдено или не поддерживает запись'?>. Укажите, в какой единице уже хранятся значения. В ведомости вес одной штуки и масса нетто всегда в граммах. Настройка не конвертирует ранее записанные значения.</div></div>
<div><label>Единица измерения для отображения остатков</label><?php $selectField('unit_field',$felice_catalog_setup_cfg['unit_field'],$felice_catalog_setup_fields);?><div class="fc-help">Для вашей текущей схемы: поле 27/246 «Единица измерения». Значение показывается рядом с остатком, отдельная колонка не создаётся.</div></div>
<div><label>Рекомендуемые товары для сайта</label><?php $selectField('recommended_products_field',$felice_catalog_setup_cfg['recommended_products_field'],$felice_catalog_setup_fields);?><div class="fc-help">Выберите поле сущности 27 типа «Сущность AJAX», которое ссылается на сущность 27. Можно выбрать несколько товаров. OpenCart получит их как штатные рекомендуемые товары в <code>product_related</code>.</div></div>
<div><label>Цена</label><?php $selectField('price_field',$felice_catalog_setup_cfg['price_field'],$felice_catalog_setup_fields);?><div class="fc-help">Заголовок колонки:</div><input class="form-control" type="text" name="cfg[label_price]" value="<?php echo $h($felice_catalog_setup_cfg['label_price']);?>"></div>
<div><label>Штатное поле «Категория»</label><?php $selectField('legacy_category_field',$felice_catalog_setup_cfg['legacy_category_field'],$felice_catalog_setup_fields);?><div class="fc-help">Для вашей схемы: 27/233 → сущность 25. Felice Catalog читает и записывает это поле напрямую.</div></div>
<div><label>Штатное поле «Подкатегория»</label><?php $selectField('legacy_subcategory_field',$felice_catalog_setup_cfg['legacy_subcategory_field'],$felice_catalog_setup_fields);?><div class="fc-help">Для вашей схемы: 27/237 → сущность 26. Отдельного назначения Felice Catalog больше нет.</div></div>
<div><label>Вкладка формы для новых характеристик</label><div class="form-control" style="height:auto;min-height:34px;background:#f6f8f9"><b>Технические данные</b> · автоматически</div><div class="fc-help">Новые характеристики из Felice Catalog всегда создаются как штатные поля сущности 27 во вкладке «Технические данные». Ручной выбор вкладки больше не используется.</div></div>
</div>
<br>
<div class="grid">
<div class="stockbox"><h4>Складская колонка №1</h4>
<label>Заголовок</label><input class="form-control" type="text" name="cfg[label_stock1]" value="<?php echo $h($felice_catalog_setup_cfg['label_stock1']);?>">
<label style="margin-top:8px">Поле отображения / права</label><?php $selectField('stock_field_1',$felice_catalog_setup_cfg['stock_field_1'],$felice_catalog_setup_fields);?>
<label style="margin-top:8px">Физический остаток</label><?php $selectField('stock1_onhand_field',$felice_catalog_setup_cfg['stock1_onhand_field'],$felice_catalog_setup_fields);?>
<label style="margin-top:8px">Резерв</label><?php $selectField('stock1_reserved_field',$felice_catalog_setup_cfg['stock1_reserved_field'],$felice_catalog_setup_fields);?>
<div class="fc-help">Если указано поле резерва, показывается «физический остаток − резерв». Если резерв = «не использовать», показывается физический остаток.</div>
</div>
<div class="stockbox"><h4>Складская колонка №2</h4>
<label>Заголовок</label><input class="form-control" type="text" name="cfg[label_stock2]" value="<?php echo $h($felice_catalog_setup_cfg['label_stock2']);?>">
<label style="margin-top:8px">Поле отображения / права</label><?php $selectField('stock_field_2',$felice_catalog_setup_cfg['stock_field_2'],$felice_catalog_setup_fields);?>
<label style="margin-top:8px">Физический остаток</label><?php $selectField('stock2_onhand_field',$felice_catalog_setup_cfg['stock2_onhand_field'],$felice_catalog_setup_fields);?>
<label style="margin-top:8px">Резерв</label><?php $selectField('stock2_reserved_field',$felice_catalog_setup_cfg['stock2_reserved_field'],$felice_catalog_setup_fields);?>
<div class="fc-help">Для вашей текущей схемы по умолчанию: 718−968 и 965−969. Это тот же принцип, что используется в AVK/ZAKUP.</div>
</div>
</div>
<br>
<div class="info"><b>0.10.26 — фильтр положительного остатка в прайсе.</b> Новая персональная настройка «Только товары с положительным свободным остатком» применяется ко всем способам подбора: категории, строка поиска, потоварный подбор и PDF. Свободный остаток считается после резервов; достаточно положительного остатка на складе Юг или Радуга.</div>
<div class="info"><b>0.10.26 — восстановление проблемных JPG.</b> Обычные JPEG/PNG/GIF передаются Dompdf как локальные файлы. Если PHP не распознаёт JPEG, модуль последовательно пробует PHP Imagick и системный ImageMagick <code>magick/convert</code>, безопасно без shell. Если восстановление невозможно, журнал показывает размер, MIME, доступность декодеров и сообщение ImageMagick.</div>
<div class="info"><b>0.10.26 — склады без жёсткого лимита.</b> Все созданные склады из сущности 29 автоматически появляются в персональной настройке колонок каталога (ПКМ по заголовкам). Старые колонки «Юг» и «Радуга» сохранены для совместимости; новые склады рассчитываются по движениям 30 и резервам 37, без создания отдельных полей 27 для каждого склада.</div>
<br>
<h4>Удаление и связанные записи</h4>
<div class="note"><b>Опасная операция.</b> Felice Catalog сначала показывает все найденные ссылки на товар. Замена товара доступна отдельно. Каскадное удаление разрешается только для сущностей из списка ниже и только пользователям со специальным правом.</div>
<label>Сущности, записи которых разрешено удалять вместе с товаром (ID через запятую)</label><input class="form-control" type="text" name="cfg[safe_delete_entities]" value="<?php echo $h($felice_catalog_setup_cfg['safe_delete_entities']);?>"><div class="fc-help">По умолчанию: 30 «Движения по складам», 32 «Товары в накладной», 37 «Позиции заказа». Любая ссылка из другой сущности блокирует каскадное удаление и требует замены.</div>
<br><button class="btn btn-primary" type="submit"><i class="fa fa-save"></i> Сохранить поля и колонки</button>
</form>
</section>

<section>
<h3>3. Пункт меню «Номенклатура»</h3>
<form method="post"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="save">
<?php foreach(array('product_entity','name_field','article_field','photo_field','manufacturer_field','unit_field','price_field','stock_field_1','stock_field_2','stock1_onhand_field','stock1_reserved_field','stock2_onhand_field','stock2_reserved_field','legacy_category_field','legacy_subcategory_field','legacy_category_entity','legacy_category_name_field','legacy_subcategory_entity','legacy_subcategory_name_field','label_name','label_article','label_manufacturer','label_price','label_stock1','label_stock2','safe_delete_entities') as $k):?><input type="hidden" name="cfg[<?php echo $h($k);?>]" value="<?php echo $h($felice_catalog_setup_cfg[$k]);?>"><?php endforeach;?>
<div class="grid">
<div><label>Как открывать каталог</label><select class="form-control" name="cfg[menu_mode]"><option value="native"<?php echo $felice_catalog_setup_cfg['menu_mode']==='native'?' selected':'';?>>Штатный пункт «Номенклатура» → Felice Catalog (рекомендуется)</option><option value="before"<?php echo $felice_catalog_setup_cfg['menu_mode']==='before'?' selected':'';?>>Отдельный пункт перед штатной «Номенклатурой»</option><option value="after"<?php echo $felice_catalog_setup_cfg['menu_mode']==='after'?' selected':'';?>>Отдельный пункт после штатной «Номенклатуры»</option><option value="end"<?php echo $felice_catalog_setup_cfg['menu_mode']==='end'?' selected':'';?>>Отдельный пункт в обычном меню плагинов</option></select><div class="fc-help">В режиме «штатный пункт» ссылка сущности 27 в меню CRM открывает Felice Catalog. Из самого каталога остаётся ссылка на штатный список.</div></div>
<div><label>Название отдельного пункта</label><input class="form-control" type="text" name="cfg[menu_title]" value="<?php echo $h($felice_catalog_setup_cfg['menu_title']);?>"></div>
</div><br><button class="btn btn-primary" type="submit"><i class="fa fa-save"></i> Сохранить меню</button></form>
</section>

<section>
<h3>4. Права Felice Catalog</h3>
<p class="info">Администратор CRM (группа 0) всегда имеет все права. Права Felice Catalog дополняют штатные права сущности 27 и не расширяют скрытые поля. Например, «Редактирование карточек» всё равно требует штатного права Update на номенклатуру.</p>
<?php if(!felice_catalog::table_exists(felice_catalog::TABLE_ACCESS)):?>
<div class="alert alert-warning">Таблица прав ещё не создана. Нажмите «Обновить / проверить структуру 0.10.38» в разделе 1.</div>
<?php elseif(!$felice_catalog_setup_groups):?>
<div class="alert alert-info">Группы пользователей в app_access_groups не найдены. Администратор продолжит иметь полный доступ.</div>
<?php else:?>
<form method="post"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="save_access">
<div style="overflow:auto"><table class="fc-access"><thead><tr><th>Группа пользователей</th><?php foreach($felice_catalog_setup_permissions as $key=>$label):?><th title="<?php echo $h($label);?>"><div class="perm-title"><?php echo $h($label);?></div></th><?php endforeach;?></tr></thead><tbody>
<?php foreach($felice_catalog_setup_groups as $gid=>$gname):$r=$felice_catalog_setup_access[$gid];?><tr><td><b><?php echo $h($gname);?></b><br><small>ID <?php echo (int)$gid;?></small></td><?php foreach($felice_catalog_setup_permissions as $key=>$label):?><td><input type="checkbox" name="access[<?php echo (int)$gid;?>][<?php echo $h($key);?>]" value="1"<?php echo !empty($r[$key])?' checked':'';?>></td><?php endforeach;?></tr><?php endforeach;?>
</tbody></table></div><br><button class="btn btn-primary" type="submit"><i class="fa fa-shield"></i> Сохранить права</button></form>
<?php endif;?>
</section>

<section>
<h3>5. Felice Integration 3.0 — контрагенты и интернет-заказы</h3>
<div class="info"><b>CRM является главным справочником контрагентов.</b> OpenCart получает покупателей из сущности 33. Интернет-заказы OpenCart возвращаются в сущность 36 «Заказы» и 37 «Позиции заказа». Связи и защита от дублей хранятся в служебных таблицах интеграции.</div>
<form method="post"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="save">
<input type="hidden" name="cfg[product_entity]" value="27">
<div class="grid3">
<div><h4>Контрагент 33</h4>
<label>Название / ФИО</label><?php $selectField('customer_name_field',$felice_catalog_setup_cfg['customer_name_field'],$felice_catalog_setup_customer_fields);?>
<label>Email</label><?php $selectField('customer_email_field',$felice_catalog_setup_cfg['customer_email_field'],$felice_catalog_setup_customer_fields);?>
<label>Телефон</label><?php $selectField('customer_phone_field',$felice_catalog_setup_cfg['customer_phone_field'],$felice_catalog_setup_customer_fields);?>
<label>Имя (необязательно)</label><?php $selectField('customer_firstname_field',$felice_catalog_setup_cfg['customer_firstname_field'],$felice_catalog_setup_customer_fields);?>
<label>Фамилия (необязательно)</label><?php $selectField('customer_lastname_field',$felice_catalog_setup_cfg['customer_lastname_field'],$felice_catalog_setup_customer_fields);?>
<label>Адрес</label><?php $selectField('customer_address_field',$felice_catalog_setup_cfg['customer_address_field'],$felice_catalog_setup_customer_fields);?>
<label>Город</label><?php $selectField('customer_city_field',$felice_catalog_setup_cfg['customer_city_field'],$felice_catalog_setup_customer_fields);?>
<label>Индекс</label><?php $selectField('customer_postcode_field',$felice_catalog_setup_cfg['customer_postcode_field'],$felice_catalog_setup_customer_fields);?>
<label>Скидка, %</label><?php $selectField('customer_discount_field',$felice_catalog_setup_cfg['customer_discount_field'],$felice_catalog_setup_customer_fields);?>
</div>
<div><h4>Заказ 36</h4>
<label>Контрагент</label><?php $selectField('order_customer_field',$felice_catalog_setup_cfg['order_customer_field'],$felice_catalog_setup_order_fields);?>
<label>Номер интернет-заказа</label><?php $selectField('order_number_field',$felice_catalog_setup_cfg['order_number_field'],$felice_catalog_setup_order_fields);?>
<label>Итог</label><?php $selectField('order_total_field',$felice_catalog_setup_cfg['order_total_field'],$felice_catalog_setup_order_fields);?>
<label>Доставка</label><?php $selectField('order_delivery_field',$felice_catalog_setup_cfg['order_delivery_field'],$felice_catalog_setup_order_fields);?>
<label>Оплата</label><?php $selectField('order_payment_field',$felice_catalog_setup_cfg['order_payment_field'],$felice_catalog_setup_order_fields);?>
<label>Комментарий</label><?php $selectField('order_comment_field',$felice_catalog_setup_cfg['order_comment_field'],$felice_catalog_setup_order_fields);?>
<label>Адрес доставки</label><?php $selectField('order_address_field',$felice_catalog_setup_cfg['order_address_field'],$felice_catalog_setup_order_fields);?>
</div>
<div><h4>Позиция заказа 37</h4>
<label>Товар</label><?php $selectField('order_line_product_field',$felice_catalog_setup_cfg['order_line_product_field'],$felice_catalog_setup_order_line_fields,false);?>
<label>Количество</label><?php $selectField('order_line_qty_field',$felice_catalog_setup_cfg['order_line_qty_field'],$felice_catalog_setup_order_line_fields,false);?>
<label>Базовая цена</label><?php $selectField('order_line_base_price_field',$felice_catalog_setup_cfg['order_line_base_price_field'],$felice_catalog_setup_order_line_fields,false);?>
<label>Цена клиенту</label><?php $selectField('order_line_sale_price_field',$felice_catalog_setup_cfg['order_line_sale_price_field'],$felice_catalog_setup_order_line_fields);?>
<label>Скидка</label><?php $selectField('order_line_discount_field',$felice_catalog_setup_cfg['order_line_discount_field'],$felice_catalog_setup_order_line_fields);?>
<div class="fc-help">Для вашей AVK-схемы по умолчанию: 602 товар, 606 количество, 607 базовая цена, 622 цена клиенту, 624 скидка.</div>
</div></div>
<br><button class="btn btn-primary" type="submit"><i class="fa fa-save"></i> Сохранить интеграцию</button>
</form>
</section>

<section>
<h3>6. Единый API CRM → OpenCart</h3>
<div class="info"><b>Никакой ручной карты ID характеристик для сайта больше не требуется.</b><br>Felice Catalog публикует защищённый JSON API. OpenCart получает из него список штатных полей 27, назначенных категориям/подкатегориям Felice Catalog, признаки «Фильтр», порядок и реальные значения товаров. Новое штатное поле, назначенное папке, автоматически становится доступно сайту после обычной синхронизации.<br><br><b>0.10.9:</b> каталог, контрагенты и интернет-заказы работают через единый endpoint; публичный адрес по-прежнему вынесен из <code>/plugins</code> в корень CRM. Это сохраняет серверный запрет прямого доступа к PHP-файлам плагинов и устраняет Apache HTTP 403.</div>
<?php if(!empty($felice_catalog_site_sync_status['installed'])):?>
<div class="alert alert-success" style="margin-top:12px"><b>Endpoint установлен.</b> Путь: <code><?php echo $h($felice_catalog_site_sync_status['path']);?></code></div>
<?php else:?>
<div class="alert alert-warning" style="margin-top:12px"><b>Endpoint в корне CRM ещё не установлен.</b> Старый адрес <code>/plugins/felice_catalog/public_sync.php</code> на защищённых серверах возвращает HTTP 403. Установите мост ниже; открывать каталог <code>/plugins</code> через Apache не требуется.</div>
<form method="post" style="margin-top:10px"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="install_site_endpoint"><button class="btn btn-warning" type="submit"><i class="fa fa-wrench"></i> Установить endpoint в корень CRM</button></form>
<?php endif;?>
<form method="post" style="margin-top:14px"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="save_site_sync">
<div class="form-group"><label><input type="checkbox" name="site_sync_enabled" value="1"<?php echo !empty($felice_catalog_setup_cfg['site_sync_enabled'])?' checked':'';?>> Разрешить защищённую синхронизацию характеристик с сайтом</label></div>
<div class="grid">
<div><label>Endpoint для OpenCart</label><input class="form-control" type="text" readonly value="<?php echo $h($felice_catalog_site_sync_endpoint);?>"><div class="fc-help">В OpenCart укажите этот адрес в настройке «Felice Catalog API».</div></div>
<div><label>Токен</label><input class="form-control" type="text" readonly value="<?php echo $h($felice_catalog_setup_cfg['site_sync_token']);?>"><div class="fc-help">Секрет хранится только в CRM и настройках OpenCart. Не добавляйте его в URL.</div></div>
</div><br><button class="btn btn-primary" type="submit"><i class="fa fa-save"></i> Сохранить доступ сайта</button></form>
<form method="post" style="margin-top:10px" onsubmit="return confirm('Создать новый токен? Старый перестанет работать сразу, его нужно будет заменить в OpenCart.');"><input type="hidden" name="token" value="<?php echo $h($_SESSION['felice_catalog_setup_token']);?>"><input type="hidden" name="setup_action" value="regenerate_site_token"><button class="btn btn-default" type="submit"><i class="fa fa-key"></i> Создать новый токен</button></form>
<div class="note" style="margin-top:14px"><b>Что получает сайт:</b> структуру назначенных характеристик, их значения у запрошенных товаров, а также штатное дерево категорий/подкатегорий и метаданные назначенных изображений групп. Запись в CRM разрешена только для операции импорта интернет-заказов OpenCart; остальные каталоговые операции остаются read-only. Запросы без токена отклоняются. За один запрос отдаётся не более 500 товаров.</div>
</section>
<section><h3>7. Штатные характеристики</h3><div class="info"><b>Felice Catalog является только интерфейсной надстройкой.</b><br>Категории читаются из 25/26. Товар находится в папке по 27/233 и 27/237. Характеристика — это штатное поле сущности 27, а её значение хранится прямо в карточке товара.<br><br>Признак «использовать в фильтрах» и назначение поля папке являются настройкой представления. Само значение характеристики не дублируется. Felice Integration 3.0 получает эту карту автоматически через endpoint выше, создаёт ЧПУ для групп и при наличии настроенных полей переносит изображения категорий/подкатегорий.</div></section>
<section><h3>8. Вход в каталог</h3><p><a class="btn btn-felice" href="<?php echo $h(url_for('felice_catalog/catalog/index'));?>"><i class="fa fa-folder-open"></i> Открыть Номенклатуру Felice</a></p></section>
</div>
