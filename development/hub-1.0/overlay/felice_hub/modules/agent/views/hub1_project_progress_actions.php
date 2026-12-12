<?php
/** Independent event delegate for project progress. Does not click legacy approval buttons. */
?>
<script>
(function(){
  if(window.feliceHub1ProgressDelegated)return;
  window.feliceHub1ProgressDelegated=true;
  const labels={reported_prepared:'Подготовка отмечена.',
    matches_proposed_state:'Сохранённое состояние совпадает с предложенным. Это не подтверждает авторство изменения или его эффект.',
    matches_original_state:'Сохранено исходное состояние; предложенное изменение ещё не наблюдается.',
    differs_from_both:'Сохранённое состояние отличается от обоих вариантов.',
    no_rows:'Сохранённой записи объекта пока нет.', unavailable:'Не удалось получить сохранённое состояние.',
    manual_review_required:'Для этого проекта нужна сверка документов, а не только остатков.'};
  document.addEventListener('submit',async function(ev){
    const form=ev.target;
    if(!(form instanceof HTMLFormElement)||!form.matches('[data-hub1-progress-form]'))return;
    ev.preventDefault();
    const mode=ev.submitter?.value;
    if(mode!=='prepared'&&mode!=='observe')return;
    const label=form.querySelector('[data-hub1-progress-status]');
    const buttons=Array.from(form.querySelectorAll('button[type="submit"]'));
    const data=new FormData(form);data.set('hub1_progress_action',mode);
    buttons.forEach(b=>b.disabled=true);
    if(label)label.textContent='Сохранение результата…';
    try{
      const response=await fetch(form.action,{method:'POST',credentials:'same-origin',body:data,
        headers:{Accept:'application/json','X-Requested-With':'XMLHttpRequest'}});
      const payload=await response.json();
      if(!response.ok||payload?.ok!==true||payload?.schema!=='felice.hub1.project.progress_response.v1'||
         payload.proposal_id!==data.get('hub1_proposal_id')||payload.operation!==mode||
         typeof payload.status!=='string'||!Object.prototype.hasOwnProperty.call(labels,payload.status)){
        if(label)label.textContent=String(payload?.error||'Сохранение не подтверждено. Обновите карточку.');
        return;
      }
      if(typeof payload.csrf==='string'&&payload.csrf){
        document.querySelectorAll('input[name="felice_agent086_csrf"]').forEach(x=>x.value=payload.csrf);
      }
      const section=form.closest('.felice-hub1-preparation');
      if(mode==='prepared'){
        const n=section?.querySelector('[data-hub1-prep-state]');if(n)n.textContent='Подготовка отмечена администратором. Изменения не выполнялись автоматически.';
        const summary=form.elements.namedItem('hub1_preparation_summary');if(summary)summary.readOnly=true;
      }else{
        const n=section?.querySelector('[data-hub1-observation-state]');if(n)n.textContent=labels[payload.status];
      }
      if(label)label.textContent='Сохранено в журнале. Никаких внешних изменений не выполнено.';
    }catch(err){if(label)label.textContent='Сервер не подтвердил результат. Проверьте карточку перед повтором.';}
    finally{
      buttons.forEach(b=>{b.disabled=(b.value==='prepared'&&form.elements.namedItem('hub1_preparation_summary')?.readOnly)||
        (b.value==='observe'&&!form.elements.namedItem('hub1_preparation_summary')?.readOnly);});
    }
  });
})();
</script>