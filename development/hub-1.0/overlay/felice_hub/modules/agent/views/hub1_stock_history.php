<?php
// FELICE HUB 1.0: read-only page navigation inside a stored, authorized case.
// This include is not an action form, API endpoint, or approval control.
$hub1History=is_array($sr['hub1_inventory_history']??null)?$sr['hub1_inventory_history']:[];
if(($hub1History['schema']??'')==='felice.hub1.stock_history_ui.v1'&&
   ($hub1History['source']??'')==='app_entity_30'&&
   !empty($hub1History['read_only'])&&empty($hub1History['can_execute'])):
    $hub1Rows=array_values(array_filter((array)($hub1History['rows']??[]),'is_array'));
    $hub1Rows=array_slice($hub1Rows,0,220);
    $hub1PageSize=20;
    $hub1TotalPages=max(1,(int)ceil(count($hub1Rows)/$hub1PageSize));
    // Static code, no dynamic business values interpolated into event handlers.
    $hub1Pager='(function(b,d){var r=b.closest("[data-hub1-history]");if(!r)return;'.
        'var total=Number(r.getAttribute("data-hub1-total"));'.
        'var size=Number(r.getAttribute("data-hub1-size"));'.
        'var p=Number(r.getAttribute("data-hub1-page"));'.
        'if(!total||!size)return;p=Math.min(total-1,Math.max(0,p+d));'.
        'r.setAttribute("data-hub1-page",String(p));'.
        'r.querySelectorAll("tr[data-hub1-row]").forEach(function(row,i){row.hidden=Math.floor(i/size)!==p;});'.
        'var label=r.querySelector("[data-hub1-label]");if(label)label.textContent=(p+1)+" / "+total;'.
        'var prev=r.querySelector("[data-hub1-prev]");if(prev)prev.disabled=p===0;'.
        'var next=r.querySelector("[data-hub1-next]");if(next)next.disabled=p===total-1;'.
        '})(this,';
?>
<section class="felice-hub1-history" data-hub1-history="1"
         data-hub1-page="0" data-hub1-size="<?php echo $hub1PageSize;?>"
         data-hub1-total="<?php echo $hub1TotalPages;?>">
<details class="felice-management-checks" open>
<summary>Движения товаров из CRM · <?php echo count($hub1Rows);?> записей на текущей странице анализа</summary>
<?php if($hub1Rows):?>
<div class="table-responsive"><table class="table table-striped table-condensed">
<thead><tr><th>Дата</th><th>ID</th><th>Товар / артикул</th><th>Операция</th><th>Со склада</th><th>На склад</th><th>Количество</th><th>Документы</th></tr></thead>
<tbody>
<?php foreach($hub1Rows as $i=>$row):
    $invoices=implode(', ',array_map('strval',array_slice((array)($row['invoices']??[]),0,5)));
    $orders=implode(', ',array_map('strval',array_slice((array)($row['orders']??[]),0,5)));
?>
<tr data-hub1-row="1"<?php if($i>=$hub1PageSize)echo ' hidden';?>>
<td><?php echo felice080_e((string)($row['date']??''));?></td>
<td><?php echo (int)($row['movement_id']??0);?></td>
<td><strong><?php echo felice080_e((string)($row['product']??''));?></strong>
<?php if(!empty($row['article'])):?><small class="text-muted"><?php echo felice080_e((string)$row['article']);?></small><?php endif;?></td>
<td><?php echo felice080_e((string)($row['kind']??''));?><?php if(!empty($row['operation']))echo ' · '.felice080_e((string)$row['operation']);?></td>
<td><?php echo felice080_e((string)($row['from']??''));?></td>
<td><?php echo felice080_e((string)($row['to']??''));?></td>
<td><?php echo felice080_e((string)($row['quantity']??''));?> <?php echo felice080_e((string)($row['unit']??''));?></td>
<td><?php if($invoices!=='')echo 'Накладные: '.felice080_e($invoices);?>
<?php if($orders!=='')echo ' Заказы: '.felice080_e($orders);?></td>
</tr>
<?php endforeach;?></tbody></table></div>
<?php if($hub1TotalPages>1):?><div class="felice-management-buttons" style="display:flex;gap:8px;align-items:center;margin:10px 0">
<button type="button" class="btn btn-default btn-sm" data-hub1-prev="1" disabled
  onclick="<?php echo felice080_e($hub1Pager.'-1)');?>">Предыдущая</button>
<span aria-live="polite" data-hub1-label="1">1 / <?php echo $hub1TotalPages;?></span>
<button type="button" class="btn btn-default btn-sm" data-hub1-next="1"
  onclick="<?php echo felice080_e($hub1Pager.'1)');?>">Следующая</button>
</div><?php endif;?>
<?php else:?><p class="text-muted">В выбранной части истории движений записей нет.</p><?php endif;?>
<?php if(!empty($hub1History['limited_on_screen'])):?><p class="text-muted">В сохранённом анализе имеются другие строки; отображение этой карточки ограничено.</p><?php endif;?>
<?php if(!empty($hub1History['has_more_in_source'])):?>
<p class="text-muted">В CRM есть следующая порция движений после ID <?php
    $next=0;foreach((array)($hub1History['pages']??[]) as $p){if(!empty($p['has_more'])&&is_int($p['next_after_id']??null)){$next=$p['next_after_id'];break;}}
    echo $next;?>. Текущая карточка показывает только загруженную порцию.</p>
<?php endif;?>
<p class="text-muted">Данные взяты из существующих складских записей CRM. Просмотр не изменяет товары, заказы и закупки.</p>
</details>
</section>
<?php endif;?>