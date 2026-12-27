import test from 'node:test';
import assert from 'node:assert/strict';
import { count, queues, displayTitle, filtered, matches, planEffect } from '../web/lib/dashboard.js';
import { groupJobs } from '../web/lib/plan_press.js';
import { waitingTasks } from '../web/lib/waiting_tasks.js';
import { planView } from '../web/lib/plan_view.js';
import { pageTask } from './service_tasks.js';

const job = { id: 'plan', repo: 'org/admin', title: 'Research org/admin: show stock levels', kind: 'research', status: 'reported', ticket_refs: ['dev:ITEM-1', 'dev:ITEM-2'] };
const tasks = [1, 2, 3, 4].map(n => pageTask({ ref: 'ITEM-' + n, title: 'Fix ' + n, why_not: n === 4 ? 'Blocked' : null }, 'dev', 'Dev'));
const board = queues(groupJobs([job]), waitingTasks(tasks, [job]));
const report = { blocks: [{ title: 'Surface the stale state', tickets: job.ticket_refs }], left_out: [{ ticket: 'dev:ITEM-3' }] };
const view = planView(report, { tasks });

test('a plan counts once, tasks it holds do not recur, and blocked work stays separate', () => {
  assert.equal(count(board.approve), 2);
  assert.deepEqual(board.approve.map(group => group.items), [[job], [tasks[2]], [tasks[3]]]);
  assert.equal(board.approve[2].folded, true);
  assert.equal(displayTitle(job), 'Show stock levels');
  assert.equal(displayTitle(tasks[0]), 'Fix 1');
});
test('filtering finds covered tickets and block outcomes even with an older title', () => {
  for (const q of ['item-1', 'stale', 'org/admin', 'FIX 2']) {
    const result = filtered(board.approve, q, () => view);
    assert.equal(count(result), 1);
    assert.equal(result[0].items[0], job);
  }
  assert.equal(matches(job, 'not present'), false);
  assert.equal(count(filtered(board.approve, 'stale', () => null)), 0);
});
test('a press on a plan says how many tasks it approves, without the excluded ones, and how many runs it queues', () => {
  assert.equal(planEffect(view), 'Approves its 2 tasks and queues one run. You read the result before anything leaves the machine.');
  assert.match(planEffect({ ...view, blockCount: 3 }, true), /queues 3 runs in order\. You read each result/);
});
test('jobs to release, results to read, pull requests to merge, work and accepted work keep their own lists', () => {
  const jobs = ['held', 'in_review', 'pr_open', 'claimed', 'queued', 'merged', 'delivering', 'delivered'].map((status, i) => ({ id: String(i), status, head_sha: 'abc' }));
  const hold = { id: 'hold', status: 'held', preflight: { held: true } };
  const result = queues(groupJobs([...jobs, hold]), []);
  assert.deepEqual(result.review.map(s => s.items), [[jobs[1]], [jobs[2]]]);
  assert.deepEqual(result.begin, [
    { label: 'Jobs awaiting release', items: [jobs[0]] },
    { label: 'Holds to review', items: [hold] },
  ]);
  assert.equal(count(result.begin), 2);
  assert.deepEqual(result.work.map(s => s.items), [[jobs[3]], [jobs[6]], [jobs[4]]]);
});
