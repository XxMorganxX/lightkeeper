import assert from 'node:assert/strict';
import test from 'node:test';
import { assessment, taskDecisions } from '../web/lib/task_decisions.js';
import { pageTask } from './service_tasks.js';

const ref = 'dev:SC-5';
const task = pageTask({ ref: 'SC-5', changed_at: 10 }, 'dev', 'Dev');
const job = { id: 'j', task_ref: ref, created_at: 20 };
const event = (detail = {}, fields = {}) => ({
  seq: 1, ts: 15, kind: 'triage.decided', actor_role: 'triager', actor: 'buildbox-triage',
  detail: { task_ref: ref, decision: 'ask', confidence: 0.97, ...detail }, ...fields,
});
const approval = (actor_role) => ({ seq: 3, ts: 19, kind: 'task_sources.approved', actor_role, job_id: 'j', detail: { task_ref: ref } });
const lookup = (triageDecisions = [], taskApprovals = [], tasks = [task]) => taskDecisions({ tasks, triageDecisions, taskApprovals });

test('confidence describes the recommendation, including a confident request for review', () => {
  const ask = assessment(event());
  assert.equal(ask.verdict, 'Ask for review');
  assert.equal(ask.score, '97%');
  const held = assessment(event({ recommendation: 'run', note: 'Daily limit' }));
  assert.match(held.verdict, /Run suggested, held/);
  assert.equal(held.score, '97%');
  assert.equal(assessment(event({ confidence: 0 })).score, '0%');
  for (const confidence of [null, NaN, 5, -1, '0.9']) assert.equal(assessment(event({ confidence })).score, null);
  assert.equal(assessment(event({ confidence: 0, recommendation: 'unavailable' })).score, null);
  assert.equal(assessment(event({ confidence: 0, reason: 'The classifier failed 3 times' })).score, null);
});

test('the approval in the trace says who let the work start, for its own job only', () => {
  const find = lookup([], [approval('approver')]);
  assert.equal(find(job).name, 'you');
  assert.equal(find(job).status, 'Approved by you');
  assert.equal(find({ ...job, id: 'other' }).name, null);
  assert.equal(find({ ...job, id: 'other' }).status, 'Approver unknown');
  assert.equal(lookup([], [approval('triager')])(job).name, 'triage');
  assert.equal(find({ id: 'manual' }).status, 'No linked task');
});

test('a task that waits is pending, whoever approved an earlier job of it', () => {
  const found = lookup([], [approval('approver')])(task);
  assert.deepEqual([found.name, found.status, found.task], [null, 'Pending approval', task]);
});

test('a row of the history shows what triage made of the job it started', () => {
  const started = approval('triager');
  const own = event({ decision: 'run' }, { job_id: 'j', seq: 2 });
  const find = lookup([event({ confidence: 0.55 }), own], [started]);
  assert.equal(find({ approval: started, task_ref: ref }).name, 'triage');
  assert.equal(find({ approval: started, task_ref: ref }).triage.score, '97%');
  assert.equal(find(job).triage.event, own);
});

test('what triage said counts only for the text it read', () => {
  assert.equal(lookup([event()])(task).triage.score, '97%');
  assert.equal(lookup([event()], [], [{ ...task, changed_at: 16 }])(task).triage, null);
  // It is carried to the job made from the task, and to no job made before it was said.
  assert.equal(lookup([event()])(job).triage.score, '97%');
  assert.equal(lookup([event()])({ ...job, created_at: 12 }).triage, null);
  assert.equal(lookup([event({ task_ref: 'other:SC-5' })])(task).triage, null);
});
