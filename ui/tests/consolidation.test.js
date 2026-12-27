import { test } from 'node:test';
import assert from 'node:assert/strict';
import { flowModel } from '../web/lib/consolidation.js';
import { planView } from '../web/lib/plan_view.js';
import { pageTask } from './service_tasks.js';

const tasks = [1,2,3,4].map(n => pageTask({ ref: 'ITEM-' + n, title: 'Fix ' + n }, 'dev', 'Dev'));
// What each task said when the plan was made: the second says something else now.
const job = { id: 'parent', status: 'reported', source_keys: Object.fromEntries(tasks.map((t, i) => [t.ref, i === 1 ? '0'.repeat(64) : t.revision])) };
const report = {
  blocks: [{ title: 'Fix sync', tickets: ['dev:ITEM-2', 'dev:ITEM-1'] }, { title: 'Show state', tickets: ['dev:ITEM-3'] }],
  left_out: [{ ticket: 'dev:ITEM-4', why: 'Different component' }],
};
const view = planView(report, { tasks });

test('only cited tasks enter the map, in report order, with the exact run, and one that changed since says so', () => {
  const map = flowModel(view, job, [], tasks);
  assert.deepEqual(map.inputs.map(t => [t.ticket.handle, t.number, t.changed]), [
    ['ITEM-2', 1, true], ['ITEM-1', 1, false], ['ITEM-3', 2, false],
  ]);
  assert.equal(map.runs.length, 2);
  assert.equal(map.approved, false);
});

test('a task the page does not know is named by its handle, and one that is over counts as changed', () => {
  const map = flowModel(planView(report), job, [], []);
  assert.equal(map.inputs[0].ticket.title, null);
  assert.equal(map.inputs[0].ticket.handle, 'ITEM-2');
  assert.equal(map.inputs[0].changed, false);
  assert.equal(flowModel(view, job, [], [{ ...tasks[0], state: 'withdrawn' }]).inputs[1].changed, true);
});

test('approved map tracks jobs by both parent and block even when returned out of order', () => {
  const jobs = [{ id: 'wrong', parent_job: 'other', block: 1 }, { id: 'second', parent_job: 'parent', block: 2 }];
  const map = flowModel(view, { ...job, status: 'planned' }, jobs, tasks);
  assert.equal(map.runs[0].child, undefined);
  assert.equal(map.runs[1].child.id, 'second');
  assert.equal(map.approved, true);
  assert.equal(map.inputs[0].changed, false);
});

test('large maps retain every ticket and its run within eight input groups', () => {
  let id = 0;
  const blocks = [12, 11, 8, 7, 5, 4, 2, 1].map(size => ({
    tickets: Array.from({ length: size }, () => 'dev:ITEM-' + ++id),
  }));
  const map = flowModel(planView({ blocks }), job, []);
  assert.equal(map.inputs.length, 8);
  const all = map.inputs.flatMap(t => t.members || [t]);
  assert.equal(new Set(all.map(t => t.key)).size, 50);
  assert.deepEqual(all, map.tasks);
  assert.deepEqual(map.runs.map(r => all.filter(t => t.number === r.number).length), [12,11,8,7,5,4,2,1]);
});

test('a declined set creates no runs and never treats the excluded tasks as inputs', () => {
  const map = flowModel(planView({ verdict: 'decline', left_out: report.left_out }), job, []);
  assert.deepEqual(map.inputs, []);
  assert.deepEqual(map.runs, []);
});
