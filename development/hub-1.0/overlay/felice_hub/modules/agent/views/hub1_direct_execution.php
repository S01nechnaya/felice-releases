<?php
/** One final confirmation of the exact server-built campaign change. */
$hub1Execute=is_array($hub1ExecuteView??null)?$hub1ExecuteView:[];
$hub1ExecuteState=(string)($hub1Execute['state']??'unavailable');
$hub1ExecuteJob=(int)($hub1Execute['execute_job_id']??0);
$hub1ExecuteAudit=(int)($hub1Execute['last_execution_request_audit_id']??0);
$hub1ExecuteCanConfirm=($hub1Execute['can_confirm']??false)===true;
$hub1ExecuteCanReconcile=($hub1Execute['can_reconcile']??false)===true;
$hub1ExecuteExpires=is_string($hub1Execute['confirmation_expires_at']??null)?$hub1Execute['confirmation_expires_at']:'';
$hub1ExecuteFresh=$hub1ExecuteExpires!==''&&strtotime($hub1ExecuteExpires)!==false&&strtotime($hub1ExecuteExpires)>time();
$hub1ExecuteReconcile=is_array($hub1Execute['reconciliation']??null)?$hub1Execute['reconciliation']:[];
$hub1ExecuteReconcilePending=in_array($hub1ExecuteReconcile['state']??'',['pending','running'],true);
$hub1UnknownReview=is_array($hub1Execute['unknown_review']??null)?$hub1Execute['unknown_review']:[];
$hub1UnknownCanReview=($hub1UnknownReview['can_review']??false)===true&&strtotime((string)($hub1UnknownReview['expires_at']??''))>time();
$hub1ExecuteCurrent=is_array($hub1Execute['current_terms']??null)?$hub1Execute['current_terms']:null;
$hub1ExecuteTarget=is_array($hub1Execute['target_terms']??null)?$hub1Execute['target_terms']:null;
$hub1ExecuteAccountName=(string)($hub1Execute['account_name']??$mc['account_name']??'');
if(trim($hub1ExecuteAccountName)==='')$hub1ExecuteAccountName='Аккаунт '.(int)($hub1Project['payload']['account_id']??0);
$hub1ExecuteHidden=(!$hub1Execute||($hub1ExecuteState==='not_ready'&&$hub1ExecuteJob<1));
$hub1ExecuteList=static function(?array $terms):string{return$terms===null?'':($terms?implode("\n",$terms):'Минус-фраз нет.');};
?>
<section data-hub1-direct-execution data-hub1-execute-account-id="<?php echo(int)($hub1Project['payload']['account_id']??0);?>" data-hub1-execute-object-id="<?php echo felice080_e((string)($hub1Project['object_id']??''));?>" style="border-top:1px solid #e8ebef;margin-top:12px;padding-top:10px"<?php if($hub1ExecuteHidden):?> hidden<?php endif;?>>
  <h5 style="margin-top:0"><strong>Применение минус-фразы</strong></h5>
  <p><span data-hub1-execute-account><?php echo felice080_e($hub1ExecuteAccountName);?></span>
    · Кампания <strong data-hub1-execute-campaign><?php echo felice080_e((string)($hub1Execute['object_id']??$hub1Project['object_id']??''));?></strong></p>
  <p data-hub1-execute-phrase-row<?php if(!is_string($hub1Execute['added_phrase']??null)||$hub1Execute['added_phrase']===''):?> hidden<?php endif;?>>Добавить минус-фразу: <strong data-hub1-execute-phrase><?php echo felice080_e((string)($hub1Execute['added_phrase']??''));?></strong></p>
  <div class="felice-hub1-project-kv" data-hub1-execute-comparison<?php if($hub1ExecuteCurrent===null||$hub1ExecuteTarget===null):?> hidden<?php endif;?>>
    <div><strong>Список на момент проверки</strong><pre data-hub1-execute-current><?php echo felice080_e($hub1ExecuteList($hub1ExecuteCurrent));?></pre></div>
    <div><strong>Список после добавления</strong><pre data-hub1-execute-target><?php echo felice080_e($hub1ExecuteList($hub1ExecuteTarget));?></pre></div>
  </div>
  <p class="text-muted" data-hub1-execute-consent-note<?php if(!$hub1ExecuteCanConfirm):?> hidden<?php endif;?>>Кнопка ниже подтверждает применение показанного изменения к этой кампании. Перед применением настройки будут проверены повторно.</p>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions'));?>" data-hub1-execution-form>
    <input type="hidden" name="agent_tab" value="questions">
    <input type="hidden" name="job_id" value="<?php echo(int)$jobId;?>">
    <input type="hidden" name="case_id" value="<?php echo(int)$mc['id'];?>">
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id);?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']);?>">
    <input type="hidden" name="hub1_revision" value="<?php echo(int)($hub1State['revision']??0);?>">
    <input type="hidden" name="hub1_confirmation_hash" value="<?php echo felice080_e((string)($hub1Execute['confirmation_hash']??''));?>">
    <input type="hidden" name="hub1_last_execution_request_audit_id" value="<?php echo $hub1ExecuteAudit;?>">
    <input type="hidden" name="execute_job_id" value="<?php echo $hub1ExecuteJob;?>">
    <input type="hidden" name="hub1_last_reconcile_request_audit_id" value="<?php echo(int)($hub1ExecuteReconcile['last_request_audit_id']??0);?>">
    <input type="hidden" name="hub1_execution_consent" value="1">
    <input type="hidden" name="hub1_read_consent" value="1">
    <input type="hidden" name="hub1_unknown_review_result_id" value="<?php echo(int)($hub1UnknownReview['result_audit_id']??0);?>">
    <input type="hidden" name="hub1_unknown_review_result_hash" value="<?php echo felice080_e((string)($hub1UnknownReview['result_sha256']??''));?>">
    <input type="hidden" name="hub1_unknown_review_consent" value="1">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf);?>">
    <button class="btn btn-primary btn-sm" type="submit" name="agent_action" value="hub1_direct_execute_confirm" data-hub1-execute-confirm<?php if(!$hub1ExecuteCanConfirm||!$hub1ExecuteFresh):?> disabled hidden<?php endif;?>>Применить это изменение</button>
    <button class="btn btn-default btn-sm" type="submit" name="agent_action" value="hub1_direct_execute_reconcile" data-hub1-execute-reconcile<?php if(!$hub1ExecuteCanReconcile||$hub1ExecuteReconcilePending):?> disabled<?php endif;?><?php if(!$hub1ExecuteCanReconcile):?> hidden<?php endif;?>>Проверить результат</button>
    <button class="btn btn-warning btn-sm" type="submit" name="agent_action" value="hub1_direct_execute_review" data-hub1-execute-review<?php if(!$hub1UnknownCanReview):?> disabled hidden<?php endif;?>>Завершить разбор — разрешить только новые отдельные проекты</button>
    <button class="btn btn-link btn-sm" type="submit" name="agent_action" value="hub1_direct_execute_status" data-hub1-execute-status<?php if($hub1ExecuteJob<1&&!$hub1ExecuteCanConfirm):?> hidden<?php endif;?>>Обновить статус</button>
    <div role="status" aria-live="polite" data-hub1-execute-message style="margin-top:7px"><?php echo felice080_e((string)($hub1Execute['message']??'Состояние применения временно недоступно. Обновите карточку.'));?></div>
  </form>
  <section data-hub1-execute-reconciliation<?php if(($hub1ExecuteReconcile['state']??'idle')==='idle'):?> hidden<?php endif;?> style="margin-top:10px">
    <p data-hub1-execute-reconcile-message><?php echo felice080_e((string)($hub1ExecuteReconcile['message']??''));?></p>
    <p class="text-muted" data-hub1-execute-observed<?php if(!is_string($hub1ExecuteReconcile['observed_at']??null)):?> hidden<?php endif;?>>Проверено: <time data-hub1-execute-observed-time datetime="<?php echo felice080_e((string)($hub1ExecuteReconcile['observed_at']??''));?>"><?php echo felice080_e((string)($hub1ExecuteReconcile['observed_at']??''));?></time></p>
    <pre data-hub1-execute-observed-terms<?php if(!is_array($hub1ExecuteReconcile['current_terms']??null)):?> hidden<?php endif;?>><?php echo felice080_e($hub1ExecuteList(is_array($hub1ExecuteReconcile['current_terms']??null)?$hub1ExecuteReconcile['current_terms']:null));?></pre>
  </section>
  <section data-hub1-execute-review-section<?php if(($hub1UnknownReview['state']??'idle')==='idle'):?> hidden<?php endif;?> style="margin-top:10px">
    <p data-hub1-execute-review-message><?php echo felice080_e((string)($hub1UnknownReview['message']??''));?></p>
    <p class="text-muted" data-hub1-execute-reviewed<?php if(!is_string($hub1UnknownReview['reviewed_at']??null)):?> hidden<?php endif;?>>Решение сохранено: <time data-hub1-execute-reviewed-time datetime="<?php echo felice080_e((string)($hub1UnknownReview['reviewed_at']??''));?>"><?php echo felice080_e((string)($hub1UnknownReview['reviewed_at']??''));?></time></p>
  </section>
  <script type="application/json" data-hub1-execution-state><?php echo json_encode($hub1Execute,JSON_HEX_TAG|JSON_HEX_AMP|JSON_HEX_APOS|JSON_HEX_QUOT|JSON_UNESCAPED_UNICODE|JSON_INVALID_UTF8_SUBSTITUTE);?></script>
</section>
