#!/usr/bin/env node
'use strict';

// Execute the actual final-consent delegate with the DOM surface it uses.
// Fetch is replaced only at its boundary; no provider or browser is contacted.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const sourcePath = path.join(__dirname, '../overlay/felice_hub/modules/agent/views/hub1_direct_execution_actions.php');
const script = fs.readFileSync(sourcePath, 'utf8').match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert.ok(script);
const fragment = fs.readFileSync(path.join(__dirname, '../overlay/felice_hub/modules/agent/views/hub1_direct_execution.php'), 'utf8');
assert.doesNotMatch(fragment, /<input\b[^>]*name="agent_action"/);
for (const [command, attribute] of [['confirm', 'confirm'], ['status', 'status'], ['reconcile', 'reconcile'], ['review', 'review']]) {
  assert.match(fragment, new RegExp('<button\\b[^>]*name="agent_action"\\s+value="hub1_direct_execute_' + command + '"\\s+data-hub1-execute-' + attribute));
}
assert.match(fragment, /JSON_HEX_TAG\|JSON_HEX_AMP\|JSON_HEX_APOS\|JSON_HEX_QUOT/);
const instant = Date.UTC(2026, 11, 11, 8, 0, 0);
const proposal = 'hp1_' + '1'.repeat(20), payloadHash = 'a'.repeat(64), confirmationHash = 'c'.repeat(64);
const emptyReconcile = () => ({ state: 'idle', message: '', job_id: null, last_request_audit_id: 0, observed_at: null, current_terms: null });
function view(overrides = {}) {
  return {
    schema: 'felice.hub1.direct_execute.view.v1', job_id: 13, case_id: 21, proposal_id: proposal,
    payload_hash: payloadHash, approval_revision: 1, state: 'ready', message: 'Подтвердите показанное изменение.',
    can_confirm: true, confirmation_hash: confirmationHash, confirmation_expires_at: new Date(instant + 300000).toISOString(),
    current_terms: ['двери'], target_terms: ['двери', 'петли'], added_phrase: 'петли', account_id: 7,
    account_name: 'Кухни', object_id: '123', last_execution_request_audit_id: 0, execute_job_id: null,
    write_attempted: false, external_writes_performed: false, can_reconcile: false, reconciliation: emptyReconcile(), ...overrides,
  };
}
const pending = overrides => view({ state: 'pending', message: 'Подтверждённое изменение ожидает обработки.',
  can_confirm: false, confirmation_hash: null, confirmation_expires_at: null, execute_job_id: 201,
  last_execution_request_audit_id: 51, ...overrides });
const applied = overrides => pending({ state: 'applied', message: 'Изменение применено; результат подтверждён.',
  write_attempted: true, external_writes_performed: true, ...overrides });
const unknown = overrides => applied({ state: 'unknown', message: 'Результат применения не подтверждён. Проверьте текущее состояние.',
  external_writes_performed: null, can_reconcile: true, ...overrides });
const reconcilePending = overrides => unknown({ reconciliation: { state: 'pending', message: 'Проверяем текущее состояние.',
  job_id: 301, last_request_audit_id: 61, observed_at: null, current_terms: null }, ...overrides });
const reconciled = overrides => unknown({ reconciliation: { state: 'target_observed', message: 'Нужная настройка подтверждена текущим чтением.',
  job_id: 301, last_request_audit_id: 61, observed_at: new Date(instant).toISOString(), current_terms: ['двери', 'петли'] }, ...overrides });
const reviewReady = () => reconciled({ unknown_review: {state:'ready',can_review:true,result_audit_id:65,
  result_sha256:'e'.repeat(64),expires_at:new Date(instant+300000).toISOString(),reviewed_at:null,message:'Сохранить разбор без повторной записи.'} });
const reviewed = () => reconciled({ can_reconcile:false, unknown_review:{state:'reviewed',can_review:false,result_audit_id:null,
  result_sha256:null,expires_at:null,reviewed_at:new Date(instant).toISOString(),message:'Старый проект не повторяется.'} });
const response = (state, csrf = 'old-token') => ({ body: { schema: 'felice.hub1.direct_execute.response.v1', ok: true, provider_execution: state, csrf } });

class Node {
  constructor() { this.attrs = new Map(); this.textContent = ''; this.hidden = false; this.disabled = false; }
  setAttribute(name, value) { this.attrs.set(name, String(value)); }
  getAttribute(name) { return this.attrs.get(name) ?? null; }
  removeAttribute(name) { this.attrs.delete(name); }
}
class HTMLFormElement extends Node {}
class CustomEvent { constructor(type,options){this.type=type;this.detail=options.detail;} }
class ExecutionForm extends HTMLFormElement {
  constructor(initial) {
    super(); this.action = 'https://crm.example.test/agent'; this.isConnected = true;
    this.fields = new Map(Object.entries({ agent_tab: 'questions', job_id: '13', case_id: '21',
      hub1_proposal_id: proposal, hub1_payload_hash: payloadHash, hub1_revision: String(initial.approval_revision),
      hub1_confirmation_hash: initial.confirmation_hash || '',
      hub1_last_execution_request_audit_id: String(initial.last_execution_request_audit_id),
      execute_job_id: String(initial.execute_job_id || 0),
      hub1_last_reconcile_request_audit_id: String(initial.reconciliation.last_request_audit_id),
      hub1_execution_consent: '1', hub1_read_consent: '1', hub1_unknown_review_consent:'1',
      hub1_unknown_review_result_id:String(initial.unknown_review?.result_audit_id||0),
      hub1_unknown_review_result_hash:initial.unknown_review?.result_sha256||'', felice_agent086_csrf: 'current-token',
    }).map(([name, value]) => [name, { value }]));
    this.elements = { namedItem: name => this.fields.get(name) || null };
    const names = ['confirm', 'status', 'reconcile', 'message', 'account', 'campaign', 'phrase', 'phrase-row',
      'comparison', 'current', 'target', 'consent-note', 'reconciliation', 'reconcile-message',
      'observed', 'observed-time', 'observed-terms','review','review-section','review-message','reviewed','reviewed-time'];
    this.nodes = Object.fromEntries(names.map(name => ['[data-hub1-execute-' + name + ']', new Node()]));
    for (const command of ['confirm', 'status', 'reconcile','review']) {
      this.node(command).name = 'agent_action'; this.node(command).value = 'hub1_direct_execute_' + command;
    }
    this.root = new Node(); this.root.hidden = initial.state === 'not_ready' && !initial.execute_job_id;
    this.root.setAttribute('data-hub1-execute-account-id', '7'); this.root.setAttribute('data-hub1-execute-object-id', '123');
    const serialized = new Node(); serialized.textContent = JSON.stringify(initial);
    this.root.querySelector = selector => selector === '[data-hub1-execution-state]' ? serialized : this.nodes[selector] || null;
    this.readComparison = new Node();
    this.card = { querySelector: selector => selector === '[data-hub1-execution-form]' ? this :
      selector === '[data-hub1-read-comparison]' ? this.readComparison : null };
    this.review = new HTMLFormElement(); this.readForm = new HTMLFormElement();
    for (const form of [this.review, this.readForm]) form.closest = selector => selector === '[data-hub1-project-id]' ? this.card : null;
  }
  matches(selector) { return selector === '[data-hub1-execution-form]'; }
  querySelector(selector) { return this.nodes[selector] || null; }
  closest(selector) { return selector === '[data-hub1-direct-execution]' ? this.root : selector === '[data-hub1-project-id]' ? this.card : null; }
  node(name) { return this.nodes['[data-hub1-execute-' + name + ']']; }
  field(name) { return this.fields.get(name).value; }
}
class FormData {
  constructor(form) { this.values = new Map([...form.fields].map(([key, field]) => [key, field.value])); }
  get(key) { return this.values.get(key) ?? null; }
  set(key, value) { this.values.set(key, value); }
  delete(key) { this.values.delete(key); }
}
async function settle() { for (let i = 0; i < 16; i++) await Promise.resolve(); }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; }
function harness(initial = view()) {
  const form = new ExecutionForm(initial), answers = [], sent = [], timers = new Map(), listeners = new Map();
  let now = instant, nextTimer = 1;
  class ClockDate extends Date { constructor(...args) { super(...(args.length ? args : [now])); } static now() { return now; } }
  const document = { hidden: false,
    addEventListener(name, fn) { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(fn); },
    dispatchEvent(event) { for(const fn of listeners.get(event.type)||[])fn(event);return true; },
    querySelectorAll(selector) { assert.equal(selector, '[data-hub1-execution-form]'); return [form]; },
  };
  const context = vm.createContext({ window: {}, document, HTMLFormElement, CustomEvent, FormData, Date: ClockDate,
    setTimeout(fn, delay) { const id = nextTimer++; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout(id) { timers.delete(id); },
    async fetch(url, options) {
      sent.push({ url, options });
      assert.equal(options.method, 'POST'); assert.equal(options.credentials, 'same-origin'); assert.equal(options.cache, 'no-store');
      assert.ok(form.node('confirm').disabled && form.node('status').disabled && form.node('reconcile').disabled,
        'all execution controls are disabled during a request');
      assert.ok(answers.length, 'unexpected network request'); const answer = await answers.shift();
      if (answer instanceof Error) throw answer;
      return { ok: answer.httpOk !== false, async json() { return answer.body; } };
    },
  });
  vm.runInContext(script[1], context, { filename: sourcePath });
  vm.runInContext(script[1], context, { filename: sourcePath });
  assert.equal(listeners.get('submit').length, 1);
  async function emit(name, event) { for (const fn of listeners.get(name) || []) await fn(event); await settle(); }
  return { form, answers, sent, timers, document, emit,
    commands: () => sent.map(item => item.options.body.get('agent_action')),
    async submit(mode) {
      let prevented = false;
      await emit('submit', { target: form, submitter: form.node(mode), preventDefault() { prevented = true; } });
      assert.ok(prevented);
    },
    async decision(next, status = 'approved_for_preparation') {
      await emit('felice-hub1-proposal-decision', { detail: { form: form.review,
        response: { revision: next.approval_revision, status, provider_execution: next } } });
    },
    async read(next, phase = 'received') {
      await emit('felice-hub1-provider-read', { detail: { form: form.readForm, phase, response: { provider_execution: next } } });
    },
    async advance(ms) {
      now += ms;
      const due = [...timers.entries()].filter(([, timer]) => timer.due <= now).sort((a, b) => a[1].due - b[1].due);
      for (const [id, timer] of due) { if (timers.has(id)) { timers.delete(id); await timer.fn(); await settle(); } }
    },
  };
}

async function main() {
  const flow = harness();
  assert.equal(flow.sent.length, 0, 'opening a fresh preview never confirms it');
  assert.equal(flow.form.node('confirm').hidden, false); assert.equal(flow.form.node('confirm').disabled, false);
  assert.equal(flow.form.node('current').textContent, 'двери'); assert.equal(flow.form.node('target').textContent, 'двери\nпетли');
  assert.equal(flow.form.readComparison.hidden, true, 'one exact comparison replaces duplicate read preview');
  flow.answers.push(response(pending())); await flow.submit('confirm');
  assert.deepEqual(flow.commands(), ['hub1_direct_execute_confirm']);
  assert.equal(flow.sent[0].options.body.get('hub1_confirmation_hash'), confirmationHash);
  assert.equal(flow.sent[0].options.body.get('hub1_execution_consent'), '1');
  assert.equal(flow.sent[0].options.body.get('hub1_read_consent'), null);
  assert.equal(flow.form.node('confirm').hidden, true);
  flow.answers.push(response(pending({ state: 'running', write_attempted: true, external_writes_performed: null })));
  await flow.advance(2000);
  assert.equal(flow.sent[1].options.body.get('hub1_execution_consent'), null);
  assert.equal(flow.sent[1].options.body.get('hub1_read_consent'), null);
  flow.answers.push(response(applied())); await flow.advance(2000);
  assert.equal(flow.form.node('message').textContent, applied().message);
  assert.equal(flow.form.node('confirm').hidden, true); assert.equal(flow.timers.size, 0);
  await flow.submit('confirm'); assert.equal(flow.sent.length, 3, 'applied operation cannot be submitted again');

  const duplicate = harness(), wait = deferred(); duplicate.answers.push(wait.promise);
  const first = duplicate.submit('confirm'); await settle(); await duplicate.submit('confirm');
  assert.equal(duplicate.sent.length, 1); wait.resolve(response(pending())); await first;

  // Lost confirmation reply recovers only saved state, including durable success.
  const lost = harness(); lost.answers.push(new Error('reply lost'), response(applied()));
  await lost.submit('confirm');
  assert.deepEqual(lost.commands(), ['hub1_direct_execute_confirm', 'hub1_direct_execute_status']);
  assert.equal(lost.form.node('message').textContent, applied().message);
  const uncertain = harness(); uncertain.answers.push(new Error('reply lost'), new Error('status unavailable'));
  await uncertain.submit('confirm'); await uncertain.submit('confirm');
  assert.equal(uncertain.sent.length, 2, 'unknown commit never causes an automatic or blind repeated confirmation');
  assert.equal(uncertain.form.node('status').hidden, false); assert.equal(uncertain.form.node('confirm').disabled, true);
  uncertain.answers.push(response(unknown())); await uncertain.submit('status');
  assert.equal(uncertain.form.node('confirm').hidden, true); assert.equal(uncertain.form.node('reconcile').hidden, false);

  // An explicit reconciliation authorizes only a new read; it cannot reapply.
  uncertain.answers.push(response(reconcilePending())); await uncertain.submit('reconcile');
  assert.equal(uncertain.sent.at(-1).options.body.get('hub1_execution_consent'), null);
  assert.equal(uncertain.sent.at(-1).options.body.get('hub1_read_consent'), '1');
  assert.equal(uncertain.sent.at(-1).options.body.get('execute_job_id'), '201');
  assert.equal(uncertain.sent.at(-1).options.body.get('hub1_last_reconcile_request_audit_id'), '0');
  uncertain.answers.push(response(reconciled())); await uncertain.advance(2000);
  assert.equal(uncertain.form.node('reconcile-message').textContent, reconciled().reconciliation.message);
  assert.equal(uncertain.form.node('observed-terms').textContent, 'двери\nпетли');
  assert.equal(uncertain.form.node('confirm').hidden, true, 'a target observation does not reopen writes');
  assert.equal(uncertain.timers.size, 0);
  uncertain.answers.push(new Error('lost reconciliation reply'), response(reconciled({ reconciliation: {
    state: 'pending', message: 'Проверяем снова.', job_id: 302, last_request_audit_id: 62, observed_at: null, current_terms: null,
  } })));
  await uncertain.submit('reconcile');
  assert.deepEqual(uncertain.commands().slice(-2), ['hub1_direct_execute_reconcile', 'hub1_direct_execute_status']);

  // A separately confirmed human review never sends another write command.
  const human = harness(reviewReady());
  assert.equal(human.form.node('review').disabled,false);
  human.answers.push(new Error('review response lost'),response(reviewed()));
  await human.submit('review');
  assert.deepEqual(human.commands(),['hub1_direct_execute_review','hub1_direct_execute_status']);
  assert.equal(human.sent[0].options.body.get('hub1_unknown_review_result_id'),'65');
  assert.equal(human.sent[0].options.body.get('hub1_unknown_review_result_hash'),'e'.repeat(64));
  assert.equal(human.sent[0].options.body.get('hub1_unknown_review_consent'),'1');
  assert.equal(human.sent[0].options.body.get('hub1_execution_consent'),null);
  assert.equal(human.sent[0].options.body.get('hub1_read_consent'),null);
  assert.equal(human.sent[1].options.body.get('hub1_unknown_review_consent'),null);
  assert.equal(human.form.node('confirm').hidden,true);
  assert.equal(human.form.node('review').hidden,true);
  await human.read(reviewReady());
  await human.submit('review');
  assert.equal(human.sent.length,2,'a delayed receipt cannot rearm review');
  const staleReview=harness(reviewReady());await staleReview.advance(300001);await staleReview.submit('review');
  assert.equal(staleReview.sent.length,0);
  assert.equal(staleReview.form.node('review').hidden,true);
  const tamperedReview=harness(reviewReady());tamperedReview.form.fields.get('hub1_unknown_review_result_hash').value='f'.repeat(64);
  await tamperedReview.submit('review');assert.equal(tamperedReview.sent.length,0);

  // Server-confirmed blocking before update requires a new read and new hash.
  const blocked = harness(pending({ state: 'blocked' }));
  await blocked.read(view({ confirmation_hash: 'd'.repeat(64), last_execution_request_audit_id: 51, execute_job_id: 201 }));
  assert.equal(blocked.form.node('confirm').disabled, false);
  blocked.answers.push(response(pending({ last_execution_request_audit_id: 52, execute_job_id: 202 })));
  await blocked.submit('confirm');
  assert.equal(blocked.sent[0].options.body.get('hub1_confirmation_hash'), 'd'.repeat(64));
  assert.equal(blocked.sent[0].options.body.get('hub1_last_execution_request_audit_id'), '51');

  // New read invalidates an old ready token, but late older read responses cannot
  // undo a newer consent or erase already-attempted operation history.
  const newRead = harness(); await newRead.read(null, 'requesting');
  await newRead.submit('confirm'); assert.equal(newRead.sent.length, 0);
  await newRead.read(view({ confirmation_hash: 'e'.repeat(64) }));
  assert.equal(newRead.form.field('hub1_confirmation_hash'), 'e'.repeat(64));
  assert.equal(newRead.form.node('confirm').disabled, false);
  const lateRead = harness(applied()); const appliedMessage = lateRead.form.node('message').textContent;
  await lateRead.read(view());
  assert.equal(lateRead.form.node('message').textContent, appliedMessage);
  assert.equal(lateRead.form.field('execute_job_id'), '201'); assert.equal(lateRead.form.node('confirm').hidden, true);
  await lateRead.read(null, 'requesting');
  assert.equal(lateRead.form.node('message').textContent, appliedMessage, 'new read cannot erase an applied history');
  await lateRead.read(pending());
  assert.equal(lateRead.form.node('message').textContent, appliedMessage, 'old same-job pending snapshot cannot replace a terminal result');
  const lateReconcile = harness(reconciled()); await lateReconcile.read(reconcilePending());
  assert.equal(lateReconcile.form.node('reconcile-message').textContent, reconciled().reconciliation.message,
    'same-job reconciliation cannot regress from observed result to pending');

  // A read response racing the in-flight confirmation cannot restore a ready
  // button. Afterwards only a local status lookup resolves the newest state.
  const concurrent = harness(), confirmReply = deferred(); concurrent.answers.push(confirmReply.promise);
  const confirmation = concurrent.submit('confirm'); await settle(); await concurrent.read(view());
  assert.equal(concurrent.sent.length, 1); assert.equal(concurrent.form.node('confirm').disabled, true);
  concurrent.answers.push(response(pending())); confirmReply.resolve(response(pending())); await confirmation;
  assert.deepEqual(concurrent.commands(), ['hub1_direct_execute_confirm', 'hub1_direct_execute_status']);

  // Decisions update the revision and preserve already-started history. Old
  // asynchronous status responses cannot re-enable a revoked confirmation.
  const revoked = harness(pending()), oldStatus = deferred(); revoked.answers.push(oldStatus.promise);
  const request = revoked.submit('status'); await settle();
  await revoked.decision(pending({ approval_revision: 2, state: 'blocked', message: 'Решение отозвано.' }), 'rejected');
  assert.equal(revoked.form.root.hidden, false); assert.equal(revoked.form.field('hub1_revision'), '2');
  oldStatus.resolve(response(applied())); await request;
  assert.equal(revoked.form.node('message').textContent, 'Решение отозвано.');
  assert.equal(revoked.form.node('confirm').hidden, true);
  const noAttempt = harness(); await noAttempt.decision(view({ approval_revision: 2, state: 'not_ready', can_confirm: false,
    confirmation_hash: null, confirmation_expires_at: null, current_terms: null, target_terms: null }), 'rejected');
  assert.equal(noAttempt.form.root.hidden, true);
  const revokedUnknown = harness(unknown());
  await revokedUnknown.decision(unknown({ approval_revision: 2 }), 'rejected');
  assert.equal(revokedUnknown.form.root.hidden, false, 'revocation cannot hide an uncertain write history');
  assert.equal(revokedUnknown.form.node('message').textContent, unknown().message);
  assert.equal(revokedUnknown.form.node('reconcile').disabled, false);
  const reservedOnly = harness(unknown({ write_attempted: false }));
  assert.equal(reservedOnly.form.node('reconcile').disabled, false, 'durably reserved unknown attempts can be reconciled even before transport');
  assert.equal(reservedOnly.form.node('confirm').hidden, true);

  // Expiry has a local timer even though completed read previews are not polled.
  const expiry = harness(); await expiry.advance(300001); await expiry.submit('confirm');
  assert.equal(expiry.sent.length, 0); assert.equal(expiry.form.node('confirm').hidden, true);
  assert.match(expiry.form.node('message').textContent, /Время подтверждения истекло/);
  const tampered = harness(); tampered.form.fields.get('hub1_confirmation_hash').value = 'f'.repeat(64);
  await tampered.submit('confirm'); assert.equal(tampered.sent.length, 0);

  // Strict identity, current request IDs, types, and outcome claims are checked
  // before replacing displayed data. Session tokens never come from these reads.
  for (const override of [{ job_id: 14 }, { case_id: 22 }, { proposal_id: 'hp1_' + '9'.repeat(20) },
    { payload_hash: 'b'.repeat(64) }, { approval_revision: 2 }, { account_id: 8 }, { object_id: '999' },
    { last_execution_request_audit_id: 50 }, { execute_job_id: 999 }, { write_attempted: false },
    { external_writes_performed: false }, { external_writes_performed: 'true' }]) {
    const invalid = harness(pending()); const before = invalid.form.node('current').textContent;
    invalid.answers.push(response(applied(override), 'invalid-token')); await invalid.submit('status');
    assert.equal(invalid.form.field('execute_job_id'), '201'); assert.equal(invalid.form.field('hub1_revision'), '1');
    assert.equal(invalid.form.node('current').textContent, before);
    assert.equal(invalid.form.field('felice_agent086_csrf'), 'current-token');
    assert.notEqual(invalid.form.node('message').textContent, applied().message);
  }
  const csrf = harness(pending()), oldToken = deferred(); csrf.answers.push(oldToken.promise);
  const checking = csrf.submit('status'); await settle(); csrf.form.fields.get('felice_agent086_csrf').value = 'new-token';
  oldToken.resolve(response(applied(), 'current-token')); await checking;
  assert.equal(csrf.form.field('felice_agent086_csrf'), 'new-token');

  const literal = harness(); await literal.read(view({ account_name: '<img src=x onerror=alert(1)>',
    target_terms: ['двери', '<script>alert(1)</script>'], added_phrase: '<script>alert(1)</script>' }));
  assert.equal(literal.form.node('account').textContent, '<img src=x onerror=alert(1)>');
  assert.equal(literal.form.node('target').textContent, 'двери\n<script>alert(1)</script>');

  // Polling is bounded and status-only; it pauses while hidden or removed.
  const bounded = harness(pending()); bounded.answers.push(response(pending())); await bounded.advance(120000);
  assert.equal(bounded.timers.size, 0); assert.match(bounded.form.node('message').textContent, /Обновить статус/);
  assert.deepEqual(bounded.commands(), ['hub1_direct_execute_status']);
  const hidden = harness(pending()); hidden.document.hidden = true; await hidden.advance(2000);
  assert.equal(hidden.sent.length, 0); await hidden.advance(120000); assert.equal(hidden.timers.size, 0);
  const removed = harness(pending()); removed.form.isConnected = false; await removed.advance(2000);
  assert.equal(removed.sent.length, 0); assert.equal(removed.timers.size, 0);
  const offline = harness(pending());
  for (let n = 0; n < 3; n++) { offline.answers.push(new Error('offline')); await offline.advance(2000); }
  assert.equal(offline.sent.length, 3); assert.equal(offline.timers.size, 0);
  console.log('Direct execution UI: OK (exact consent, lost replies, no repeats, read-only reconciliation, expiry, races, identity, native actions)');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
