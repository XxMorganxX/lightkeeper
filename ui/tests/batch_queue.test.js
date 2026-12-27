import test from 'node:test';
import assert from 'node:assert/strict';
import { createBatchQueue, queueWords } from '../web/lib/batch_queue.js';

const row = (key, extra = {}) => ({ key, id: key, title: 'Job ' + key, action: 'release', version: '1', ...extra });

// Each action waits until the test lets it go, so what the queue says in between can be read.
function harness({ refresh = async () => true } = {}) {
  const calls = [];
  const gates = [];
  const settled = [];
  const queue = createBatchQueue({
    refresh,
    api: { act: id => { calls.push(id); return new Promise((resolve, reject) => gates.push({ resolve, reject })); } },
    reportFailure() {}, onChange() {},
    onSettled: entries => settled.push(entries.map(entry => entry.outcome)),
  });
  return { queue, calls, gates, settled };
}
const tick = () => new Promise(resolve => setImmediate(resolve));
const current = rows => key => rows.find(one => one.key === key);

test('a running queue names its position and the action being applied', async () => {
  const { queue, gates } = harness();
  const rows = [row('a'), row('b'), row('c')];
  const ended = queue.add(rows, current(rows));
  assert.equal(queueWords(queue).short, 'Checking the queue');
  await tick();
  assert.equal(queueWords(queue).line, 'Applying action 1 of 3…');
  gates[0].resolve({});
  await tick();
  assert.deepEqual(queueWords(queue), { tone: 'busy', over: 1, total: 3, title: 'Job b', line: 'Applying action 2 of 3…', short: 'Applying 2 of 3' });
  gates[1].resolve({});
  await tick();
  gates[2].resolve({});
  await ended;
  assert.equal(queue.running, false);
  assert.equal(queueWords(queue).short, '3 completed');
  assert.equal(queueWords(queue).tone, 'done');
});

test('a second batch waits for the first and is counted with it', async () => {
  const { queue, calls, gates } = harness();
  const first = [row('a')];
  const second = [row('b')];
  const ended = queue.add(first, current(first));
  await tick();
  queue.add(second, current(second));
  await tick();
  assert.deepEqual(calls, ['a']);
  assert.equal(queueWords(queue).short, 'Applying 1 of 2');
  gates[0].resolve({});
  await tick();
  assert.deepEqual(calls, ['a', 'b']);
  assert.equal(queueWords(queue).short, 'Applying 2 of 2');
  gates[1].resolve({});
  await ended;
  assert.equal(queueWords(queue).short, '2 completed');
});

test('a row is held until its batch has settled, not only until its own action ended', async () => {
  const { queue, gates } = harness();
  const rows = [row('a'), row('b')];
  const ended = queue.add(rows, current(rows));
  await tick();
  gates[0].resolve({});
  await tick();
  assert.deepEqual(queue.held(), ['a', 'b']);
  gates[1].resolve({});
  await ended;
  assert.equal(queue.holds('a'), false);
});

test('a row skipped at the confirmation is listed, not counted and never held', async () => {
  const { queue, gates } = harness();
  const rows = [row('a'), row('b', { skip: 'Already in progress or queued.' })];
  const ended = queue.add(rows, current(rows));
  await tick();
  assert.equal(queue.holds('b'), false);
  assert.equal(queueWords(queue).short, 'Applying 1 of 1');
  gates[0].resolve({});
  await ended;
  assert.equal(queueWords(queue).short, '1 completed · 1 skipped');
  assert.equal(queueWords(queue).tone, 'done');
});

test('nothing is sent when the queue cannot be read again', async () => {
  for (const refresh of [async () => false, async () => { throw new Error('down'); }]) {
    const { queue, calls, settled } = harness({ refresh });
    const rows = [row('a')];
    await queue.add(rows, current(rows));
    assert.deepEqual(calls, []);
    assert.deepEqual(settled, [['skip']]);
    assert.match(queue.entries[0].message, /Nothing was sent/);
    assert.equal(queueWords(queue).tone, 'trouble');
  }
});

test('an ended session leaves the rest marked not started', async () => {
  const { queue, calls, gates } = harness();
  const rows = [row('a'), row('b')];
  const ended = queue.add(rows, current(rows));
  await tick();
  gates[0].reject(Object.assign(new Error('session'), { sessionEnded: true }));
  await ended;
  assert.deepEqual(calls, ['a']);
  assert.deepEqual(queue.entries.map(entry => [entry.outcome, entry.message]), [['error', 'Error: session'], ['skip', 'Not started.']]);
  assert.equal(queueWords(queue).short, '0 completed · 1 failed · 1 skipped');
});

test('results stay until they are cleared, and a running queue cannot be cleared', async () => {
  const { queue, gates } = harness();
  const rows = [row('a')];
  const ended = queue.add(rows, current(rows));
  await tick();
  queue.clear();
  assert.equal(queue.entries.length, 1);
  gates[0].resolve({});
  await ended;
  assert.equal(queue.entries.length, 1);
  queue.clear();
  assert.equal(queue.entries.length, 0);
});
