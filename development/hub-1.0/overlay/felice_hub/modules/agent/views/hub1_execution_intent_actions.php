<?php /** Separate delegate for saving inert execution requests; no external API. */ ?>
<script>
(function(){
 if(window.feliceHub1ExecutionIntentDelegate)return;
 window.feliceHub1ExecutionIntentDelegate=true;
 document.addEventListener('submit',async function(ev){
   const form=ev.target;
   if(!(form instanceof HTMLFormElement)||!form.matches('[data-hub1-execution-request-form]'))return;
   ev.preventDefault();
   const label=form.querySelector('[data-hub1-execution-response]');
   const btn=form.querySelector('button[type="submit"]');
   if(btn)btn.disabled=true;
   if(label)label.textContent='Сохранение заявки…';
   const data=new FormData(form);
   try{
     const rsp=await fetch(form.action,{method:'POST',credentials:'same-origin',body:data,
       headers:{Accept:'application/json','X-Requested-With':'XMLHttpRequest'}});
     const body=await rsp.json();
     if(!rsp.ok||body?.ok!==true||body?.schema!=='felice.hub1.execution.intent_response.v1'||
        body.proposal_id!==data.get('hub1_proposal_id')||
        body.intent_hash!==data.get('hub1_intent_hash')||
        body.external_writes_performed!==false||body.execution_enabled!==false||
        body.execution_authorization_issued!==false){
       if(label)label.textContent=String(body?.error||'Сохранение не подтверждено. Обновите карточку.');
       if(btn)btn.disabled=false;
       return;
     }
     if(typeof body.csrf==='string'&&body.csrf){
       document.querySelectorAll('input[name="felice_agent086_csrf"]').forEach(x=>x.value=body.csrf);
     }
     if(label)label.textContent='Заявка сохранена в журнале. Изменения не выполнялись; перед исполнением потребуется отдельное согласование.';
   }catch(err){
     if(label)label.textContent='Сервер не подтвердил сохранение. Проверьте карточку перед повтором.';
     if(btn)btn.disabled=false;
   }
 });
})();
</script>