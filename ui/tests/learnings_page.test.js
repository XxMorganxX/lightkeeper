// The Learnings page (SPEC, Learnings): what is listed where, what each press sends, and that it says nothing is applied.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { resolveApiRoute } from '../server/route_allowlist.js';

const { createLearnings, shownOf, stepWords } = await import('../web/lib/learnings_page.js');
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const press = async (id, words) => {
  const button = all(byId(id)).find((node) => node.nodeName === 'BUTTON' && node.textContent.startsWith(words));
  assert.ok(button, words);
  button.listeners.click[0]();
  await settle();
};
const learning = (n, fields) => ({ n, ref: `LN-${n}`, learning: `Rule ${n}.`, applies_to: 'this_project', belongs_in: 'project_instructions', repo: 'octo/demo', state: 'new', seen: 1, proposed: 1, first_at: 1, last_at: n,
  sightings: [{ evidence: `Seen in ${n}.`, subject: 'jb_0123456789ab', step: 'verify', repo: 'octo/demo', machine: 'buildbox', at: 1 }], ...fields });

async function page(learnings, fail) {
  for (const id of ['learnings-body', 'learnings-states', 'learnings-filter']) byId(id).replaceChildren();
  const sent = [];
  const said = [];
  const counts = { new: 0, kept: 0, dismissed: 0 };
  for (const one of learnings) counts[one.state] += 1;
  await createLearnings({ toast: (text) => said.push(text), onError() {},
    api: { learnings: async () => ({ learnings, counts }), decideLearning: async (n, verb) => { sent.push([n, verb]); if (fail) throw fail; } } }).load();
  return { sent, said };
}

test('a_new_learning_shows_its_rule_its_reach_its_place_and_its_grounds', async () => {
  await page([learning(1, { seen: 3, proposed: 5 }), learning(2, { state: 'kept' })]);
  const words = byId('learnings-body').textContent;
  for (const part of ['Rule 1.', 'LN-1', 'This project', 'demo', 'Seen in 3 runs', 'CLAUDE.md or AGENTS.md', 'Seen in 1.', 'Verifying', 'And 4 earlier.']) assert.ok(words.includes(part), part);
  assert.ok(!words.includes('Rule 2.'));
  assert.equal(byId('nav-learnings-count').textContent, '1');
  assert.ok(all(byId('learnings-body')).some((node) => node.getAttribute?.('href') === '#job=jb_0123456789ab'));
});

test('keep_and_dismiss_send_only_the_number_and_say_that_nothing_was_applied', async () => {
  const { sent, said } = await page([learning(1)]);
  await press('learnings-body', 'Keep');
  await press('learnings-body', 'Dismiss');
  assert.deepEqual(sent, [[1, 'keep'], [1, 'dismiss']]);
  assert.equal(said[0], 'Kept. Nothing was applied.');
});

test('a_press_that_fails_says_why', async () => {
  const { said } = await page([learning(1)], Object.assign(new Error('x'), { plain: 'Not reached.' }));
  await press('learnings-body', 'Keep');
  assert.deepEqual(said, ['Not reached.']);
});

test('the_tabs_and_the_filter_narrow_the_list', async () => {
  await page([learning(1), learning(2, { applies_to: 'lightkeeper' }), learning(3, { state: 'dismissed' })]);
  await press('learnings-filter', 'Lightkeeper');
  assert.ok(byId('learnings-body').textContent.includes('Rule 2.') && !byId('learnings-body').textContent.includes('Rule 1.'));
  await press('learnings-states', 'Dismissed');
  assert.match(byId('learnings-body').textContent, /None of these apply there/);
  await press('learnings-filter', 'All');
  assert.match(byId('learnings-body').textContent, /Rule 3\./);
});

test('what_most_runs_met_comes_first_and_an_unknown_step_is_said_as_it_is', () => {
  assert.deepEqual(shownOf([learning(1, { seen: 2 }), learning(2), learning(3)], 'new', '').map((one) => one.n), [1, 3, 2]);
  assert.equal(stepWords('some_step'), 'some step');
});

test('an_empty_queue_says_what_will_come', async () => {
  await page([]);
  assert.match(byId('learnings-body').textContent, /most steps teach nothing/);
});

test('the_page_can_read_and_judge_and_never_propose', () => {
  const none = new URLSearchParams();
  assert.equal(resolveApiRoute('GET', '/v1/learnings', none).keyRole, 'approver');
  assert.equal(resolveApiRoute('POST', '/v1/learnings/3/keep', none).upstreamPath, '/v1/learnings/3/keep');
  for (const path of ['/v1/learnings', '/v1/learnings/0/keep', '/v1/learnings/3/apply']) assert.equal(resolveApiRoute('POST', path, none).allowed, false, path);
});
