import test from 'node:test';
import assert from 'node:assert/strict';
import { nextStep, todayLists, todayRows } from '../web/lib/today.js';
import { keyOf } from '../web/lib/dashboard.js';
import { decision } from '../web/lib/today_selection.js';
import { pageTask } from './service_tasks.js';

const task = pageTask({ ref: 'ITEM-1', title: 'Export logs' });
const second = pageTask({ ref: 'ITEM-2', title: 'Fix timeout' });
const stuck = pageTask({ ref: 'ITEM-3', title: 'Call the supplier', why_not: 'It is not coding work.' });
const run = { id: 'jb_1', status: 'queued', title: 'Run import', repo: 'octo/demo' };
const head = 'a'.repeat(40);
const build = (tasks, jobs, more = {}) => todayLists({ tasks, jobs, ...more });
const rows = (model, filter = '', query = '', view = 'needs') => todayRows(model, view, filter, query, () => null).rows;

test('run requests are one list: tasks to approve, held jobs, proposals and ideas, each counted once', () => {
  const proposal = { n: 4, ref: 'S-4', title: 'Add a check', repo: 'octo/demo', machines: ['desk'] };
  const lake = { kind: 'lake', work: 'code', id: 2, title: 'Dark mode', repo: 'octo/demo', ref: 'B-1.2', actionLabel: 'Approve and run' };
  const model = build([task, second, stuck], [run, { ...run, id: 'jb_2', status: 'held' }], { proposals: [proposal], lake: [lake] });
  assert.equal(model.totals.needs, 5);
  assert.equal(model.totals.work, 1);
  assert.equal(model.totals.blocked, 1);
  assert.deepEqual(rows(model, 'run').map(nextStep), ['Release run']);
  assert.equal(rows(model, 'approve').length, 4);
  assert.deepEqual(rows(model, 'approve').filter((item) => item.proposal).map(keyOf), ['proposal:4']);
  assert.deepEqual(rows(model, '', 'timeout').map(keyOf), [keyOf(second)]);
  assert.equal(nextStep(stuck), 'Can’t start');
});

test('results are not on Today: they are on Review & merge, to be read before anything else', () => {
  const read = { ...run, id: 'jb_2', status: 'in_review', head_sha: head };
  const open = { ...run, id: 'jb_3', status: 'pr_open', head_sha: head, pr_url: 'https://github.com/octo/demo/pull/7' };
  const heldMerge = { ...run, id: 'jb_4', status: 'pr_open', head_sha: head, note: 'A check failed.' };
  const going = { ...run, id: 'jb_5', status: 'delivering' };
  const model = build([], [read, open, heldMerge, going]);
  assert.equal(model.totals.needs, 0);
  assert.equal(model.mergeDecisions, 3);
  assert.deepEqual(rows(model, 'review', '', 'merges').map((job) => job.id), ['jb_2']);
  assert.deepEqual(rows(model, 'merge', '', 'merges').map((job) => job.id), ['jb_3']);
  assert.deepEqual(rows(model, 'attention', '', 'merges').map((job) => job.id), ['jb_4']);
  assert.equal(rows(model, '', '', 'merges').length, 4);
  assert.deepEqual(rows(model, '', '#7', 'merges').map((job) => job.id), ['jb_3']);
  assert.equal(nextStep(read), 'Read and choose');
  // Nothing in a list accepts.
  assert.equal(decision(read).action, undefined);
});

test('a failed run that gave its task back is shown on the task once, until a newer run', () => {
  const failed = { ...run, status: 'failed', task_ref: task.ref };
  const model = build([task], [failed]);
  assert.deepEqual(rows(model), [task]);
  assert.deepEqual(rows(model, 'attention'), [task]);
  assert.equal(model.prior.get(task.ref), failed);
  assert.deepEqual(rows(build([task], [{ ...run, id: 'jb_2', task_ref: task.ref }, failed])), []);
});

test('a type of work groups the rows and filters them; agent approvals come from the trace', () => {
  const approval = { seq: 3, ts: 10, kind: 'task_sources.approved', actor_role: 'triager', job_id: 'jb_1', detail: { task_ref: task.ref } };
  const model = build([task], [{ ...run, task_ref: task.ref }], { taskApprovals: [approval] });
  assert.equal(model.totals.agent, 1);
  assert.deepEqual(rows(model, 'agent', '', 'work').map((job) => job.id), ['jb_1']);
  const category = model.options.needs && todayRows(model, 'work', '', '', () => null).choices.find((one) => one.category);
  assert.ok(category.value.startsWith('category:'));
});
