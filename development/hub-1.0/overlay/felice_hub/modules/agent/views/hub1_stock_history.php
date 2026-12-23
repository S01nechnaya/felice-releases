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
    $hub1NextCursor=null;
    foreach((array)($hub1History['pages']??[]) as $p){
        if(!empty($p['has_more'])&&is_int($p['next_after_id']??null)&&$p['next_after_id']>0){
            $hub1NextCursor=$p['next_after_id'];break;
        }
    }
    // A compact card may hide already analysed rows. Start the read-only
    // continuation immediately after the displayed rows, without a gap.
    $hub1DisplayCursor=$hub1History['display_next_after_id']??null;
    if(is_int($hub1DisplayCursor)&&$hub1DisplayCursor>0){
        $hub1NextCursor=$hub1DisplayCursor;
    }
    $hub1Job=(int)($jobId??0);
    $hub1ScopeHash=(string)($hub1History['scope_hash']??'');
    $hub1CanFetch=(!empty($canAsk)&&$hub1Job>0&&is_string($csrf??null)&&$csrf!==''&&
        is_int($hub1NextCursor)&&count((array)($hub1History['periods']??[]))===1&&
        preg_match('/^[a-f0-9]{64}$/D',$hub1ScopeHash));
    // Signature key is server-only and stored in CRM session, NOT the visible CSRF token.
    if($hub1CanFetch && isset($_SESSION) && is_array($_SESSION)){
        if(!is_string($_SESSION['felice_hub1_stock_paging_key']??null)||
           !preg_match('/^[a-f0-9]{64}$/D',$_SESSION['felice_hub1_stock_paging_key'])){
            $_SESSION['felice_hub1_stock_paging_key']=bin2hex(random_bytes(32));
        }
        $hub1Proof=hash_hmac('sha256',implode('|',[
            (int)($app_user['id']??0),$hub1Job,$hub1ScopeHash,$hub1NextCursor]),
            $_SESSION['felice_hub1_stock_paging_key']);
    }else{$hub1Proof='';$hub1CanFetch=false;}
    $hub1PageUrl=$hub1CanFetch?url_for('felice_hub/agent/index'):'';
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
         data-hub1-endpoint="<?php echo felice080_e($hub1PageUrl);?>"
         data-hub1-job="<?php echo $hub1Job;?>"
         data-hub1-cursor="<?php echo $hub1CanFetch?$hub1NextCursor:0;?>"
         data-hub1-proof="<?php echo felice080_e($hub1Proof);?>"
         data-hub1-csrf="<?php echo $hub1CanFetch?felice080_e($csrf):'';?>"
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
<?php if($hub1CanFetch):?>
<div class="felice-management-buttons" style="margin:10px 0">
<button type="button" class="btn btn-default btn-sm" data-hub1-load="1">Загрузить следующие 50 движений из CRM</button>
<span class="text-muted" role="status" aria-live="polite" data-hub1-status="1"></span>
</div>
<?php elseif(!empty($hub1History['has_more_in_source'])||!empty($hub1History['limited_on_screen'])):?><p class="text-muted">Для продолжения истории выберите один период и откройте исходный вопрос с правами доступа к Аналитику продаж.</p><?php endif;?>
<p class="text-muted">Данные взяты из существующих складских записей CRM. Просмотр не изменяет товары, заказы и закупки.</p>
<?php
$hub1Signals=array_values(array_filter((array)($sr['hub1_native_product_warehouse_signals']??[]),'is_array'));
$hub1Groups=array_values(array_filter((array)($sr['hub1_native_group_totals']??[]),'is_array'));
$hub1Cell=static function($v){return felice080_e(is_scalar($v)?(string)$v:'—');};

$hub1Idle=(array)($sr['hub1_native_idle_catalog']??[]);
if(!empty($hub1Idle['pages'])):?>
<details class="felice-management-checks">
<summary>Номенклатура без датированных движений · <?php echo count((array)($hub1Idle['rows']??[]));?></summary>
<p class="text-muted">Выборка охватывает выбранные товары либо товары с ненулевым/неизвестным остатком или положительным критическим порогом. Текущий остаток из карточки товара CRM (27), а не остаток на конец выбранного периода. Полное чтение датированных движений само по себе не доказывает наличие товара на протяжении всего периода. Нулевой прогноз показывается только при достаточной истории и положительном независимо прочитанном начальном остатке по формуле CRM. Это не количество заказа.</p>
<?php foreach((array)$hub1Idle['pages'] as $p):?>
<p><?php echo $hub1Cell($p['period']['from']??null);?> — <?php echo $hub1Cell($p['period']['to']??null);?>: <?php echo !empty($p['catalog_complete'])?'Выборка номенклатуры прочитана полностью':'Выборка номенклатуры прочитана не полностью';?>; строк проверено <?php echo $hub1Cell($p['rows_scanned']??null);?>
<?php if(!empty($p['reason'])):?> · <?php echo $hub1Cell($p['reason']);?><?php endif;?>
<?php if(!empty($p['next_after_id'])):?> · Последний ID <?php echo $hub1Cell($p['next_after_id']);?><?php endif;?>
<?php if(!empty($p['missing_requested_products'])):?> · Не найдены товары №<?php echo $hub1Cell(implode(', ',(array)$p['missing_requested_products']));?><?php endif;?></p>
<?php endforeach;?>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар / артикул</th><th>Склад / период</th><th>Текущий остаток</th><th>Критический остаток</th><th>Сигнал</th><th>Исторический остаток / обороты</th><th>Прогноз 14 / 30 дн.</th></tr></thead><tbody>
<?php foreach((array)($hub1Idle['rows']??[]) as $s):
$idleLabels=['below_critical'=>'Ниже критического остатка','negative_stock'=>'Отрицательный остаток','positive_stock_without_dated_movement'=>'Проверить запас без датированных движений'];?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?> · <?php echo $hub1Cell($s['article']??null);?> · №<?php echo $hub1Cell($s['product_id']??null);?></td>
<td><?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php echo $hub1Cell($s['stock_quantity']??null);?> <?php echo !empty($s['unit_resolved'])?$hub1Cell($s['unit']??null):'единица не установлена';?></td>
<td><?php echo $hub1Cell($s['critical_stock']??null);?></td>
<td><?php echo $hub1Cell($idleLabels[$s['candidate']??'']??'Недостаточно данных для сигнала');?></td>
<td><?php $idleTurn=(array)($s['historical_turnover']??[]);
if($idleTurn):?>Начало / конец: <?php echo $hub1Cell($idleTurn['opening_quantity']??null);?> / <?php echo $hub1Cell($idleTurn['closing_quantity']??null);?>; обороты: <?php echo $hub1Cell($idleTurn['turns']??null);?>
<?php else:
$idleTurnReasons=['zero_average_historical_balance'=>'Нет положительного исторического остатка',
'negative_historical_balance'=>'Отрицательный исторический остаток',
'opening_read_incomplete'=>'Начальный остаток прочитан не полностью',
'opening_read_unavailable'=>'Не удалось прочитать начальный остаток',
'opening_quantity_or_date_invalid'=>'Некорректное количество или дата до периода',
'movement_quantity_unit_or_kind_invalid'=>'Не установлена единица измерения'];
echo $hub1Cell($idleTurnReasons[$s['historical_turnover_reason']??'']??'Исторический остаток не установлен');endif;?></td>
<td><?php if(!empty($s['forecast'])):?><?php echo $hub1Cell($s['forecast']['expected_14d']??null);?> / <?php echo $hub1Cell($s['forecast']['expected_30d']??null);?> <?php echo $hub1Cell($s['unit']??null);?>
<?php else:?>Не рассчитан<?php endif;?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
if($hub1Signals):?>
<details class="felice-management-checks">
<summary>Расход, прогноз и запас по товарам · <?php echo count($hub1Signals);?></summary>
<p class="text-muted">Запас в днях и разрыв прогноза относительно текущего остатка без закупок и сроков поставки — не историческая оборачиваемость и не количество заказа. ABC — по количеству выдач клиентам за 28+ дней, отдельно по складу, периоду и единице, только по товарам выбранной истории (не денежный оборот и не весь каталог); границы 80/95%, одинаковые количества в одном классе. XYZ: вариация недельного расхода, минимум 8 полных недель; X ≤ 10%, Y ≤ 25%, Z &gt; 25%.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар</th><th>Склад / период</th><th>Расход</th><th>Текущий остаток</th><th>Запас, дней</th><th>Разрыв 14 / 30 дн.</th><th>ABC</th><th>XYZ</th><th>Изменение двух последних известных цен прихода</th></tr></thead><tbody>
<?php foreach($hub1Signals as $s):?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?></td>
<td><?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php echo $hub1Cell($s['sale_issue_units_observed']??null);?> <?php echo $hub1Cell($s['unit']??null);?><?php if(empty($s['read_complete'])||empty($s['data_quality']['valid_for_forecast']))echo ' (наблюдаемая часть)';?></td>
<td><?php echo $hub1Cell($s['stock_quantity']??null);?></td><td><?php echo $hub1Cell($s['stock_coverage_days']??null);?></td>
<td><?php echo $hub1Cell($s['forecast_stock_gap_14d']??null);?> / <?php echo $hub1Cell($s['forecast_stock_gap_30d']??null);?></td>
<td><?php if(isset($s['abc']['class'])):?>
<?php echo $hub1Cell($s['abc']['class']);?> · <?php echo $hub1Cell($s['abc']['quantity_share_percent']??null);?>%
<small class="text-muted">(<?php echo $hub1Cell($s['abc']['cohort_product_count']??null);?> поз.; <?php echo $hub1Cell($s['abc']['cohort_customer_issue_quantity']??null);?> <?php echo $hub1Cell($s['abc']['unit']??null);?><?php if(!empty($s['abc']['filtered_products']))echo '; выбранные товары';?>)</small>
<?php else:
    $abcReasons=['fewer_than_28_days'=>'менее 28 дней','no_positive_customer_issue'=>'нет выдач клиентам',
        'complete_valid_comparable_history_required'=>'нужна полная корректная история сопоставимых товаров'];
    echo $hub1Cell($abcReasons[$s['abc_reason']??'']??null);
endif;?></td>
<td><?php echo $hub1Cell($s['xyz']['class']??null);?><?php if(isset($s['xyz']['complete_weeks']))echo ' · '.$hub1Cell($s['xyz']['complete_weeks']).' нед.';?></td>
<td><?php if(isset($s['receipt_price_change']['change_percent']))echo $hub1Cell($s['receipt_price_change']['change_percent']).'% (№'.$hub1Cell($s['receipt_price_change']['previous']['movement_id']??null).' → №'.$hub1Cell($s['receipt_price_change']['latest']['movement_id']??null).')';else echo '—';?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
if($hub1Signals):?>
<details class="felice-management-checks">
<summary>Условная потребность в пополнении и проверка прогноза</summary>
<p class="text-muted">Потребность за 14 / 30 дней = прогноз расхода + критический остаток − текущий остаток (не ниже нуля), при отсутствии новых поступлений. Это не количество заказа. Дата заказа требует срока новой поставки; планы закупок не считаются фактически неполученным товаром.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар / склад / период</th><th>Потребность 14 / 30</th><th>До снижения ниже порога, дней</th><th>Проект закупки (30 дней)</th><th>Ограничения</th><th>Проверка прогноза на истории</th></tr></thead><tbody>
<?php foreach($hub1Signals as $s):
$p=(array)($s['replenishment_scenario']??[]);
$reasons=['supplier_lead_time_missing'=>'Неизвестен срок новой поставки','purchase_context_incomplete'=>'Закупочный контекст неполный','open_purchase_plan_needs_reconciliation'=>'Необходимо сверить открытые закупки','complete_valid_forecast_required'=>'Нет полного корректного прогноза','stock_or_threshold_unknown_or_invalid'=>'Неизвестен или некорректен остаток либо порог','negative_customer_demand'=>'Некорректный отрицательный расход','purchase_snapshot_date_or_completed_history_required'=>'Нет даты текущего расчёта или история включает незавершённый день','no_projected_30d_shortage'=>'Нет прогнозируемой потребности за 30 дней']; ?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?> · <?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php echo $hub1Cell($p['required_to_keep_threshold_14d']??null);?> / <?php echo $hub1Cell($p['required_to_keep_threshold_30d']??null);?> <?php echo $hub1Cell($s['unit']??null);?></td>
<td><?php echo $hub1Cell($p['days_until_below_threshold']??null);?></td>
<td><?php if(isset($p['purchase_quantity'])):?>
<div><?php echo $hub1Cell($p['purchase_quantity']);?> <?php echo $hub1Cell($s['unit']??null);?> · заказать <?php echo $hub1Cell($p['order_date']??null);?></div>
<div>Расчётное поступление <?php echo $hub1Cell($p['expected_receipt_date']??null);?>; срок <?php echo $hub1Cell($p['supplier_lead_time_days']??null);?> дней (ввод пользователя).</div>
<?php if(!empty($p['threshold_breach_before_receipt'])):?>До поступления прогнозируется снижение ниже порога.<?php endif;?>
<?php else:?>—<?php endif;?></td>
<td><?php foreach((array)($p['reasons']??[]) as $reason)echo '<div>'.$hub1Cell($reasons[$reason]??$reason).'</div>';?></td>
<td><?php $tests=(array)($s['forecast']['backtests']??[]);if(!$tests)echo 'Недостаточно полной истории для проверки';foreach($tests as $b):?>
<div><?php echo $hub1Cell($b['days']??null);?> дн. (<?php echo $hub1Cell($b['actual_period']['from']??null);?> — <?php echo $hub1Cell($b['actual_period']['to']??null);?>): прогноз <?php echo $hub1Cell($b['predicted_quantity']??null);?>, факт <?php echo $hub1Cell($b['actual_quantity']??null);?>, отклонение <?php echo $hub1Cell($b['signed_error_actual_minus_forecast']??null);?>; причина не установлена.</div>
<?php endforeach;?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
if($hub1Signals):?>
<details class="felice-management-checks">
<summary>Нулевой запас, возможный избыток и всплески расхода · <?php echo count($hub1Signals);?></summary>
<p class="text-muted">Текущий запас без поступлений минус прогноз на 30 дней — условный остаток. Критический уровень является минимумом, а не пределом избытка. Запас без выдач клиентам за полные 28+ дней — повод проверить спрос. Всплеск: расход дня более чем в три раза выше медианы положительных дней предыдущих 28 дней (не менее семи таких дней). Это проверяемые сигналы, не установленная причина и не правило закупки.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар / склад / период</th><th>Текущий запас</th><th>Условный остаток / выше минимума через 30 дн.</th><th>Запас без выдач</th><th>Всплески расхода</th></tr></thead><tbody>
<?php foreach($hub1Signals as $s):
$o=(array)($s['stock_observations']??[]);
$stockLabels=['negative'=>'Отрицательный остаток','zero'=>'Нулевой остаток','positive'=>'Положительный остаток','unknown'=>'Неизвестный остаток'];?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?> · <?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php echo $hub1Cell($stockLabels[$o['stock_status']??'unknown']??null);?>: <?php echo $hub1Cell($s['stock_quantity']??null);?> <?php echo $hub1Cell($s['unit']??null);?></td>
<td><?php echo $hub1Cell($o['remaining_after_30d']??null);?> / <?php echo $hub1Cell($o['above_critical_after_30d']??null);?> <?php echo $hub1Cell($s['unit']??null);?></td>
<td><?php echo ($o['no_customer_issue_with_stock']??null)===true?'Да — проверить спрос':((($o['no_customer_issue_with_stock']??null)===false)?'Нет':'Неизвестно');?></td>
<td><?php if(empty($o['spike_days_evaluated']))echo 'Недостаточно полной истории для сравнения';else echo 'Сопоставлено дней: '.$hub1Cell($o['spike_days_evaluated']);?>
<?php foreach((array)($o['demand_spikes']??[]) as $spike):?>
<div><?php echo $hub1Cell($spike['day']??null);?>: <?php echo $hub1Cell($spike['quantity']??null);?> / медиана <?php echo $hub1Cell($spike['prior_median']??null);?> (<?php echo $hub1Cell($spike['prior_period']['from']??null);?> — <?php echo $hub1Cell($spike['prior_period']['to']??null);?>), движения №<?php echo $hub1Cell(implode(', ',(array)($spike['movement_ids']??[])));?>; причина не установлена.</div>
<?php endforeach;?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
if($hub1Signals):?>
<details class="felice-management-checks">
<summary>Историческая оборачиваемость · <?php echo count($hub1Signals);?></summary>
<p class="text-muted">Физическая оборачиваемость: выдачи клиентам / средний остаток на конец каждого дня выбранного периода. Начальный остаток — агрегат предшествующих движений CRM по формуле 30/960,964 (приход 4 минус расход 5). Перемещение, ревизия и резервирование не прибавляются повторно поверх этой формулы. Это не текущий запас в днях и не денежный оборот.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар</th><th>Склад / период</th><th>Начало</th><th>Конец</th><th>Средний остаток</th><th>Обороты</th><th>Дней на оборот</th><th>Основание / ограничение</th></tr></thead><tbody>
<?php foreach($hub1Signals as $s):
$t=(array)($s['historical_turnover']??[]);
$reasons=['movement_read_incomplete'=>'История движений неполная',
 'movement_quantity_unit_or_kind_invalid'=>'Некорректное количество, единица или вид движения',
 'opening_balance_missing_or_ambiguous'=>'Начальный остаток не прочитан или неоднозначен',
 'opening_read_incomplete'=>'Начальный остаток прочитан не полностью',
 'opening_rows_ambiguous'=>'Неоднозначные начальные остатки',
 'opening_read_unavailable'=>'Не удалось прочитать начальный остаток',
 'opening_quantity_or_date_invalid'=>'Некорректное количество или дата до периода',
 'negative_historical_balance'=>'Отрицательный исторический остаток',
 'zero_average_historical_balance'=>'Нулевой средний остаток',
 'movement_quantity_or_date_invalid_for_balance'=>'Некорректное количество или дата для баланса'];
?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?> · <?php echo $hub1Cell($s['unit']??null);?></td>
<td><?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php echo $hub1Cell($t['opening_quantity']??null);?></td>
<td><?php echo $hub1Cell($t['closing_quantity']??null);?></td>
<td><?php echo $hub1Cell($t['average_daily_closing_quantity']??null);?></td>
<td><?php echo $hub1Cell($t['turns']??null);?></td>
<td><?php echo $hub1Cell($t['days_per_turn']??null);?></td>
<td><?php if($t):?>Дней: <?php echo $hub1Cell($t['days']??null);?>; движений до периода: <?php echo $hub1Cell($t['opening_source_movement_count']??null);?>; выдачи: <?php echo $hub1Cell($t['customer_issue_quantity']??null);?>
<?php else:echo $hub1Cell($reasons[$s['historical_turnover_reason']??'']??'В сохранённом отчёте нет расчёта');endif;?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
$hub1SupplierRows=[];
foreach($hub1Signals as $s)foreach((array)($s['supplier_receipts']??[]) as $p)
    if(is_array($p))$hub1SupplierRows[]=[$s,$p];
if($hub1SupplierRows):?>
<details class="felice-management-checks">
<summary>Поступления по поставщикам · <?php echo count($hub1SupplierRows);?></summary>
<p class="text-muted">Физический приход по связям движения с накладными CRM (30 → 31/314). Поставщик указан по текущему краткому наименованию контрагента (если доступно) и ID CRM. Неоднозначные и отсутствующие связи показаны отдельно; одна операция не удваивается из-за нескольких накладных.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар</th><th>Склад / период</th><th>Поставщик (ID CRM)</th><th>Приход</th><th>Движения / накладные</th><th>Качество</th></tr></thead><tbody>
<?php foreach($hub1SupplierRows as [$s,$p]):?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?></td>
<td><?php echo $hub1Cell($s['warehouse']??null);?> · <?php echo $hub1Cell($s['period']['from']??null);?> — <?php echo $hub1Cell($s['period']['to']??null);?></td>
<td><?php if(!empty($p['supplier_name']))echo $hub1Cell($p['supplier_name']).' (ID '.$hub1Cell($p['supplier_id']??null).')';else echo $hub1Cell($p['supplier_id']??'Не установлен');?></td>
<td><?php echo $hub1Cell($p['receipt_units_observed']??null);?> <?php echo $hub1Cell($s['unit']??null);?></td>
<td>№<?php echo $hub1Cell(implode(', ',(array)($p['source_movement_ids']??[])));?> / №<?php echo $hub1Cell(implode(', ',(array)($p['invoice_ids']??[])));?></td>
<td><?php
$reasons=['invoice_links_incomplete'=>'Связи накладных прочитаны не полностью',
    'invoice_link_missing'=>'Нет связи с накладной','invoice_lookup_incomplete'=>'Накладная недоступна',
    'invoice_warehouse_mismatch'=>'Склад накладной не совпадает',
    'invoice_counterparty_missing_or_ambiguous'=>'Контрагент отсутствует или неоднозначен',
    'invoice_counterparty_conflict'=>'Разные контрагенты в связанных накладных',
    'invoice_attribution_unavailable'=>'Связь с контрагентом недоступна'];
echo $hub1Cell($reasons[$p['reason']??'']??(!empty($p['complete_supplier_breakdown'])?'Полная выбранная история':'Наблюдаемая часть'));
if(!empty($p['unknown_quantity_or_unit_count']))echo '; неизвестное количество/единица: '.$hub1Cell($p['unknown_quantity_or_unit_count']);
?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;
$hub1PurchaseRows=[];
foreach(array_merge($hub1Signals,(array)($hub1Idle['rows']??[])) as $s){
    $p=$s['purchase_plan']??null;
    if(is_array($p))$hub1PurchaseRows[($s['product_id']??'').'|'.($s['warehouse']??'')]=[$s,$p];
}
if($hub1PurchaseRows):?>
<details class="felice-management-checks">
<summary>Открытые закупочные заявки по товарам</summary>
<p class="text-muted">Текущий снимок документов 52/53, не итог за период. Заказано минус отменено — план; черновики, отправленные и подтверждённые заявки разделены. Дата по позиции ожидаемая, не факт поступления. Подтверждённое количество не вычитается из потребности без факта получения по строке.</p>
<div class="table-responsive"><table class="table table-condensed table-striped">
<thead><tr><th>Товар / склад</th><th>Черновики</th><th>Отправлено</th><th>Подтверждено (план)</th><th>Осталось получить по подтверждённым</th><th>Состояние и даты заявок</th></tr></thead><tbody>
<?php foreach($hub1PurchaseRows as [$s,$p]):?>
<tr><td><?php echo $hub1Cell($s['product_name']??$s['product_id']??null);?> · <?php echo $hub1Cell($s['warehouse']??null);?></td>
<?php foreach(['draft','sent','confirmed'] as $state):?><td><?php echo $hub1Cell($p['planned_quantities'][$state]??'Неизвестно');?> <?php echo $hub1Cell($p['unit']??null);?></td><?php endforeach;?>
<td><?php echo $hub1Cell($p['confirmed_remaining_quantity']??'Неизвестно');?>
<?php if(!empty($p['remaining_reason'])):
$purchaseReasons=['purchase_documents_incomplete'=>'Документы прочитаны не полностью','purchase_data_invalid'=>'Неизвестные статус, количество или единица','received_quantity_and_exact_receipt_link_missing'=>'Нет фактического количества получения по строке закупки'];
echo '<small class="text-muted"> · '.$hub1Cell($purchaseReasons[$p['remaining_reason']]??$p['remaining_reason']).'</small>';endif;?></td>
<td><?php foreach((array)($p['lines']??[]) as $line):
if(!is_array($line))continue;?>
<div>№<?php echo $hub1Cell($line['purchase_id']??null);?> / строка №<?php echo $hub1Cell($line['line_id']??null);?> · <?php echo $hub1Cell($line['status_name']??'Неизвестный статус');?> · <?php echo $hub1Cell($line['net_planned_quantity']??null);?> <?php echo $hub1Cell($line['ordered_unit']??null);?> · ожидается <?php echo $hub1Cell($line['expected_date']??null);?></div>
<?php endforeach;?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;if($hub1Groups):?>
<details class="felice-management-checks">
<summary>Группы и подгруппы по складам · <?php echo count($hub1Groups);?></summary>
<p class="text-muted">Только товары из выбранной истории движений; наименования и принадлежность — текущие данные CRM, не исторические снимки. Единицы измерения не смешиваются. Группы и подгруппы — отдельные разрезы, их не нужно складывать. Прогноз по суммарному дневному расходу выбранных товаров (от 28 дней); перемещения не являются спросом. При неполноте источника, единиц или принадлежности показана лишь наблюдаемая часть, без прогноза.</p>
<div class="table-responsive"><table class="table table-condensed table-striped"><thead><tr><th>Группа / подгруппа (ID CRM)</th><th>Склад / период</th><th>Ед.</th><th>Расход</th><th>Приход</th><th>Возврат</th><th>Перемещения в / из</th><th>Прогноз 14 / 30 дней по группе</th><th>Проверка прогноза</th><th>Качество</th></tr></thead><tbody>
<?php foreach($hub1Groups as $g):?>
<tr><td><?php if(!empty($g['category_name']))echo $hub1Cell($g['category_name']).' (ID '.$hub1Cell($g['category_id']??null).')';else echo $hub1Cell($g['category_id']??null);?> / <?php if(!empty($g['subcategory_name']))echo $hub1Cell($g['subcategory_name']).' (ID '.$hub1Cell($g['subcategory_id']??null).')';else echo $hub1Cell($g['subcategory_id']??null);?></td>
<td><?php echo $hub1Cell($g['warehouse']??null);?> · <?php echo $hub1Cell($g['period']['from']??null);?> — <?php echo $hub1Cell($g['period']['to']??null);?></td><td><?php echo $hub1Cell($g['unit']??null);?></td>
<td><?php echo $hub1Cell($g['sale_issue_units_observed']??null);?></td><td><?php echo $hub1Cell($g['receipt_units']??null);?></td><td><?php echo $hub1Cell($g['return_units']??null);?></td>
<td><?php echo $hub1Cell($g['transfer_in_units']??null);?> / <?php echo $hub1Cell($g['transfer_out_units']??null);?></td>
<td><?php if(!empty($g['forecast'])): echo $hub1Cell($g['forecast']['expected_14d']??null);?> / <?php echo $hub1Cell($g['forecast']['expected_30d']??null);
else:
$groupReasons=['group_history_incomplete_or_invalid'=>'Неполная или некорректная история группы','group_daily_history_missing'=>'Нет дневной истории','group_daily_history_inconsistent'=>'Дневной расход не совпадает с итогом','group_negative_daily_demand'=>'Отрицательный дневной расход','group_history_not_sufficient'=>'Недостаточная длительность истории'];
echo $hub1Cell($groupReasons[$g['forecast_reason']??'']??'Не рассчитан');
endif;?></td>
<td><?php $groupChecks=(array)($g['forecast']['backtests']??[]);if(!$groupChecks):?>—<?php else:foreach($groupChecks as $check):?>
<div><?php echo $hub1Cell($check['days']??null);?> дн.: прогноз <?php echo $hub1Cell($check['predicted_quantity']??null);?>, факт <?php echo $hub1Cell($check['actual_quantity']??null);?>, отклонение <?php echo $hub1Cell($check['signed_error_actual_minus_forecast']??null);?></div>
<?php endforeach;endif;?></td>
<td><?php echo !empty($g['complete_observed_membership'])?'Полная выбранная история':'Наблюдаемая часть';?></td></tr>
<?php endforeach;?></tbody></table></div></details>
<?php endif;?>
</details>
</section>
<?php endif;?>