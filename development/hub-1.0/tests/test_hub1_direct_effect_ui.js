#!/usr/bin/env node
'use strict';
// Run the actual delegate against its DOM boundary. Fetch never reaches a server.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const rootPath=path.join(__dirname,'../overlay/felice_hub/modules/agent/views');
const sourcePath=path.join(rootPath,'hub1_direct_effect_actions.php');
const script=fs.readFileSync(sourcePath,'utf8').match(/<script>\s*([\s\S]*?)\s*<\/script>/)[1];
const fragment=fs.readFileSync(path.join(rootPath,'hub1_direct_effect.php'),'utf8');
const nativeForms=[...fragment.matchAll(/<form\b[\s\S]*?<\/form>/g)].map(m=>m[0]);
assert.equal(nativeForms.length,3,'read, candidate and revoke each retain their native form');
assert.doesNotMatch(nativeForms[0],/<input\b[^>]*name="agent_action"/);
assert.match(nativeForms[0],/name="agent_action" value="hub1_direct_effect_request"/);
assert.match(nativeForms[0],/name="agent_action" value="hub1_direct_effect_status"/);
assert.match(nativeForms[1],/candidate_hash/);assert.doesNotMatch(nativeForms[1],/approved_hash/);
assert.match(nativeForms[2],/approved_hash/);assert.doesNotMatch(nativeForms[2],/candidate_hash/);
for(const decision of ['approved','rejected'])assert.match(nativeForms[1],new RegExp('name="hub1_experience_decision" value="'+decision+'"'));
assert.match(nativeForms[2],/name="hub1_experience_decision" value="revoked"/);
assert.match(fragment,/JSON_HEX_TAG\|JSON_HEX_AMP\|JSON_HEX_APOS\|JSON_HEX_QUOT/);
assert.match(fragment,/Наличие строк не подтверждает полноту загрузки/);
const instant=Date.UTC(2026,11,12,8),proposal='hp1_'+'1'.repeat(20),payload='a'.repeat(64),operation='b'.repeat(64),candidate='c'.repeat(64),older='d'.repeat(64);
const emptyExperience=()=>({revision:0,status:'not_reviewed',decision_audit_id:0,candidate_hash:null,approved_hash:null,
  summary:'',current_summary:'',reviewed_at:null,is_current:false,can_approve:false,can_reject:false,can_revoke:false,message:''});
function view(overrides={}){return{schema:'felice.hub1.direct_effect.view.v1',job_id:13,case_id:21,proposal_id:proposal,payload_hash:payload,
  approval_revision:1,account_id:7,account_name:'Кухни',object_id:'123',execute_job_id:201,execution_result_audit_id:61,operation_sha256:operation,
  state:'idle',message:'Можно оценить сохранённые данные.',can_request:true,effect_job_id:null,last_request_audit_id:0,
  assessment_result_audit_id:null,assessment:null,experience:emptyExperience(),...overrides};}
function assessment(overrides={}){return{schema:'felice.hub1.direct_effect.outcome.v1',status:'unverified',reason:'saved_import_completeness_unproven',
  evaluated_at:new Date(instant).toISOString(),timezone:'Asia/Yekaterinburg',available_after:'2026-12-12T00:00:00+05:00',
  periods:{before:{from:'2026-11-27',to:'2026-12-03'},after:{from:'2026-12-05',to:'2026-12-11'},excluded_from:'2026-12-04',excluded_to:'2026-12-04'},
  metrics:[{code:'spend',label:'Расходы',unit:'RUB',before:{value:'1234.56',observed_days:7,expected_days:7,missing_dates:[]},
    after:{value:'1000.00',observed_days:6,expected_days:7,missing_dates:['2026-12-07']},delta:null}],
  quality:{day_rows_complete:false,metric_coverage_confirmed:false,import_completeness_proven:false},confirmed_contacts:null,
  causal_effect_established:false,business_effect_measured:false,memory_eligible:true,assessment_sha256:'e'.repeat(64),...overrides};}
const pending=(overrides={})=>view({state:'pending',message:'Ожидаем оценку.',can_request:false,effect_job_id:301,last_request_audit_id:71,...overrides});
const observed=(overrides={})=>pending({state:'unverified',message:'Сохранённые строки найдены; полнота не подтверждена.',can_request:true,
  assessment_result_audit_id:72,assessment:assessment(),experience:{...emptyExperience(),candidate_hash:candidate,
    summary:'Наблюдаем изменение сохранённых показателей, причинная связь не подтверждена.',can_approve:true,can_reject:true},...overrides});
const approved=(overrides={})=>observed({experience:{...observed().experience,revision:1,status:'approved',decision_audit_id:81,
  approved_hash:candidate,current_summary:'Ранее одобренное ограниченное наблюдение.',reviewed_at:new Date(instant).toISOString(),
  is_current:true,can_approve:false,can_reject:false,can_revoke:true,message:'Наблюдение сохранено для этого аккаунта.'},...overrides});
const response=(v,csrf='stale-token')=>({body:{schema:'felice.hub1.direct_effect.response.v1',ok:true,provider_effect:v,csrf}});
class Node{
  constructor(tag=''){this.tagName=tag;this.attrs=new Map();this.children=[];this._text='';this.hidden=false;this.disabled=false;}
  set textContent(v){this._text=String(v);this.children=[];}get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}
  set innerHTML(v){throw new Error('Raw HTML is forbidden: '+v);}
  setAttribute(n,v){this.attrs.set(n,String(v));}getAttribute(n){return this.attrs.get(n)??null;}removeAttribute(n){this.attrs.delete(n);}
  appendChild(n){this.children.push(n);return n;}replaceChildren(...nodes){this.children=nodes;this._text='';}
}
class HTMLFormElement extends Node{}
class Form extends HTMLFormElement{
  constructor(kind,initial){super('form');this.kind=kind;this.action='https://crm.example.test/agent';this.isConnected=true;
    const common={agent_tab:'questions',job_id:'13',case_id:'21',hub1_proposal_id:proposal,hub1_payload_hash:payload,
      hub1_revision:String(initial.approval_revision),felice_agent086_csrf:'fresh-token'};
    const extra=kind==='main'?{execute_job_id:String(initial.execute_job_id||0),hub1_last_effect_request_audit_id:String(initial.last_request_audit_id),hub1_saved_read_consent:'1'}:
      {agent_action:'hub1_direct_experience_decide',hub1_experience_revision:String(initial.experience.revision),
        hub1_experience_hash:(kind==='candidate'?initial.experience.candidate_hash:initial.experience.approved_hash)||''};
    this.fields=new Map(Object.entries({...common,...extra}).map(([k,v])=>[k,{value:v}]));this.elements={namedItem:n=>this.fields.get(n)||null};}
  matches(selector){return selector==='[data-hub1-effect-form]'?this.kind==='main':selector==='[data-hub1-experience-form]'&&this.kind!=='main';}
  closest(selector){return selector==='[data-hub1-direct-effect]'?this.root:selector==='[data-hub1-project-id]'?this.card:null;}
  field(name){return this.fields.get(name)?.value;}
}
class FormData{
  constructor(form){this.values=new Map([...form.fields].map(([k,v])=>[k,v.value]));}
  set(k,v){this.values.set(k,String(v));}get(k){return this.values.get(k)??null;}delete(k){this.values.delete(k);}
}
async function settle(){for(let i=0;i<20;i++)await Promise.resolve();}
function deferred(){let resolve;const promise=new Promise(done=>{resolve=done;});return{promise,resolve};}
function harness(initial=view()){
  const form=new Form('main',initial),candidateForm=new Form('candidate',initial),revokeForm=new Form('revoke',initial),root=new Node('section');
  const names=['request','status','message','available','available-time','assessment','periods','before-period','after-period','timezone',
    'excluded','excluded-period','metrics','metric-rows','quality','evaluated','evaluated-time','experience','saved-experience',
    'saved-summary','candidate-experience','candidate-summary','new-experience'];
  const nodes=Object.fromEntries(names.map(name=>['[data-hub1-effect-'+name+']',new Node()]));
  for(const name of ['approve','reject','revoke','message'])nodes['[data-hub1-experience-'+name+']']=new Node();
  const node=name=>nodes['[data-hub1-effect-'+name+']']||nodes['[data-hub1-experience-'+name+']'];
  for(const mode of ['request','status']){node(mode).name='agent_action';node(mode).value='hub1_direct_effect_'+mode;}
  for(const [mode,decision]of Object.entries({approve:'approved',reject:'rejected',revoke:'revoked'})){node(mode).name='hub1_experience_decision';node(mode).value=decision;}
  root.setAttribute('data-hub1-effect-account-id','7');root.setAttribute('data-hub1-effect-object-id','123');
  const serialized=new Node();serialized.textContent=JSON.stringify(initial);
  root.querySelector=selector=>selector==='[data-hub1-effect-form]'?form:selector==='[data-hub1-experience-form="candidate"]'?candidateForm:
    selector==='[data-hub1-experience-form="revoke"]'?revokeForm:selector==='[data-hub1-effect-state]'?serialized:nodes[selector]||null;
  const card={querySelector:s=>s==='[data-hub1-effect-form]'?form:null};
  for(const f of [form,candidateForm,revokeForm]){f.root=root;f.card=card;}
  const review=new HTMLFormElement(),execution=new HTMLFormElement();review.closest=execution.closest=s=>s==='[data-hub1-project-id]'?card:null;
  const answers=[],sent=[],timers=new Map(),listeners=new Map();let now=instant,nextTimer=1;
  class ClockDate extends Date{constructor(...args){super(...(args.length?args:[now]));}static now(){return now;}}
  const document={hidden:false,addEventListener(n,fn){if(!listeners.has(n))listeners.set(n,[]);listeners.get(n).push(fn);},
    querySelectorAll(s){assert.equal(s,'[data-hub1-effect-form]');return[form];},createElement(tag){return new Node(tag);}};
  const context=vm.createContext({window:{},document,HTMLFormElement,FormData,Date:ClockDate,
    setTimeout(fn,delay){const id=nextTimer++;timers.set(id,{fn,due:now+delay});return id;},clearTimeout(id){timers.delete(id);},
    async fetch(url,options){sent.push({url,options});assert.equal(options.method,'POST');assert.equal(options.credentials,'same-origin');assert.equal(options.cache,'no-store');
      for(const mode of ['request','status','approve','reject','revoke'])assert.equal(node(mode).disabled,true,'all controls disabled while fetching');
      assert.ok(answers.length,'unexpected network request');const answer=await answers.shift();if(answer instanceof Error)throw answer;
      return{ok:answer.httpOk!==false,async json(){return answer.body;}};}});
  vm.runInContext(script,context,{filename:sourcePath});vm.runInContext(script,context,{filename:sourcePath});
  assert.equal(listeners.get('submit').length,1);
  async function emit(n,event){for(const fn of listeners.get(n)||[])await fn(event);await settle();}
  return{form,candidateForm,revokeForm,root,node,nodes,answers,sent,timers,document,
    commands:()=>sent.map(r=>r.options.body.get('agent_action')),
    async submit(mode){let prevented=false;const source=['request','status'].includes(mode)?form:mode==='revoke'?revokeForm:candidateForm;
      await emit('submit',{target:source,submitter:node(mode),preventDefault(){prevented=true;}});assert.ok(prevented);},
    async decision(revision=2){await emit('felice-hub1-proposal-decision',{detail:{form:review,response:{revision}}});},
    async executed(id=201){await emit('felice-hub1-direct-execution',{detail:{form:execution,provider_execution:{state:'applied',job_id:13,proposal_id:proposal,approval_revision:Number(form.field('hub1_revision')),execute_job_id:id,last_execution_request_audit_id:51}}});},
    async advance(ms){now+=ms;const due=[...timers.entries()].filter(([,t])=>t.due<=now).sort((a,b)=>a[1].due-b[1].due);
      for(const[id,t]of due)if(timers.has(id)){timers.delete(id);await t.fn();await settle();}},
  };
}
(async()=>{
  const h=harness();assert.equal(h.sent.length,0);assert.equal(h.node('request').hidden,false);assert.equal(h.node('experience').hidden,true);
  h.answers.push(response(pending()));await h.submit('request');assert.deepEqual(h.commands(),['hub1_direct_effect_request']);
  assert.equal(h.sent[0].options.body.get('hub1_saved_read_consent'),'1');assert.equal(h.node('request').hidden,true);
  h.answers.push(response(observed()));await h.advance(2000);assert.equal(h.commands()[1],'hub1_direct_effect_status');
  assert.equal(h.sent[1].options.body.get('hub1_saved_read_consent'),null);assert.equal(h.node('metrics').hidden,false);
  assert.match(h.node('metric-rows').textContent,/1234,56/);assert.match(h.node('metric-rows').textContent,/6 \/ 7 дней со строками/);
  assert.match(h.node('metric-rows').textContent,/2026-12-07/);assert.match(h.node('metric-rows').textContent,/Не рассчитывается/);
  assert.doesNotMatch(h.node('metric-rows').textContent,/\-234|18,99|count/);assert.match(h.node('metric-rows').textContent,/₽/);
  assert.equal(h.form.field('felice_agent086_csrf'),'fresh-token');assert.equal(h.candidateForm.field('felice_agent086_csrf'),'fresh-token');
  assert.equal(h.node('approve').hidden,false);assert.equal(h.timers.size,0);

  const duplicate=harness(),late=deferred();duplicate.answers.push(late.promise);const first=duplicate.submit('request');await settle();
  await duplicate.submit('request');assert.equal(duplicate.sent.length,1);late.resolve(response(pending()));await first;

  const lost=harness();lost.answers.push(new Error('response lost'),response(pending()));await lost.submit('request');
  assert.deepEqual(lost.commands(),['hub1_direct_effect_request','hub1_direct_effect_status']);
  assert.equal(lost.sent[1].options.body.get('hub1_saved_read_consent'),null);

  const learn=harness(observed());learn.answers.push(new Error('response lost'),response(approved()));await learn.submit('approve');
  assert.deepEqual(learn.commands(),['hub1_direct_experience_decide','hub1_direct_effect_status']);
  assert.equal(learn.sent[0].options.body.get('hub1_experience_decision'),'approved');assert.equal(learn.sent[0].options.body.get('hub1_experience_hash'),candidate);
  assert.equal(learn.node('approve').hidden,true);assert.equal(learn.node('revoke').hidden,false);assert.equal(learn.revokeForm.field('hub1_experience_hash'),candidate);
  assert.equal(learn.form.field('felice_agent086_csrf'),'fresh-token');assert.equal(learn.node('saved-summary').textContent,approved().experience.current_summary);

  const refreshed=approved({effect_job_id:302,last_request_audit_id:91,assessment_result_audit_id:92,
    experience:{...approved().experience,candidate_hash:older,summary:'Новое ограниченное наблюдение.',is_current:false,can_approve:true}});
  const update=harness(refreshed);assert.equal(update.node('approve').textContent,'Обновить опыт');
  assert.equal(update.node('new-experience').hidden,false);assert.equal(update.node('saved-experience').hidden,false);
  assert.equal(update.candidateForm.field('hub1_experience_hash'),older);assert.equal(update.revokeForm.field('hub1_experience_hash'),candidate);
  const revoked={...refreshed,experience:{...refreshed.experience,status:'revoked',revision:2,decision_audit_id:93,can_revoke:false,approved_hash:null,message:'Отозвано.'}};
  update.answers.push(response(revoked));await update.submit('revoke');assert.equal(update.sent[0].options.body.get('hub1_experience_hash'),candidate);
  assert.equal(update.sent[0].options.body.get('hub1_experience_decision'),'revoked');assert.equal(update.node('saved-experience').hidden,true);

  const reject=harness(observed());reject.answers.push(response(observed({experience:{...observed().experience,status:'rejected',revision:1,decision_audit_id:81,can_reject:false,message:'Не сохранено.'}})));
  await reject.submit('reject');assert.equal(reject.sent[0].options.body.get('hub1_experience_decision'),'rejected');

  const stale=harness(approved());stale.answers.push(response(pending()));await stale.submit('status');
  assert.equal(stale.node('revoke').hidden,false);assert.equal(stale.form.field('hub1_last_effect_request_audit_id'),'71');
  stale.answers.push(response(observed()));await stale.submit('status');assert.equal(stale.node('revoke').hidden,false,'old memory revision cannot erase approval');
  const damaged=approved({state:'unavailable',can_request:false,effect_job_id:302,last_request_audit_id:91,assessment_result_audit_id:null,assessment:null,
    experience:{...approved().experience,candidate_hash:null,summary:'',is_current:false}});
  const retainedAfterError=harness(approved());retainedAfterError.answers.push(response(damaged));await retainedAfterError.submit('status');
  assert.equal(retainedAfterError.node('metrics').hidden,true);assert.equal(retainedAfterError.node('saved-experience').hidden,false);
  assert.equal(retainedAfterError.node('revoke').hidden,false);assert.equal(retainedAfterError.node('revoke').disabled,false);
  assert.equal(retainedAfterError.node('approve').hidden,true,'invalid new assessment cannot replace approved experience');

  for(const mutate of [v=>{v.account_id=8;},v=>{v.object_id='124';},v=>{v.assessment.causal_effect_established=true;},
      v=>{v.assessment.metrics[0].before.value=1.5;},v=>{v.assessment.metrics[0].delta='-234.56';},
      v=>{v.assessment.quality.import_completeness_proven=true;}]){
    const invalid=observed();mutate(invalid);const bad=harness();bad.answers.push(response(invalid));await bad.submit('status');
    assert.equal(bad.node('metrics').hidden,true);assert.equal(bad.node('approve').hidden,true,'invalid assessment does not enable learning');
  }

  const unsafe=observed({experience:{...observed().experience,summary:'<img src=x onerror=alert(1)> сохранённое наблюдение'}});
  unsafe.assessment.metrics[0].label='<script>alert(1)</script>';const literal=harness(unsafe);
  assert.match(literal.node('metric-rows').textContent,/<script>alert\(1\)<\/script>/);assert.match(literal.node('candidate-summary').textContent,/<img/);
  const zero=observed();zero.assessment.metrics[0].before.value=0;zero.assessment.metrics[0].after.value=null;
  const zeroView=harness(zero);assert.equal(zeroView.node('metric-rows').children[0].children[1].children[0].textContent,'0');
  assert.equal(zeroView.node('metric-rows').children[0].children[2].children[0].textContent,'Нет данных');

  const waiting=observed({state:'waiting_window',can_request:false,assessment:assessment({status:'waiting_window',available_after:'2026-12-20T00:00:00+05:00',memory_eligible:false}),experience:emptyExperience()});
  const future=harness(waiting);assert.equal(future.node('metrics').hidden,true);assert.equal(future.node('request').hidden,true);assert.equal(future.sent.length,0);
  await future.submit('request');assert.equal(future.sent.length,0);

  const retained=harness(approved());retained.answers.push(response(approved({approval_revision:2})));await retained.decision(2);
  assert.deepEqual(retained.commands(),['hub1_direct_effect_status']);assert.equal(retained.form.field('hub1_revision'),'2');
  assert.equal(retained.candidateForm.field('hub1_revision'),'2');assert.equal(retained.node('saved-experience').hidden,false);

  const activated=harness(view({state:'not_ready',can_request:false,execute_job_id:null,execution_result_audit_id:null,operation_sha256:null}));
  assert.equal(activated.root.hidden,true);activated.answers.push(response(view()));await activated.executed();
  assert.deepEqual(activated.commands(),['hub1_direct_effect_status']);assert.equal(activated.root.hidden,false);assert.equal(activated.node('request').hidden,false);
  await activated.executed();assert.equal(activated.sent.length,1,'same execution does not repeatedly refresh assessment');

  const errors=harness(pending());for(let i=0;i<3;i++){errors.answers.push(new Error('offline'));await errors.advance(2000);}
  assert.equal(errors.sent.length,3);assert.equal(errors.timers.size,0,'polling stops after three errors');
  const timeout=harness(pending());await timeout.advance(120001);assert.equal(timeout.sent.length,0);assert.equal(timeout.timers.size,0,'polling stops after two minutes');
  console.log('Direct effect UI: OK (saved-data assessment, unknown coverage, exact experience decisions, native hashes, no repeats, bounded status, identity, late replies)');
})().catch(error=>{console.error(error);process.exitCode=1;});
