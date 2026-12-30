import assert from 'node:assert/strict';
import test from 'node:test';
import { leftOpen, tickedAtFirst, relatedTask } from '../web/lib/accepting.js';

const job = (fields = {}) => ({
  graph_version: 3, status: 'merged', pr_state: 'merged',
  packet: { eligible_refs_after_merge: ['tracker:T-1', 'tracker:T-2'], authorized_refs: [],
    related: [{ ref: 'tracker:T-2', title: 'Other fault', evidence: 'same line' }] },
  ...fields,
});

test('a_task_the_job_was_not_made_for_is_never_ticked_for_the_owner', () => {
  assert.deepEqual(tickedAtFirst(job(), 'merge'), ['tracker:T-1']);
  assert.equal(relatedTask(job(), 'tracker:T-2').evidence, 'same line');
  assert.equal(relatedTask(job(), 'tracker:T-1'), null);
});

test('it_stays_ticked_once_the_owner_ticked_it', () => {
  assert.deepEqual(tickedAtFirst(job({ finishes: ['tracker:T-2'] }), 'merge'), ['tracker:T-2']);
});

test('it_is_not_listed_as_still_open_after_landing', () => {
  assert.deepEqual(leftOpen(job()), ['tracker:T-1']);
});
