<?php
/** Only an execution-intent preview. There is NO active external executor. */
require_once dirname(__DIR__,3).'/classes/hub_v100/execution_intent.php';
$hub1ExecutionView=null;$hub1ExistingRequest=null;$hub1ExecutionError=false;
try {
    $approval=is_array($hub1State??null)?$hub1State:[];
    $progress=is_array($hub1ProgressState??null)?$hub1ProgressState:[];
    $hub1ExecutionView=FeliceHub1ExecutionIntent::preview((array)$mc,$hub1Project,$approval,$progress,(int)$jobId);
    if($hub1ExecutionView['ready_to_request']){
        // An injected journal is useful for isolated view tests; normal HUB uses its own CRM connection.
        $journal=(isset($hub1ExecutionJournal)&&$hub1ExecutionJournal instanceof FeliceHub1ExecutionIntent)
            ?$hub1ExecutionJournal:new FeliceHub1ExecutionIntent();
        $hub1ExistingRequest=$journal->current($hub1Project,(int)$mc['id'],(int)$jobId);
    }
}catch(Throwable $e){$hub1ExecutionError=true;}
$hub1Ready=is_array($hub1ExecutionView)&&!empty($hub1ExecutionView['ready_to_request']);
$hub1Reason=$hub1ExecutionView['reason']??'readiness_unavailable';
$hub1Reasons=[
 'scope_or_owner_unavailable'=>'Нет доступа к области проекта.',
 'operation_not_allowlisted'=>'Этот тип изменения пока не выполняется через API. Закупки остаются ручными.',
 'new_preparation_approval_required'=>'Необходимо действующее согласование подготовки.',
 'preparation_not_recorded'=>'Сначала отметьте подготовку.',
 'approval_revision_changed'=>'Версия согласования изменилась.',
 'saved_state_not_read'=>'Сначала сверьте сохранённое состояние объекта.',
 'already_observed_proposed'=>'В сохранённых данных предлагаемый вариант уже установлен; новая заявка не нужна.',
 'saved_state_drift'=>'Сохранённое состояние отличается от исходного. Перед новым проектом нужно повторить анализ.',
 'saved_state_eligible_for_request'=>'Сохранено исходное состояние; заявку можно подготовить, но не исполнять.',
];
?>
<div class="felice-hub1-execution-preview" style="border-top:1px solid #e8ebee;padding-top:10px;margin-top:12px">
 <strong>Точное действие · отдельная заявка</strong>
 <p class="text-muted" data-hub1-execution-description><?php echo felice080_e($hub1Reasons[$hub1Reason]??'Действие пока недоступно.'); ?></p>
 <?php if($hub1Ready&&!$hub1ExecutionError&&is_array($hub1ExecutionView['plan'])):
    $ex=$hub1ExecutionView['plan'];
    $operationText=['avito.listing_title_replace_exact'=>'Авито — заменить заголовок одного объявления',
        'yandex_direct.add_exact_negative_phrase'=>'Директ — добавить одну минус-фразу в выбранную кампанию'];
 ?>
  <p><strong><?php echo felice080_e($operationText[$ex['operation']]??$ex['operation']); ?></strong><br>
     <small>Аккаунт <?php echo felice080_e((string)$ex['account_external_id']); ?> · объект <?php echo felice080_e((string)$ex['object_id']); ?></small></p>
  <?php if($hub1ExistingRequest!==null&&($hub1ExistingRequest['intent_hash']??null)===$hub1ExecutionView['intent_hash']):?>
    <p class="text-muted" data-hub1-execution-state>Заявка №<?php echo (int)$hub1ExistingRequest['audit_id']; ?> сохранена. Исполнение ожидает отдельной живой проверки API и нового точного согласования.</p>
  <?php else:?>
    <form method="post" action="<?php echo felice080_e($tabUrl('questions')); ?>" data-hub1-execution-request-form>
      <input type="hidden" name="agent_action" value="hub1_execution_request">
      <input type="hidden" name="job_id" value="<?php echo(int)$jobId; ?>">
      <input type="hidden" name="case_id" value="<?php echo(int)$mc['id']; ?>">
      <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id); ?>">
      <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']); ?>">
      <input type="hidden" name="hub1_intent_hash" value="<?php echo felice080_e((string)$hub1ExecutionView['intent_hash']); ?>">
      <input type="hidden" name="hub1_execution_approval_revision" value="<?php echo (int)$hub1State['revision']; ?>">
      <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf); ?>">
      <button type="submit" class="btn btn-default btn-sm">Сохранить заявку на исполнение (без запуска)</button>
      <div class="text-muted" data-hub1-execution-response role="status" aria-live="polite"></div>
    </form>
  <?php endif; ?>
 <?php endif; ?>
 <small class="text-muted">Сейчас нет подключённого исполнителя Авито/Директа. Заявка не меняет ничего во внешних системах и не разрешает выполнить действие позднее без нового подтверждения. Перед реальным применением потребуется чтение актуального состояния через API и точная проверка версии.</small>
</div>