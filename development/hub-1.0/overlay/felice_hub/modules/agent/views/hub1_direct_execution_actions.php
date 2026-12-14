<?php // Final consent, saved status, and explicitly read-only reconciliation. ?>
<script>
(function(){
  'use strict';
  if(window.feliceHub1DirectExecutionLoaded)return;
  window.feliceHub1DirectExecutionLoaded=true;
  const states=new Set(['unavailable','not_ready','ready','pending','running','applied','already_applied','stale','blocked','failed','unknown']);
  const readStates=new Set(['idle','pending','running','target_observed','before_observed','drift','unavailable']);
  const terminal=new Set(['applied','already_applied','stale','blocked','failed','unknown']);
  const terminalReads=new Set(['target_observed','before_observed','drift','unavailable']);
  const actions={confirm:'hub1_direct_execute_confirm',status:'hub1_direct_execute_status',reconcile:'hub1_direct_execute_reconcile',review:'hub1_direct_execute_review'};
  const reviewOf=view=>view?.unknown_review||{state:'idle',can_review:false,result_audit_id:null,result_sha256:null,expires_at:null,reviewed_at:null,message:''};
  const freshReview=view=>reviewOf(view).can_review===true&&Date.parse(reviewOf(view).expires_at)>Date.now();
  const tracked=new WeakMap();
  const field=(form,name)=>form.elements.namedItem(name);
  const value=(form,name)=>String(field(form,name)?.value??'');
  const section=form=>form.closest('[data-hub1-direct-execution]');
  const card=form=>form.closest('[data-hub1-project-id]');
  const identity=form=>['job_id','case_id','hub1_proposal_id','hub1_payload_hash','hub1_revision'].map(name=>value(form,name)).join('|');
  const pending=state=>state==='pending'||state==='running';
  const integer=(value,zero=false)=>Number.isSafeInteger(value)&&(zero?value>=0:value>0);
  const optionalId=value=>value===null||integer(value);
  const date=value=>value===null||(typeof value==='string'&&value.length<=40&&Number.isFinite(Date.parse(value)));
  const terms=value=>value===null||(Array.isArray(value)&&value.length<=401&&value.every(term=>typeof term==='string'&&term.length<=2048));
  const text=(root,selector,content)=>{const node=root.querySelector(selector);if(node)node.textContent=content;};
  const hide=(root,selector,hidden)=>{const node=root.querySelector(selector);if(node)node.hidden=hidden;};
  function local(form){
    if(!tracked.has(form))tracked.set(form,{epoch:0,busy:false,timer:null,expiry:null,started:0,failures:0,
      uncertain:false,controller:null,view:null,everAttempted:false,operation:null,externalChanged:false});
    return tracked.get(form);
  }
  function stopTimer(state,key){if(state[key]!==null)clearTimeout(state[key]);state[key]=null;}
  function usable(form,epoch,signature){return form.isConnected!==false&&local(form).epoch===epoch&&identity(form)===signature;}
  function validView(view,form,reset){
    const root=section(form),state=local(form);
    if(!root||!view||view.schema!=='felice.hub1.direct_execute.view.v1'||!states.has(view.state)||
       !integer(view.job_id)||String(view.job_id)!==value(form,'job_id')||
       !integer(view.case_id)||String(view.case_id)!==value(form,'case_id')||
       view.proposal_id!==value(form,'hub1_proposal_id')||view.payload_hash!==value(form,'hub1_payload_hash')||
       !integer(view.approval_revision,true)||String(view.approval_revision)!==value(form,'hub1_revision')||
       !integer(view.account_id)||String(view.account_id)!==root.getAttribute('data-hub1-execute-account-id')||
       typeof view.object_id!=='string'||view.object_id!==root.getAttribute('data-hub1-execute-object-id')||
       typeof view.account_name!=='string'||view.account_name.length>1000||
       typeof view.message!=='string'||view.message.length>3000||
       typeof view.can_confirm!=='boolean'||typeof view.can_reconcile!=='boolean'||
       typeof view.write_attempted!=='boolean'||![null,false,true].includes(view.external_writes_performed)||
       !optionalId(view.execute_job_id)||!integer(view.last_execution_request_audit_id,true)||
       (!reset&&view.last_execution_request_audit_id<Number(value(form,'hub1_last_execution_request_audit_id')))||
       !(view.confirmation_hash===null||(typeof view.confirmation_hash==='string'&&/^[a-f0-9]{64}$/.test(view.confirmation_hash)))||
       !date(view.confirmation_expires_at)||!terms(view.current_terms)||!terms(view.target_terms)||
       !(view.added_phrase===null||(typeof view.added_phrase==='string'&&view.added_phrase.length<=2048)))return false;
    if(view.can_confirm&&(view.state!=='ready'||view.write_attempted||state.everAttempted||view.external_writes_performed!==false||
       view.confirmation_hash===null||view.confirmation_expires_at===null||view.current_terms===null||view.target_terms===null||!view.added_phrase))return false;
    if(view.state==='applied'&&(!view.write_attempted||view.external_writes_performed!==true))return false;
    if(view.state==='already_applied'&&(view.write_attempted||view.external_writes_performed!==false))return false;
    const oldJob=Number(value(form,'execute_job_id'));
    if(!reset&&view.last_execution_request_audit_id===Number(value(form,'hub1_last_execution_request_audit_id'))&&oldJob>0&&view.execute_job_id!==oldJob)return false;
    if(!reset&&state.view&&view.last_execution_request_audit_id===state.view.last_execution_request_audit_id&&
       view.execute_job_id===state.view.execute_job_id&&terminal.has(state.view.state)&&pending(view.state))return false;
    const read=view.reconciliation;
    if(!read||!readStates.has(read.state)||typeof read.message!=='string'||read.message.length>3000||
       !optionalId(read.job_id)||!integer(read.last_request_audit_id,true)||!date(read.observed_at)||!terms(read.current_terms)||
       (!reset&&view.execute_job_id===oldJob&&read.last_request_audit_id<Number(value(form,'hub1_last_reconcile_request_audit_id'))))return false;
    if(view.can_reconcile&&!integer(view.execute_job_id))return false;
    if(pending(read.state)&&!integer(read.job_id))return false;
    if(!reset&&state.view&&view.execute_job_id===state.view.execute_job_id&&read.last_request_audit_id===state.view.reconciliation.last_request_audit_id&&
       read.job_id===state.view.reconciliation.job_id&&terminalReads.has(state.view.reconciliation.state)&&pending(read.state))return false;
    const review=reviewOf(view);
    if(!['idle','ready','reviewed'].includes(review.state)||typeof review.can_review!=='boolean'||
       !optionalId(review.result_audit_id)||!(review.result_sha256===null||(typeof review.result_sha256==='string'&&/^[a-f0-9]{64}$/.test(review.result_sha256)))||
       !date(review.expires_at)||!date(review.reviewed_at)||typeof review.message!=='string'||review.message.length>3000)return false;
    if(review.can_review&&(review.state!=='ready'||view.state!=='unknown'||!view.write_attempted||
       !['target_observed','drift'].includes(read.state)||review.result_audit_id===null||review.result_sha256===null||review.expires_at===null))return false;
    if(review.state==='reviewed'&&(view.state!=='unknown'||view.can_confirm||view.can_reconcile||review.can_review||review.reviewed_at===null))return false;
    if(!reset&&state.view&&view.execute_job_id===state.view.execute_job_id&&reviewOf(state.view).state==='reviewed'&&review.state!=='reviewed')return false;
    return true;
  }
  function fresh(view){return !!view&&view.can_confirm===true&&typeof view.confirmation_expires_at==='string'&&Date.parse(view.confirmation_expires_at)>Date.now();}
  function controls(form){
    const root=section(form),state=local(form),view=state.view;if(!root)return;
    const confirm=form.querySelector('[data-hub1-execute-confirm]');
    const reconcile=form.querySelector('[data-hub1-execute-reconcile]');
    const status=form.querySelector('[data-hub1-execute-status]');
    const review=form.querySelector('[data-hub1-execute-review]');
    const canReview=freshReview(view);
    if(review){review.hidden=!canReview;review.disabled=!canReview||state.busy||state.uncertain||root.hidden;}
    const canConfirm=fresh(view)&&!state.everAttempted;
    if(confirm){confirm.hidden=!canConfirm;confirm.disabled=!canConfirm||state.busy||state.uncertain||root.hidden;}
    if(reconcile){reconcile.hidden=view?.can_reconcile!==true;reconcile.disabled=state.busy||state.uncertain||root.hidden||view?.can_reconcile!==true||pending(view?.reconciliation?.state);}
    if(status){status.hidden=!(state.uncertain||view?.execute_job_id||view?.state==='ready'||view?.state==='unavailable');status.disabled=state.busy||root.hidden;}
    hide(root,'[data-hub1-execute-consent-note]',!canConfirm);
  }
  function expire(form){
    const state=local(form);stopTimer(state,'expiry');
    const review=reviewOf(state.view);
    if(!state.view?.can_confirm&&!review.can_review)return;
    const delay=Date.parse(state.view?.can_confirm?state.view.confirmation_expires_at:review.expires_at)-Date.now();
    if(delay<=0){
      controls(form);
      if(state.view?.can_confirm)text(section(form),'[data-hub1-execute-message]','Время подтверждения истекло. Проверьте актуальные данные кампании перед применением.');
      else text(section(form),'[data-hub1-execute-review-message]','Срок сверки истёк. Получите свежий результат; старое изменение не повторяется.');
      return;
    }
    state.expiry=setTimeout(()=>{state.expiry=null;if(form.isConnected!==false)expire(form);},Math.min(delay+1,2147483647));
  }
  function applyView(form,view){
    const root=section(form),state=local(form);if(!root)return;
    stopTimer(state,'timer');stopTimer(state,'expiry');
    state.view=view;state.failures=0;state.uncertain=false;state.everAttempted=state.everAttempted||view.write_attempted;
    root.hidden=view.state==='not_ready'&&!view.execute_job_id;
    field(form,'hub1_confirmation_hash').value=view.confirmation_hash||'';
    field(form,'hub1_last_execution_request_audit_id').value=String(view.last_execution_request_audit_id);
    field(form,'execute_job_id').value=String(view.execute_job_id||0);
    field(form,'hub1_last_reconcile_request_audit_id').value=String(view.reconciliation.last_request_audit_id);
    text(root,'[data-hub1-execute-account]',view.account_name||'Аккаунт '+view.account_id);
    text(root,'[data-hub1-execute-campaign]',view.object_id);
    text(root,'[data-hub1-execute-phrase]',view.added_phrase||'');
    hide(root,'[data-hub1-execute-phrase-row]',!view.added_phrase);
    const list=items=>items===null?'':(items.length?items.join('\n'):'Минус-фраз нет.');
    text(root,'[data-hub1-execute-current]',list(view.current_terms));
    text(root,'[data-hub1-execute-target]',list(view.target_terms));
    const comparison=view.current_terms!==null&&view.target_terms!==null;
    hide(root,'[data-hub1-execute-comparison]',!comparison);
    // The exact confirmation comparison replaces the earlier read preview in
    // this card. Its arrays come from the server-bound confirmation snapshot.
    const readComparison=card(form)?.querySelector('[data-hub1-read-comparison]');
    if(comparison&&readComparison)readComparison.hidden=true;
    text(root,'[data-hub1-execute-message]',view.message);
    const read=view.reconciliation;
    hide(root,'[data-hub1-execute-reconciliation]',read.state==='idle');
    text(root,'[data-hub1-execute-reconcile-message]',read.message);
    hide(root,'[data-hub1-execute-observed]',read.observed_at===null);
    const time=root.querySelector('[data-hub1-execute-observed-time]');
    if(time){time.setAttribute('datetime',read.observed_at||'');time.textContent=read.observed_at?new Date(read.observed_at).toLocaleString('ru-RU'):'';}
    hide(root,'[data-hub1-execute-observed-terms]',read.current_terms===null);
    text(root,'[data-hub1-execute-observed-terms]',list(read.current_terms));
    const review=reviewOf(view);
    if(field(form,'hub1_unknown_review_result_id'))field(form,'hub1_unknown_review_result_id').value=String(review.result_audit_id||0);
    if(field(form,'hub1_unknown_review_result_hash'))field(form,'hub1_unknown_review_result_hash').value=review.result_sha256||'';
    hide(root,'[data-hub1-execute-review-section]',review.state==='idle');
    text(root,'[data-hub1-execute-review-message]',review.message);
    hide(root,'[data-hub1-execute-reviewed]',review.reviewed_at===null);
    const reviewed=root.querySelector('[data-hub1-execute-reviewed-time]');
    if(reviewed){reviewed.setAttribute('datetime',review.reviewed_at||'');reviewed.textContent=review.reviewed_at?new Date(review.reviewed_at).toLocaleString('ru-RU'):'';}
    if(!pending(view.state)&&!pending(read.state))state.started=0;
    controls(form);expire(form);
    document.dispatchEvent(new CustomEvent('felice-hub1-direct-execution',{detail:{form,provider_execution:view}}));
  }
  function schedule(form){
    const root=section(form),state=local(form),view=state.view;stopTimer(state,'timer');
    if(form.isConnected===false||!root||root.hidden||state.busy||state.failures>=3||!view||
       (!pending(view.state)&&!pending(view.reconciliation.state)))return;
    if(!state.started)state.started=Date.now();
    if(Date.now()-state.started>=120000){
      text(root,'[data-hub1-execute-message]','Обработка продолжается. Нажмите «Обновить статус», чтобы получить сохранённый результат.');controls(form);return;
    }
    state.timer=setTimeout(()=>{state.timer=null;if(document.hidden){schedule(form);return;}run(form,'status',false);},2000);
  }
  function invalidate(form,message){
    const state=local(form),root=section(form);state.epoch++;stopTimer(state,'timer');stopTimer(state,'expiry');
    state.controller?.abort();state.controller=null;state.busy=false;state.operation=null;state.started=0;
    state.uncertain=true;field(form,'hub1_confirmation_hash').value='';form.removeAttribute('aria-busy');
    if(state.view)state.view={...state.view,can_confirm:false,confirmation_hash:null,confirmation_expires_at:null,
      unknown_review:{...reviewOf(state.view),can_review:false}};
    if(root){text(root,'[data-hub1-execute-message]',message);controls(form);}
  }
  async function run(form,mode,manual){
    const state=local(form),root=section(form),view=state.view;
    if(!root||root.hidden||form.isConnected===false||state.busy)return;
    if(mode==='confirm'&&(!fresh(view)||state.everAttempted||state.uncertain||value(form,'hub1_confirmation_hash')!==view.confirmation_hash)){expire(form);return;}
    if(mode==='reconcile'&&(!view?.can_reconcile||state.uncertain||pending(view.reconciliation.state)))return;
    if(mode==='review'&&(!freshReview(view)||state.uncertain||
       value(form,'hub1_unknown_review_result_id')!==String(reviewOf(view).result_audit_id)||
       value(form,'hub1_unknown_review_result_hash')!==reviewOf(view).result_sha256))return;
    if(manual){state.started=Date.now();state.failures=0;}
    stopTimer(state,'timer');state.busy=true;state.operation=mode;controls(form);form.setAttribute('aria-busy','true');
    const epoch=state.epoch,signature=identity(form),data=new FormData(form);
    data.set('agent_action',actions[mode]);
    if(mode!=='confirm')data.delete('hub1_execution_consent');
    if(mode!=='reconcile')data.delete('hub1_read_consent');
    if(mode!=='review'){data.delete('hub1_unknown_review_consent');data.delete('hub1_unknown_review_result_id');data.delete('hub1_unknown_review_result_hash');}
    text(root,'[data-hub1-execute-message]',mode==='confirm'?'Сохраняем подтверждение этого изменения…':mode==='reconcile'?'Запускаем проверку результата…':mode==='review'?'Сохраняем решение по неопределённой попытке…':'Обновляем сохранённый статус…');
    const controller=window.AbortController?new window.AbortController():null;state.controller=controller;
    const deadline=controller?setTimeout(()=>controller.abort(),20000):null;
    let recover=false;
    try{
      const response=await fetch(form.action,{method:'POST',credentials:'same-origin',cache:'no-store',body:data,
        headers:{Accept:'application/json','X-Requested-With':'XMLHttpRequest'},signal:controller?.signal});
      const body=await response.json();if(!usable(form,epoch,signature))return;
      if(!response.ok||body?.ok!==true||body.schema!=='felice.hub1.direct_execute.response.v1'||!validView(body.provider_execution,form,false))
        throw new Error('Unconfirmed execution state');
      applyView(form,body.provider_execution);
      // These routes do not rotate CSRF. A delayed response must not restore a
      // token that another card's proposal decision has already replaced.
    }catch(error){
      if(!usable(form,epoch,signature))return;
      state.failures++;state.uncertain=state.uncertain||mode!=='status';recover=mode!=='status';
      text(root,'[data-hub1-execute-message]',recover?'Ответ не получен. Проверяем сохранённое состояние; повторная команда не отправляется.':'Не удалось обновить статус. Нажмите «Обновить статус» или обновите карточку.');
    }finally{
      if(deadline!==null)clearTimeout(deadline);
      if(usable(form,epoch,signature)){state.busy=false;state.operation=null;state.controller=null;form.removeAttribute('aria-busy');controls(form);}
    }
    if(!usable(form,epoch,signature))return;
    if(recover){await run(form,'status',false);return;}
    if(state.externalChanged){state.externalChanged=false;await run(form,'status',false);return;}
    schedule(form);
  }
  document.addEventListener('submit',function(event){
    const form=event.target;if(!(form instanceof HTMLFormElement)||!form.matches('[data-hub1-execution-form]'))return;
    event.preventDefault();
    const action=event.submitter?.name==='agent_action'?event.submitter.value:'';
    const mode=Object.keys(actions).find(key=>actions[key]===action);if(!mode)return;
    return run(form,mode,true);
  });
  document.addEventListener('felice-hub1-provider-read',function(event){
    const readForm=event.detail?.form;if(!(readForm instanceof HTMLFormElement))return;
    const form=readForm.closest('[data-hub1-project-id]')?.querySelector('[data-hub1-execution-form]');
    if(!(form instanceof HTMLFormElement))return;
    const state=local(form);
    if(state.busy&&state.operation!=='status'){state.externalChanged=true;return;}
    if(event.detail.phase==='requesting'){
      // Reading again cannot erase an already-issued execution or its history.
      if(state.view?.execute_job_id&&!state.view.can_confirm)return;
      invalidate(form,'Текущая проверка изменилась. Подтверждение будет доступно после получения актуального состояния.');return;
    }
    const view=event.detail.response?.provider_execution;
    // Validate before invalidating: an old read response may have been produced
    // before the final confirmation and must leave the newer execution intact.
    if(!validView(view,form,false))return;
    invalidate(form,'Обновляем состояние применения.');applyView(form,view);schedule(form);
  });
  document.addEventListener('felice-hub1-proposal-decision',function(event){
    const review=event.detail?.form,body=event.detail?.response;
    if(!(review instanceof HTMLFormElement)||!body)return;
    const form=review.closest('[data-hub1-project-id]')?.querySelector('[data-hub1-execution-form]');
    if(!(form instanceof HTMLFormElement))return;
    invalidate(form,'Решение изменилось. Обновите статус применения, прежде чем продолжить.');
    field(form,'hub1_revision').value=String(body.revision);
    if(validView(body.provider_execution,form,true)){applyView(form,body.provider_execution);schedule(form);}
  });
  function scan(){
    document.querySelectorAll('[data-hub1-execution-form]').forEach(form=>{
      const state=local(form);
      if(!state.view){
        try{
          const raw=section(form)?.querySelector('[data-hub1-execution-state]')?.textContent;
          const view=JSON.parse(raw||'null');
          if(validView(view,form,true))applyView(form,view);
          else{state.uncertain=true;controls(form);}
        }catch(error){state.uncertain=true;controls(form);}
      }else{controls(form);expire(form);}
      schedule(form);
    });
  }
  document.addEventListener('felice-management-updated',scan);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)scan();});
  scan();
})();
</script>
