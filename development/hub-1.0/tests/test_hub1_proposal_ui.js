#!/usr/bin/env node
'use strict';

// Execute the actual browser script with only the DOM surface it uses.
// No network, third-party packages, rewritten decision logic, or API fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const sourcePath = path.join(__dirname, '../overlay/felice_hub/modules/agent/views/hub1_proposal_actions.php');
const source = fs.readFileSync(sourcePath, 'utf8');
const match = source.match(/<script>\s*([\s\S]*?)\s*<\/script>/);
assert.ok(match, 'the shipped proposal delegate must contain a browser script');

class HTMLFormElement {}
class Button {
  constructor(value) { this.value = value; this.disabled = false; this.hidden = false; this.removed = false; }
  remove() { this.removed = true; }
}
class ProposalForm extends HTMLFormElement {
  constructor(id, approved = false) {
    super();
    this.action = 'https://crm.example.test/index.php?module=felice_hub/agent/index';
    this.fields = new Map(Object.entries({
      agent_action: 'hub1_proposal_decision', job_id: '13', case_id: '21',
      hub1_proposal_id: id, hub1_payload_hash: 'a'.repeat(64),
      hub1_revision: '0', felice_agent086_csrf: 'initial-token', hub1_comment: '',
    }).map(([name, value]) => [name, { value }]));
    this.elements = { namedItem: name => this.fields.get(name) || null };
    this.buttons = ['approved_for_preparation', 'revision_requested', 'deferred', 'rejected'].map(value => new Button(value));
    this.buttons[0].hidden = approved;
    this.output = { textContent: '' };
    this.label = { textContent: approved ? 'Согласовано · ещё не выполнено' : 'На рассмотрении' };
    this.note = { hidden: !approved, textContent: 'Предложение согласовано. Исполнитель пока не подключён; изменения не выполнялись.' };
    this.card = { querySelector: selector => ({
      '[data-hub1-decision-label]': this.label,
      '[data-hub1-approved-state]': this.note,
    }[selector] || null) };
  }
  matches(selector) { return selector === '[data-hub1-review-form]'; }
  querySelector(selector) {
    if (selector === '.felice-hub1-project-result') return this.output;
    if (selector === 'button[name="hub1_decision"][value="approved_for_preparation"]') {
      return this.buttons.find(button => button.value === 'approved_for_preparation' && !button.removed) || null;
    }
    return null;
  }
  querySelectorAll(selector) {
    assert.equal(selector, 'button[type="submit"]');
    return this.buttons.filter(button => !button.removed);
  }
  closest(selector) { return selector === '[data-hub1-project-id]' ? this.card : null; }
}
class FormData {
  constructor(form) { this.values = new Map([...form.fields].map(([key, field]) => [key, field.value])); }
  set(key, value) { this.values.set(key, value); }
  get(key) { return this.values.get(key); }
}

async function main() {
  const form = new ProposalForm('hp1_' + '1'.repeat(20));
  const secondForm = new ProposalForm('hp1_' + '2'.repeat(20), true);
  const forms = [form, secondForm];
  const handlers = [];
  const pending = [];
  const sent = [];
  const decisionEvents = [];
  const document = {
    addEventListener(event, handler) { assert.equal(event, 'submit'); handlers.push(handler); },
    dispatchEvent(event) { decisionEvents.push(event); },
    querySelectorAll(selector) {
      assert.equal(selector, 'input[name="felice_agent086_csrf"]');
      return forms.map(item => item.fields.get('felice_agent086_csrf'));
    },
  };
  const sandbox = vm.createContext({ window: {}, document, HTMLFormElement, FormData,
    CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    async fetch(url, options) {
      sent.push({ url, options });
      assert.equal(options.method, 'POST');
      assert.equal(options.credentials, 'same-origin');
      assert.ok(form.buttons.every(button => button.disabled), 'buttons stay disabled during the request');
      assert.ok(pending.length, 'unexpected network request');
      const next = pending.shift();
      if (next instanceof Error) throw next;
      return { ok: next.httpOk !== false, async json() { return next.body; } };
    },
  });
  vm.runInContext(match[1], sandbox, { filename: sourcePath });
  vm.runInContext(match[1], sandbox, { filename: sourcePath });
  assert.equal(handlers.length, 1, 'including the delegate twice must not send duplicate requests');

  async function submit(decision, response) {
    const button = form.buttons.find(item => item.value === decision && !item.removed);
    assert.ok(button && !button.hidden && !button.disabled, 'the requested action must remain usable without reload');
    const previousRevision = form.fields.get('hub1_revision').value;
    const previousCsrf = form.fields.get('felice_agent086_csrf').value;
    pending.push(response);
    let prevented = false;
    await handlers[0]({ target: form, submitter: button, preventDefault() { prevented = true; } });
    assert.ok(prevented, 'proposal submit stays on the current page');
    const last = sent.at(-1);
    assert.equal(last.url, form.action);
    assert.equal(last.options.body.get('hub1_decision'), decision);
    assert.equal(last.options.body.get('hub1_revision'), previousRevision, 'the next action sends the latest confirmed revision');
    assert.equal(last.options.body.get('felice_agent086_csrf'), previousCsrf, 'the next action sends the latest session token');
    assert.ok(form.buttons.every(item => !item.disabled), 'controls recover after success or failure');
  }
  let revision = 0;
  function accepted(status) {
    revision++;
    return { body: { schema: 'felice.hub1.proposal.review_response.v1', ok: true,
      proposal_id: form.fields.get('hub1_proposal_id').value, status, revision,
      csrf: 'rotated-' + revision, external_writes_performed: false, execution_status: 'not_started' } };
  }
  function assertState(approved, label) {
    const approveButton = form.querySelector('button[name="hub1_decision"][value="approved_for_preparation"]');
    assert.ok(approveButton, 'approval control is retained for later decisions');
    assert.equal(approveButton.hidden, approved);
    assert.equal(form.note.hidden, !approved, 'an approval note cannot survive a rejected or deferred decision');
    assert.equal(form.label.textContent, label);
    assert.equal(form.fields.get('hub1_revision').value, String(revision));
    assert.ok(forms.every(item => item.fields.get('felice_agent086_csrf').value === 'rotated-' + revision),
      'CSRF rotation updates every proposal form');
    assert.equal(secondForm.label.textContent, 'Согласовано · ещё не выполнено', 'another proposal keeps its own decision');
    assert.equal(secondForm.fields.get('hub1_revision').value, '0', 'another proposal keeps its own revision');
    assert.equal(secondForm.buttons[0].hidden, true);
  }

  await submit('approved_for_preparation', accepted('approved_for_preparation'));
  assertState(true, 'Согласовано · ещё не выполнено');
  for (const [status, label] of [['rejected', 'Отклонено'], ['deferred', 'Отложено'], ['revision_requested', 'Требуется доработка']]) {
    await submit(status, accepted(status));
    assertState(false, label);
    await submit('approved_for_preparation', accepted('approved_for_preparation'));
    assertState(true, 'Согласовано · ещё не выполнено');
  }

  const beforeFailure = { revision: form.fields.get('hub1_revision').value, csrf: form.fields.get('felice_agent086_csrf').value };
  const confirmedCount = decisionEvents.length;
  assert.equal(confirmedCount, revision, 'each confirmed decision notifies the read panel exactly once');
  assert.ok(decisionEvents.every(event => event.type === 'felice-hub1-proposal-decision' && event.detail.form === form));
  await submit('rejected', { httpOk: false, body: { ok: false, error: 'Версия решения изменилась.' } });
  assertState(true, 'Согласовано · ещё не выполнено');
  assert.equal(form.output.textContent, 'Версия решения изменилась.');
  await submit('deferred', { body: { schema: 'felice.hub1.proposal.review_response.v1', ok: true,
    proposal_id: 'hp1_' + '9'.repeat(20), status: 'deferred', revision: 99, csrf: 'wrong-token' } });
  assertState(true, 'Согласовано · ещё не выполнено');
  await submit('revision_requested', new Error('request interrupted'));
  assertState(true, 'Согласовано · ещё не выполнено');
  assert.deepEqual({ revision: form.fields.get('hub1_revision').value, csrf: form.fields.get('felice_agent086_csrf').value }, beforeFailure);
  assert.equal(decisionEvents.length, confirmedCount, 'failed decisions cannot invalidate the last confirmed read view');

  const requestsBeforeIgnored = sent.length;
  await handlers[0]({ target: {}, submitter: { value: 'approved_for_preparation' }, preventDefault() { throw new Error('unrelated submit intercepted'); } });
  assert.equal(sent.length, requestsBeforeIgnored, 'unrelated forms do not trigger proposal writes');
  assert.equal(pending.length, 0);
  console.log('Proposal UI transitions: OK (approve/reject/defer/revise, retained controls, revisions, all-form CSRF, failed responses)');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
