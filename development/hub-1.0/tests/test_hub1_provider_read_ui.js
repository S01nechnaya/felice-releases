#!/usr/bin/env node
'use strict';

// Exercise the shipped read delegate: explicit consent, bounded saved-status polling,
// duplicate submissions, lost enqueue replies, and decisions racing a read result.
// No real browser, provider request, external package, or rewritten UI logic.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const sourcePath = path.join(__dirname, '../overlay/felice_hub/modules/agent/views/hub1_provider_read_actions.php');
const match = fs.readFileSync(sourcePath, 'utf8').match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert.ok(match);
const fragment = fs.readFileSync(path.join(__dirname, '../overlay/felice_hub/modules/agent/views/hub1_provider_read.php'), 'utf8');
// Native form submission without JavaScript must preserve read-only status action.
assert.doesNotMatch(fragment, /<input\b[^>]*name="agent_action"/);
assert.match(fragment, /<button\b[^>]*name="agent_action"\s+value="hub1_provider_read_request"\s+data-hub1-read-request/);
assert.match(fragment, /<button\b[^>]*name="agent_action"\s+value="hub1_provider_read_status"\s+data-hub1-read-refresh/);
const proposal = 'hp1_' + '1'.repeat(20), hash = 'a'.repeat(64);
const instant = Date.UTC(2026, 11, 11, 8, 0, 0);

function view(overrides = {}) {
  return {
    schema: 'felice.hub1.provider_read.view.v1', job_id: 13, case_id: 21,
    proposal_id: proposal, payload_hash: hash, approval_revision: 1,
    state: 'idle', reason: 'not_requested', message: 'Можно проверить.', can_request: true,
    last_request_audit_id: 0, read_job_id: null, observed_at: null,
    current_terms: null, proposed_terms: null, added_phrase: 'петли',
    can_execute: false, external_writes_performed: false, ...overrides,
  };
}
const queued = overrides => view({ state: 'pending', reason: 'read_in_progress', message: 'Проверка ожидает обработки.',
  can_request: false, last_request_audit_id: 51, read_job_id: 201, ...overrides });
const complete = overrides => queued({ state: 'read', reason: 'current_campaign_read', message: 'Данные получены.',
  can_request: true, observed_at: new Date(instant).toISOString(), current_terms: ['двери'],
  proposed_terms: ['двери', 'петли'], ...overrides });
const response = (state, csrf = 'current-token') => ({ body: {
  schema: 'felice.hub1.provider_read.response.v1', ok: true, provider_read: state, csrf,
} });

class Node {
  constructor() { this.attrs = new Map(); this.textContent = ''; this.hidden = false; this.disabled = false; }
  setAttribute(name, value) { this.attrs.set(name, String(value)); }
  getAttribute(name) { return this.attrs.get(name) ?? null; }
  removeAttribute(name) { this.attrs.delete(name); }
}
class HTMLFormElement extends Node {}
class ReadForm extends HTMLFormElement {
  constructor(initial) {
    super(); this.isConnected = true; this.action = 'https://crm.example.test/agent';
    this.fields = new Map(Object.entries({ agent_tab: 'questions',
      job_id: '13', case_id: '21', hub1_proposal_id: proposal, hub1_payload_hash: hash,
      hub1_revision: String(initial.approval_revision), hub1_last_request_audit_id: String(initial.last_request_audit_id),
      hub1_read_consent: '1', felice_agent086_csrf: 'current-token',
    }).map(([name, value]) => [name, { value }]));
    this.elements = { namedItem: name => this.fields.get(name) || null };
    this.nodes = Object.fromEntries(['request', 'refresh', 'message', 'observed', 'time', 'added', 'phrase',
      'comparison', 'current-label', 'current', 'proposed-section', 'proposed'].map(name => ['[data-hub1-read-' + name + ']', new Node()]));
    this.nodes['[data-hub1-read-request]'].name = 'agent_action';
    this.nodes['[data-hub1-read-request]'].value = 'hub1_provider_read_request';
    this.nodes['[data-hub1-read-refresh]'].name = 'agent_action';
    this.nodes['[data-hub1-read-refresh]'].value = 'hub1_provider_read_status';
    this.root = new Node(); this.root.hidden = initial.state === 'not_approved';
    this.root.setAttribute('data-hub1-read-state', initial.state);
    this.root.setAttribute('data-hub1-read-can-request', initial.can_request ? '1' : '0');
    this.root.setAttribute('data-hub1-read-job', String(initial.read_job_id || 0));
    this.root.querySelector = selector => this.nodes[selector] || null;
    this.card = { querySelector: selector => selector === '[data-hub1-read-form]' ? this : null };
    this.review = new HTMLFormElement(); this.review.closest = selector => selector === '[data-hub1-project-id]' ? this.card : null;
    this.nodes['[data-hub1-read-message]'].textContent = initial.message;
    this.nodes['[data-hub1-read-current]'].textContent = (initial.current_terms || []).join('\n');
    this.nodes['[data-hub1-read-proposed]'].textContent = (initial.proposed_terms || []).join('\n');
    this.nodes['[data-hub1-read-comparison]'].hidden = initial.current_terms === null;
    this.nodes['[data-hub1-read-observed]'].hidden = initial.observed_at === null;
  }
  matches(selector) { return selector === '[data-hub1-read-form]'; }
  querySelector(selector) { return this.nodes[selector] || null; }
  closest(selector) { return selector === '[data-hub1-provider-read]' ? this.root : selector === '[data-hub1-project-id]' ? this.card : null; }
  node(name) { return this.nodes['[data-hub1-read-' + name + ']']; }
  field(name) { return this.fields.get(name).value; }
}
class FormData {
  constructor(form) { this.values = new Map([...form.fields].map(([key, field]) => [key, field.value])); }
  set(key, value) { this.values.set(key, value); }
  get(key) { return this.values.get(key) ?? null; }
  delete(key) { this.values.delete(key); }
}
async function settle() { for (let i = 0; i < 12; i++) await Promise.resolve(); }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; }

function harness(initial = view()) {
  const form = new ReadForm(initial), answers = [], sent = [], timers = new Map(), listeners = new Map();
  let now = instant, nextTimer = 1;
  class ClockDate extends Date { constructor(...args) { super(...(args.length ? args : [now])); } static now() { return now; } }
  const readEvents = [];
  const secondCsrf = { value: 'current-token' };
  const document = {
    hidden: false,
    dispatchEvent(event) { readEvents.push(event); },
    addEventListener(name, fn) { if (!listeners.has(name)) listeners.set(name, []); listeners.get(name).push(fn); },
    querySelectorAll(selector) {
      if (selector === '[data-hub1-read-form]') return [form];
      if (selector === 'input[name="felice_agent086_csrf"]') return [form.fields.get('felice_agent086_csrf'), secondCsrf];
      throw new Error('Unexpected selector ' + selector);
    },
  };
  const sandbox = vm.createContext({ window: {}, document, HTMLFormElement, FormData, Date: ClockDate,
    CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    setTimeout(fn, delay) { const id = nextTimer++; timers.set(id, { fn, due: now + delay }); return id; },
    clearTimeout(id) { timers.delete(id); },
    async fetch(url, options) {
      sent.push({ url, options });
      assert.equal(options.method, 'POST'); assert.equal(options.credentials, 'same-origin'); assert.equal(options.cache, 'no-store');
      assert.ok(form.node('request').disabled && form.node('refresh').disabled, 'read controls disabled during a request');
      assert.ok(answers.length, 'unexpected network request');
      const next = await answers.shift();
      if (next instanceof Error) throw next;
      return { ok: next.httpOk !== false, async json() { return next.body; } };
    },
  });
  vm.runInContext(match[1], sandbox, { filename: sourcePath });
  vm.runInContext(match[1], sandbox, { filename: sourcePath });
  assert.equal(listeners.get('submit').length, 1, 'double script inclusion is inert');
  async function emit(name, event) { for (const fn of listeners.get(name) || []) await fn(event); await settle(); }
  return { form, answers, sent, timers, document, secondCsrf, readEvents, emit,
    commands: () => sent.map(item => item.options.body.get('agent_action')),
    async submit(mode) {
      let prevented = false;
      await emit('submit', { target: form, submitter: form.node(mode === 'request' ? 'request' : 'refresh'), preventDefault() { prevented = true; } });
      assert.ok(prevented);
    },
    async decision(state, status = 'approved_for_preparation') {
      await emit('felice-hub1-proposal-decision', { detail: { form: form.review,
        response: { revision: state.approval_revision, status, provider_read: state } } });
    },
    async advance(ms) {
      now += ms;
      const due = [...timers.entries()].filter(([, timer]) => timer.due <= now).sort((a, b) => a[1].due - b[1].due);
      for (const [id, timer] of due) { if (timers.has(id)) { timers.delete(id); await timer.fn(); await settle(); } }
    },
  };
}

async function main() {
  // Neither opening a card nor reading its saved state grants API consent.
  const flow = harness();
  assert.equal(flow.sent.length, 0); assert.equal(flow.timers.size, 0); assert.equal(flow.form.node('request').disabled, false);
  flow.answers.push(response(queued())); await flow.submit('request');
  assert.deepEqual(flow.commands(), ['hub1_provider_read_request']);
  assert.deepEqual(flow.readEvents.map(event => event.detail.phase), ['requesting', 'received']);
  assert.ok(flow.readEvents.every(event => event.type === 'felice-hub1-provider-read' && event.detail.form === flow.form));
  assert.equal(flow.sent[0].options.body.get('hub1_read_consent'), '1');
  assert.equal(flow.form.field('hub1_last_request_audit_id'), '51');
  assert.equal(flow.form.node('request').disabled, true); assert.equal(flow.timers.size, 1);
  flow.answers.push(response(queued({ state: 'running' }))); await flow.advance(2000);
  assert.equal(flow.sent[1].options.body.get('hub1_read_consent'), null, 'status cannot submit a second consent');
  assert.equal(flow.form.root.getAttribute('data-hub1-read-state'), 'running');
  flow.answers.push(response(complete(), 'returned-token')); await flow.advance(2000);
  assert.equal(flow.form.node('current').textContent, 'двери');
  assert.equal(flow.form.node('proposed').textContent, 'двери\nпетли');
  assert.equal(flow.form.node('comparison').hidden, false); assert.equal(flow.form.node('observed').hidden, false);
  assert.equal(flow.form.node('request').disabled, false); assert.equal(flow.timers.size, 0, 'completed reads are never polled repeatedly');
  assert.equal(flow.secondCsrf.value, 'current-token', 'read endpoints cannot rotate or roll back session tokens');
  flow.answers.push(response(queued({ last_request_audit_id: 52, read_job_id: 202 })));
  await flow.submit('request');
  assert.equal(flow.sent.at(-1).options.body.get('hub1_last_request_audit_id'), '51', 'fresh reads use the latest confirmed audit');
  assert.equal(flow.form.node('comparison').hidden, true, 'old comparison is cleared while a new read is pending');

  // A double click cannot create simultaneous queue submissions.
  const duplicate = harness(), wait = deferred(); duplicate.answers.push(wait.promise);
  const first = duplicate.submit('request'); await settle(); await duplicate.submit('request');
  assert.equal(duplicate.sent.length, 1);
  wait.resolve(response(queued())); await first;

  // Lost queue acknowledgement: read existing journal state, never automatically re-enqueue.
  const lost = harness(); lost.answers.push(new Error('reply lost'), response(queued()));
  await lost.submit('request');
  assert.deepEqual(lost.commands(), ['hub1_provider_read_request', 'hub1_provider_read_status']);
  assert.equal(lost.sent[1].options.body.get('hub1_read_consent'), null);
  assert.equal(lost.form.node('request').disabled, true);
  const lostTwice = harness(); lostTwice.answers.push(new Error('lost'), new Error('status unavailable'));
  await lostTwice.submit('request'); await lostTwice.submit('request');
  assert.equal(lostTwice.sent.length, 2, 'uncertain commit cannot be retried as another read');
  assert.equal(lostTwice.form.node('refresh').hidden, false);
  lostTwice.answers.push(response(view())); await lostTwice.submit('status');
  assert.equal(lostTwice.form.node('request').disabled, false, 'a confirmed empty journal permits a new explicit request');

  // Revocation and re-approval invalidate all older in-flight status replies.
  const race = harness(queued()), late = deferred(); race.answers.push(late.promise);
  const reading = race.submit('status'); await settle();
  await race.decision(view({ state: 'not_approved', approval_revision: 2, last_request_audit_id: 51, can_request: false }), 'rejected');
  assert.equal(race.form.root.hidden, true); assert.equal(race.form.node('comparison').hidden, true);
  late.resolve(response(complete(), 'stale-csrf')); await reading;
  assert.equal(race.form.field('hub1_revision'), '2'); assert.equal(race.secondCsrf.value, 'current-token');
  assert.equal(race.form.node('current').textContent, '', 'late old observation cannot reappear');
  assert.equal(race.timers.size, 0);
  await race.decision(view({ approval_revision: 3, last_request_audit_id: 51, state: 'stale', reason: 'request_for_previous_approval' }));
  assert.equal(race.form.root.hidden, false); assert.equal(race.form.node('request').disabled, false);
  assert.equal(race.form.field('hub1_last_request_audit_id'), '51');

  // A decision on another card can rotate CSRF while this card is reading status.
  const tokenRace = harness(queued()), tokenWait = deferred(); tokenRace.answers.push(tokenWait.promise);
  const tokenRead = tokenRace.submit('status'); await settle();
  tokenRace.form.fields.get('felice_agent086_csrf').value = 'new-decision-token';
  tokenRace.secondCsrf.value = 'new-decision-token';
  tokenWait.resolve(response(complete(), 'current-token')); await tokenRead;
  assert.equal(tokenRace.form.field('felice_agent086_csrf'), 'new-decision-token');
  assert.equal(tokenRace.secondCsrf.value, 'new-decision-token', 'late reads cannot undo another card\'s CSRF rotation');
  tokenRace.answers.push(response(queued({ last_request_audit_id: 52, read_job_id: 202 })));
  await tokenRace.submit('request');
  assert.equal(tokenRace.sent.at(-1).options.body.get('felice_agent086_csrf'), 'new-decision-token');

  // Identity, version and authority mismatches never update data or session tokens.
  for (const override of [{ proposal_id: 'hp1_' + '9'.repeat(20) }, { job_id: 14 }, { case_id: 22 },
    { payload_hash: 'b'.repeat(64) }, { approval_revision: 2 }, { can_execute: true },
    { external_writes_performed: true }, { last_request_audit_id: 50 }, { read_job_id: 999 }]) {
    const invalid = harness(queued()); invalid.answers.push(response(complete(override), 'invalid-token'));
    await invalid.submit('status');
    assert.equal(invalid.form.node('comparison').hidden, true);
    assert.equal(invalid.secondCsrf.value, 'current-token');
    assert.equal(invalid.form.field('hub1_last_request_audit_id'), '51');
  }

  // Provider strings remain literal text, and stale snapshots are explicitly labelled.
  const literal = harness(queued());
  literal.answers.push(response(complete({ state: 'stale', current_terms: ['<img src=x onerror=alert(1)>'], proposed_terms: null })));
  await literal.submit('status');
  assert.equal(literal.form.node('current').textContent, '<img src=x onerror=alert(1)>');
  assert.equal(literal.form.node('current-label').textContent, 'На момент последней проверки');
  assert.equal(literal.form.node('proposed-section').hidden, true); assert.equal(literal.timers.size, 0);

  // Polling is bounded, pauses in hidden tabs, and does not outlive a removed card.
  const bounded = harness(queued()); bounded.answers.push(response(queued())); await bounded.advance(120000);
  assert.equal(bounded.timers.size, 0); assert.match(bounded.form.node('message').textContent, /Обновить статус/);
  const hidden = harness(queued()); hidden.document.hidden = true; await hidden.advance(2000);
  assert.equal(hidden.sent.length, 0);
  await hidden.advance(120000); assert.equal(hidden.timers.size, 0);
  const removed = harness(queued()); removed.form.isConnected = false; await removed.advance(2000);
  assert.equal(removed.sent.length, 0); assert.equal(removed.timers.size, 0);
  const failed = harness(queued());
  for (let attempt = 0; attempt < 3; attempt++) { failed.answers.push(new Error('offline')); await failed.advance(2000); }
  assert.equal(failed.sent.length, 3); assert.equal(failed.timers.size, 0); assert.equal(failed.form.node('refresh').hidden, false);

  console.log('Provider-read UI: OK (consent, bounded polling, lost replies, duplicate clicks, revocation races, identity, literal text)');
}
main().catch(error => { console.error(error); process.exitCode = 1; });
