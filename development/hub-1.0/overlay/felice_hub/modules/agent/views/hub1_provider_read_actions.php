<?php // Read status polling never grants consent or submits an advertising change. ?>
<script>
(function(){
  'use strict';
  if(window.feliceHub1ProviderReadLoaded)return;
  window.feliceHub1ProviderReadLoaded=true;
  const states=new Set(['idle','not_approved','pending','running','read','already_applied','stale','blocked','unavailable']);
  const tracked=new WeakMap();
  const pending=state=>state==='pending'||state==='running';
  const field=(form,name)=>form.elements.namedItem(name);
  const value=(form,name)=>String(field(form,name)?.value??'');
  const section=form=>form.closest('[data-hub1-provider-read]');
  const identity=form=>['job_id','case_id','hub1_proposal_id','hub1_payload_hash','hub1_revision'].map(name=>value(form,name)).join('|');
  const text=(root,selector,content)=>{const node=root.querySelector(selector);if(node)node.textContent=content;};
  const hide=(root,selector,hidden)=>{const node=root.querySelector(selector);if(node)node.hidden=hidden;};
  function local(form){
    if(!tracked.has(form))tracked.set(form,{epoch:0,busy:false,timer:null,started:0,failures:0,uncertain:false,controller:null});
    return tracked.get(form);
  }
  function clearTimer(state){if(state.timer!==null)clearTimeout(state.timer);state.timer=null;}
  function usable(form,epoch,signature){return form.isConnected!==false&&local(form).epoch===epoch&&identity(form)===signature;}
  function controls(form){
    const root=section(form),state=local(form);if(!root)return;
    const status=root.getAttribute('data-hub1-read-state');
    const request=form.querySelector('[data-hub1-read-request]');
    const refresh=form.querySelector('[data-hub1-read-refresh]');
    if(request)request.disabled=state.busy||state.uncertain||root.hidden||pending(status)||root.getAttribute('data-hub1-read-can-request')!=='1';
    if(refresh){
      refresh.disabled=state.busy||root.hidden;
      refresh.hidden=!(state.uncertain||pending(status)||(Number(root.getAttribute('data-hub1-read-job'))>0&&['stale','blocked','unavailable'].includes(status)));
    }
  }
  function validView(view,form,allowAuditReset){
    if(!view||view.schema!=='felice.hub1.provider_read.view.v1'||!states.has(view.state)||
       view.can_execute!==false||view.external_writes_performed!==false||typeof view.can_request!=='boolean'||
       !Number.isSafeInteger(view.job_id)||String(view.job_id)!==value(form,'job_id')||
       !Number.isSafeInteger(view.case_id)||String(view.case_id)!==value(form,'case_id')||
       view.proposal_id!==value(form,'hub1_proposal_id')||view.payload_hash!==value(form,'hub1_payload_hash')||
       !Number.isSafeInteger(view.approval_revision)||String(view.approval_revision)!==value(form,'hub1_revision')||
       !Number.isSafeInteger(view.last_request_audit_id)||view.last_request_audit_id<0||
       (!allowAuditReset&&view.last_request_audit_id<Number(value(form,'hub1_last_request_audit_id')))||
       !(view.read_job_id===null||(Number.isSafeInteger(view.read_job_id)&&view.read_job_id>0))||
       typeof view.message!=='string'||view.message.length>3000||typeof view.reason!=='string'||view.reason.length>200||
       !(view.observed_at===null||(typeof view.observed_at==='string'&&view.observed_at.length<=40&&Number.isFinite(Date.parse(view.observed_at))))||
       !(view.added_phrase===null||(typeof view.added_phrase==='string'&&view.added_phrase.length<=2048)))return false;
    for(const terms of [view.current_terms,view.proposed_terms]){
      if(terms!==null&&(!Array.isArray(terms)||terms.length>401||terms.some(term=>typeof term!=='string'||term.length>2048)))return false;
    }
    const oldJob=Number(section(form)?.getAttribute('data-hub1-read-job')||0);
    if(!allowAuditReset&&view.last_request_audit_id===Number(value(form,'hub1_last_request_audit_id'))&&oldJob>0&&
       view.read_job_id!==oldJob&&view.state!=='not_approved')return false;
    return true;
  }
  function applyView(form,view){
    const root=section(form),state=local(form);if(!root)return;
    clearTimer(state);state.failures=0;state.uncertain=false;
    root.setAttribute('data-hub1-read-state',view.state);
    root.setAttribute('data-hub1-read-can-request',view.can_request?'1':'0');
    root.setAttribute('data-hub1-read-job',String(view.read_job_id||0));
    root.hidden=view.state==='not_approved';
    field(form,'hub1_last_request_audit_id').value=String(view.last_request_audit_id);
    text(root,'[data-hub1-read-message]',view.message);
    hide(root,'[data-hub1-read-observed]',view.observed_at===null);
    const when=root.querySelector('[data-hub1-read-time]');
    if(when){when.setAttribute('datetime',view.observed_at||'');when.textContent=view.observed_at?new Date(view.observed_at).toLocaleString('ru-RU'):'';}
    hide(root,'[data-hub1-read-added]',!view.added_phrase);
    text(root,'[data-hub1-read-phrase]',view.added_phrase||'');
    hide(root,'[data-hub1-read-comparison]',view.current_terms===null);
    hide(root,'[data-hub1-read-proposed-section]',view.proposed_terms===null);
    text(root,'[data-hub1-read-current-label]',view.state==='stale'?'На момент последней проверки':'В Директе на момент проверки');
    const list=terms=>terms===null?'':(terms.length?terms.join('\n'):'Минус-фраз нет.');
    text(root,'[data-hub1-read-current]',list(view.current_terms));
    text(root,'[data-hub1-read-proposed]',list(view.proposed_terms));
    if(!pending(view.state))state.started=0;
    controls(form);
  }
  function schedule(form){
    const root=section(form),state=local(form);clearTimer(state);
    if(form.isConnected===false||!root||root.hidden||!pending(root.getAttribute('data-hub1-read-state'))||state.busy||state.failures>=3)return;
    if(!state.started)state.started=Date.now();
    if(Date.now()-state.started>=120000){
      text(root,'[data-hub1-read-message]','Проверка продолжается. Нажмите «Обновить статус», чтобы получить её результат.');
      controls(form);return;
    }
    state.timer=setTimeout(function(){
      state.timer=null;
      if(document.hidden){schedule(form);return;}
      run(form,'status',false);
    },2000);
  }
  async function run(form,mode,manual){
    const root=section(form),state=local(form);if(!root||root.hidden||form.isConnected===false||state.busy)return;
    if(mode==='request'&&(state.uncertain||pending(root.getAttribute('data-hub1-read-state'))||root.getAttribute('data-hub1-read-can-request')!=='1'))return;
    if(manual){state.started=Date.now();state.failures=0;}
    clearTimer(state);state.busy=true;controls(form);form.setAttribute('aria-busy','true');
    if(mode==='request')document.dispatchEvent(new CustomEvent('felice-hub1-provider-read',{
      detail:{form,phase:'requesting',response:null}}));
    const epoch=state.epoch,signature=identity(form),data=new FormData(form);
    data.set('agent_action',mode==='request'?'hub1_provider_read_request':'hub1_provider_read_status');
    if(mode==='status')data.delete('hub1_read_consent');
    text(root,'[data-hub1-read-message]',mode==='request'?'Запускаем проверку текущих данных…':'Обновляем статус проверки…');
    const controller=window.AbortController?new window.AbortController():null;state.controller=controller;
    const deadline=controller?setTimeout(()=>controller.abort(),20000):null;
    let recover=false;
    try{
      const response=await fetch(form.action,{method:'POST',credentials:'same-origin',cache:'no-store',body:data,
        headers:{Accept:'application/json','X-Requested-With':'XMLHttpRequest'},signal:controller?.signal});
      const body=await response.json();
      if(!usable(form,epoch,signature))return;
      if(!response.ok||body?.ok!==true||body.schema!=='felice.hub1.provider_read.response.v1'||!validView(body.provider_read,form,false))
        throw new Error('Unconfirmed provider read state');
      applyView(form,body.provider_read);
      document.dispatchEvent(new CustomEvent('felice-hub1-provider-read',{detail:{form,phase:'received',response:body}}));
      // These endpoints never rotate CSRF. A late status response must not undo
      // a newer session token returned by a decision on another project card.
    }catch(error){
      if(!usable(form,epoch,signature))return;
      state.failures++;state.uncertain=state.uncertain||mode==='request';recover=mode==='request';
      text(root,'[data-hub1-read-message]',recover?'Ответ о запуске не получен. Проверяем, сохранился ли запрос…':'Не удалось обновить статус. Нажмите «Обновить статус» или обновите карточку.');
    }finally{
      if(deadline!==null)clearTimeout(deadline);
      if(usable(form,epoch,signature)){state.busy=false;state.controller=null;form.removeAttribute('aria-busy');controls(form);}
    }
    if(!usable(form,epoch,signature))return;
    // A lost enqueue response is recovered only by a saved-state read. Never resubmit consent.
    if(recover){await run(form,'status',false);return;}
    schedule(form);
  }
  document.addEventListener('submit',function(event){
    const form=event.target;
    if(!(form instanceof HTMLFormElement)||!form.matches('[data-hub1-read-form]'))return;
    event.preventDefault();
    const action=event.submitter?.name==='agent_action'?event.submitter.value:'';
    const mode=action==='hub1_provider_read_request'?'request':action==='hub1_provider_read_status'?'status':null;
    if(mode===null)return;
    return run(form,mode,true);
  });
  document.addEventListener('felice-hub1-proposal-decision',function(event){
    const review=event.detail?.form,body=event.detail?.response;
    if(!(review instanceof HTMLFormElement)||!body)return;
    const card=review.closest('[data-hub1-project-id]'),form=card?.querySelector('[data-hub1-read-form]');
    if(!(form instanceof HTMLFormElement))return;
    const state=local(form);state.epoch++;clearTimer(state);state.controller?.abort();state.controller=null;
    state.busy=false;state.started=0;state.uncertain=false;form.removeAttribute('aria-busy');
    field(form,'hub1_revision').value=String(body.revision);
    if(validView(body.provider_read,form,true)){applyView(form,body.provider_read);schedule(form);return;}
    // A confirmed new decision invalidates old observations even when its view is unavailable.
    const root=section(form);root.hidden=body.status!=='approved_for_preparation';
    root.setAttribute('data-hub1-read-state','unavailable');root.setAttribute('data-hub1-read-can-request','0');root.setAttribute('data-hub1-read-job','0');
    hide(root,'[data-hub1-read-comparison]',true);hide(root,'[data-hub1-read-observed]',true);hide(root,'[data-hub1-read-added]',true);
    text(root,'[data-hub1-read-current]','');text(root,'[data-hub1-read-proposed]','');
    text(root,'[data-hub1-read-message]','Решение сохранено. Обновите карточку перед проверкой актуальных данных.');controls(form);
  });
  function scan(){document.querySelectorAll('[data-hub1-read-form]').forEach(form=>{controls(form);schedule(form);});}
  document.addEventListener('felice-management-updated',scan);
  document.addEventListener('visibilitychange',function(){if(!document.hidden)scan();});
  scan();
})();
</script>
