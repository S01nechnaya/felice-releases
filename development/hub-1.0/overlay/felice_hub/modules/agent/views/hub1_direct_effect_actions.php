<?php // Saved assessment reads and exact, explicit experience decisions. ?>
<script>
(function(){
  'use strict';
  if(window.feliceHub1DirectEffectLoaded)return;
  window.feliceHub1DirectEffectLoaded=true;
  const states=new Set(['unavailable','not_ready','idle','pending','running','waiting_window','unverified','partial','blocked']);
  const outcomes=new Set(['unavailable','waiting_window','unverified','partial','blocked']);
  const reviews=new Set(['not_reviewed','approved','rejected','revoked','unavailable']);
  const tracked=new WeakMap();
  const field=(form,name)=>form.elements.namedItem(name);
  const value=(form,name)=>String(field(form,name)?.value??'');
  const section=form=>form.closest('[data-hub1-direct-effect]');
  const main=root=>root?.querySelector('[data-hub1-effect-form]');
  const forms=root=>[main(root),root.querySelector('[data-hub1-experience-form="candidate"]'),root.querySelector('[data-hub1-experience-form="revoke"]')].filter(Boolean);
  const signature=form=>['job_id','case_id','hub1_proposal_id','hub1_payload_hash','hub1_revision'].map(name=>value(form,name)).join('|');
  const integer=(n,zero=false)=>Number.isSafeInteger(n)&&(zero?n>=0:n>0);
  const id=n=>n===null||integer(n);
  const hash=s=>s===null||(typeof s==='string'&&/^[a-f0-9]{64}$/.test(s));
  const textValue=(s,max=6000)=>typeof s==='string'&&s.length<=max;
  const day=s=>typeof s==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(s)&&Number.isFinite(Date.parse(s+'T00:00:00Z'));
  const date=s=>s===null||(textValue(s,40)&&Number.isFinite(Date.parse(s)));
  const pending=s=>s==='pending'||s==='running';
  const text=(root,selector,s)=>{const node=root.querySelector(selector);if(node)node.textContent=s;};
  const hide=(root,selector,hidden)=>{const node=root.querySelector(selector);if(node)node.hidden=hidden;};
  const numeric=n=>n===null||(Number.isSafeInteger(n)&&n>=0)||(typeof n==='string'&&n.length<=100&&/^\d+(?:\.\d+)?$/.test(n));
  const period=p=>p&&day(p.from)&&day(p.to)&&p.from<=p.to;
  const metricPeriod=p=>p&&numeric(p.value)&&integer(p.observed_days,true)&&integer(p.expected_days,true)&&
    p.observed_days<=366&&p.expected_days<=366&&Array.isArray(p.missing_dates)&&p.missing_dates.length<=366&&p.missing_dates.every(day);
  function local(form){
    if(!tracked.has(form))tracked.set(form,{epoch:0,busy:false,timer:null,started:0,failures:0,uncertain:false,view:null,controller:null,executionKey:null});
    return tracked.get(form);
  }
  function stop(state){if(state.timer!==null)clearTimeout(state.timer);state.timer=null;}
  function usable(form,epoch,key){return form.isConnected!==false&&local(form).epoch===epoch&&signature(form)===key;}
  function validAssessment(a){
    if(a===null)return true;
    if(!a||a.schema!=='felice.hub1.direct_effect.outcome.v1'||!outcomes.has(a.status)||
       !date(a.evaluated_at)||!date(a.available_after)||!(a.timezone===null||textValue(a.timezone,100))||
       a.confirmed_contacts!==null||a.causal_effect_established!==false||a.business_effect_measured!==false||
       typeof a.memory_eligible!=='boolean'||!hash(a.assessment_sha256)||a.assessment_sha256===null||
       !a.quality||typeof a.quality.day_rows_complete!=='boolean'||a.quality.metric_coverage_confirmed!==false||
       a.quality.import_completeness_proven!==false||!Array.isArray(a.metrics)||a.metrics.length>20)return false;
    if(a.periods!==null&&(!a.periods||!period(a.periods.before)||!period(a.periods.after)||
       !day(a.periods.excluded_from)||!day(a.periods.excluded_to)))return false;
    return a.metrics.every(m=>m&&textValue(m.code,100)&&textValue(m.label,200)&&textValue(m.unit,50)&&
      metricPeriod(m.before)&&metricPeriod(m.after)&&m.delta===null);
  }
  function validView(v,form){
    const root=section(form),state=local(form);
    if(!root||!v||v.schema!=='felice.hub1.direct_effect.view.v1'||!states.has(v.state)||
       !integer(v.job_id)||String(v.job_id)!==value(form,'job_id')||!integer(v.case_id)||String(v.case_id)!==value(form,'case_id')||
       v.proposal_id!==value(form,'hub1_proposal_id')||v.payload_hash!==value(form,'hub1_payload_hash')||
       !integer(v.approval_revision,true)||String(v.approval_revision)!==value(form,'hub1_revision')||
       !integer(v.account_id)||String(v.account_id)!==root.getAttribute('data-hub1-effect-account-id')||
       typeof v.object_id!=='string'||v.object_id!==root.getAttribute('data-hub1-effect-object-id')||
       !textValue(v.account_name,1000)||!textValue(v.message,3000)||typeof v.can_request!=='boolean'||
       !id(v.execute_job_id)||!id(v.execution_result_audit_id)||!hash(v.operation_sha256)||
       !id(v.effect_job_id)||!integer(v.last_request_audit_id,true)||!id(v.assessment_result_audit_id)||
       !validAssessment(v.assessment))return false;
    if(v.can_request&&(!integer(v.execute_job_id)||!integer(v.execution_result_audit_id)||v.operation_sha256===null||pending(v.state)))return false;
    if(pending(v.state)&&(!integer(v.effect_job_id)||!integer(v.last_request_audit_id)))return false;
    const e=v.experience;
    if(!e||!integer(e.revision,true)||!reviews.has(e.status)||!integer(e.decision_audit_id,true)||
       !hash(e.candidate_hash)||!hash(e.approved_hash)||!textValue(e.summary)||!textValue(e.current_summary)||
       !date(e.reviewed_at)||typeof e.is_current!=='boolean'||!textValue(e.message,3000)||
       ['can_approve','can_reject','can_revoke'].some(k=>typeof e[k]!=='boolean'))return false;
    if((e.can_approve||e.can_reject)&&(e.candidate_hash===null||!v.assessment?.memory_eligible))return false;
    if(e.can_revoke&&(e.status!=='approved'||e.approved_hash===null))return false;
    if(e.status==='approved'&&e.can_reject)return false;
    const old=state.view;
    if(old){
      if(v.last_request_audit_id<old.last_request_audit_id||e.revision<old.experience.revision)return false;
      if(v.last_request_audit_id===old.last_request_audit_id&&old.effect_job_id!==null&&v.effect_job_id!==old.effect_job_id)return false;
      if(v.execute_job_id!==old.execute_job_id&&old.execute_job_id!==null)return false;
      if(v.last_request_audit_id===old.last_request_audit_id&&!pending(old.state)&&pending(v.state))return false;
      if(e.revision===old.experience.revision&&e.decision_audit_id!==old.experience.decision_audit_id)return false;
    }
    return true;
  }
  function controls(form){
    const root=section(form),state=local(form),v=state.view;if(!root)return;
    const waiting=v?.state==='waiting_window'&&v.assessment?.available_after&&Date.parse(v.assessment.available_after)>Date.now();
    const rules={request:v?.can_request===true&&!waiting,status:!!v?.execute_job_id||state.uncertain,
      approve:v?.experience.can_approve===true,reject:v?.experience.can_reject===true,revoke:v?.experience.can_revoke===true};
    for(const [name,allowed] of Object.entries(rules)){
      const button=root.querySelector(name==='approve'||name==='reject'||name==='revoke'?'[data-hub1-experience-'+name+']':'[data-hub1-effect-'+name+']');
      if(button){button.hidden=!allowed;button.disabled=!allowed||state.busy||root.hidden||(state.uncertain&&name!=='status');}
    }
  }
  function formatNumber(v){return v===null?'Нет данных':String(v).replace('.',',');}
  function setTime(root,name,value,timezone){
    hide(root,'[data-hub1-effect-'+name+']',value===null);
    const node=root.querySelector('[data-hub1-effect-'+name+'-time]');
    if(node){node.setAttribute('datetime',value||'');try{node.textContent=value?new Date(value).toLocaleString('ru-RU',timezone?{timeZone:timezone}:undefined):'';}catch(error){node.textContent=value||'';}}
  }
  function renderMetrics(root,metrics){
    const body=root.querySelector('[data-hub1-effect-metric-rows]');if(!body)return;
    body.replaceChildren();
    for(const metric of metrics){
      const row=document.createElement('tr'),heading=document.createElement('th');heading.setAttribute('scope','row');
      const unit=metric.unit==='count'?'':metric.unit==='RUB'?'₽':metric.unit;
      heading.textContent=metric.label+(unit?' ('+unit+')':'');row.appendChild(heading);
      for(const side of ['before','after']){
        const p=metric[side],cell=document.createElement('td'),value=document.createElement('span'),coverage=document.createElement('small');
        value.textContent=formatNumber(p.value);coverage.className='text-muted';coverage.textContent=p.observed_days+' / '+p.expected_days+' дней со строками';
        cell.appendChild(value);cell.appendChild(document.createElement('br'));cell.appendChild(coverage);
        if(p.missing_dates.length){const details=document.createElement('details'),summary=document.createElement('summary'),dates=document.createElement('small');
          summary.textContent='Даты без строк';dates.textContent=p.missing_dates.join(', ');details.appendChild(summary);details.appendChild(dates);cell.appendChild(details);}
        row.appendChild(cell);
      }
      const delta=document.createElement('td');delta.textContent='Не рассчитывается';row.appendChild(delta);body.appendChild(row);
    }
  }
  function applyView(form,v){
    const state=local(form),root=section(form);stop(state);state.view=v;state.uncertain=false;state.failures=0;
    root.hidden=v.state==='not_ready'&&!v.execute_job_id;
    field(form,'execute_job_id').value=String(v.execute_job_id||0);
    field(form,'hub1_last_effect_request_audit_id').value=String(v.last_request_audit_id);
    text(root,'[data-hub1-effect-message]',v.message);
    const a=v.assessment,p=a?.periods,e=v.experience;
    hide(root,'[data-hub1-effect-assessment]',a===null);
    hide(root,'[data-hub1-effect-periods]',!p);hide(root,'[data-hub1-effect-excluded]',!p);
    text(root,'[data-hub1-effect-before-period]',p?p.before.from+' — '+p.before.to:'');
    text(root,'[data-hub1-effect-after-period]',p?p.after.from+' — '+p.after.to:'');
    text(root,'[data-hub1-effect-excluded-period]',p?p.excluded_from+' — '+p.excluded_to:'');
    text(root,'[data-hub1-effect-timezone]',a?.timezone||'Не задан');
    setTime(root,'available',a?.available_after??null,a?.timezone);setTime(root,'evaluated',a?.evaluated_at??null,a?.timezone);renderMetrics(root,a?.metrics||[]);
    hide(root,'[data-hub1-effect-metrics]',!a||a.status==='waiting_window'||!a.metrics.some(m=>m.before.value!==null||m.after.value!==null));
    hide(root,'[data-hub1-effect-experience]',!e.summary&&!e.current_summary&&e.status==='not_reviewed');
    hide(root,'[data-hub1-effect-saved-experience]',e.status!=='approved'||!e.current_summary);
    hide(root,'[data-hub1-effect-candidate-experience]',!e.summary||(e.status==='approved'&&e.is_current));
    hide(root,'[data-hub1-effect-new-experience]',e.status!=='approved'||e.is_current||!e.summary);
    text(root,'[data-hub1-effect-saved-summary]',e.current_summary);text(root,'[data-hub1-effect-candidate-summary]',e.summary);
    text(root,'[data-hub1-experience-message]',e.message);
    const candidate=root.querySelector('[data-hub1-experience-form="candidate"]'),revoke=root.querySelector('[data-hub1-experience-form="revoke"]');
    for(const f of [candidate,revoke])if(f)field(f,'hub1_experience_revision').value=String(e.revision);
    if(candidate)field(candidate,'hub1_experience_hash').value=e.candidate_hash||'';
    if(revoke)field(revoke,'hub1_experience_hash').value=e.approved_hash||'';
    text(root,'[data-hub1-experience-approve]',e.status==='approved'?'Обновить опыт':'Сохранить в памяти');
    if(!pending(v.state))state.started=0;controls(form);
  }
  function schedule(form){
    const state=local(form),root=section(form);stop(state);
    if(form.isConnected===false||!root||root.hidden||state.busy||state.failures>=3||!pending(state.view?.state))return;
    if(!state.started)state.started=Date.now();
    if(Date.now()-state.started>=120000){text(root,'[data-hub1-effect-message]','Оценка ещё обрабатывается. Обновите сохранённый статус позже.');return;}
    state.timer=setTimeout(()=>{state.timer=null;if(document.hidden||Date.now()-state.started>=120000){schedule(form);return;}run(form,'status',false);},2000);
  }
  async function run(form,mode,manual,source=form){
    const root=section(form),state=local(form),v=state.view;
    if(!root||form.isConnected===false||state.busy)return;
    if(mode!=='status'&&(root.hidden||state.uncertain))return;
    if(mode==='request'&&(!v?.can_request||pending(v.state)||
       (v.state==='waiting_window'&&v.assessment?.available_after&&Date.parse(v.assessment.available_after)>Date.now())))return;
    const decision={approve:'approved',reject:'rejected',revoke:'revoked'}[mode];
    if(decision&&!v?.experience['can_'+mode])return;
    if(manual){state.started=Date.now();state.failures=0;}
    const data=new FormData(source),epoch=state.epoch,key=signature(form);
    if(decision){data.set('agent_action','hub1_direct_experience_decide');data.set('hub1_experience_decision',decision);}
    else{data.set('agent_action','hub1_direct_effect_'+mode);if(mode!=='request')data.delete('hub1_saved_read_consent');}
    stop(state);state.busy=true;controls(form);root.setAttribute('aria-busy','true');
    text(root,decision?'[data-hub1-experience-message]':'[data-hub1-effect-message]',decision?'Сохраняем решение об опыте…':mode==='request'?'Запрашиваем оценку сохранённых данных…':'Обновляем сохранённый статус…');
    const controller=window.AbortController?new window.AbortController():null;state.controller=controller;
    const deadline=controller?setTimeout(()=>controller.abort(),20000):null;let recover=false;
    try{
      const response=await fetch(source.action,{method:'POST',credentials:'same-origin',cache:'no-store',body:data,
        headers:{Accept:'application/json','X-Requested-With':'XMLHttpRequest'},signal:controller?.signal});
      const body=await response.json();if(!usable(form,epoch,key))return;
      if(!response.ok||body?.ok!==true||body.schema!=='felice.hub1.direct_effect.response.v1'||!validView(body.provider_effect,form))throw new Error('Unconfirmed effect state');
      applyView(form,body.provider_effect);
      // The endpoint preserves CSRF. Late status replies cannot replace another
      // form's newer token, nor create another evaluation or experience decision.
    }catch(error){
      if(!usable(form,epoch,key))return;
      state.failures++;state.uncertain=state.uncertain||mode!=='status';recover=mode!=='status';
      text(root,decision?'[data-hub1-experience-message]':'[data-hub1-effect-message]',recover?'Ответ не получен. Проверяем сохранённое состояние; решение повторно не отправляется.':'Статус временно недоступен. Обновите его или откройте карточку заново.');
    }finally{
      if(deadline!==null)clearTimeout(deadline);
      if(usable(form,epoch,key)){state.busy=false;state.controller=null;root.removeAttribute('aria-busy');controls(form);}
    }
    if(!usable(form,epoch,key))return;
    if(recover){await run(form,'status',false);return;}schedule(form);
  }
  function refresh(form,revision){
    const root=section(form),state=local(form);state.epoch++;stop(state);state.controller?.abort();state.controller=null;
    state.busy=false;state.uncertain=true;root.removeAttribute('aria-busy');
    if(revision!==undefined)for(const f of forms(root))field(f,'hub1_revision').value=String(revision);
    controls(form);run(form,'status',false);
  }
  document.addEventListener('submit',function(event){
    const source=event.target;if(!(source instanceof HTMLFormElement))return;
    if(source.matches('[data-hub1-effect-form]')){
      event.preventDefault();const action=event.submitter?.name==='agent_action'?event.submitter.value:'';
      const mode=action==='hub1_direct_effect_request'?'request':action==='hub1_direct_effect_status'?'status':null;
      if(mode)return run(source,mode,true);
    }else if(source.matches('[data-hub1-experience-form]')){
      event.preventDefault();const decision=event.submitter?.name==='hub1_experience_decision'?event.submitter.value:'';
      const mode={approved:'approve',rejected:'reject',revoked:'revoke'}[decision],form=main(section(source));
      if(mode&&form)return run(form,mode,true,source);
    }
  });
  document.addEventListener('felice-hub1-proposal-decision',function(event){
    const source=event.detail?.form,body=event.detail?.response;
    if(!(source instanceof HTMLFormElement)||!body||!integer(body.revision,true))return;
    const form=source.closest('[data-hub1-project-id]')?.querySelector('[data-hub1-effect-form]');
    if(form&&body.revision>=Number(value(form,'hub1_revision')))refresh(form,body.revision);
  });
  document.addEventListener('felice-hub1-direct-execution',function(event){
    const source=event.detail?.form,v=event.detail?.provider_execution;
    if(!(source instanceof HTMLFormElement)||!v||v.state!=='applied')return;
    const form=source.closest('[data-hub1-project-id]')?.querySelector('[data-hub1-effect-form]');
    if(!form||String(v.job_id)!==value(form,'job_id')||v.proposal_id!==value(form,'hub1_proposal_id')||
       String(v.approval_revision)!==value(form,'hub1_revision'))return;
    const state=local(form),key=String(v.execute_job_id)+'|'+String(v.last_execution_request_audit_id);
    if(state.executionKey===key||state.view?.execute_job_id===v.execute_job_id)return;
    state.executionKey=key;refresh(form);
  });
  function scan(){
    document.querySelectorAll('[data-hub1-effect-form]').forEach(form=>{
      const state=local(form);
      if(!state.view){
        try{const v=JSON.parse(section(form)?.querySelector('[data-hub1-effect-state]')?.textContent||'null');
          if(validView(v,form))applyView(form,v);else{state.uncertain=true;controls(form);}}
        catch(error){state.uncertain=true;controls(form);}
      }else controls(form);
      schedule(form);
    });
  }
  document.addEventListener('felice-management-updated',scan);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)scan();});scan();
})();
</script>
