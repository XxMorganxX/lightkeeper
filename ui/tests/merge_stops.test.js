import { test } from 'node:test';
import assert from 'node:assert/strict';

import { mergeNeedsLook } from '../web/lib/accepting.js';
import { jobPhrase } from '../web/lib/job_words.js';
import { inTheWay, stopsOf, stopWord } from '../web/lib/merge_stops.js';
import { blockers, nextStep, todayLists } from '../web/lib/today.js';
import { decision } from '../web/lib/today_selection.js';

const stop = (kind, text) => ({ kind, text });
const job = (stops, more = {}) => ({
  id: 'jb_000000000001', title: 'Tidy the reader', repo: 'octo/demo', status: 'pr_open', head_sha: 'a'.repeat(40), attempt: 1, round: 0,
  pr_url: 'https://github.com/octo/demo/pull/7', merge_look: { looked_at: 100, stops }, ...more,
});
const lists = (jobs) => todayLists({ tasks: [], jobs });

test('a pull request with a stop needs attention, says why, and is not ready to merge', () => {
  const stopped = job([stop('conflicts', 'It conflicts with main.')]);
  assert.equal(stopWord(stopped), 'Has a conflict');
  assert.deepEqual(blockers(stopped), ['It conflicts with main.']);
  assert.equal(nextStep(stopped), 'Has a conflict');
  assert.equal(jobPhrase(stopped), 'Pull request #7: Has a conflict');
  const [review, merge, attention] = lists([stopped]).options.merges.map(([, , rows]) => rows);
  assert.deepEqual([review, merge, attention], [[], [], [stopped]]);
});

test('a batch leaves it out with the same words', () => {
  const stopped = job([stop('changes_requested', 'ann asked for changes.')]);
  assert.equal(mergeNeedsLook(stopped), 'ann asked for changes.');
  assert.equal(decision(stopped).skip, 'ann asked for changes.');
});

test('checks that are only running leave it where it was', () => {
  const waiting = job([stop('checks_pending', 'Required checks are still running: tests.')]);
  assert.deepEqual([inTheWay(waiting), blockers(waiting), mergeNeedsLook(waiting)], [[], [], null]);
  assert.equal(nextStep(waiting), 'Ready to merge');
});

test('no look, another state or a session at work mean no stops', () => {
  const stops = [stop('draft', 'It is still a draft.')];
  for (const one of [job(stops, { merge_look: null }), job(stops, { status: 'in_review' }), job(stops, { fix_job: 'jb_2' })]) {
    assert.deepEqual(stopsOf(one), []);
  }
});

test('a stop a newer service names is still said', () => {
  assert.equal(stopWord(job([stop('something_new', 'Text.')])), 'Cannot merge yet');
});
