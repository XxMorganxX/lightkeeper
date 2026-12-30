import test from 'node:test';
import assert from 'node:assert/strict';
import { selectionRange, selectionLabel, decision, declineDecision, checkDecision, applyDecision, holdOneAnother, runBatch } from '../web/lib/today_selection.js';
import { pageTask } from './service_tasks.js';

const task = pageTask({ ref: 'ITEM-1', title: 'Fix test' });
const job = { id: 'jb_a', title: 'Fix test', status: 'held' };
const result = { ...job, status: 'in_review', head_sha: '123abcdef' };
const pr = { ...job, status: 'pr_open', head_sha: '123abcdef' };
const plan = { ...job, status: 'reported' };
const context = { sha256: 'digest', plan: { blockCount: 2, ticketCount: 3 } };

test('bulk actions distinguish approval, release and mixed selections', () => {
  const label = (...items) => selectionLabel(items.map(item => decision(item, context)));
  assert.equal(label(task), 'Approve and run');
  assert.equal(label(job), 'Release selected');
  assert.equal(label(plan), 'Approve plans');
  assert.equal(label(pr), 'Merge selected');
  assert.equal(label(task, job), 'Review actions');
  assert.equal(label(task, job, pr), 'Review actions');
  assert.equal(label(), 'View selection');
});

test('ranges follow visible order in both directions and never infer a hidden anchor', () => {
  const keys = ['a', 'c', 'd', 'e'];
  assert.deepEqual(selectionRange(keys, 'a', 'd'), ['a', 'c', 'd']);
  assert.deepEqual(selectionRange(keys, 'e', 'c'), ['c', 'd', 'e']);
  assert.deepEqual(selectionRange(keys, 'b', 'e'), ['e']);
  assert.deepEqual(selectionRange(keys, null, 'c'), ['c']);
  assert.deepEqual(selectionRange(keys, 'a', 'missing'), []);
});

test('unavailable work, missing heads and unread or declined plans cannot be submitted', async () => {
  for (const item of [pageTask({ ref: 'ITEM-2', why_not: 'It is not coding work.' }), { ...job, status: 'running' },
    { ...job, status: 'queued' }, { ...pr, head_sha: null }, plan]) {
    const row = decision(item);
    assert.ok(row.skip);
    await assert.rejects(applyDecision(row, {}), /unavailable/i);
  }
  assert.ok(decision(plan, { ...context, plan: { blockCount: 1, declined: true } }).skip);
});

const readable = { ...result, repo: 'octo/demo', base_branch: 'main', can_deliver: ['branch', 'merge'], change: { files: 2, added: 5, removed: 1, sensitive: 0 } };
const packet = { job_id: job.id, head_sha: result.head_sha, attempt: 1, round: 0, packet_digest: 'd1', accept_blockers: [], merge_blockers: [], eligible_refs_after_merge: ['tracker:ITEM-1'] };
const checked = { ...readable, attempt: 1, round: 0, graph_version: 1, packet };

test('a result is accepted from a list as a merge of the commit and the packet it showed', async () => {
  const calls = [];
  const api = { act: async (...args) => { calls.push(args); } };
  const row = decision({ ...readable, task_ref: 'tracker:ITEM-1' });
  assert.equal(row.skip, undefined);
  assert.match(row.detail, /2 files, \+5 −1 · No second agent checked it · Finishes tracker:ITEM-1/);
  assert.match(await applyDecision(row, api), /^Accepted/);
  await applyDecision(decision(checked), api);
  assert.deepEqual(calls, [
    [job.id, 'accept', { how: 'merge', head_sha: result.head_sha, refs: ['tracker:ITEM-1'] }],
    [job.id, 'accept', { how: 'merge', head_sha: result.head_sha, refs: ['tracker:ITEM-1'], packet_digest: 'd1' }],
  ]);
  assert.ok(checkDecision(row, decision({ ...readable, head_sha: 'newer' })).skip);
  assert.equal(selectionLabel([row]), 'Accept and merge');
  assert.equal(selectionLabel([row, decision(pr)]), 'Accept and merge');
});

test('a result with something a list cannot show has to be opened', () => {
  const change = readable.change;
  for (const [item, why] of [
    [{ ...readable, change: { ...change, sensitive: 1 } }, /can run by itself/],
    [{ ...readable, change: { ...change, truncated: true } }, /too long/],
    [{ ...readable, change: null }, /not known/],
    [{ ...readable, can_deliver: ['branch'] }, /cannot be merged/],
    [{ ...readable, changed_tasks: { 'tracker:ITEM-1': 'v2' } }, /task changed/],
    [{ ...readable, openActions: 1 }, /part for you/],
    [{ ...checked, packet: null }, /could not be read/],
    [{ ...checked, packet: { ...packet, merge_blockers: ['Set the key first.'] } }, /Set the key/],
    [{ ...checked, packet: { ...packet, open_first: 'Checks of its CI were not made here. Open it.' } }, /not made here/],
  ]) {
    const row = decision(item);
    assert.match(row.skip, why);
    assert.equal(row.action, undefined);
  }
});

test('checked work never follows another merge into its branch, and nothing overtakes it there', async () => {
  const run = async (items) => {
    const rows = items.map((item, at) => decision({ ...item, id: 'jb_' + at, ...(item.packet ? { packet: { ...packet, job_id: 'jb_' + at } } : {}) }));
    const sent = [];
    await runBatch(rows, { current: (key) => rows.find((row) => row.key === key), api: { act: async (id) => sent.push(id) }, reportFailure() {}, progress() {} });
    return [sent, holdOneAnother(rows)];
  };
  assert.deepEqual(await run([readable, readable]), [['jb_0', 'jb_1'], false]);
  assert.deepEqual(await run([checked, checked]), [['jb_0'], true]);
  assert.deepEqual(await run([readable, checked]), [['jb_0'], true]);
  assert.deepEqual(await run([checked, readable]), [['jb_0'], true]);
  assert.deepEqual(await run([checked, { ...checked, repo: 'octo/other' }]), [['jb_0', 'jb_1'], false]);
});

test('changed or missing items never inherit a selection, even when the key is reused', () => {
  const check = (item, changed, extra = {}) => checkDecision(decision(item, context),
    changed && decision(changed, { ...context, ...extra }));
  assert.ok(check(task, null).skip);
  assert.ok(check(task, { ...task, revision: 'f'.repeat(64) }).skip);
  assert.ok(check(task, { ...task, can_start: false, why_not: 'It is paused.' }).skip);
  assert.ok(!check(task, { ...task }).skip);
  assert.ok(check(plan, plan, { sha256: 'other' }).skip);
  assert.equal(decision(plan, context).label, 'Approve plan and 3 tasks · Queue 2 runs');
  const original = decision(job);
  assert.ok(checkDecision(original, { ...original, skip: 'In flight' }).skip);
  assert.ok(check(job, { ...job, attempt: 2 }).skip);
  assert.ok(check(pr, result).skip);
  assert.ok(check(pr, { ...pr, head_sha: 'new' }).skip);
  assert.ok(!check(pr, pr).skip);
});

test('one action per row, pinning texts, heads and reports', async () => {
  const calls = [];
  const api = {
    approveTask: ({ source, own_ref, revision }) => { calls.push(['approveTask', source, own_ref, revision]); return { job: { status: 'held' } }; },
    approvePlan: (...args) => { calls.push(['approvePlan', ...args]); return { jobs: [1, 2] }; },
    act: (...args) => { calls.push(args); return {}; },
  };
  const apply = item => applyDecision(decision(item, context), api);
  assert.match(await apply(task), /held/i);
  await apply(job);
  await apply(plan);
  assert.equal(await apply(pr), 'Merged.');
  assert.deepEqual(calls, [
    ['approveTask', 'task-tracker', 'ITEM-1', task.revision],
    [job.id, 'release', {}], ['approvePlan', plan.id, 'digest'],
    [pr.id, 'merge', { head_sha: pr.head_sha }],
  ]);
});

test('batch skips stale rows, isolates failures and removes only successful selections', async () => {
  const rows = [job, { ...job, id: 'jb_b' }, { ...job, id: 'jb_c' }, { ...job, id: 'jb_d' }]
    .map(item => decision(item, context));
  const chosen = new Map(rows.map(row => [row.key, row]));
  const calls = [];
  const outcomes = [];
  const counts = await runBatch(rows, {
    current: key => key === 'job:jb_b' ? null : chosen.get(key),
    api: { act(id) { calls.push(id); if (id === 'jb_c') throw new Error('busy'); } },
    reportFailure() {},
    progress(row, outcome) {
      if (outcome === 'done') chosen.delete(row.key);
      if (outcome !== 'pending') outcomes.push(outcome);
    },
  });
  assert.deepEqual(calls, ['jb_a', 'jb_c', 'jb_d']);
  assert.deepEqual(outcomes, ['done', 'skip', 'error', 'done']);
  assert.deepEqual([...chosen.keys()], ['job:jb_b', 'job:jb_c']);
  assert.deepEqual(counts, { done: 2, failed: 1, skipped: 1 });
});

test('an ended session stops the remaining writes', async () => {
  const rows = [job, { ...job, id: 'jb_b' }].map(item => decision(item, context));
  let calls = 0;
  const counts = await runBatch(rows, {
    current: key => rows.find(row => row.key === key),
    api: { act() { calls++; throw Object.assign(new Error('session'), { sessionEnded: true }); } },
    reportFailure() {}, progress() {},
  });
  assert.equal(calls, 1);
  assert.deepEqual(counts, { done: 0, failed: 1, skipped: 1 });
});

test('declining never starts a task, takes one that cannot start too, and skips jobs, history and changed texts', async () => {
  const blocked = pageTask({ ref: 'ITEM-2', why_not: 'It is not coding work.' });
  const other = pageTask({ ref: 'ITEM-1', title: 'Theirs' }, 'github', 'GitHub issues');
  const selected = [task, blocked, other, job, plan, pr].map(item => decision(item, context));
  selected.push({ key: 'approval:1', ref: 'ITEM-5', skip: 'Read only' });
  const rows = selected.map(declineDecision);
  const current = new Map(rows.map(row => [row.key, row]));
  current.set(rows[0].key, declineDecision(decision({ ...task, revision: 'f'.repeat(64) }, context)));
  const calls = [];
  const results = await runBatch(rows, {
    current: key => current.get(key),
    api: { declineTask({ source, own_ref, revision }) { calls.push([source, own_ref, revision]); if (own_ref === 'ITEM-2') throw new Error('busy'); } },
    progress() {}, reportFailure() {},
  });
  assert.deepEqual(calls, [['task-tracker', 'ITEM-2', blocked.revision], ['github', 'ITEM-1', other.revision]]);
  assert.deepEqual(results, { done: 1, failed: 1, skipped: 5 });
  assert.equal(selected[0].action, 'task');
  assert.equal(selected[1].skip, 'It is not coding work.');
});

test('a pre-flight hold needs an individual review and cannot inherit a batch release', () => {
  const held = decision({ ...job, preflight: { held: true } }, context);
  assert.match(held.skip, /holds it/);
  assert.ok(checkDecision(decision(job, context), held).skip);
});

test('one batch merges one change of a plan: the others wait for a new combined check', async () => {
  const merge = (id, planId) => ({ key: 'job:' + id, id, planId, action: 'merge', head: 'h', body: {} });
  const rows = [merge('a', 'p'), merge('b', 'p'), merge('c')];
  const sent = [];
  const skipped = [];
  const result = await runBatch(rows, { current: (key) => rows.find((row) => row.key === key), api: { act: async (id) => sent.push(id) },
    reportFailure() {}, progress: (row, outcome) => outcome === 'skip' && skipped.push(row.id) });
  assert.deepEqual([sent, skipped, result.done], [['a', 'c'], ['b'], 2]);
});
