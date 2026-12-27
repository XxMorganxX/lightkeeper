// Model calls (SPEC, The trace): triage's classifier and the proposer keep every call they
// make in the queue service, and use an answer only once its record has landed.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { checkoutState, createCallRecorder } from '../server/model_calls.js';
import { createClassifier } from '../triage/classifier.js';
import { createProposer } from '../research/proposer.js';

const FAKE = fileURLToPath(new URL('./fixtures/fake_claude.js', import.meta.url));
const triage = JSON.parse(fs.readFileSync(new URL('../triage/config.json', import.meta.url), 'utf8'));
const research = JSON.parse(fs.readFileSync(new URL('../research/config.json', import.meta.url), 'utf8'));
const COMMIT = 'a'.repeat(40);

let dir;
beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-model-calls-'));
});

function fakeClient(answer = { status: 201, body: { call: { n: 7, purpose: 'triage' } } }) {
  const sent = [];
  return {
    sent,
    async request(request) {
      sent.push(request);
      if (answer instanceof Error) throw answer;
      return { status: answer.status, contentType: 'application/json', body: Buffer.from(JSON.stringify(answer.body)) };
    },
  };
}

function classifier(mode, record) {
  return createClassifier({ ...triage.classifier, claude_bin: FAKE }, {
    systemPrompt: 'Judge it.', schema: triage.verdict_schema, workDir: path.join(dir, 'work'),
    env: { PATH: process.env.PATH, HOME: dir, FAKE_CLAUDE_RECORD: path.join(dir, 'seen.json'), FAKE_CLAUDE_MODE: mode },
    record,
  });
}

test('the_recorder_posts_the_call_with_its_role_and_the_ui_commit', async () => {
  const client = fakeClient();
  const recorder = createCallRecorder({ client, role: 'triager', checkout: { commit: COMMIT, dirty: false } });
  const answer = await recorder.record({ model: 'm', ok: true, input: 'x' });
  assert.deepEqual(answer, { ok: true, n: 7 });
  assert.equal(client.sent.length, 1);
  assert.equal(client.sent[0].method, 'POST');
  assert.equal(client.sent[0].path, '/v1/model_calls');
  assert.equal(client.sent[0].role, 'triager');
  assert.deepEqual(JSON.parse(client.sent[0].body), { model: 'm', ok: true, input: 'x', client_commit: COMMIT, client_dirty: false });
});

test('a_refused_or_unsent_record_is_a_reason_never_a_throw', async () => {
  for (const answer of [{ status: 400, body: { error: { code: 'invalid_field', message: 'bad' } } }, new Error('service_unreachable')]) {
    const recorder = createCallRecorder({ client: fakeClient(answer), role: 'researcher', checkout: { commit: null, dirty: null } });
    const result = await recorder.record({ model: 'm' });
    assert.equal(result.ok, false);
    assert.equal(typeof result.reason, 'string');
  }
});

test('the_checkout_state_names_the_commit_and_whether_ui_has_changed', () => {
  const repo = path.join(dir, 'repo');
  fs.mkdirSync(path.join(repo, 'ui'), { recursive: true });
  fs.mkdirSync(path.join(repo, 'worker'));
  fs.writeFileSync(path.join(repo, 'ui', 'a.js'), 'one\n');
  fs.writeFileSync(path.join(repo, 'worker', 'b.py'), 'one\n');
  const git = (...args) => execFileSync('git', args, { cwd: repo, encoding: 'utf8' }).trim();
  git('init', '-q', '-b', 'main');
  git('add', '-A');
  git('-c', 'user.name=t', '-c', 'user.email=t@example.com', 'commit', '-q', '-m', 'one');
  const head = git('rev-parse', 'HEAD');
  assert.deepEqual(checkoutState(repo), { commit: head, dirty: false });
  fs.writeFileSync(path.join(repo, 'worker', 'b.py'), 'two\n');
  assert.deepEqual(checkoutState(repo), { commit: head, dirty: false });
  fs.writeFileSync(path.join(repo, 'ui', 'a.js'), 'two\n');
  assert.deepEqual(checkoutState(repo), { commit: head, dirty: true });
  assert.deepEqual(checkoutState(path.join(dir, 'not-a-repo')), { commit: null, dirty: null });
});

test('a_classifier_call_is_recorded_whole_before_its_verdict_is_given', async () => {
  const calls = [];
  const result = await classifier('ok', async (call) => { calls.push(call); return { ok: true, n: 3 }; }).classify('Repository: acme/admin');
  assert.equal(result.ok, true);
  assert.equal(result.model_call, 3);
  assert.equal(calls.length, 1);
  const call = calls[0];
  assert.equal(call.model, triage.classifier.model);
  assert.equal(call.effort, triage.classifier.effort);
  assert.equal(call.system_prompt, 'Judge it.');
  assert.equal(call.input, 'Repository: acme/admin');
  assert.deepEqual(call.schema, triage.verdict_schema);
  assert.equal(JSON.parse(call.output).structured_output.decision, 'run');
  assert.equal(call.exit_code, 0);
  assert.equal(call.ok, true);
  assert.equal(call.reason, null);
  assert.equal(call.cost_usd, 0.011);
  assert.equal(typeof call.started_at, 'number');
  assert.ok(Number.isInteger(call.duration_ms) && call.duration_ms >= 0);
});

test('a_failed_classifier_call_is_recorded_with_why_and_stays_failed', async () => {
  const calls = [];
  const result = await classifier('exit', async (call) => { calls.push(call); return { ok: true, n: 4 }; }).classify('item');
  assert.equal(result.ok, false);
  assert.match(result.reason, /claude exited 1/);
  assert.equal(calls[0].ok, false);
  assert.equal(calls[0].reason, result.reason);
  assert.equal(calls[0].exit_code, 1);
  assert.equal(calls[0].stderr, 'not logged in');
});

test('a_good_verdict_whose_record_failed_is_not_given', async () => {
  const result = await classifier('ok', async () => ({ ok: false, reason: 'service_unreachable' })).classify('item');
  assert.equal(result.ok, false);
  assert.match(result.reason, /could not be recorded/);
});

test('a_timed_out_call_is_recorded_with_no_exit_code', async () => {
  const calls = [];
  const slow = createClassifier({ ...triage.classifier, claude_bin: FAKE, timeout_ms: 300 }, {
    systemPrompt: 'Judge it.', schema: triage.verdict_schema, workDir: path.join(dir, 'work'),
    env: { PATH: process.env.PATH, HOME: dir, FAKE_CLAUDE_RECORD: path.join(dir, 'seen.json'), FAKE_CLAUDE_MODE: 'hang' },
    record: async (call) => { calls.push(call); return { ok: true, n: 5 }; },
  });
  const result = await slow.classify('item');
  assert.deepEqual(result, { ok: false, reason: 'timed out after 300 ms' });
  assert.equal(calls[0].exit_code, null);
  assert.equal(calls[0].reason, 'timed out after 300 ms');
});

test('a_proposer_call_is_recorded_and_its_record_gates_the_candidates', async () => {
  const P = research.proposer;
  const fake = path.join(dir, 'claude');
  fs.writeFileSync(fake, `#!/bin/sh\ncat > /dev/null\necho '{"is_error":false,"total_cost_usd":0.002,"structured_output":{"candidates":[{"tasks":["ITEM-1","ITEM-2"],"reason":"Same panel."}]}}'\n`, { mode: 0o755 });
  const tasks = [{ ref: 'ITEM-1', title: 'One' }, { ref: 'ITEM-2', title: 'Two' }];
  const calls = [];
  const make = (record) => createProposer({ ...P, model: { ...P.model, claude_bin: fake } },
    { workDir: path.join(dir, 'work'), env: { PATH: process.env.PATH }, record });

  const kept = await make(async (call) => { calls.push(call); return { ok: true, n: 9 }; })
    .propose({ repo: 'acme/admin', topic: '', tasks, evaluated: [] });
  assert.equal(kept.ok, true);
  assert.equal(kept.candidates.length, 1);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].model, P.model.model);
  assert.match(calls[0].input, /ITEM-1/);
  assert.match(calls[0].system_prompt, /\S/);
  assert.deepEqual(calls[0].schema, P.answer_schema);
  assert.equal(calls[0].ok, true);

  const refused = await make(async () => ({ ok: false, reason: 'invalid_field' }))
    .propose({ repo: 'acme/admin', topic: '', tasks, evaluated: [] });
  assert.equal(refused.ok, false);
  assert.match(refused.reason, /could not be recorded/);
});
