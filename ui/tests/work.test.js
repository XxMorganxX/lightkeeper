import test from 'node:test';
import assert from 'node:assert/strict';
import { NO_PROJECT, openMatches, openWork } from '../web/lib/work.js';

const now = 1798000000;
const task = (ref, title, links = []) => ({ title, ref: 'dev:' + ref, state: 'open', actor: 'agent', stage: 'approved', project: 'demo', repo: 'octo/demo', links });
const job = (id, status, extra = {}) => ({ id, title: id, status, updated_at: now, repo: 'octo/demo', ...extra });
const input = {
  tasks: [task('ITEM-1', 'First'), task('ITEM-2', 'Second', ['APP-18']), task('ITEM-3', 'Third', ['APP-18']), task('ITEM-4', 'Solo')],
  jobs: [
    job('running', 'running', { task_ref: 'dev:ITEM-1' }),
    job('proposal', 'reported', { kind: 'research', ticket_refs: ['dev:ITEM-2', 'dev:ITEM-3'] }),
    job('done', 'merged'), job('old', 'failed', { updated_at: now - 14 * 86400 }), job('check', 'checked'),
  ],
};
const rows = options => openWork({ ...input, ...options }).rows;

test('open work has each task once and folds the matching live job and plan into their rows', () => {
  const open = rows();
  assert.equal(open.length, 3);
  assert.deepEqual(open.flatMap(row => row.members.map(t => t.ref)).sort(), input.tasks.map(t => t.ref));
  assert.equal(open.find(row => row.group).job.id, 'proposal');
  assert.equal(open.find(row => row.task?.ref === 'dev:ITEM-1').job.id, 'running');
  assert.deepEqual(open.filter(row => openMatches(row, 'third')).map(row => row.job.id), ['proposal']);
  assert.deepEqual(open.filter(row => openMatches(row, 'item-4')).map(row => row.title), ['Solo']);
});

test('repo-only jobs inherit a unique project but never guess between projects', () => {
  const jobs = [job('independent', 'queued')];
  const project = (tasks, registry) => rows({ tasks, jobs, registry }).find(row => row.job).project;
  assert.equal(project(input.tasks), 'demo');
  const shared = [...input.tasks, { ...task('ITEM-9', 'Another'), project: 'Other' }];
  assert.equal(project(shared), 'octo/demo');
  assert.equal(project(shared, [{ repo: 'Octo/Demo', name: 'Lightkeeper' }]), 'Lightkeeper');
});

test('a task with no project stands with the rest of its repo', () => {
  const tasks = [input.tasks[0], { ...task('ITEM-9', 'Loose'), project: null }, { ...task('ITEM-8', 'Nowhere'), project: null, repo: null }];
  assert.deepEqual(rows({ tasks, jobs: [] }).map(row => [row.title, row.project]).sort(), [['First', 'demo'], ['Loose', 'demo'], ['Nowhere', NO_PROJECT]]);
});

test('a previous failed attempt never hides the source task', () => {
  const jobs = [job('attempt', 'failed', { task_ref: 'dev:ITEM-1' })];
  assert.deepEqual(rows({ jobs, tasks: [input.tasks[0]] }).map(row => row.title), ['First']);
});

test('open work links an available task to Today and a claimed group member to its job', () => {
  const work = rows({ tasks: input.tasks.map(one => ({ ...one, ready: true })) });
  assert.equal(work.find(row => row.task?.ref === 'dev:ITEM-4').task.href, '#task=dev%3AITEM-4');
  assert.equal(work.find(row => row.group).members[0].href, '#job=proposal');
});
