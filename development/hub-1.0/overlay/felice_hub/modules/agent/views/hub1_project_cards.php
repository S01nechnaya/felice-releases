<?php
/** Independent Agent project cards. DO NOT use legacy management_decision. */
require_once dirname(__DIR__,3).'/classes/hub_v100/proposal_review.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/provider_read.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_execution.php';
require_once dirname(__DIR__,3).'/classes/hub_v100/direct_effect.php';
$hub1Projects=felice_hub1_case_projects((array)($mc??[]));
$hub1CrossReview=($mc['origin']??null)==='cross_job';
if($hub1Projects):
    $hub1Labels=['not_requested'=>'На рассмотрении','approved_for_preparation'=>'Согласовано','rejected'=>'Отклонено',
        'deferred'=>'Отложено','revision_requested'=>'Требуется доработка'];
    $hub1SourceLabels=['avito'=>'Авито','yandex_direct'=>'Яндекс Директ','inventory'=>'Аналитик продаж'];
    $hub1Journal=null;$hub1JournalError=false;
    try{$hub1Journal=new FeliceHub1ProposalJournal();}catch(Throwable $e){$hub1JournalError=true;}
    $hub1ReadJournal=null;
    try{$hub1ReadJournal=new FeliceHub1ProviderReadJournal();}catch(Throwable $e){}
    $hub1ExecuteJournal=null;
    try{$hub1ExecuteJournal=new FeliceHub1DirectExecutionJournal();}catch(Throwable $e){}
    $hub1EffectJournal=null;
    try{$hub1EffectJournal=new FeliceHub1DirectEffectJournal();}catch(Throwable $e){}
?>
<style>
.felice-hub1-projects{margin:15px 0;border-top:1px solid #dce5ed;padding-top:12px}
.felice-hub1-project-card{border:1px solid #dce5ed;border-radius:8px;padding:12px;margin:10px 0;background:#fff}
.felice-hub1-project-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap}
.felice-hub1-project-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin:9px 0}
.felice-hub1-project-kv pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:200px;overflow:auto;background:#f8fafc;border:1px solid #e8ebef;padding:8px;font-size:12px}
.felice-hub1-project-form .btn{margin:2px 6px 2px 0}
.felice-hub1-project-form textarea{max-width:680px}
.felice-hub1-project-card [hidden]{display:none!important}
.felice-hub1-project-form button[hidden],.felice-hub1-project-card [data-hub1-approved-state][hidden]{display:none!important}
</style>
<section class="felice-hub1-projects" aria-label="Отдельные предложения FELICE Agent">
<h4>Предложения FELICE Agent</h4>
<p class="text-muted">Здесь можно согласовать предложение или изменить решение. История согласования сохраняется в карточке.</p>
<?php foreach($hub1Projects as $hub1Id=>$hub1Project):
    $hub1State=null;
    if($hub1Journal!==null){
        try{$hub1State=$hub1Journal->current((int)$mc['id'],$hub1Project,(int)$jobId);}
        catch(Throwable $e){$hub1JournalError=true;}
    }
    $hub1Reviewable=is_array($hub1State)&&!$hub1JournalError&&!empty($mc['can_manage']);
    $hub1ManualDirect=$hub1Project['source']==='yandex_direct'&&($hub1Project['after']['manual_review_only']??null)===true;
    $hub1ReadView=null;
    if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Reviewable&&$hub1Project['source']==='yandex_direct'&&$hub1ReadJournal!==null){
        try{$hub1ReadView=$hub1ReadJournal->current($mc,$hub1Project,$hub1State,(int)$jobId);}
        catch(Throwable $e){}
    }
    $hub1ExecuteView=null;
    if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Reviewable&&$hub1Project['source']==='yandex_direct'&&$hub1ExecuteJournal!==null){
        try{$hub1ExecuteView=$hub1ExecuteJournal->current($mc,$hub1Project,$hub1State,(int)$jobId);}
        catch(Throwable $e){}
    }
    $hub1EffectView=null;
    if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Reviewable&&$hub1Project['source']==='yandex_direct'&&$hub1EffectJournal!==null){
        try{$hub1EffectView=$hub1EffectJournal->current($mc,$hub1Project,$hub1State,(int)$jobId);}
        catch(Throwable $e){}
    }
    $hub1Status=$hub1State['status']??'unavailable';
    $hub1StatusText=$hub1Labels[$hub1Status]??'История решения временно недоступна';
    $hub1Before=json_encode($hub1Project['before'],JSON_PRETTY_PRINT|JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
    $hub1After=json_encode($hub1Project['after'],JSON_PRETTY_PRINT|JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
    if($hub1Project['source']==='inventory'&&($hub1Project['after']['manual_review_only']??null)===true&&
        ($hub1Project['after']['supplier_lead_time_source']??null)==='explicit_user_input_not_supplier_confirmation'){
        $a=$hub1Project['after'];
        $hub1After='Проект на 30 дней: '.$a['purchase_quantity'].' '.($a['unit']??'ед.').
            '; заказать '.$a['order_date'].'; расчётное поступление '.$a['expected_receipt_date'].
            '. Срок '.$a['supplier_lead_time_days'].' дней указан пользователем, поставщиком не подтверждён.'.
            (!empty($a['threshold_breach_before_receipt'])?' До поступления прогнозируется снижение ниже порога.':'').
            ' Проверить условия поставщика; закупка не создана.';
    }
    if($hub1Project['source']==='inventory'&&($hub1Project['after']['manual_review_only']??null)===true&&
        is_int($hub1Project['after']['supplier_lead_time_days']??null)&&
        !empty($hub1Project['after']['purchase_block_reasons'])){
        $hub1After='Количество и дата заказа не рассчитаны. Срок '.$hub1Project['after']['supplier_lead_time_days'].
            ' дней указан пользователем. Причины указаны в обосновании; закупка не создана.';
    }
    if($hub1Project['source']==='avito'&&is_string($hub1Project['before']['title']??null)&&is_string($hub1Project['after']['title']??null)){
        $hub1Before=$hub1Project['before']['title'];$hub1After=$hub1Project['after']['title'];
    }
    $hub1ManualRestore=$hub1Project['source']==='avito'&&
        array_keys($hub1Project['before'])===['status']&&array_keys($hub1Project['after'])===['status']&&
        is_string($hub1Project['before']['status'])&&
        in_array(strtolower(trim($hub1Project['before']['status'])),['old','archived'],true)&&
        $hub1Project['after']['status']==='active';
    if($hub1ManualRestore){
        $hub1Before='Неактивно (сохранённый статус: '.$hub1Project['before']['status'].')';
        $hub1After='Активно — только после проверки и отдельного решения';
    }
    $hub1PromotionQuote=$hub1Project['source']==='avito'&&
        ($hub1Project['after']['proposal_to_prepare']??null)==='promotion_quote'&&
        is_array($hub1Project['before']['observed_account_charge']??null);
    if($hub1PromotionQuote){
        $charge=$hub1Project['before']['observed_account_charge'];
        $service=(string)($charge['service_slug']??'');
        $hub1Before='Списание по аккаунту '.(string)($charge['date']??'').': '.
            (string)($charge['amount_rub']??'').' ₽; '.($service!==''?$service:'категория продвижения').
            '. Списание не относится к объявлению как доказанная стоимость. Текущая услуга неизвестна.';
        $hub1After='Подготовить ручную проверку применимости услуги, текущих подключений и цены. Стоимость нового подключения неизвестна; лимит не согласован.';
    }
    $hub1AvitoBudgetReview=$hub1Project['source']==='avito'&&
        ($hub1Project['after']['manual_review_only']??null)===true&&
        is_string($hub1Project['before']['observed_spend_rub']??null)&&
        is_string($hub1Project['after']['comparison_spend_rub']??null);
    if($hub1AvitoBudgetReview){
        $period=$hub1Project['before']['period']??[];
        $reference=$hub1Project['after']['reference_period']??[];
        $hub1Before='Расход аккаунта: '.$hub1Project['before']['observed_spend_rub'].' ₽ за '.
            ($period['from']??'').' — '.($period['to']??'').'; обращения: '.
            ($hub1Project['before']['observed_contacts']??'').'. Настроенный бюджет неизвестен.';
        $hub1After='Сценарий сравнения: '.$hub1Project['after']['comparison_spend_rub'].' ₽ за '.
            (int)($hub1Project['after']['comparison_days']??0).' дн. (факт за '.
            ($reference['from']??'').' — '.($reference['to']??'').'; обращения: '.
            ($hub1Project['after']['reference_contacts']??'').'). Не новый лимит. Ничего не изменено.';
    }
    $hub1StrategyReview=$hub1Project['source']==='yandex_direct'&&
        array_keys($hub1Project['before'])===['observed_strategy_type']&&
        is_string($hub1Project['before']['observed_strategy_type'])&&
        is_string($hub1Project['after']['strategy_type_to_review']??null)&&
        ($hub1Project['after']['manual_review_only']??null)===true;
    if($hub1StrategyReview){
        $hub1Before='Сохранённое наблюдение режима: '.$hub1Project['before']['observed_strategy_type'];
        $hub1After='Ручная проверка ранее наблюдавшегося режима: '.$hub1Project['after']['strategy_type_to_review'].
            '. Точные параметры и лимит бюджета не согласованы.';
    }
    $hub1BudgetReview=$hub1ManualDirect&&is_string($hub1Project['before']['observed_spend_rub']??null)&&
        is_string($hub1Project['after']['comparison_spend_rub']??null);
    if($hub1BudgetReview){
        $period=$hub1Project['before']['period']??[];
        $reference=$hub1Project['after']['reference_period']??[];
        $hub1Before='Сохранённый расход: '.$hub1Project['before']['observed_spend_rub'].' ₽ за '.
            ($period['from']??'').' — '.($period['to']??'').'.';
        $observed=$hub1Project['before']['observed_channel_limits']??null;
        $limits=is_array($observed)?($observed['limits']??[]):[];
        if(is_array($limits)&&count($limits)>0&&count($limits)<=2){
            $hub1Before.="\nСохранённые лимиты каналов (не общий бюджет):";
            foreach($limits as $limit){
                if(!is_array($limit))continue;
                $micros=$limit['amount_micros']??null;
                if(!is_int($micros)||$micros<=0)continue;
                $fraction=rtrim(str_pad((string)($micros%1000000),6,'0',STR_PAD_LEFT),'0');
                $amount=(string)intdiv($micros,1000000).($fraction!==''?'.'.$fraction:'');
                $channel=($limit['channel']??null)==='Search'?'Поиск':'РСЯ';
                $when=($limit['kind']??null)==='weekly'?'в неделю':
                    ('за '.($limit['from']??'').' — '.($limit['to']??'').'; автопродление: '.(($limit['auto_continue']??'')==='YES'?'да':'нет'));
                $hub1Before.="\n".$channel.': '.$amount.' '.($observed['currency']??'').' '.$when.' ('.($limit['strategy_type']??'').')';
            }
            $hub1Before.="\nОбщий настроенный бюджет неизвестен; лимиты не складываются.";
        }else{$hub1Before.=' Настроенный бюджет неизвестен.';}
        $hub1After='Сценарий сравнения: '.$hub1Project['after']['comparison_spend_rub'].' ₽ за '.
            (int)($hub1Project['after']['comparison_days']??0).' дн. (факт за '.
            ($reference['from']??'').' — '.($reference['to']??'').'). Не новый лимит.';
    }
    $hub1GeographyReview=$hub1ManualDirect&&
        is_array($hub1Project['before']['observed_presence_region']??null)&&
        is_array($hub1Project['before']['comparison_presence_region']??null)&&
        is_string($hub1Project['after']['presence_region_id_to_review']??null)&&
        ($hub1Project['after']['manual_review_only']??null)===true;
    if($hub1GeographyReview){
        $period=$hub1Project['before']['period']??[];
        $hub1Before='Фактическое местонахождение за '.($period['from']??'').' — '.($period['to']??'').':';
        foreach(['observed_presence_region','comparison_presence_region'] as $key){
            $region=$hub1Project['before'][$key];
            $hub1Before.="\n".($region['region_name']??'').' (ID '.($region['region_id']??'').'): '.
                ($region['clicks']??'').' кликов, '.($region['spend']??'').' ₽, '.($region['conversions']??'').' конверсий.';
        }
        $hub1Before.="\nНастройки геотаргетинга неизвестны; конверсии не равны обращениям.";
        $hub1After='Ручная проверка географии: '.($hub1Project['after']['presence_region_name_to_review']??'').
            ' (ID '.$hub1Project['after']['presence_region_id_to_review'].'). Сверить регионы групп и географию обслуживания; не исключать автоматически.';
    }
    $hub1GoalReview=$hub1ManualDirect&&
        is_string($hub1Project['before']['counter_id']??null)&&
        is_string($hub1Project['before']['goal_id']??null)&&
        ($hub1Project['after']['test_goal_trigger']??null)===true;
    if($hub1GoalReview){
        $earlier=$hub1Project['before']['earlier_period']??[];
        $later=$hub1Project['before']['later_period']??[];
        $hub1Before='Счётчик '.$hub1Project['before']['counter_id'].', цель '.$hub1Project['before']['goal_id'].
            ': '.($hub1Project['before']['earlier_reaches']??'').' → '.($hub1Project['before']['later_reaches']??'').
            ' достижений ('.($earlier['from']??'').' — '.($earlier['to']??'').'; '.
            ($later['from']??'').' — '.($later['to']??'').'). Условие цели неизвестно; привязка достижений к кампании не доказана.';
        $hub1After='Ручная проверка срабатывания цели '.$hub1Project['before']['goal_id'].
            ' на kitchen.felice.ru: сверить условие и проверить событие без рабочей заявки. Настройки не изменяются.';
    }
    $hub1AdTextReview=$hub1ManualDirect&&
        ($hub1Project['after']['new_variant_not_existing_ad']??null)===true&&
        is_string($hub1Project['before']['adgroup_id']??null)&&
        ($hub1Project['after']['adgroup_id']??null)===$hub1Project['before']['adgroup_id']&&
        is_string($hub1Project['after']['draft_title']??null)&&is_string($hub1Project['after']['draft_text']??null);
    if($hub1AdTextReview){
        $hub1Before='Группа '.$hub1Project['before']['adgroup_id'].', сохранённая строка '.
            ($hub1Project['before']['observed_day']??'').': «'.($hub1Project['before']['observed_query']??'').'». '.
            ($hub1Project['before']['observed_clicks']??'').' кликов, '.
            ($hub1Project['before']['observed_spend_rub']??'').' ₽, 0 рекламных конверсий. '.
            'Текущий ID объявления и текст неизвестны.';
        $hub1After="Ручной черновик нового варианта, не замена объявления.\nЗаголовок: ".
            $hub1Project['after']['draft_title']."\nТекст: ".$hub1Project['after']['draft_text'];
    }
    // Do not hide existing exclusions or describe a replacement/removal as
    // an append. The administrator must see the actual full proposed diff.
    $hub1DirectNegatives=$hub1Project['source']==='yandex_direct'&&
        is_array($hub1Project['before']['negative_keywords']??null)&&
        is_array($hub1Project['after']['negative_keywords']??null);
    if($hub1DirectNegatives){
        $old=$hub1Project['before']['negative_keywords'];
        $new=$hub1Project['after']['negative_keywords'];
        if(array_is_list($old)&&array_is_list($new)&&count($new)===count($old)+1&&
            array_slice($new,0,count($old))===$old&&is_string($new[count($old)])&&
            !in_array($new[count($old)],$old,true)&&
            array_keys($hub1Project['before'])===['negative_keywords']&&
            array_keys($hub1Project['after'])===['negative_keywords']){
            $hub1Before='Минус-фраз сейчас: '.count($old)."\n".$hub1Before;
            $hub1After='Добавить минус-фразу: '.$new[count($old)]."\n".$hub1After;
        }
    }
?>
<div class="felice-hub1-project-card" data-hub1-project-id="<?php echo felice080_e($hub1Id); ?>">
  <div class="felice-hub1-project-head">
    <div><small><?php echo felice080_e($hub1SourceLabels[$hub1Project['source']]??$hub1Project['source']); ?> · Объект <?php echo felice080_e($hub1Project['object_id']); ?></small>
    <?php if($hub1CrossReview):?><small> · Приоритет <?php echo(int)$hub1Project['priority'];?> · <?php echo felice080_e((string)($hub1Project['warehouse']?:($hub1Project['account_name']?:($hub1Project['cross_scope']['account_external_id']??''))));?></small><?php endif;?>
    <div><strong><?php echo felice080_e($hub1Project['title']); ?></strong></div>
    <details><summary>Сведения о предложении</summary><small>Проект <?php echo felice080_e($hub1Id); ?> · версия <?php echo felice080_e(substr($hub1Project['payload_hash'],0,12)); ?></small></details></div>
    <span class="label label-default" data-hub1-decision-label><?php echo felice080_e($hub1StatusText); ?></span>
  </div>
  <?php if($hub1Project['rationale']!==''):?><p><?php echo nl2br(felice080_e($hub1Project['rationale']));?></p><?php endif;?>
  <div class="felice-hub1-project-kv">
   <div><strong><?php echo in_array($hub1Project['source'],['yandex_direct','avito'],true)?'На момент анализа':'Сейчас'; ?></strong><pre><?php echo felice080_e((string)$hub1Before); ?></pre></div>
   <div><strong>Предлагается</strong><pre><?php echo felice080_e((string)$hub1After); ?></pre></div>
  </div>
  <?php if($hub1StrategyReview):?><p class="text-muted">Не переключать стратегию по этому наблюдению. Сверьте актуальный режим, цели, географию и бюджет; требуется отдельное решение по точной конфигурации.</p><?php endif;?>
  <?php if($hub1BudgetReview):?><p class="text-muted">Ручная оценка расхода, не изменение бюджета. Не считать разницу гарантированной экономией. Сверьте актуальный лимит, полноту данных и риск снижения обращений; требуется отдельное решение.</p><?php endif;?>
  <?php if($hub1GeographyReview):?><p class="text-muted">Фактическое местонахождение не является настройкой таргетинга. Не исключать регион по этому наблюдению. Изменение требует отдельного решения по точной конфигурации.</p><?php endif;?>
  <?php if($hub1DirectNegatives):?><p class="text-muted">Сверьте актуальный список минус-фраз, смысл запроса и синтаксис Директа. Проект не подтверждает экономию или изменение числа обращений. Применение требует отдельного согласования точного изменения.</p><?php endif;?>
  <?php if($hub1ManualRestore):?><p class="text-muted">Ручной проект. Сверьте актуальность объявления, причину неактивности, допустимость восстановления и стоимость. Без отдельного решения размещение и оплата не выполняются.</p><?php endif;?>
  <?php if($hub1PromotionQuote):?><p class="text-muted">Ручной проект. Получить актуальную цену, срок и лимит. Ничего не подключается и не оплачивается; отдельное согласование точного действия обязательно.</p><?php endif;?>
  <?php if($hub1CrossReview):?><p class="text-muted"><?php echo felice080_e((string)($hub1Project['ranking_basis']['risk_note']??''));?> <?php echo felice080_e((string)($hub1Project['ranking_basis']['cost_note']??''));?></p><?php endif;?>
  <small>Показатель: <?php echo felice080_e($hub1Project['expected_kpi']?:'по результатам проверки'); ?>. Основания: <?php echo felice080_e(implode(', ',array_slice($hub1Project['evidence_refs'],0,8))); ?>.</small>
  <p class="text-muted" data-hub1-approved-state<?php if($hub1Status!=='approved_for_preparation'):?> hidden<?php endif;?>><strong>Предложение согласовано.</strong> Применение конкретного изменения подтверждается отдельно.</p>
  <?php if($hub1Reviewable):?>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions')); ?>" class="felice-hub1-project-form" data-hub1-review-form>
    <input type="hidden" name="agent_action" value="hub1_proposal_decision">
    <input type="hidden" name="agent_tab" value="questions">
    <input type="hidden" name="job_id" value="<?php echo(int)$jobId;?>">
    <input type="hidden" name="case_id" value="<?php echo(int)$mc['id'];?>">
    <?php if($hub1CrossReview):?><input type="hidden" name="hub1_origin" value="cross_job"><?php endif;?>
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id);?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']);?>">
    <input type="hidden" name="hub1_revision" value="<?php echo(int)$hub1State['revision'];?>">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf);?>">
    <details><summary>Комментарий к решению (необязательно)</summary>
      <label>Комментарий
        <textarea class="form-control" name="hub1_comment" maxlength="1500" rows="2"></textarea>
      </label>
    </details>
    <div style="margin-top:8px">
      <button class="btn btn-primary btn-sm" type="submit" name="hub1_decision" value="approved_for_preparation"<?php if($hub1Status==='approved_for_preparation'):?> hidden<?php endif;?>>Согласовать предложение</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="revision_requested">Доработать</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="deferred">Отложить</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="rejected">Отклонить</button>
    </div>
    <div role="status" aria-live="polite" class="felice-hub1-project-result" style="margin-top:5px"></div>
  </form>
  <?php if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Project['source']==='yandex_direct')require __DIR__.'/hub1_provider_read.php'; ?>
  <?php if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Project['source']==='yandex_direct')require __DIR__.'/hub1_direct_execution.php'; ?>
  <?php if(!$hub1CrossReview&&!$hub1ManualDirect&&$hub1Project['source']==='yandex_direct')require __DIR__.'/hub1_direct_effect.php'; ?>
  <?php elseif($hub1JournalError):?><p class="text-warning">Не удалось получить историю согласования. Действия временно недоступны; исходный проект сохранён.</p><?php endif;?>
</div>
<?php endforeach;?></section>
<?php endif;?>
