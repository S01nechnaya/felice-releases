<?php
/** Saved-data assessment and explicitly reviewed experience for one execution. */
$hub1Effect=is_array($hub1EffectView??null)?$hub1EffectView:[];
$hub1EffectState=(string)($hub1Effect['state']??'unavailable');
$hub1EffectExecution=(int)($hub1Effect['execute_job_id']??0);
$hub1EffectAssessment=is_array($hub1Effect['assessment']??null)?$hub1Effect['assessment']:null;
$hub1EffectExperience=is_array($hub1Effect['experience']??null)?$hub1Effect['experience']:[];
$hub1EffectPending=in_array($hub1EffectState,['pending','running'],true);
$hub1EffectCanRequest=($hub1Effect['can_request']??false)===true&&!$hub1EffectPending;
$hub1EffectMetrics=is_array($hub1EffectAssessment['metrics']??null)?$hub1EffectAssessment['metrics']:[];
$hub1EffectHasMetrics=($hub1EffectAssessment['status']??'')!=='waiting_window'&&count(array_filter($hub1EffectMetrics,static fn($m)=>is_array($m)&&(($m['before']['value']??null)!==null||($m['after']['value']??null)!==null)))>0;
$hub1EffectPeriods=is_array($hub1EffectAssessment['periods']??null)?$hub1EffectAssessment['periods']:null;
$hub1EffectSummary=(string)($hub1EffectExperience['summary']??'');
$hub1EffectSaved=(string)($hub1EffectExperience['current_summary']??'');
$hub1EffectApproved=($hub1EffectExperience['status']??'')==='approved';
$hub1EffectCurrent=($hub1EffectExperience['is_current']??false)===true;
$hub1EffectNumber=static function($value):string{
    if(is_int($value))return number_format($value,0,',',' ');
    if(is_string($value)&&preg_match('/^-?[0-9]+(?:\.[0-9]+)?$/D',$value))return str_replace('.',',',$value);
    return'Нет данных';
};
$hub1EffectUnit=static fn($unit):string=>$unit==='RUB'?'₽':($unit==='count'?'':(string)$unit);
$hub1EffectWindow=static function($window):string{
    return is_array($window)?(string)($window['from']??'').' — '.(string)($window['to']??''):'';
};
$hub1EffectCoverage=static function($period):string{
    if(!is_array($period))return'';
    return(int)($period['observed_days']??0).' / '.(int)($period['expected_days']??0).' дней со строками';
};
$hub1EffectCommon=static function()use($jobId,$mc,$hub1Id,$hub1Project,$hub1State,$csrf):void{?>
    <input type="hidden" name="agent_tab" value="questions">
    <input type="hidden" name="job_id" value="<?php echo(int)$jobId;?>">
    <input type="hidden" name="case_id" value="<?php echo(int)$mc['id'];?>">
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id);?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']);?>">
    <input type="hidden" name="hub1_revision" value="<?php echo(int)($hub1State['revision']??0);?>">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf);?>">
<?php };
?>
<section data-hub1-direct-effect data-hub1-effect-account-id="<?php echo(int)($hub1Project['payload']['account_id']??0);?>" data-hub1-effect-object-id="<?php echo felice080_e((string)($hub1Project['object_id']??''));?>" style="border-top:1px solid #e8ebef;margin-top:12px;padding-top:10px"<?php if(!$hub1Effect||($hub1EffectState==='not_ready'&&$hub1EffectExecution<1)):?> hidden<?php endif;?>>
  <h5 style="margin-top:0"><strong>Результат изменения</strong></h5>
  <p class="text-muted">Здесь можно сравнить сохранённые показатели до и после применения. Такое сравнение само по себе не доказывает влияние изменения на обращения.</p>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions'));?>" data-hub1-effect-form>
    <?php $hub1EffectCommon();?>
    <input type="hidden" name="execute_job_id" value="<?php echo $hub1EffectExecution;?>">
    <input type="hidden" name="hub1_last_effect_request_audit_id" value="<?php echo(int)($hub1Effect['last_request_audit_id']??0);?>">
    <input type="hidden" name="hub1_saved_read_consent" value="1">
    <button class="btn btn-default btn-sm" type="submit" name="agent_action" value="hub1_direct_effect_request" data-hub1-effect-request<?php if(!$hub1EffectCanRequest):?> disabled hidden<?php endif;?>>Оценить по сохранённым данным</button>
    <button class="btn btn-link btn-sm" type="submit" name="agent_action" value="hub1_direct_effect_status" data-hub1-effect-status<?php if($hub1EffectExecution<1):?> hidden<?php endif;?>>Обновить статус</button>
    <div role="status" aria-live="polite" data-hub1-effect-message style="margin-top:7px"><?php echo felice080_e((string)($hub1Effect['message']??'Состояние оценки временно недоступно. Обновите карточку.'));?></div>
  </form>
  <p class="text-muted" data-hub1-effect-available<?php if(!is_string($hub1EffectAssessment['available_after']??null)):?> hidden<?php endif;?>>Сравнение полного окна доступно с: <time data-hub1-effect-available-time datetime="<?php echo felice080_e((string)($hub1EffectAssessment['available_after']??''));?>"><?php echo felice080_e((string)($hub1EffectAssessment['available_after']??''));?></time></p>
  <div data-hub1-effect-assessment<?php if(!$hub1EffectAssessment):?> hidden<?php endif;?>>
    <p data-hub1-effect-periods<?php if(!$hub1EffectPeriods):?> hidden<?php endif;?>>До: <strong data-hub1-effect-before-period><?php echo felice080_e($hub1EffectWindow($hub1EffectPeriods['before']??null));?></strong><br>После: <strong data-hub1-effect-after-period><?php echo felice080_e($hub1EffectWindow($hub1EffectPeriods['after']??null));?></strong><br>Часовой пояс аккаунта: <span data-hub1-effect-timezone><?php echo felice080_e((string)($hub1EffectAssessment['timezone']??'Не задан'));?></span></p>
    <p class="text-muted" data-hub1-effect-excluded<?php if(!$hub1EffectPeriods):?> hidden<?php endif;?>>Переходный период исключён: <span data-hub1-effect-excluded-period><?php echo felice080_e((string)($hub1EffectPeriods['excluded_from']??'').' — '.(string)($hub1EffectPeriods['excluded_to']??''));?></span>.</p>
    <div class="table-responsive" data-hub1-effect-metrics<?php if(!$hub1EffectHasMetrics):?> hidden<?php endif;?>>
      <table class="table table-condensed table-bordered" style="margin-bottom:6px">
        <caption>Наблюдаемые данные выбранной кампании</caption>
        <thead><tr><th scope="col">Показатель</th><th scope="col">До</th><th scope="col">После</th><th scope="col">Изменение</th></tr></thead>
        <tbody data-hub1-effect-metric-rows>
        <?php foreach($hub1EffectMetrics as $metric):if(!is_array($metric))continue;?>
          <tr><th scope="row"><?php echo felice080_e((string)($metric['label']??''));?><?php $unit=$hub1EffectUnit($metric['unit']??'');if($unit!==''):?> <small>(<?php echo felice080_e($unit);?>)</small><?php endif;?></th>
          <?php foreach(['before','after'] as $side):$period=$metric[$side]??[];?>
          <td><span><?php echo felice080_e($hub1EffectNumber($period['value']??null));?></span><br><small class="text-muted"><?php echo felice080_e($hub1EffectCoverage($period));?></small>
          <?php if(!empty($period['missing_dates'])&&is_array($period['missing_dates'])):?><details><summary>Даты без строк</summary><small><?php echo felice080_e(implode(', ',$period['missing_dates']));?></small></details><?php endif;?></td>
          <?php endforeach;?><td>Не рассчитывается</td></tr>
        <?php endforeach;?>
        </tbody>
      </table>
      <p class="text-muted" data-hub1-effect-quality>Наличие строк не подтверждает полноту загрузки. Значения относятся к найденным данным; изменение показателей и стоимость обращения не рассчитываются. Рекламные конверсии не равны подтверждённым обращениям. Часовой пояс взят из настроек аккаунта; соответствие датам отчёта ещё не подтверждено.</p>
    </div>
    <p class="text-muted" data-hub1-effect-evaluated<?php if(!is_string($hub1EffectAssessment['evaluated_at']??null)):?> hidden<?php endif;?>>Оценка сохранена: <time data-hub1-effect-evaluated-time datetime="<?php echo felice080_e((string)($hub1EffectAssessment['evaluated_at']??''));?>"><?php echo felice080_e((string)($hub1EffectAssessment['evaluated_at']??''));?></time></p>
  </div>
  <section data-hub1-effect-experience<?php if($hub1EffectSummary===''&&$hub1EffectSaved===''&&($hub1EffectExperience['status']??'not_reviewed')==='not_reviewed'):?> hidden<?php endif;?>>
    <h5><strong>Наблюдения для следующих рекомендаций</strong></h5>
    <div data-hub1-effect-saved-experience<?php if(!$hub1EffectApproved||$hub1EffectSaved===''):?> hidden<?php endif;?>>
      <strong>Утверждённое наблюдение (не правило)</strong><p data-hub1-effect-saved-summary><?php echo felice080_e($hub1EffectSaved);?></p>
    </div>
    <div data-hub1-effect-candidate-experience<?php if($hub1EffectSummary===''||($hub1EffectApproved&&$hub1EffectCurrent)):?> hidden<?php endif;?>>
      <strong>Проект наблюдения</strong><p data-hub1-effect-candidate-summary><?php echo felice080_e($hub1EffectSummary);?></p>
    </div>
    <p class="text-muted" data-hub1-effect-new-experience<?php if(!$hub1EffectApproved||$hub1EffectCurrent||$hub1EffectSummary===''):?> hidden<?php endif;?>>Новая оценка пока не сохранена. Агент продолжает учитывать ранее одобренное наблюдение.</p>
    <p class="text-muted">Сохранение разрешает учитывать это наблюдение в рекомендациях для данного аккаунта. Оно не создаёт правило автоматического действия и не подтверждает причинную связь.</p>
    <form method="post" action="<?php echo felice080_e($tabUrl('questions'));?>" data-hub1-experience-form="candidate">
      <?php $hub1EffectCommon();?>
      <input type="hidden" name="agent_action" value="hub1_direct_experience_decide">
      <input type="hidden" name="hub1_experience_revision" value="<?php echo(int)($hub1EffectExperience['revision']??0);?>">
      <input type="hidden" name="hub1_experience_hash" value="<?php echo felice080_e((string)($hub1EffectExperience['candidate_hash']??''));?>">
      <button class="btn btn-primary btn-sm" type="submit" name="hub1_experience_decision" value="approved" data-hub1-experience-approve<?php if(($hub1EffectExperience['can_approve']??false)!==true):?> disabled hidden<?php endif;?>><?php echo $hub1EffectApproved?'Обновить опыт':'Сохранить в памяти';?></button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_experience_decision" value="rejected" data-hub1-experience-reject<?php if(($hub1EffectExperience['can_reject']??false)!==true):?> disabled hidden<?php endif;?>>Не сохранять</button>
    </form>
    <form method="post" action="<?php echo felice080_e($tabUrl('questions'));?>" data-hub1-experience-form="revoke" style="margin-top:6px">
      <?php $hub1EffectCommon();?>
      <input type="hidden" name="agent_action" value="hub1_direct_experience_decide">
      <input type="hidden" name="hub1_experience_revision" value="<?php echo(int)($hub1EffectExperience['revision']??0);?>">
      <input type="hidden" name="hub1_experience_hash" value="<?php echo felice080_e((string)($hub1EffectExperience['approved_hash']??''));?>">
      <button class="btn btn-link btn-sm" type="submit" name="hub1_experience_decision" value="revoked" data-hub1-experience-revoke<?php if(($hub1EffectExperience['can_revoke']??false)!==true):?> disabled hidden<?php endif;?>>Отозвать из памяти</button>
    </form>
    <div role="status" aria-live="polite" data-hub1-experience-message style="margin-top:5px"><?php echo felice080_e((string)($hub1EffectExperience['message']??''));?></div>
  </section>
  <script type="application/json" data-hub1-effect-state><?php echo json_encode($hub1Effect,JSON_HEX_TAG|JSON_HEX_AMP|JSON_HEX_APOS|JSON_HEX_QUOT|JSON_UNESCAPED_UNICODE|JSON_INVALID_UTF8_SUBSTITUTE);?></script>
</section>
