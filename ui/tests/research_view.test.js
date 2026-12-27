import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pageTask } from './service_tasks.js';
import { researchPools, researchRows, blockOrigin, isResearch, checkTopic, unfinishedTasks, proposalRows, declinedReason, shortResearchTitle } from '../web/lib/research_view.js';

const TT = 'task-tracker';

const task = (ref, extra = {}) => pageTask({ ref, title: `Title of ${ref}`, repo: 'acme/web', ...extra });
const offered = (tasks, jobs) => researchPools(tasks, jobs).map((pool) => [pool.repo, pool.tasks.length]);

test('a repo is offered when at least one of its tasks could be started by a press', () => {
  const tasks = [
    task('ITEM-1'),
    task('ITEM-2'),
    task('ITEM-3', { repo: 'acme/api', work: 'other', why_not: 'It is not coding work.' }),
    task('ITEM-4', { repo: 'acme/ops' }),
  ];
  const jobs = [{ id: 'jb_000000000001', status: 'queued', task_ref: `${TT}:ITEM-4` }];
  assert.deepEqual(offered(tasks, jobs), [['acme/web', 2]]);
});

test('a task a block job carries is not plannable again', () => {
  const tasks = [task('ITEM-1')];
  const jobs = [{ id: 'jb_000000000001', status: 'queued', ticket_refs: [`${TT}:ITEM-1`] }];
  assert.deepEqual(offered(tasks, jobs), []);
  assert.deepEqual(offered(tasks, [{ ...jobs[0], status: 'failed' }]), [['acme/web', 1]]);
});

test('research jobs are listed newest first with their state in words', () => {
  const jobs = [
    { id: 'jb_000000000001', kind: 'research', status: 'running', title: 'A', repo: 'acme/web', created_at: 10 },
    { id: 'jb_000000000002', kind: 'research', status: 'reported', title: 'B', repo: 'acme/web', created_at: 30 },
    { id: 'jb_000000000003', kind: 'research', status: 'planned', title: 'C', repo: 'acme/web', created_at: 20 },
    { id: 'jb_000000000004', kind: 'code', status: 'queued', title: 'Block 2', parent_job: 'jb_000000000003', block: 2, created_at: 21 },
    { id: 'jb_000000000005', kind: 'code', status: 'merged', title: 'Block 1', parent_job: 'jb_000000000003', block: 1, created_at: 21 },
    { id: 'jb_000000000006', kind: 'research', status: 'rejected', title: 'D', repo: 'acme/web', created_at: 5 },
    { id: 'jb_000000000007', kind: 'research', status: 'failed', title: 'E', repo: 'acme/web', created_at: 4 },
    { id: 'jb_000000000008', status: 'held', title: 'Plain', created_at: 50 },
  ];
  const rows = researchRows(jobs);
  assert.deepEqual(rows.map((r) => [r.id, r.words, r.tone]), [
    ['jb_000000000002', 'Waiting on you', 'wait'],
    ['jb_000000000003', 'Planned', 'good'],
    ['jb_000000000001', 'Running', 'live'],
    ['jb_000000000006', 'Dismissed', null],
    ['jb_000000000007', 'Failed', 'bad'],
  ]);
  assert.deepEqual(rows[1].blocks.map((b) => [b.id, b.block]), [['jb_000000000005', 1], ['jb_000000000004', 2]]);
});

test('isResearch tells the kinds apart, treating a missing kind as code', () => {
  assert.equal(isResearch({ kind: 'research' }), true);
  assert.equal(isResearch({ kind: 'code' }), false);
  assert.equal(isResearch({}), false);
});

test('a block job says which plan and block it came from and the tasks it closes', () => {
  const parent = { id: 'jb_000000000001', kind: 'research', title: 'Research: login', status: 'planned' };
  const child = { id: 'jb_000000000002', kind: 'code', parent_job: parent.id, block: 2, ticket_refs: [`${TT}:ITEM-1`, `${TT}:ITEM-7`] };
  const origin = blockOrigin(child, [parent, child], [task('ITEM-1')]);
  assert.equal(origin.parentId, parent.id);
  assert.equal(origin.parentTitle, 'Research: login');
  assert.equal(origin.block, 2);
  assert.deepEqual(origin.tickets.map((t) => [t.handle, t.title]), [['ITEM-1', 'Title of ITEM-1'], ['ITEM-7', null]]);
  assert.equal(blockOrigin({ id: 'jb_000000000003' }, [], []), null);
});

test('a block whose plan is no longer listed still names the plan by id', () => {
  const origin = blockOrigin({ id: 'jb_000000000002', parent_job: 'jb_000000000009', block: 1, ticket_refs: [] }, [], []);
  assert.equal(origin.parentTitle, null);
  assert.equal(origin.parentId, 'jb_000000000009');
});

test('a topic must be one line of at most 200 characters', () => {
  assert.equal(checkTopic('Login and sessions'), null);
  assert.match(checkTopic('  '), /topic/i);
  assert.match(checkTopic('a\nb'), /one line/);
  assert.match(checkTopic('x'.repeat(201)), /200/);
});

test('work that landed lists the tasks nobody has called done yet, and nothing before it landed', () => {
  const given = { why_not: 'A job already has it (jb_000000000002).' };
  const tasks = [task('ITEM-1', given), task('ITEM-2', { state: 'finished', why_not: 'It is done.' }), task('ITEM-3'), task('ITEM-9', given)];
  const block = { id: 'jb_000000000002', status: 'merged', ticket_refs: [1, 2, 3].map((n) => `${TT}:ITEM-${n}`) };
  // The third changed since: it can be started again, so it is not this work that finishes it.
  assert.deepEqual(unfinishedTasks(block, tasks).map((t) => t.own_ref), ['ITEM-1']);
  assert.deepEqual(unfinishedTasks({ ...block, ticket_refs: null, task_ref: `${TT}:ITEM-9`, status: 'delivered' }, tasks).map((t) => t.own_ref), ['ITEM-9']);
  for (const status of ['in_review', 'pr_open', 'delivering', 'rejected']) assert.deepEqual(unfinishedTasks({ ...block, status }, tasks), [], status);
});

test('a_declined_run_is_listed_as_kept_separate_and_never_waits_first', () => {
  const jobs = [
    { id: 'jb_000000000001', kind: 'research', status: 'declined', title: 'A', repo: 'acme/web', created_at: 30 },
    { id: 'jb_000000000002', kind: 'research', status: 'reported', title: 'B', repo: 'acme/web', created_at: 10 },
  ];
  const rows = researchRows(jobs);
  assert.deepEqual(rows.map((row) => row.id), ['jb_000000000002', 'jb_000000000001']);
  assert.equal(rows[1].words, 'Kept separate');
  assert.equal(rows[1].tone, null);
});

test('a_declined_reason_comes_from_the_trace_first_then_the_report', () => {
  const events = [{ kind: 'run.declined', job_id: 'jb_000000000001', detail: { reason: 'Trace says.' } }];
  assert.equal(declinedReason('jb_000000000001', events, { reason: 'Report says.' }), 'Trace says.');
  assert.equal(declinedReason('jb_000000000001', [], { reason: 'Report says.' }), 'Report says.');
  assert.equal(declinedReason('jb_000000000001', null, null), '');
});

test('proposals_are_listed_newest_first_with_what_happened_in_words', () => {
  const tasks = [task('ITEM-1'), task('ITEM-2')];
  const events = [
    { seq: 1, ts: 100, kind: 'research.proposed', job_id: null, detail: { watch_id: 1, repo: 'acme/web', ticket_refs: [`${TT}:ITEM-1`, `${TT}:ITEM-2`], key: 'k1', reason: 'Both fix login.', outcome: 'added', job_id: 'jb_000000000001' } },
    { seq: 2, ts: 200, kind: 'research.proposed', job_id: null, detail: { watch_id: 1, repo: 'acme/web', ticket_refs: [`${TT}:ITEM-1`, `${TT}:ITEM-9`], key: 'k2', reason: 'Same file.', outcome: 'skipped', skip_reason: 'cap_reached' } },
    { seq: 3, ts: 300, kind: 'job.enqueued', job_id: 'x', detail: {} },
  ];
  const rows = proposalRows(events, tasks, { limit: 10 });
  assert.equal(rows.length, 2);
  assert.equal(rows[0].key, 'k2');
  assert.equal(rows[0].outcome, 'skipped');
  assert.match(rows[0].words, /daily limit/);
  assert.equal(rows[0].tickets[1].title, null);
  assert.equal(rows[1].words, 'Research started');
  assert.equal(rows[1].jobId, 'jb_000000000001');
  assert.equal(rows[1].tickets[0].title, 'Title of ITEM-1');
  assert.equal(proposalRows(events, tasks, { limit: 1 }).length, 1);
});

test('a_watch_topic_is_optional_but_still_one_short_line', () => {
  assert.equal(checkTopic('', { optional: true }), null);
  assert.equal(checkTopic('a\nb', { optional: true }), 'Keep the topic to one line.');
});

// A research row on the Research page drops the "Research <repo>: " its repo chip already says.
test('shortResearchTitle_drops_the_prefix_the_repo_chip_already_says', () => {
  assert.equal(shortResearchTitle('Research acme/admin: the admin page and its sync', 'acme/admin'), 'the admin page and its sync');
  assert.equal(shortResearchTitle('Research acme/admin', 'acme/admin'), 'Research acme/admin');
  assert.equal(shortResearchTitle('Research acme/stock: alerts', 'acme/admin'), 'Research acme/stock: alerts');
  assert.equal(shortResearchTitle('Opening hours', 'acme/admin'), 'Opening hours');
});
