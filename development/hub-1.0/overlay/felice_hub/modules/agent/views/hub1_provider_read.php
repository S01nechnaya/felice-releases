<?php
/** Existing project card: one explicitly requested read, never an execution form. */
$hub1Read=is_array($hub1ReadView??null)?$hub1ReadView:[];
$hub1ReadState=(string)($hub1Read['state']??'unavailable');
$hub1ReadApproved=($hub1State['status']??'')==='approved_for_preparation';
$hub1ReadJob=(int)($hub1Read['read_job_id']??0);
$hub1ReadAudit=(int)($hub1Read['last_request_audit_id']??0);
$hub1ReadCanRequest=($hub1Read['can_request']??false)===true;
$hub1ReadPending=in_array($hub1ReadState,['pending','running'],true);
$hub1ReadCurrent=is_array($hub1Read['current_terms']??null)?$hub1Read['current_terms']:null;
$hub1ReadProposed=is_array($hub1Read['proposed_terms']??null)?$hub1Read['proposed_terms']:null;
$hub1ReadObserved=is_string($hub1Read['observed_at']??null)?$hub1Read['observed_at']:'';
$hub1ReadAdded=is_string($hub1Read['added_phrase']??null)?$hub1Read['added_phrase']:'';
$hub1ExecutionComparison=is_array($hub1ExecuteView['current_terms']??null)&&is_array($hub1ExecuteView['target_terms']??null);
$hub1ReadTime=$hub1ReadObserved;
if($hub1ReadObserved!==''&&isset($feliceFmtDateTime)&&is_callable($feliceFmtDateTime))
    $hub1ReadTime=(string)$feliceFmtDateTime($hub1ReadObserved);
?>
<section data-hub1-provider-read data-hub1-read-state="<?php echo felice080_e($hub1ReadState); ?>"
    data-hub1-read-can-request="<?php echo $hub1ReadCanRequest?'1':'0'; ?>"
    data-hub1-read-job="<?php echo $hub1ReadJob; ?>" style="border-top:1px solid #e8ebef;margin-top:12px;padding-top:10px"
    <?php if(!$hub1ReadApproved):?> hidden<?php endif;?>>
  <h5 style="margin-top:0"><strong>Актуальные настройки кампании</strong></h5>
  <p class="text-muted">Проверка получит текущие минус-фразы этой кампании из Яндекс Директа. Настройки рекламы не изменятся.</p>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions')); ?>" data-hub1-read-form>
    <input type="hidden" name="agent_tab" value="questions">
    <input type="hidden" name="job_id" value="<?php echo(int)$jobId;?>">
    <input type="hidden" name="case_id" value="<?php echo(int)$mc['id'];?>">
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id);?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']);?>">
    <input type="hidden" name="hub1_revision" value="<?php echo(int)$hub1State['revision'];?>">
    <input type="hidden" name="hub1_last_request_audit_id" value="<?php echo $hub1ReadAudit;?>">
    <input type="hidden" name="hub1_read_consent" value="1">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf);?>">
    <button class="btn btn-default btn-sm" type="submit" name="agent_action" value="hub1_provider_read_request" data-hub1-read-request
        <?php if(!$hub1ReadCanRequest||$hub1ReadPending):?> disabled<?php endif;?>>Проверить актуальные данные</button>
    <button class="btn btn-link btn-sm" type="submit" name="agent_action" value="hub1_provider_read_status" data-hub1-read-refresh
        <?php if(!$hub1ReadPending&&!($hub1ReadJob>0&&in_array($hub1ReadState,['stale','blocked','unavailable'],true))):?> hidden<?php endif;?>>Обновить статус</button>
    <div role="status" aria-live="polite" data-hub1-read-message style="margin-top:7px"><?php echo felice080_e((string)($hub1Read['message']??'Не удалось получить историю проверки. Обновите карточку.')); ?></div>
  </form>
  <p class="text-muted" data-hub1-read-observed<?php if($hub1ReadObserved===''):?> hidden<?php endif;?> style="margin-top:7px">Данные получены: <time data-hub1-read-time datetime="<?php echo felice080_e($hub1ReadObserved);?>"><?php echo felice080_e($hub1ReadTime);?></time></p>
  <p data-hub1-read-added<?php if($hub1ReadAdded===''):?> hidden<?php endif;?>>Предложенная минус-фраза: <strong data-hub1-read-phrase><?php echo felice080_e($hub1ReadAdded);?></strong></p>
  <div class="felice-hub1-project-kv" data-hub1-read-comparison<?php if($hub1ReadCurrent===null||$hub1ExecutionComparison):?> hidden<?php endif;?>>
    <div><strong data-hub1-read-current-label><?php echo $hub1ReadState==='stale'?'На момент последней проверки':'В Директе на момент проверки'; ?></strong><pre data-hub1-read-current><?php echo felice080_e($hub1ReadCurrent===null?'':($hub1ReadCurrent?implode("\n",$hub1ReadCurrent):'Минус-фраз нет.')); ?></pre></div>
    <div data-hub1-read-proposed-section<?php if($hub1ReadProposed===null):?> hidden<?php endif;?>><strong>После добавления</strong><pre data-hub1-read-proposed><?php echo felice080_e($hub1ReadProposed===null?'':($hub1ReadProposed?implode("\n",$hub1ReadProposed):'Минус-фраз нет.')); ?></pre></div>
  </div>
</section>
