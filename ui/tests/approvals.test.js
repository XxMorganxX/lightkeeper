import test from 'node:test';
import assert from 'node:assert/strict';
import { categoryOf, approvalViews } from '../web/lib/approvals.js';
import { count, keyOf, filtered } from '../web/lib/dashboard.js';
import { pageTask } from './service_tasks.js';

const task = pageTask({ ref: 'ITEM-1', title: 'Build an email preference panel', repo: 'a/b', kind: 'build', changed_at: 25 }, 'buildbox');
const job = { id: 'jb_1', task_ref: 'buildbox:ITEM-1', title: task.title, repo: task.repo, status: 'running' };
const event = (seq, detail = {}, extra = {}) => ({ seq, kind: 'triage.decided', actor_role: 'triager',
  job_id: job.id, detail: { task_ref: job.task_ref, decision: 'run', ...detail }, ...extra });
const approval = (seq, extra = {}) => ({ seq, kind: 'task_sources.approved', actor_role: 'triager', job_id: job.id, detail: { task_ref: job.task_ref }, ...extra });
const views = (decisions, extra = {}) => approvalViews({ plans: [], waiting: [], jobs: [job], tasks: [task], decisions, approvals: [], ...extra });

test('work groups distinguish intent from incidental references to communication or tests', () => {
  const group = (title, fields) => categoryOf({ ...task, title, ...fields }).label;
  assert.equal(group(task.title), 'Coding');
  assert.equal(group('Align the button with its label'), 'Coding');
  assert.equal(group('Call the supplier about the order', { kind: 'errand', repo: null }), 'Communication');
  assert.equal(group('Build a profile page with tests'), 'Coding');
  assert.equal(group('Standardize CI across all software projects'), 'Consolidation');
  assert.equal(group('Unify error handling between apps'), 'Consolidation');
  assert.equal(group('Fix the flaky checkout test'), 'Software testing');
  assert.equal(group('Verify the release', { kind: 'verify' }), 'Software testing');
  assert.equal(group('Follow up with a vendor', { kind: 'outreach', work: 'other' }), 'Communication');
  assert.equal(group('Send the launch email', { kind: null, work: 'other' }), 'Communication');
  assert.equal(group('Choose a test vendor', { kind: 'decide' }), 'Decisions');
  assert.equal(group('Verify registration', { kind: 'verify', repo: null, work: 'other' }), 'Other');
  assert.equal(group('Two changes', { kind: 'research', status: 'reported' }), 'Consolidation');
});

test('unexplained questions and workstreams appear under Unsure among what cannot start', () => {
  const manual = pageTask({ ref: 'ITEM-84', repo: 'octo/demo', kind: 'decide', actor: 'owner_decides',
    title: 'Rule on Q5 to Q9 of the design notes and review the W9 pull request', why_not: 'You decide.' });
  const { blocked, yours } = views([], { waiting: [manual, { ...manual, ref: 'ITEM-85', title: 'Choose the default library version' }] });
  assert.equal(count(yours), 0);
  assert.equal(count(blocked), 2);
  assert.deepEqual(filtered(blocked, 'unsure', () => null).flatMap(group => group.items), [manual]);
  const category = categoryOf(manual);
  assert.equal(category.label, 'Unsure');
  assert.match(category.reason, /Q5.*Q9.*W9/);
});

test('shorthand as the subject differs from quarters, ticket numbers and incidental labels', () => {
  const label = title => categoryOf({ kind: 'decide', title }).label;
  for (const title of ['Resolve Q11–Q20', 'Rule on Q7', 'Answer Q1 through Q4', 'Review the W1 draft PR', 'Review W2 and W3']) {
    assert.equal(label(title), 'Unsure', title);
  }
  for (const title of ['Review Q1 to Q4 budgets', 'Review PR #52 for ITEM-84', 'Choose the retry limit (Q7)',
    'Review the sign-in change (W1)', 'Q7: Should the app retry failed requests?',
    'Review W1 (add retries for network failures)', 'Decide whether to support S3']) {
    assert.equal(label(title), 'Decisions', title);
  }
});

test('a shorthand of any capital letter is unclear when the title asks you to act on it, and not otherwise', () => {
  const label = title => categoryOf({ kind: 'decide', title }).label;
  for (const title of ['Rule on B7 to B9', 'Resolve A12', 'Review the K3 pull request', 'Answer D2 and D5']) {
    assert.equal(label(title), 'Unsure', title);
  }
  for (const title of ['S3 uploads fail for large files', 'M1 builds are slow', 'H1 to H6 headings need more space',
    'Choose the paper size (A4)', 'Decide whether to support e2 machines']) {
    assert.equal(label(title), 'Decisions', title);
  }
});

test('actionability stays independent of category and plans count once', () => {
  const coding = task;
  const manual = pageTask({ ref: 'ITEM-2', title: task.title, kind: 'outreach', work: 'other', why_not: 'Manual task' });
  const plan = { ...job, kind: 'research', status: 'reported' };
  const result = views([], { plans: [plan], waiting: [coding, manual] });
  assert.equal(count(result.yours), 2);
  assert.equal(count(result.blocked), 1);
  assert.equal(result.blocked[0].label, 'Communication');
  assert.equal(count(filtered(result.blocked, 'communication', () => null)), 1);
});

test('only an approval in the trace that triage made is its own, once for each task, newest first', () => {
  const mine = approval(3, { actor_role: 'approver', job_id: 'jb_3' });
  const { agent } = views([], { approvals: [approval(1, { job_id: 'jb_0' }), approval(2), mine] });
  const rows = agent.flatMap(section => section.items);
  assert.deepEqual(rows.map(keyOf), ['approval:2']);
  assert.equal(rows[0].job, job);
  assert.equal(rows[0].own_ref, 'ITEM-1');
});

test('an approval whose job and task are gone is still named', () => {
  const [row] = views([], { approvals: [approval(4, { job_id: 'jb_9', detail: { task_ref: 'other:ITEM-1' } })] }).agent.flatMap(section => section.items);
  assert.equal(row.title, 'other:ITEM-1');
  assert.equal(row.job, undefined);
});

test('new groups share one level, merge spelling variants and keep Other last', () => {
  const waiting = ['Data analysis', 'data-analysis', 'Scheduling', 'coding', 'Other'].map((work_category, i) =>
    pageTask({ ref: 'ITEM-' + i, repo: 'a/b', kind: 'build', work_category, work: 'other', title: 'Review material', why_not: 'Not coding.' }));
  const { blocked } = views([], { waiting });
  assert.deepEqual(blocked.map(s => [s.category, s.items.length]), [
    ['Coding', 1], ['Data analysis', 2], ['Scheduling', 1], ['Other', 1],
  ]);
  assert.equal(count(filtered(blocked, 'data analysis', () => null)), 2);
  assert.equal(count(blocked), waiting.length);
  assert.deepEqual(views([], { waiting: waiting.slice(0, 2) }).blocked.map(s => s.label), ['Data analysis']);
});

test('triage groups follow a task through pending and agent approval views without granting approval', () => {
  const waiting = [task];
  const suggestion = event(1, { decision: 'ask', work_category: 'Accessibility' }, { job_id: null, ts: 30 });
  const result = views([suggestion], { waiting });
  assert.equal(result.yours[0].label, 'Accessibility');
  assert.equal(categoryOf(result.yours[0].items[0]).label, 'Accessibility');
  assert.equal(count(result.agent), 0);
  assert.equal(views([{ ...suggestion, ts: 20 }], { waiting }).yours[0].label, 'Coding');
  assert.equal(views([event(2, { work_category: 'Accessibility' })], { approvals: [approval(3)] }).agent[0].label, 'Accessibility');
});

test('broad categories win over subgroups, project labels and misleading status text', () => {
  for (const work_category of ['Coding / Python', 'Needs approval', 'Approved', 'acme/repo', 'ITEM-42', 'Lightkeeper', 'a'.repeat(50)]) {
    assert.equal(categoryOf({ ...task, repo: 'org/lightkeeper', work_category }).label, 'Coding', work_category);
  }
  assert.equal(categoryOf({ ...task, work_category: 'Integration testing' }).label, 'Software testing');
  assert.equal(categoryOf({ ...task, work_category: 'Docs' }).label, 'Documentation');
  assert.equal(categoryOf({ ...task, title: 'Update the README' }).label, 'Documentation');
  assert.equal(categoryOf({ ...task, kind: 'outreach', work_category: 'Email' }).label, 'Communication');
  assert.equal(categoryOf({ ...task, kind: 'research', status: 'reported', work_category: 'Design' }).label, 'Consolidation');
});
