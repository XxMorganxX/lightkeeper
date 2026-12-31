import { test } from 'node:test';
import assert from 'node:assert/strict';

import { lastTrouble, mergeNeedsLook, standingWords } from '../web/lib/accepting.js';
import { actionsFor, placeFor, waitsFor } from '../web/lib/job_states.js';
import { jobPhrase } from '../web/lib/job_words.js';
import { mergesByItself } from '../web/lib/merge_stops.js';
import { todayLists } from '../web/lib/today.js';

const job = (more = {}) => ({
  id: 'jb_000000000001', title: 'Tidy the reader', repo: 'octo/demo', status: 'pr_open', head_sha: 'a'.repeat(40), attempt: 1, round: 0,
  pr_url: 'https://github.com/octo/demo/pull/7', merge_look: null, merges_when_green: { since: 100 }, ...more,
});
const waits = { seq: 5, kind: 'job.merge_failed', detail: { problem: 'checks_running', waits: true, reason: '1 check is still running: tests.' } };

test('a merge that waits for its checks waits on nobody, and says what it waits for', () => {
  assert.equal(waitsFor(job()), null);
  assert.equal(placeFor(job()), 'work');
  assert.equal(jobPhrase(job()), 'Pull request #7 merges once its checks pass');
  assert.match(standingWords(job()), /merges by itself once GitHub’s checks pass/);
  assert.equal(lastTrouble(job(), [waits]), null);
  assert.match(mergeNeedsLook(job()), /by itself/);
});

test('it is on Review & merge as on its way, and counts as no decision', () => {
  const model = todayLists({ tasks: [], jobs: [job()] });
  assert.deepEqual(model.lists.merges[0].items.map((one) => one.id), [job().id]);
  assert.equal(model.mergeDecisions, 0);
});

test('its page can merge it now or call it off, and one that does not wait has nothing to call off', () => {
  assert.deepEqual(actionsFor(job()), ['merge', 'call_off', 'send_back', 'reject']);
  assert.deepEqual(actionsFor(job({ merges_when_green: null })), ['merge', 'send_back', 'reject']);
});

test('one that something else stops needs attention all the same', () => {
  const stopped = job({ merge_look: { looked_at: 1, stops: [{ kind: 'review_required', text: 'It needs a review.' }] } });
  assert.equal(mergesByItself(stopped), false);
  assert.equal(waitsFor(stopped), 'merge');
  assert.equal(todayLists({ tasks: [], jobs: [stopped] }).mergeDecisions, 1);
});
