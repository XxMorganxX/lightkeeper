// Finished work that is put on its branch as it is now, as the page says it.
import test from 'node:test';
import assert from 'node:assert/strict';
import { actionsFor } from '../web/lib/job_states.js';
import { lastTrouble, standingWords } from '../web/lib/accepting.js';
import { api } from '../web/lib/api.js';
import { inTheWay, mergeSaid, mergesByItself, stopWord } from '../web/lib/merge_stops.js';

const open = (more) => ({ id: 'jb_0123456789ab', status: 'pr_open', kind: 'code', machine: 'buildbox', head_sha: 'a'.repeat(40),
  pr_url: 'https://github.com/octo/demo/pull/7', merge_look: null, merges_when_green: null, ...more });
const stop = (kind, more) => ({ kind, text: 'main has changed.', ...more });

test('a stop that is got past by itself leaves the merge button where it is', () => {
  const job = open({ merge_look: { stops: [stop('base_moved', { by_itself: true })] } });
  assert.deepEqual(inTheWay(job), []);
  assert.equal(stopWord(job), '');
  assert.equal(inTheWay(open({ merge_look: { stops: [stop('base_moved')] } })).length, 1);
});

test('a merge that waits its turn happens by itself and can be called off', () => {
  const job = open({ lands_in_turn: { since: 1 } });
  assert.equal(mergesByItself(job), true);
  assert.ok(actionsFor(job).includes('call_off'));
  assert.match(mergeSaid(job), /its turn/);
});

test('a press that started an update is not called merged', () => {
  const job = open({ status: 'changes_requested', round: 1, refresh: { cause: ['base_moved'], asked: true } });
  assert.match(mergeSaid(job), /merges by itself if it stays the same/);
  assert.match(standingWords(job), /you read it once more/);
  assert.equal(mergeSaid(open({ status: 'merged' })), 'Merged.');
});

test('an update that failed is not taken for changes you asked for', () => {
  const events = [{ seq: 1, kind: 'job.refresh_started', attempt: 1, round: 1, detail: {} },
    { seq: 2, kind: 'run.failed', attempt: 1, round: 1, detail: { note: 'no room' } }];
  assert.match(lastTrouble(open({}), events).text, /could not be put on top of it: no room/);
});

test('what the merge call answers with is what the words are made from', async (t) => {
  const job = open({ status: 'changes_requested', round: 1, refresh: { cause: ['base_moved'], asked: true } });
  t.mock.method(globalThis, 'fetch', async () => new Response(JSON.stringify({ job }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
  assert.match(mergeSaid(await api.act(job.id, 'merge', {})), /merges by itself/);
});
