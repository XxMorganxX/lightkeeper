import test from 'node:test';
import assert from 'node:assert/strict';
import { checkWords, sentWords, shownDone } from '../web/lib/finished_work.js';

const check = { current: true, decision: 'already_done', reason: 'The option is there.', checked_at: 1000, checked_sha: 'abcdef0123' };

test('a check counts only for the order as it is now', () => {
  assert.equal(checkWords({ ...check, current: false }, 2000), null);
  assert.equal(checkWords(null, 2000), null);
  assert.match(checkWords(check, 2000).text, /at abcdef0: it looks already done\. The option is there\./);
});

test('the same order sent before for nothing is said so', () => {
  const words = sentWords({ at: 1000, status: 'failed', said: 'No test ran', unchanged: true }, 2000);
  assert.equal(words.tone, 'bad');
  assert.match(words.text, /the run failed\. No test ran\. Nothing in the task has changed since\./);
});

test('closing as already done needs the current check, or the hold of its own job', () => {
  assert.equal(shownDone({ check }), true);
  assert.equal(shownDone({ check: { ...check, current: false } }), false);
  assert.equal(shownDone({ check }, { status: 'held', preflight: { decision: 'sound' } }), false);
  assert.equal(shownDone({}, { status: 'held', preflight: { decision: 'already_done' } }), true);
});
