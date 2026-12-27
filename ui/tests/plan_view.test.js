import { test } from 'node:test';
import assert from 'node:assert/strict';
import { planView, ticketLabel, ticketWords, approvedWords } from '../web/lib/plan_view.js';
import { pageTask } from './service_tasks.js';

const DH = 'task-tracker';
const TASKS = [
  pageTask({ ref: 'ITEM-1', title: 'Login page forgets the email' }),
  pageTask({ ref: 'ITEM-2', title: 'Session cookie is not Secure' }),
  pageTask({ ref: 'ITEM-3', title: 'Rename the auth module' }),
];

function block(extra = {}) {
  return {
    title: 'Keep the email on a failed login',
    explanation: 'The form clears itself.',
    tickets: [`${DH}:ITEM-1`],
    touches: ['web/login.js'],
    leaves_alone: 'The session code.',
    done_when: ['A failed login keeps the email'],
    size: 'small',
    risk: 'Low.',
    work_order: 'Do it.',
    ...extra,
  };
}

const REPORT = {
  summary: 'Two changes finish three tasks.',
  blocks: [block(), block({ title: 'Harden the cookie', tickets: [`${DH}:ITEM-2`, `${DH}:ITEM-9`], size: 'medium' })],
  left_out: [{ ticket: `${DH}:ITEM-3`, why: 'Needs your call on naming.' }],
};

test('a ticket shows by its title, with the handle as the second line', () => {
  assert.deepEqual(ticketLabel(`${DH}:ITEM-1`, TASKS), { ref: `${DH}:ITEM-1`, handle: 'ITEM-1', title: 'Login page forgets the email' });
});

test('a ticket the source no longer lists shows its handle and says the title is unknown', () => {
  assert.deepEqual(ticketLabel(`${DH}:ITEM-9`, TASKS), { ref: `${DH}:ITEM-9`, handle: 'ITEM-9', title: null });
});

test('a ticket from another source is not matched to this source\'s tasks', () => {
  assert.equal(ticketLabel('other-source:ITEM-1', TASKS).title, null);
});

test('a plan lists its blocks in order, numbered from 1, with every field', () => {
  const view = planView(REPORT, { tasks: TASKS });
  assert.equal(view.summary, 'Two changes finish three tasks.');
  assert.equal(view.blockCount, 2);
  assert.equal(view.ticketCount, 3);
  assert.deepEqual(view.blocks.map((b) => [b.number, b.title]), [[1, 'Keep the email on a failed login'], [2, 'Harden the cookie']]);
  const first = view.blocks[0];
  assert.equal(first.explanation, 'The form clears itself.');
  assert.deepEqual(first.touches, ['web/login.js']);
  assert.equal(first.leavesAlone, 'The session code.');
  assert.deepEqual(first.doneWhen, ['A failed login keeps the email']);
  assert.equal(first.size, 'small');
  assert.equal(first.sizeWord, 'Small');
  assert.equal(first.risk, 'Low.');
  assert.equal(first.workOrder, 'Do it.');
  assert.deepEqual(view.blocks[1].tickets.map((t) => t.title), ['Session cookie is not Secure', null]);
});

test('left out tickets carry their title and the reason', () => {
  const view = planView(REPORT, { tasks: TASKS });
  assert.deepEqual(view.leftOut, [{ ref: `${DH}:ITEM-3`, handle: 'ITEM-3', title: 'Rename the auth module', why: 'Needs your call on naming.' }]);
});

test('a malformed report gives an empty plan instead of throwing', () => {
  for (const bad of [null, 'text', { blocks: 'x' }, { blocks: [null, { tickets: 'x' }] }]) {
    const view = planView(bad, { tasks: TASKS });
    assert.equal(typeof view.summary, 'string');
    assert.ok(Array.isArray(view.blocks));
    assert.ok(Array.isArray(view.leftOut));
  }
});

test('an unknown size is shown as given, not hidden', () => {
  assert.equal(planView({ blocks: [block({ size: 'huge' })] }, { tasks: [] }).blocks[0].sizeWord, 'huge');
});

test('a ticket at a glance is its title; an unlisted one is said in words, its handle in brackets', () => {
  assert.equal(ticketWords({ ref: `${DH}:ITEM-1`, handle: 'ITEM-1', title: 'Login page forgets the email' }), 'Login page forgets the email');
  assert.equal(ticketWords({ ref: `${DH}:ITEM-99`, handle: 'ITEM-99', title: null }), 'a task that is no longer listed (ITEM-99)');
});

test('after Approve plan the toast says how many coding jobs were queued', () => {
  assert.equal(approvedWords(3), 'Plan approved: three coding jobs queued, one per block.');
  assert.equal(approvedWords(1), 'Plan approved: one coding job queued.');
});

test('a_block_carries_its_blast_radius_as_a_level_and_a_sentence', () => {
  const view = planView({ blocks: [block({ blast_radius: { level: 'narrow', why: 'Only the login form changes.' } })] }, { tasks: TASKS });
  assert.deepEqual(view.blocks[0].blast, { level: 'narrow', word: 'Narrow reach', why: 'Only the login form changes.' });
});

test('an_old_report_without_blast_radius_still_reads_and_an_unknown_level_is_dropped', () => {
  assert.equal(planView({ blocks: [block()] }).blocks[0].blast, null);
  assert.equal(planView({ blocks: [block({ blast_radius: { level: 'huge', why: 'x' } })] }).blocks[0].blast, null);
});

test('a_declined_report_reads_as_a_decline_with_its_reason', () => {
  const view = planView({ verdict: 'decline', reason: 'They touch different parts.', blocks: [], left_out: [{ ticket: `${DH}:ITEM-1`, why: 'Alone is fine.' }] }, { tasks: TASKS });
  assert.equal(view.declined, true);
  assert.equal(view.reason, 'They touch different parts.');
  assert.equal(view.leftOut.length, 1);
  assert.equal(planView(REPORT).declined, false);
});

test('a plan and each block carry their to-do in order, one line each', () => {
  const view = planView({ summary: 'One change.', todo: ['Run block 1', ' ', 'Merge it', 7],
    blocks: [{ title: 'Skip empty rows', todo: ['Skip empty rows in the reader', 'Run the tests'] }] });
  assert.deepEqual(view.todo, ['Run block 1', 'Merge it']);
  assert.deepEqual(view.blocks[0].todo, ['Skip empty rows in the reader', 'Run the tests']);
});

test('a report stored before to-dos gives empty lists, not an error', () => {
  const view = planView({ summary: 'Old.', blocks: [{ title: 'Old block' }] });
  assert.deepEqual(view.todo, []);
  assert.deepEqual(view.blocks[0].todo, []);
  assert.deepEqual(planView({ todo: 'not a list', blocks: [{ todo: { a: 1 } }] }).blocks[0].todo, []);
});
