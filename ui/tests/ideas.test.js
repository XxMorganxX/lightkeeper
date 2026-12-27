import test from 'node:test';
import assert from 'node:assert/strict';
import { isIdea, ideaWord, splitIdeas, ideasFor } from '../web/lib/ideas.js';
import { queues, count } from '../web/lib/dashboard.js';
import { pageTask } from './service_tasks.js';

const task = (ref, fields) => ({ ...pageTask({ ref, purpose: 'protect', ...fields }), ref });
test('an idea is a waiting task with the surface purpose, whoever would do it', () => {
  assert.equal(isIdea(task('T-1', { purpose: 'surface' })), true);
  assert.equal(isIdea(task('T-2', { purpose: 'surface', actor: 'owner_decides', work: null })), true);
  for (const purpose of ['protect', 'requested', 'own', null, undefined]) assert.equal(isIdea(task('T-4', { purpose })), false);
  assert.equal(isIdea({ id: 'jb_1', purpose: 'surface' }), false);
});

test('a significant idea is listed first and is never said to start work', () => {
  const big = task('T-9', { purpose: 'idea', actor: 'owner_decides', work: 'unstated', why_not: 'Yours.' });
  assert.deepEqual(splitIdeas([task('T-2', { purpose: 'surface' }), big]).ideas.map((t) => t.ref), ['T-9', 'T-2']);
  assert.equal(ideaWord(big), 'An idea for you to decide');
});

test('an idea leaves the approval lists and their count', () => {
  const { ideas, waiting } = splitIdeas([task('T-1'), task('T-2', { purpose: 'surface' }), task('T-3', { purpose: 'surface', why_not: 'Blocked.' })]);
  assert.deepEqual(ideas.map((t) => t.ref), ['T-2', 'T-3']);
  const board = queues({ plan: [], begin: [], close: [], review: [], work: [], queue: [] }, waiting);
  assert.equal(count(board.approve), 1);
  assert.deepEqual(board.approve.flatMap((s) => s.items).map((t) => t.ref), ['T-1']);
});

test('only an idea an agent can do says that approving it starts the work', () => {
  assert.equal(ideaWord(task('T-1', { purpose: 'surface' })), 'Approving it starts the work');
  assert.equal(ideaWord(task('T-2', { purpose: 'surface', actor: 'owner_decides', why_not: 'Yours.' })), 'your call');
  assert.equal(ideaWord(task('T-3', { purpose: 'surface', why_not: 'Blocked.' })), 'for an agent');
});

test('the filter leaves the ideas that match it, and an empty one leaves them all', () => {
  const ideas = [task('T-1', { purpose: 'surface', title: 'Weekly digest' }), task('T-2', { purpose: 'surface' })];
  assert.deepEqual(ideasFor(ideas, ' '), ideas);
  assert.deepEqual(ideasFor(ideas, 'digest').map((t) => t.ref), ['T-1']);
  assert.deepEqual(ideasFor(ideas, 'nothing'), []);
});
