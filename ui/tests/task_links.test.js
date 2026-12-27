import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canStart, inHand, jobHolding, originOf, ownRef, taskForJob, taskLinkOf } from '../web/lib/task_links.js';
import { countWord, plural } from '../web/lib/today_words.js';
import { pageTask } from './service_tasks.js';

const TT = 'task-tracker';
const REF = 'task-tracker:ITEM-55';
const NAMES = { [TT]: 'Task Tracker' };
const job = (fields) => ({ id: 'jb_000000000001', status: 'held', task_ref: null, source: 'ui-sender', ...fields });

test('a_task_ref_names_the_source_and_the_task_whatever_the_source_calls_it', () => {
  assert.deepEqual(taskLinkOf(job({ task_ref: REF })), { sourceId: TT, ref: 'ITEM-55' });
  assert.deepEqual(taskLinkOf(job({ task_ref: 'github:octo.demo-12' })), { sourceId: 'github', ref: 'octo.demo-12' });
  assert.equal(ownRef('folder:fix_the-login.md'), 'fix_the-login.md');
  assert.equal(ownRef('whatever a person typed'), 'whatever a person typed');
});

test('free_text_task_refs_are_not_links', () => {
  for (const value of ['TICKET-41', 'ITEM-55', 'task-tracker:', 'Task Tracker:ITEM-55', 'a:b:c', 'github:octo/demo#12', '', null, 42]) {
    assert.equal(taskLinkOf(job({ task_ref: value })), null, String(value));
  }
});

test('a_job_has_its_task_in_hand_until_it_is_given_up_or_over', () => {
  for (const status of ['held', 'queued', 'claimed', 'running', 'in_review', 'changes_requested', 'delivering', 'pr_open', 'merging']) {
    assert.ok(jobHolding([job({ status, task_ref: REF })], REF), status);
  }
  for (const status of ['failed', 'rejected', 'cancelled', 'merged', 'delivered', 'archived']) {
    assert.equal(jobHolding([job({ status, task_ref: REF })], REF), null, status);
  }
});

test('the_newest_job_that_holds_the_task_is_the_one_found', () => {
  const jobs = [job({ id: 'jb_00000000000c', status: 'cancelled', task_ref: REF }), job({ id: 'jb_00000000000b', status: 'queued', task_ref: REF }),
    job({ id: 'jb_00000000000a', status: 'running', task_ref: REF })];
  assert.equal(jobHolding(jobs, REF).id, 'jb_00000000000b');
  assert.equal(jobHolding(jobs, 'task-tracker:ITEM-5'), null);
  assert.equal(jobHolding(jobs, 'another-source:ITEM-55'), null);
});

test('a_press_starts_what_the_service_says_can_start_unless_a_newer_list_shows_a_job_on_it', () => {
  const task = pageTask({ ref: 'ITEM-55' });
  assert.equal(canStart(task, []), true);
  assert.equal(canStart(task, [job({ status: 'queued', task_ref: REF })]), false);
  assert.equal(canStart(pageTask({ ref: 'ITEM-55', why_not: 'It is blocked.' }), []), false);
  // Work that landed, for a task whose text has changed since: the service offers it once more.
  assert.equal(canStart(task, [job({ status: 'merged', task_ref: REF })]), true);
  assert.equal(inHand(task, []), false);
  assert.equal(inHand({ ...task, working: true }, []), true);
});

test('a_job_finds_its_task_only_in_its_own_source', () => {
  const tasks = [pageTask({ ref: 'ITEM-55', title: 'Theirs' }, 'other', 'Other'), pageTask({ ref: 'ITEM-55', title: 'Ours' })];
  assert.equal(taskForJob(job({ task_ref: REF }), tasks).title, 'Ours');
  assert.equal(taskForJob(job({ task_ref: 'other:ITEM-55' }), tasks).title, 'Theirs');
  assert.equal(taskForJob(job({ task_ref: 'task-tracker:ITEM-99' }), tasks), null);
  assert.equal(taskForJob(job({}), tasks), null);
});

test('origin_is_the_source_for_a_linked_job_and_by_hand_otherwise', () => {
  assert.deepEqual(originOf(job({ task_ref: REF }), NAMES), { sourceId: TT, ref: 'ITEM-55', label: 'Task Tracker' });
  assert.equal(originOf(job({ task_ref: 'scouts:SC-3' }), NAMES).label, 'Scout, SC-3');
  assert.equal(originOf(job({ task_ref: 'TICKET-41', source: 'desk-cli' }), NAMES).label, 'Added by hand');
  assert.equal(originOf(job({ task_ref: 'unknown-source:ITEM-1' }), NAMES).label, 'Added by hand');
});

test('counts_are_written_as_words_up_to_twelve', () => {
  assert.equal(countWord(1), 'one');
  assert.equal(countWord(12), 'twelve');
  assert.equal(countWord(13), '13');
  assert.equal(plural(1, 'note', 'notes'), '1 note');
  assert.equal(plural(3, 'note', 'notes'), '3 notes');
});

// A block's job and a live research plan carry tasks in `ticket_refs`.
test('a_block_job_holds_every_task_it_cites_until_abandoned', () => {
  const block = job({ id: 'jb_0000000000b1', status: 'queued', ticket_refs: [REF, 'task-tracker:ITEM-70'], parent_job: 'jb_0000000000r1', block: 1 });
  assert.equal(jobHolding([block], 'task-tracker:ITEM-70'), block);
  assert.equal(jobHolding([block], 'task-tracker:ITEM-38'), null);
  assert.equal(jobHolding([block], 'other-source:ITEM-70'), null);
  assert.equal(jobHolding([{ ...block, status: 'failed' }], 'task-tracker:ITEM-70'), null);
});

test('a_research_job_holds_its_plannable_tasks_while_live_and_not_once_planned', () => {
  const research = job({ id: 'jb_0000000000r1', kind: 'research', ticket_refs: [REF], context_refs: ['task-tracker:ITEM-62'] });
  for (const status of ['held', 'queued', 'claimed', 'running', 'reported']) {
    assert.equal(jobHolding([{ ...research, status }], REF)?.id, research.id, status);
  }
  // Once planned, its blocks carry the cited tasks and the rest are free again.
  // A declined set is a finished answer: its tasks are free for their own read.
  for (const status of ['planned', 'declined', 'failed', 'rejected', 'cancelled']) {
    assert.equal(jobHolding([{ ...research, status }], REF), null, status);
  }
  // Context is not held.
  assert.equal(jobHolding([{ ...research, status: 'running' }], 'task-tracker:ITEM-62'), null);
});
