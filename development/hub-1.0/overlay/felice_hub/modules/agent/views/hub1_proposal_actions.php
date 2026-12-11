<?php
/** One event delegate; does not reuse legacy management-case forms. */
?>
<script>
(function(){
  if(window.feliceHub1ReviewDelegated)return;
  window.feliceHub1ReviewDelegated=true;
  const labels={approved_for_preparation:'Согласовано · ожидает безопасного исполнения',rejected:'Отклонено',
    deferred:'Отложено',revision_requested:'Требуется доработка'};
  document.addEventListener('submit',async function(ev){
    const form=ev.target;
    if(!(form instanceof HTMLFormElement)||!form.matches('[data-hub1-review-form]'))return;
    ev.preventDefault();
    const btn=ev.submitter;
    const decision=btn?.value;
    if(!Object.prototype.hasOwnProperty.call(labels,decision))return;
    const output=form.querySelector('.felice-hub1-project-result');
    const buttons=Array.from(form.querySelectorAll('button[type="submit"]'));
    const data=new FormData(form);data.set('hub1_decision',decision);
    buttons.forEach(x=>x.disabled=true);
    if(output)output.textContent='Сохранение решения…';
    try{
      const r=await fetch(form.action,{method:'POST',credentials:'same-origin',body:data,
        headers:{'Accept':'application/json','X-Requested-With':'XMLHttpRequest'}});
      const body=await r.json();
      if(!r.ok||body?.ok!==true||body?.schema!=='felice.hub1.proposal.review_response.v1'
          ||body.proposal_id!==data.get('hub1_proposal_id')||!Number.isInteger(body.revision)
          ||!Object.prototype.hasOwnProperty.call(labels,body.status)){
        if(output)output.textContent=String(body?.error||'Сохранение не подтверждено. Обновите карточку.');
        return;
      }
      form.elements.namedItem('hub1_revision').value=String(body.revision);
      if(typeof body.csrf==='string'&&body.csrf){
        document.querySelectorAll('input[name="felice_agent086_csrf"]').forEach(x=>x.value=body.csrf);
      }
      const card=form.closest('[data-hub1-project-id]');
      const label=card?.querySelector('[data-hub1-decision-label]');
      if(label)label.textContent=labels[body.status];
      if(body.status==='approved_for_preparation'){
        const approve=form.querySelector('button[name="hub1_decision"][value="approved_for_preparation"]');
        if(approve)approve.remove();
        let note=card?.querySelector('[data-hub1-approved-state]');
        if(!note&&card){note=document.createElement('p');note.className='text-muted';note.setAttribute('data-hub1-approved-state','');form.before(note);}
        if(note)note.textContent='Предложение согласовано. Исполнитель пока не подключён; внешних изменений не было.';
      }
      if(output)output.textContent=body.status==='approved_for_preparation'?'Согласовано. Следующие технические проверки выполняются внутри ХАБа, когда будет подключён исполнитель.':'Решение сохранено. Никаких внешних действий не выполнено.';
    }catch(err){if(output)output.textContent='Сервер не подтвердил решение. Проверьте карточку перед повтором.';}
    finally{buttons.forEach(x=>x.disabled=false);}
  });
})();
</script>