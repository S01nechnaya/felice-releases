<?php
/** FELICE HUB 1.0. Project preparation and saved-data readback, not external execution. */
require_once dirname(__DIR__,3).'/classes/hub_v100/project_progress.php';
$hub1ProgressState=null;
try {
    $hub1ProgressState=(new FeliceHub1ProgressJournal())->state((int)$mc['id'],$hub1Project,(int)$jobId);
}catch(Throwable $e){$hub1ProgressState=null;}
$hub1Prepared=is_array($hub1ProgressState['preparation']??null);
$hub1Observation=is_array($hub1ProgressState['observation']??null)?$hub1ProgressState['observation']:null;
$hub1Observations=[
  'matches_proposed_state'=>'Сохранённое состояние совпало с предложенным вариантом. Это не доказывает причину изменения или рост обращений.',
  'matches_original_state'=>'В сохранённых данных всё ещё указано исходное состояние.',
  'differs_from_both'=>'Сохранённое состояние отличается и от исходного, и от предложенного.',
  'no_rows'=>'В выбранном аккаунте пока нет сохранённой записи этого объекта.',
  'unavailable'=>'Не удалось прочитать сохранённое состояние объекта.',
  'manual_review_required'=>'Для складского проекта требуется проверка фактических документов; изменение остатка не означает выполнение закупки.',
];
?>
<div class="felice-hub1-preparation" style="border-top:1px solid #eee;margin-top:12px;padding-top:10px">
  <strong>Подготовка и проверка результата</strong>
  <?php if($hub1Prepared):?>
   <p class="text-muted" data-hub1-prep-state>Подготовка отмечена администратором: <?php echo felice080_e((string)$hub1ProgressState['preparation']['summary']); ?></p>
  <?php else:?><p class="text-muted" data-hub1-prep-state>Подготовка ещё не отмечена выполненной.</p><?php endif;?>
  <?php if($hub1Observation):?><p class="text-muted" data-hub1-observation-state><?php echo felice080_e($hub1Observations[$hub1Observation['status']]??'Результат сохранённой проверки доступен в журнале.'); ?></p><?php else:?><p class="text-muted" data-hub1-observation-state>Проверка сохранённого состояния пока не выполнена.</p><?php endif;?>
  <?php if($hub1ProgressState===null):?><p class="text-warning">Временно недоступен журнал подготовки; сохранение отключено.</p><?php else:?>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions')); ?>" data-hub1-progress-form>
    <input type="hidden" name="agent_action" value="hub1_project_progress">
    <input type="hidden" name="job_id" value="<?php echo (int)$jobId; ?>">
    <input type="hidden" name="case_id" value="<?php echo (int)$mc['id']; ?>">
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id); ?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']); ?>">
    <input type="hidden" name="hub1_approval_revision" value="<?php echo (int)$hub1ProgressState['approval_revision']; ?>">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf); ?>">
    <label>Что подготовлено (заполняет администратор)
     <textarea class="form-control" name="hub1_preparation_summary" maxlength="1500" rows="2" <?php echo $hub1Prepared?'readonly':'';?> placeholder="Например: подготовлен вариант объявления, изменения ещё не опубликованы."><?php echo $hub1Prepared?felice080_e((string)$hub1ProgressState['preparation']['summary']):'';?></textarea>
    </label>
    <div style="margin-top:8px">
      <button class="btn btn-default btn-sm" type="submit" name="hub1_progress_action" value="prepared" <?php echo $hub1Prepared?'disabled':''; ?>>Отметить подготовку</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_progress_action" value="observe" <?php echo $hub1Prepared?'':'disabled'; ?>>Сверить сохранённое состояние</button>
    </div>
    <div class="text-muted" data-hub1-progress-status role="status" aria-live="polite"></div>
  </form>
  <?php endif;?>
  <small class="text-muted">Сверка читает только данные ХАБа. Совпадение значений не подтверждает, кто изменил объект, и не доказывает эффект. Рекламные и складские изменения автоматически не выполняются.</small>
  <?php require __DIR__.'/hub1_execution_intent.php'; ?>
</div>