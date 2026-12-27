// Why a press failed, asked of a session that can only answer (SPEC, The page). Off unless a setting turns it on.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { start, loadConfig } from '../server.js';
import { startFakeService } from './fake_service.js';

const job = 'jb_0123456789ab';
const token = 'lk_' + 'ab'.repeat(32);
const secret = 'Sensitive task prompt';
const answer = { explanation: 'A merge check may still be outstanding.', next: 'pull_request' };

async function fixture(t, generate = async () => answer, mode = 'enabled') {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'lk-diagnostics-'));
  const service = await startFakeService();
  const config = loadConfig();
  const file = path.join(dir, 'token.env');
  await fs.writeFile(file, 'LIGHTKEEPER_KEY=' + token, { mode: 0o600 });
  Object.assign(config, { ui_port: 0, service: service.url, approver_key_file: file,
    sender_key_file: file, refusal_log_file: path.join(dir, 'refusals.jsonl') });
  const trace = config.action_diagnostics.trace_file = path.join(dir, 'trace.jsonl');
  config.action_diagnostics.enabled = mode !== 'disabled';
  if (mode === 'default') config.action_diagnostics.enabled = loadConfig().action_diagnostics.enabled;
  const prompts = [];
  const ui = await start({ config, log: () => {}, diagnose: async prompt => {
    prompts.push(JSON.parse(prompt));
    return generate();
  } });
  t.after(async () => {
    await ui.close();
    await service.close();
    await fs.rm(dir, { force: true, recursive: true });
  });
  const entry = await fetch(ui.entryUrl, { redirect: 'manual' });
  const session = new URLSearchParams(new URL(ui.entryUrl).hash.slice(1)).get('s');
  const headers = { origin: ui.origin, cookie: entry.headers.get('set-cookie').split(';')[0],
    'x-lightkeeper-session': session, 'content-type': 'application/json' };
  const post = (url, value, extra = {}) => fetch(ui.origin + url, { method: 'POST',
    body: JSON.stringify(value), headers: { ...headers, ...extra } });
  const fail = async (url = '/api/v1/jobs/' + job + '/merge') => {
    const result = await post(url, { prompt: secret, kind: 'research' });
    assert.equal(result.ok, false);
    return result.headers.get('x-lightkeeper-diagnostic');
  };
  const diagnose = (ticket, extra) => post('/session/action-diagnostic', { ticket, prompt: secret }, extra);
  return { fail, diagnose, prompts, trace, service, post, headers, ui };
}

test('only a real failed write can request one diagnosis and no input text reaches the agent or trace', async t => {
  const { fail, diagnose, prompts, trace, service, post, headers, ui } = await fixture(t);
  const made = await post('/api/v1/jobs', { prompt: secret });
  assert.equal(made.headers.get('x-lightkeeper-diagnostic'), null);
  const read = await fetch(ui.origin + '/api/v1/jobs/' + job + '/preflight', { headers });
  assert.equal(read.headers.get('x-lightkeeper-diagnostic'), null);
  assert.equal(await fail('/api/v1/claims'), null);
  const ticket = await fail();
  assert.match(ticket, /^[a-f0-9]{64}$/);
  assert.equal((await diagnose(ticket, { 'x-lightkeeper-session': '0'.repeat(64) })).status, 401);
  assert.equal((await diagnose(ticket, { origin: 'http://other.invalid' })).status, 403);
  assert.equal((await diagnose('forged')).status, 404);
  assert.deepEqual(prompts, []);
  const result = await diagnose(ticket);
  assert.equal(result.status, 200);
  assert.equal((await result.json()).explanation, answer.explanation);
  assert.equal((await diagnose(ticket)).status, 404);
  assert.equal(prompts.length, 1);
  assert.equal(prompts[0].error, 'merge_failed');
  assert.equal(prompts[0].job, 'held');
  const log = await fs.readFile(trace, 'utf8');
  assert.equal((await fs.stat(trace)).mode & 0o777, 0o600);
  assert.match(log, /merge_failed/);
  for (const value of [secret, token, ticket, 'GitHub said no', job, headers.cookie, headers['x-lightkeeper-session']]) {
    assert.equal(JSON.stringify(prompts).includes(value), false);
    assert.equal(log.includes(value), false);
  }
  assert.deepEqual(service.requests.filter(r => r.method === 'POST').map(r => r.url), ['/v1/jobs', '/v1/jobs/' + job + '/merge']);
});

for (const mode of ['disabled']) test(mode + ' never issues model tickets or launches a process', async t => {
  const { fail, diagnose, prompts, trace } = await fixture(t, undefined, mode);
  assert.equal(await fail(), null);
  assert.equal((await diagnose('forged')).status, 404);
  assert.deepEqual(prompts, []);
  await assert.rejects(fs.access(trace), { code: 'ENOENT' });
});

test('it is off in the config as shipped', () => {
  assert.equal(loadConfig().action_diagnostics.enabled, false);
});

test('a press about a key is never diagnosed', async t => {
  const { post, prompts } = await fixture(t);
  const result = await post('/keys', { nonsense: true });
  assert.equal(result.ok, false);
  assert.equal(result.headers.get('x-lightkeeper-diagnostic'), null);
  assert.deepEqual(prompts, []);
});

test('matching failures share a bounded call and unsafe model text falls back without hiding the error', async t => {
  const { fail, diagnose, prompts, trace } = await fixture(t, async () => ({ ...answer, explanation: '<script>malicious</script>' }));
  const tickets = await Promise.all([fail(), fail(), fail()]);
  const responses = await Promise.all(tickets.map(ticket => diagnose(ticket).then(r => r.json())));
  assert.equal(prompts.length, 1);
  for (const response of responses) {
    assert.equal(response.explanation, null);
    assert.match(response.next, /pull request/i);
  }
  assert.doesNotMatch(await fs.readFile(trace, 'utf8'), /malicious/);
});

test('failed job creation and plan approval preserve the original error when the agent is offline', async t => {
  const { fail, diagnose, prompts } = await fixture(t, async () => { throw new Error(secret); });
  for (const url of ['/api/v1/jobs', '/research']) {
    const result = await diagnose(await fail(url));
    assert.equal(result.status, 200);
    const advice = await result.json();
    assert.equal(advice.explanation, null);
    assert.ok(advice.next);
    assert.equal(JSON.stringify(advice).includes(secret), false);
  }
  assert.equal(prompts.length, 2);
});
