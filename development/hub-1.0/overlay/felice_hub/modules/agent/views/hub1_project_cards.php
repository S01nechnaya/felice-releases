<?php
/** Independent Agent project cards. DO NOT use legacy management_decision. */
require_once dirname(__DIR__,3).'/classes/hub_v100/proposal_review.php';
$hub1Projects=felice_hub1_case_projects((array)($mc??[]));
if($hub1Projects):
    $hub1Labels=['not_requested'=>'На рассмотрении','approved_for_preparation'=>'Согласована подготовка','rejected'=>'Отклонено',
        'deferred'=>'Отложено','revision_requested'=>'Требуется доработка'];
    $hub1SourceLabels=['avito'=>'Авито','yandex_direct'=>'Яндекс Директ','inventory'=>'Аналитик продаж'];
    $hub1Journal=null;$hub1JournalError=false;
    try{$hub1Journal=new FeliceHub1ProposalJournal();}catch(Throwable $e){$hub1JournalError=true;}
?>
<style>
.felice-hub1-projects{margin:15px 0;border-top:1px solid #dce5ed;padding-top:12px}
.felice-hub1-project-card{border:1px solid #dce5ed;border-radius:8px;padding:12px;margin:10px 0;background:#fff}
.felice-hub1-project-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;flex-wrap:wrap}
.felice-hub1-project-kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px;margin:9px 0}
.felice-hub1-project-kv pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:200px;overflow:auto;background:#f8fafc;border:1px solid #e8ebef;padding:8px;font-size:12px}
.felice-hub1-project-form .btn{margin:2px 6px 2px 0}
.felice-hub1-project-form textarea{max-width:680px}
</style>
<section class="felice-hub1-projects" aria-label="Отдельные предложения FELICE Agent">
<h4>Отдельные проекты FELICE Agent</h4>
<p class="text-muted">Согласование касается только подготовки указанного проекта. Ни реклама, ни закупки, ни сообщения клиентам автоматически не изменяются. Старые кнопки «Принять / Отклонить» ниже относятся к другому поручению.</p>
<?php foreach($hub1Projects as $hub1Id=>$hub1Project):
    $hub1State=null;
    if($hub1Journal!==null){
        try{$hub1State=$hub1Journal->current((int)$mc['id'],$hub1Project,(int)$jobId);}
        catch(Throwable $e){$hub1JournalError=true;}
    }
    $hub1Reviewable=is_array($hub1State)&&!$hub1JournalError&&!empty($mc['can_manage']);
    $hub1Status=$hub1State['status']??'unavailable';
    $hub1StatusText=$hub1Labels[$hub1Status]??'История решения временно недоступна';
    $hub1Before=json_encode($hub1Project['before'],JSON_PRETTY_PRINT|JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
    $hub1After=json_encode($hub1Project['after'],JSON_PRETTY_PRINT|JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_INVALID_UTF8_SUBSTITUTE);
?>
<div class="felice-hub1-project-card" data-hub1-project-id="<?php echo felice080_e($hub1Id); ?>">
  <div class="felice-hub1-project-head">
    <div><small><?php echo felice080_e($hub1SourceLabels[$hub1Project['source']]??$hub1Project['source']); ?> · Объект <?php echo felice080_e($hub1Project['object_id']); ?></small>
    <div><strong><?php echo felice080_e($hub1Project['title']); ?></strong></div>
    <small>Проект <?php echo felice080_e($hub1Id); ?> · версия <?php echo felice080_e(substr($hub1Project['payload_hash'],0,12)); ?></small></div>
    <span class="label label-default" data-hub1-decision-label><?php echo felice080_e($hub1StatusText); ?></span>
  </div>
  <?php if($hub1Project['rationale']!==''):?><p><?php echo nl2br(felice080_e($hub1Project['rationale']));?></p><?php endif;?>
  <div class="felice-hub1-project-kv">
   <div><strong>Сейчас</strong><pre><?php echo felice080_e((string)$hub1Before); ?></pre></div>
   <div><strong>Предлагается</strong><pre><?php echo felice080_e((string)$hub1After); ?></pre></div>
  </div>
  <small>Показатель: <?php echo felice080_e($hub1Project['expected_kpi']?:'по результатам проверки'); ?>. Основания: <?php echo felice080_e(implode(', ',array_slice($hub1Project['evidence_refs'],0,8))); ?>.</small>
  <?php if($hub1Status==='approved_for_preparation'):?><p class="text-muted"><strong>Подготовка согласована.</strong> Исполнение не начато; для внешнего действия потребуется отдельное точное подтверждение.</p><?php endif;?>
  <?php if($hub1Status==='approved_for_preparation' && $hub1Reviewable)require __DIR__.'/hub1_project_progress.php'; ?>
  <?php if($hub1Reviewable):?>
  <form method="post" action="<?php echo felice080_e($tabUrl('questions')); ?>" class="felice-hub1-project-form" data-hub1-review-form>
    <input type="hidden" name="agent_action" value="hub1_proposal_decision">
    <input type="hidden" name="agent_tab" value="questions">
    <input type="hidden" name="job_id" value="<?php echo(int)$jobId;?>">
    <input type="hidden" name="case_id" value="<?php echo(int)$mc['id'];?>">
    <input type="hidden" name="hub1_proposal_id" value="<?php echo felice080_e($hub1Id);?>">
    <input type="hidden" name="hub1_payload_hash" value="<?php echo felice080_e($hub1Project['payload_hash']);?>">
    <input type="hidden" name="hub1_revision" value="<?php echo(int)$hub1State['revision'];?>">
    <input type="hidden" name="felice_agent086_csrf" value="<?php echo felice080_e($csrf);?>">
    <label>Комментарий к проекту (необязательно)
      <textarea class="form-control" name="hub1_comment" maxlength="1500" rows="2"></textarea>
    </label>
    <div style="margin-top:8px">
      <button class="btn btn-primary btn-sm" type="submit" name="hub1_decision" value="approved_for_preparation">Согласовать подготовку</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="revision_requested">Доработать</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="deferred">Отложить</button>
      <button class="btn btn-default btn-sm" type="submit" name="hub1_decision" value="rejected">Отклонить</button>
    </div>
    <div role="status" aria-live="polite" class="felice-hub1-project-result" style="margin-top:5px"></div>
  </form>
  <?php elseif($hub1JournalError):?><p class="text-warning">Не удалось получить историю согласования. Действия временно недоступны; исходный проект сохранён.</p><?php endif;?>
</div>
<?php endforeach;?></section>
<?php endif;?>