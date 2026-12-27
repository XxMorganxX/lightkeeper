// What the page makes of triage's decisions (SPEC, Triage): the latest one per task or
// job, a tag for Today's rows, and the verdict line beside a task waiting on approval.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { latestDecisionFor, triageTag, verdictOf } from '../web/lib/triage_decisions.js';

let seq = 0;
function decided(decision, { jobId = null, taskRef = null, reason = 'Because.', at = 1000, outsideEffects = false } = {}) {
  seq += 1;
  return { seq, kind: 'triage.decided', job_id: jobId, received_at: at, actor: 'buildbox-triage', detail: { decision, reason, task_ref: taskRef, size: 'small', confidence: 0.9, outside_effects: outsideEffects, note: null } };
}
const job = (id, status, fields = {}) => ({ id, status, title: `Job ${id}`, task_ref: null, ...fields });

test('the_latest_decision_for_a_job_or_its_task_wins', () => {
  const first = decided('ask', { taskRef: 'task-tracker:ITEM-1' });
  const second = decided('would_run', { taskRef: 'task-tracker:ITEM-1' });
  const onJob = decided('ask', { jobId: 'jb_000000000001' });
  const all = [first, second, onJob];
  assert.equal(latestDecisionFor(all, { taskRef: 'task-tracker:ITEM-1' }), second);
  assert.equal(latestDecisionFor(all, { jobId: 'jb_000000000001' }), onJob);
  // A job made from the task carries the task's decision until the job has its own.
  assert.equal(latestDecisionFor(all, { jobId: 'jb_000000000009', taskRef: 'task-tracker:ITEM-1' }), second);
  assert.equal(latestDecisionFor(all, { jobId: 'jb_000000000009' }), null);
});

test('a_tag_says_what_triage_decided_and_carries_its_reason', () => {
  assert.deepEqual(triageTag(decided('would_run', { reason: 'A small fix.' })), { text: 'Triage would run', kind: 'triage-high', title: 'A small fix.' });
  assert.equal(triageTag(decided('run')).text, 'Triage ran it');
  assert.equal(triageTag(decided('capped')).text, 'Triage: at its limit');
  assert.equal(triageTag(decided('ask', { outsideEffects: true })).text, 'Triage: ask you');
  assert.equal(triageTag(decided('ask')).text, 'Triage: safe to try');
  assert.equal(triageTag(null), null);
});

test('faith_is_high_when_triage_would_run_medium_when_an_ask_stays_in_the_repo_low_when_it_reaches_outside', () => {
  for (const decision of ['run', 'would_run', 'capped']) assert.equal(triageTag(decided(decision)).kind, 'triage-high', decision);
  assert.equal(triageTag(decided('ask', { outsideEffects: false })).kind, 'triage-medium');
  assert.equal(triageTag(decided('ask', { outsideEffects: true })).kind, 'triage-low');
  // A failed classification is recorded with the most cautious values, so it is low.
  const failed = decided('ask');
  delete failed.detail.outside_effects;
  assert.equal(triageTag(failed).kind, 'triage-low');
});

test('the_verdict_line_shows_the_reason_and_puts_a_note_that_held_it_back_on_hover', () => {
  const shadow = decided('would_run', { reason: 'Fine.' });
  shadow.detail.note = 'shadow mode: nothing was done';
  assert.deepEqual(verdictOf(shadow), { tag: { text: 'Triage would run', kind: 'triage-high' }, faith: 'high', reason: 'Fine.', hover: '' });
  const narrowed = decided('ask', { reason: 'Looks fine.' });
  narrowed.detail.note = 'Held for you: the classifier sized it large.';
  assert.equal(verdictOf(narrowed).hover, 'Held for you: the classifier sized it large.');
  assert.equal(verdictOf(null), null);
});
