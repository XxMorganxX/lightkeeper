import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { api, setSessionKey, setPageMessages, setActionDiagnosticHandler, setActionFailureHandler } from '../web/lib/api.js';
import { installActionDiagnostics } from '../web/lib/action_diagnostic.js';

const job = 'jb_0123456789ab';
const ticket = 'f'.repeat(64);
const headers = { 'x-lightkeeper-diagnostic': ticket };
const diagnosticPath = '/session/action-diagnostic';
const tick = () => new Promise(resolve => setImmediate(resolve));
const refusal = () => Response.json({ error: { code: 'merge_failed', message: 'Check failed' } }, { status: 502, headers });

function setup(t, respond) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (path, init) => {
    calls.push({ path, init });
    return respond(path, init);
  };
  setSessionKey('key');
  setPageMessages({ merge_failed: 'Merge failed. {message}' });
  document.body = new Node('body');
  document.querySelector = () => null;
  Node.prototype.remove = function () { this.parentNode?.removeChild(this); };
  installActionDiagnostics();
  t.after(() => {
    setActionDiagnosticHandler(null);
    globalThis.fetch = original;
    delete Node.prototype.remove;
  });
  return calls;
}

test('the original failure arrives without waiting for diagnosis, with no write replay or hidden page data', async t => {
  let resolve;
  const answer = new Promise(done => { resolve = done; });
  const calls = setup(t, path => path === diagnosticPath ? answer : refusal());
  await assert.rejects(api.act(job, 'approve', { unrelated: 'private' }), { code: 'merge_failed' });
  assert.match(document.body.textContent, /Checking.*Check failed/);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].path, diagnosticPath);
  assert.equal(calls[1].init.headers['X-Lightkeeper-Session'], 'key');
  assert.deepEqual(JSON.parse(calls[1].init.body), { ticket });
  resolve(Response.json({ explanation: 'The branch may be behind.', next: 'Check the pull request.' }));
  await tick();
  assert.match(document.body.textContent, /Agent diagnosis.*Check failed.*branch.*pull request/);
  document.body.childNodes[0].childNodes[0].listeners.click[0]();
  assert.equal(document.body.textContent, '');
});

test('a partial response can be diagnosed, and a successful follow-up retires any stale answer', async t => {
  let resolve;
  const answer = new Promise(done => { resolve = done; });
  let released = false;
  const calls = setup(t, path => path === diagnosticPath ? answer
    : Response.json({ released, job: { id: job } }, { headers: released ? {} : headers }));
  const press = () => api.research({ repo: 'octo/demo', topic: 'Sign-in' });
  assert.equal((await press()).released, false);
  assert.match(document.body.textContent, /start is unconfirmed/);
  released = true;
  assert.equal((await press()).released, true);
  resolve(Response.json({ explanation: 'Uncertain.', next: 'Check the job.' }));
  await tick();
  assert.equal(document.body.textContent, '');
  assert.equal(calls.length, 3);
});

test('an unavailable diagnosis never recurses and failed background reads do not launch a diagnosis', async t => {
  const calls = setup(t, refusal);
  await assert.rejects(api.jobs());
  await assert.rejects(api.streamTicket());
  assert.equal(document.body.textContent, '');
  await assert.rejects(api.act(job, 'approve'));
  await tick();
  assert.match(document.body.textContent, /What to check.*Check failed.*current status/);
  assert.equal(calls.length, 4);
});

test('losing the connection after a user action gives a safe fallback without repeating it', async t => {
  const calls = setup(t, () => { throw new Error('lost response'); });
  await assert.rejects(api.addJob({}), { code: 'ui_unreachable' });
  await tick();
  assert.match(document.body.textContent, /confirm the result.*before repeating/);
  assert.equal(calls.length, 1);
});

test('a model-free server keeps the original error and offers local guidance without extra calls', async t => {
  const calls = setup(t, () => Response.json({ error: { code: 'task_changed', message: 'Close uncertain.' } }, { status: 502 }));
  await assert.rejects(api.act(job, 'approve'), { code: 'task_changed' });
  await tick();
  assert.match(document.body.textContent, /What to check.*Close uncertain.*before repeating/);
  assert.equal(calls.length, 1);
});

test('a merge that only asks for a reason is neither diagnosed nor told to the bell', async t => {
  setup(t, () => Response.json({ error: { code: 'merge_needs_reason', message: 'A check failed: tests.' } }, { status: 409, headers }));
  const raised = [];
  setActionFailureHandler(failure => raised.push(failure));
  t.after(() => setActionFailureHandler(null));
  await assert.rejects(api.act(job, 'merge'), err => err.plain === 'A check failed: tests.');
  assert.equal(document.body.textContent, '');
  assert.deepEqual(raised, []);
});

test('the notice shows the last failure while the bell is given every one, with its diagnosis', async t => {
  setup(t, path => path === diagnosticPath ? Response.json({ explanation: 'Behind its base.', next: 'Check it.' }) : refusal());
  const raised = [];
  setActionFailureHandler(failure => raised.push(failure));
  t.after(() => setActionFailureHandler(null));
  await assert.rejects(api.act(job, 'approve'));
  await assert.rejects(api.act(job, 'release'));
  await tick();
  assert.equal(document.body.childNodes.length, 1);
  assert.deepEqual(raised.map(({ path, code }) => [path.split('/').at(-1), code]), [['approve', 'merge_failed'], ['release', 'merge_failed']]);
  assert.equal((await raised[0].answer).explanation, 'Behind its base.');
});
