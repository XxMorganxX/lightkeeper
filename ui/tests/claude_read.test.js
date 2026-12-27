// Claude's read: every task that waits on the owner's approval is in exactly one group,
// with how its work would start. A view over what the trace and the jobs already hold.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { claudeRead, READ_GROUPS } from '../web/lib/claude_read.js';
import { ownRef } from '../web/lib/task_links.js';
import { pageTask } from './service_tasks.js';

const ref = (n) => `task-tracker:ITEM-${n}`;
const task = (n, extra = {}) => pageTask({ ref: `ITEM-${n}`, title: `Task ${n}`, repo: 'acme/web', ...extra });
let seq = 0;
const decided = (n, decision, extra = {}) => ({ seq: ++seq, kind: 'triage.decided', job_id: null, detail: { decision, reason: `Reason ${n}.`, task_ref: ref(n), outside_effects: false, note: null, ...extra } });
const research = (id, status, refs, extra = {}) => ({ id, kind: 'research', status, title: `Research ${id}`, repo: 'acme/web', ticket_refs: refs.map(ref), ...extra });

function keysOf(read) {
  return Object.fromEntries(read.groups.map((group) => [group.key, group.items.map((item) => ownRef(item.ref))]));
}

test('groups_come_in_the_contract_order_each_with_how_its_work_would_start', () => {
  assert.deepEqual(READ_GROUPS.map((group) => group.key), ['plan', 'researching', 'alone', 'separate', 'ask', 'unread']);
  for (const group of READ_GROUPS) {
    assert.ok(group.label, group.key);
    assert.ok(group.start, group.key);
    // One word for the row on Today; a task nothing has read says nothing.
    assert.equal(typeof group.word, 'string', group.key);
    if (group.key !== 'unread') assert.ok(group.word && group.word.split(' ').length <= 2, group.key);
  }
  assert.equal(READ_GROUPS.find((group) => group.key === 'unread').word, '');
});

test('every_waiting_task_lands_in_exactly_one_group_by_precedence', () => {
  const tasks = [1, 2, 3, 4, 5, 6, 7].map((n) => task(n));
  const jobs = [
    research('jb_000000000001', 'reported', [1, 7]),
    research('jb_000000000002', 'running', [2]),
    research('jb_000000000003', 'declined', [4, 3]),
  ];
  const reports = new Map([['jb_000000000001', { verdict: 'consolidate', blocks: [{ title: 'B one', tickets: [ref(1)] }, { title: 'B two', tickets: [ref(7)] }] }]]);
  // Task 7 is also judged by triage and declined elsewhere: the plan wins.
  const decisions = [decided(3, 'would_run'), decided(5, 'ask'), decided(7, 'would_run'), decided(2, 'would_run')];
  const events = [{ seq: 99, kind: 'run.declined', job_id: 'jb_000000000003', detail: { reason: 'They touch different parts.' } }];
  const read = claudeRead({ tasks, jobs, reports, decisions, events });
  assert.deepEqual(keysOf(read), {
    plan: ['ITEM-1', 'ITEM-7'],
    researching: ['ITEM-2'],
    alone: ['ITEM-3'],
    separate: ['ITEM-4'],
    ask: ['ITEM-5'],
    unread: ['ITEM-6'],
  });
  assert.equal(read.total, 7);
  const all = read.groups.flatMap((group) => group.items.map((item) => item.ref));
  assert.equal(new Set(all).size, all.length);
});

test('a_task_in_a_plan_names_the_plan_and_its_block', () => {
  const jobs = [research('jb_000000000001', 'reported', [1, 2])];
  const reports = new Map([['jb_000000000001', { verdict: 'consolidate', blocks: [{ title: 'First', tickets: [ref(2)] }, { title: 'Second', tickets: [ref(1)] }] }]]);
  const read = claudeRead({ tasks: [task(1)], jobs, reports, decisions: [], events: [] });
  const item = read.groups.find((group) => group.key === 'plan').items[0];
  assert.equal(item.title, 'Task 1');
  assert.match(item.note, /Block 2/);
  assert.match(item.note, /Research jb_000000000001/);
  assert.equal(item.jobId, 'jb_000000000001');
});

test('a_plan_whose_report_is_not_read_yet_still_holds_its_tasks', () => {
  const jobs = [research('jb_000000000001', 'reported', [1])];
  const read = claudeRead({ tasks: [task(1)], jobs, reports: new Map(), decisions: [], events: [] });
  assert.deepEqual(keysOf(read).plan, ['ITEM-1']);
});

test('a_left_out_task_of_a_waiting_plan_is_not_in_the_plan', () => {
  const jobs = [research('jb_000000000001', 'reported', [1, 2])];
  const reports = new Map([['jb_000000000001', { verdict: 'consolidate', blocks: [{ title: 'Only', tickets: [ref(1)] }], left_out: [{ ticket: ref(2), why: 'x' }] }]]);
  const read = claudeRead({ tasks: [task(1), task(2)], jobs, reports, decisions: [], events: [] });
  assert.deepEqual(keysOf(read).plan, ['ITEM-1']);
  assert.deepEqual(keysOf(read).unread, ['ITEM-2']);
});

test('kept_separate_carries_the_reason_from_the_trace_or_the_report', () => {
  const jobs = [research('jb_000000000003', 'declined', [1]), research('jb_000000000004', 'declined', [2])];
  const events = [{ seq: 1, kind: 'run.declined', job_id: 'jb_000000000003', detail: { reason: 'From the trace.' } }];
  const reports = new Map([['jb_000000000004', { verdict: 'decline', reason: 'From the report.', blocks: [] }]]);
  const read = claudeRead({ tasks: [task(1), task(2)], jobs, reports, decisions: [], events });
  const notes = read.groups.find((group) => group.key === 'separate').items.map((item) => item.note);
  assert.deepEqual(notes, ['From the trace.', 'From the report.']);
});

test('triage_ask_lands_in_ask_you_and_the_newest_decision_wins', () => {
  const decisions = [decided(1, 'would_run'), decided(1, 'ask', { outside_effects: true })];
  const read = claudeRead({ tasks: [task(1)], jobs: [], reports: new Map(), decisions, events: [] });
  assert.deepEqual(keysOf(read).ask, ['ITEM-1']);
  assert.equal(read.groups.find((group) => group.key === 'ask').items[0].note, 'Reason 1.');
});

test('tasks_that_do_not_wait_or_that_a_coding_job_holds_are_not_counted', () => {
  const tasks = [task(1, { state: 'declined' }), task(2, { working: true, job: { id: 'jb_000000000008', status: 'running', kind: 'code' } }), task(3, { state: 'closed' }), task(4)];
  const jobs = [{ id: 'jb_000000000009', status: 'queued', task_ref: ref(4) }];
  const read = claudeRead({ tasks, jobs, reports: new Map(), decisions: [], events: [] });
  assert.equal(read.total, 0);
});

test('an_abandoned_research_job_puts_its_tasks_back_to_their_own_read', () => {
  const jobs = [research('jb_000000000001', 'rejected', [1]), research('jb_000000000002', 'failed', [2])];
  const read = claudeRead({ tasks: [task(1), task(2)], jobs, reports: new Map(), decisions: [], events: [] });
  assert.deepEqual(keysOf(read).unread, ['ITEM-1', 'ITEM-2']);
});

test('nothing_in_reports_breaks_it', () => {
  const read = claudeRead({ tasks: [task(1)], jobs: [research('jb_000000000001', 'reported', [1])], reports: { jb_000000000001: { blocks: 'junk' } }, decisions: null, events: null });
  assert.deepEqual(keysOf(read).plan, ['ITEM-1']);
});

test('a_task_lightkeeper_could_not_run_says_why_so_one_press_is_not_promised', () => {
  const tasks = [task(1, { why_not: 'No machine of yours has acme/web yet.' }), task(2)];
  const read = claudeRead({ tasks, jobs: [], reports: new Map(), decisions: [decided(1, 'would_run'), decided(2, 'would_run')], events: [] });
  const items = read.groups.find((group) => group.key === 'alone').items;
  assert.equal(items[0].cannotRun, 'No machine of yours has acme/web yet.');
  assert.equal(items[1].cannotRun, null);
});

test('a_left_out_task_of_a_waiting_plan_that_triage_judged_follows_triage', () => {
  const jobs = [research('jb_000000000001', 'reported', [1, 2])];
  const reports = new Map([['jb_000000000001', { verdict: 'consolidate', blocks: [{ title: 'Only', tickets: [ref(1)] }], left_out: [{ ticket: ref(2), why: 'Different area.' }] }]]);
  const read = claudeRead({ tasks: [task(1), task(2)], jobs, reports, decisions: [decided(2, 'ask')], events: [] });
  assert.deepEqual(keysOf(read).ask, ['ITEM-2']);
  assert.deepEqual(keysOf(read).plan, ['ITEM-1']);
});

test('when_several_declined_sets_hold_a_task_the_newest_decline_gives_the_reason', () => {
  // Jobs listed with the newer decline first and second, so list order cannot decide it.
  for (const order of [['jb_000000000005', 'jb_000000000006'], ['jb_000000000006', 'jb_000000000005']]) {
    const jobs = order.map((id) => research(id, 'declined', [1]));
    const events = [
      { seq: 10, kind: 'run.declined', job_id: 'jb_000000000005', detail: { reason: 'Older.' } },
      { seq: 20, kind: 'run.declined', job_id: 'jb_000000000006', detail: { reason: 'Newer.' } },
    ];
    const read = claudeRead({ tasks: [task(1)], jobs, reports: new Map(), decisions: [], events });
    const item = read.groups.find((group) => group.key === 'separate').items[0];
    assert.equal(item.note, 'Newer.');
    assert.equal(item.jobId, 'jb_000000000006');
  }
});
