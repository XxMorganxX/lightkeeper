import { test } from 'node:test';
import assert from 'node:assert/strict';
import { changedWords, problemWords, stageWord, waitingTasks, whoseWord } from '../web/lib/waiting_tasks.js';
import { pageTask } from './service_tasks.js';

const job = (fields) => ({ id: 'jb_000000000001', status: 'held', task_ref: null, ...fields });
const refs = (tasks) => tasks.map((task) => task.ref);

test('the_open_tasks_of_every_source_wait_and_those_that_are_over_do_not', () => {
  const tasks = [pageTask({ ref: 'demo-1' }), pageTask({ ref: 'demo-1' }, 'github', 'GitHub issues'),
    ...['declined', 'withdrawn', 'closed', 'finished'].map((state) => pageTask({ ref: state, state }))];
  assert.deepEqual(refs(waitingTasks(tasks, [])), ['task-tracker:demo-1', 'github:demo-1']);
});

test('a_task_a_job_has_in_hand_does_not_wait_and_one_whose_work_landed_unfinished_does', () => {
  const landed = pageTask({ ref: 'ITEM-4', job: { id: 'jb_4', status: 'delivered', kind: 'code' }, why_not: 'A job already has it (jb_4).' });
  const tasks = [pageTask({ ref: 'ITEM-1' }), pageTask({ ref: 'ITEM-2' }), pageTask({ ref: 'ITEM-3', working: true }), landed];
  const jobs = [job({ status: 'running', task_ref: 'task-tracker:ITEM-1' }), job({ status: 'rejected', task_ref: 'task-tracker:ITEM-2' }), job({ id: 'jb_4', status: 'delivered', task_ref: landed.ref })];
  assert.deepEqual(refs(waitingTasks(tasks, jobs)), ['task-tracker:ITEM-2', 'task-tracker:ITEM-4']);
});

test('what_one_press_would_start_comes_first_then_agent_tasks_then_the_rest', () => {
  const tasks = [
    pageTask({ ref: 'ITEM-1', actor: 'owner', why_not: 'It is for you.' }), pageTask({ ref: 'ITEM-2', why_not: 'No machine has it.' }), pageTask({ ref: 'ITEM-3' }),
    pageTask({ ref: 'ITEM-4', actor: 'owner_decides', why_not: 'You decide.' }), pageTask({ ref: 'ITEM-5' }), pageTask({ ref: 'ITEM-6', why_not: 'It names no repository.' }),
  ];
  // Inside a group the service's own order is kept: by priority.
  assert.deepEqual(waitingTasks(tasks, []).map((t) => t.own_ref), ['ITEM-3', 'ITEM-5', 'ITEM-2', 'ITEM-6', 'ITEM-1', 'ITEM-4']);
});

test('a_stage_and_an_actor_are_said_in_plain_words', () => {
  assert.equal(stageWord({ stage: 'candidate' }), 'Candidate');
  assert.equal(stageWord({ stage: 'in_review' }), 'In review');
  assert.equal(stageWord({ stage: null }), '');
  assert.equal(whoseWord({ actor: 'agent' }), 'for an agent');
  assert.equal(whoseWord({ actor: 'owner' }), 'yours to do');
  assert.equal(whoseWord({ actor: 'owner_decides' }), 'your call');
  assert.equal(whoseWord({ actor: 'someone_else' }), 'someone else\'s');
  assert.equal(whoseWord({}), '');
});

test('a_text_that_changed_after_it_was_approved_is_said', () => {
  assert.equal(changedWords(pageTask({ ref: 'ITEM-1' })), '');
  assert.match(changedWords(pageTask({ ref: 'ITEM-1', lapsed: true })), /Task Tracker changed it or took it back before work began\. Read it again/);
  assert.match(changedWords(pageTask({ ref: 'ITEM-1', changed_after_approval: true })), /The work goes on with the text it was given/);
});

test('what_a_source_says_is_wrong_with_a_task_is_said_with_who_says_it', () => {
  assert.equal(problemWords(pageTask({ ref: 'ITEM-1' })), '');
  assert.equal(problemWords(pageTask({ ref: 'ITEM-1', problem: 'It cannot be closed.' })), 'Task Tracker reports a problem with this task: It cannot be closed.');
});
