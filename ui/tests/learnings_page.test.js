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
const learning = (n, fields) => ({ n, ref: `LN-${n}`, learning: `Rule ${n}.`, applies_to: 'this_project', belongs_in: 'project_instructions', repo: 'octo/demo', state: 'new', seen: 1, proposed: 1, repos: 1, suggest_global: false, scope: { scope: 'project', kind: null, step: null, confirmed: false }, first_at: 1, last_at: n,
  sightings: [{ evidence: `Seen in ${n}.`, subject: 'jb_0123456789ab', step: 'verify', repo: 'octo/demo', machine: 'buildbox', at: 1 }], ...fields });

const held = { suggestions: [] };
async function page(learnings, fail, draft = { repo: 'octo/demo', title: 'Add a learned rule', prompt: 'Add it to AGENTS.md:\n\n> Rule 1.' }) {
  for (const id of ['learnings-body', 'learnings-states', 'learnings-filter']) byId(id).replaceChildren();
  const sent = [];
  const said = [];
  const counts = { new: 0, kept: 0, dismissed: 0 };
  for (const one of learnings) counts[one.state] += 1;
  await createLearnings({ toast: (text) => said.push(text), onError() {},
    api: { learnings: async () => ({ learnings, counts, suggestions: held.suggestions }), judgeLearningGroup: async (n, verb) => { sent.push(['group', n, verb]); }, learningTask: async (n) => { sent.push([n, 'draft']); return draft; }, makeLearningTask: async (n, prompt) => { sent.push([n, 'task', prompt]); }, decideLearning: async (n, verb, body) => { sent.push(body ? [n, verb, body] : [n, verb]); if (fail) throw fail; } } }).load();
  return { sent, said };
}

test('a_new_learning_shows_its_rule_its_reach_its_place_and_its_grounds', async () => {
  await page([learning(1, { seen: 3, proposed: 5 }), learning(2, { state: 'kept' })]);
  const words = byId('learnings-body').textContent;
  for (const part of ['Rule 1.', 'LN-1', 'This project (suggested)', 'demo', 'Seen in 3 runs', 'CLAUDE.md or AGENTS.md', 'Seen in 1.', 'Verifying', 'And 4 earlier.']) assert.ok(words.includes(part), part);
  assert.ok(!words.includes('Rule 2.'));
  assert.equal(byId('nav-learnings-count').textContent, '1');
  assert.ok(all(byId('learnings-body')).some((node) => node.getAttribute?.('href') === '#job=jb_0123456789ab'));
});

test('keep_and_dismiss_send_only_the_number_and_say_that_no_session_is_given_it', async () => {
  const { sent, said } = await page([learning(1)]);
  await press('learnings-body', 'Keep');
  await press('learnings-body', 'Dismiss');
  assert.deepEqual(sent, [[1, 'keep', { scope: 'project', kind: null, step: null }], [1, 'dismiss']]);
  assert.equal(said[0], 'Kept. No session is given it.');
});

test('a_press_that_fails_says_why', async () => {
  const { said } = await page([learning(1)], Object.assign(new Error('x'), { plain: 'Not reached.' }));
  await press('learnings-body', 'Keep');
  assert.deepEqual(said, ['Not reached.']);
});

test('the_tabs_and_the_filter_narrow_the_list', async () => {
  await page([learning(1), learning(2, { scope: { scope: 'flow', kind: null, step: 'verify', confirmed: false } }), learning(3, { state: 'dismissed' })]);
  await press('learnings-filter', 'Agent flow');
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

const field = (label) => all(byId('learnings-body')).find((node) => node.getAttribute?.('aria-label') === label);
const pick = (label, value) => {
  const node = field(label);
  assert.ok(node, label);
  node.value = value;
  node.listeners[node.nodeName === 'SELECT' ? 'change' : 'input'][0]({ target: node });
};

test('the_owner_picks_where_it_holds_and_keep_sends_that', async () => {
  const { sent } = await page([learning(1)]);
  pick('Where LN-1 holds', 'kind');
  pick('Kind of project for LN-1', 'apps with a database');
  pick('Step for LN-1', 'verify');
  await press('learnings-body', 'Keep');
  assert.deepEqual(sent, [[1, 'keep', { scope: 'kind', kind: 'apps with a database', step: 'verify' }]]);
});

test('a_kind_with_no_name_is_asked_for_and_nothing_is_sent', async () => {
  const { sent, said } = await page([learning(1)]);
  pick('Where LN-1 holds', 'kind');
  await press('learnings-body', 'Keep');
  assert.deepEqual(sent, []);
  assert.match(said[0], /Name the kind/);
});

test('a_kept_one_can_be_moved_and_says_when_it_was_seen_in_two_repositories', async () => {
  const { sent } = await page([learning(1, { state: 'kept', repos: 2, suggest_global: true, scope: { scope: 'project', kind: null, step: null, confirmed: true } })]);
  await press('learnings-states', 'Kept');
  assert.match(byId('learnings-body').textContent, /Seen in 2 repositories\. Consider Every project\./);
  pick('Where LN-1 holds', 'global');
  await press('learnings-body', 'Save where it holds');
  assert.deepEqual(sent, [[1, 'keep', { scope: 'global', kind: null, step: null }]]);
});

test('a_kind_is_shown_by_its_name_and_the_step_filter_narrows', async () => {
  await page([learning(1, { scope: { scope: 'kind', kind: 'web apps', step: null, confirmed: false } }),
    learning(2, { scope: { scope: 'global', kind: null, step: 'verify', confirmed: false } })]);
  assert.match(byId('learnings-body').textContent, /Projects of a kind: web apps/);
  const step = all(byId('learnings-filter')).find((node) => node.nodeName === 'SELECT');
  step.value = 'verify';
  step.listeners.change[0]({ target: step });
  assert.ok(byId('learnings-body').textContent.includes('Rule 2.') && !byId('learnings-body').textContent.includes('Rule 1.'));
});

const kept = (scope, fields) => learning(1, { state: 'kept', scope: { scope, kind: null, step: null, confirmed: true }, task: null, ...fields });

test('a_kept_project_learning_becomes_a_held_task_with_the_text_the_owner_left', async () => {
  const { sent, said } = await page([kept('project')]);
  await press('learnings-states', 'Kept');
  await press('learnings-body', 'Make a task from this');
  const box = field('The order for LN-1');
  assert.equal(box.value, 'Add it to AGENTS.md:\n\n> Rule 1.');
  assert.match(byId('learnings-body').textContent, /evidence is left out/);
  pick('The order for LN-1', 'My own words.');
  await press('learnings-body', 'Create held task');
  assert.deepEqual(sent, [[1, 'draft'], [1, 'task', 'My own words.']]);
  assert.match(said[0], /Held\. Nothing starts until you start it\./);
  assert.equal(field('The order for LN-1'), undefined);
});

test('an_open_task_is_linked_and_not_offered_again_and_a_dead_one_is', async () => {
  await page([kept('project', { task: { job: 'jb_0123456789ab', status: 'held' } })]);
  await press('learnings-states', 'Kept');
  assert.ok(!byId('learnings-body').textContent.includes('Make a task'));
  assert.ok(all(byId('learnings-body')).some((node) => node.getAttribute?.('href') === '#job=jb_0123456789ab' && node.textContent === 'Open the task'));
  await page([kept('project', { task: { job: 'jb_0123456789ab', status: 'cancelled' } })]);
  await press('learnings-states', 'Kept');
  assert.ok(byId('learnings-body').textContent.includes('Make a task from this'));
});

test('any_other_scope_gives_text_to_copy_and_says_where_it_goes', async () => {
  for (const [scope, extra, where, text] of [['global', {}, 'prompts.coding.append', 'Rule 1.'], ['kind', { kind: 'web apps' }, 'prompts.coding.append', 'In web apps projects: Rule 1.'],
    ['flow', { step: 'research' }, 'prompts.research.append', 'Rule 1.'], ['flow', { step: 'verify' }, 'No setting reaches this step', 'Rule 1.']]) {
    await page([kept(scope, { scope: { scope, kind: null, step: null, confirmed: true, ...extra } })]);
    await press('learnings-states', 'Kept');
    const words = byId('learnings-body').textContent;
    assert.ok(words.includes(where), where);
    assert.ok(all(byId('learnings-body')).some((node) => node.nodeName === 'CODE' && node.textContent === text), text);
    assert.ok(!words.includes('Make a task'));
  }
});

test('the_page_may_read_a_draft_and_make_the_held_task_and_nothing_more', () => {
  const none = new URLSearchParams();
  assert.equal(resolveApiRoute('GET', '/v1/learnings/3/task', none).upstreamPath, '/v1/learnings/3/task');
  assert.equal(resolveApiRoute('POST', '/v1/learnings/3/task', none).keyRole, 'approver');
});

const member = (n, state = 'new') => ({ n, ref: `LN-${n}`, learning: `Rule ${n}.`, state });

test('a_suggested_group_shows_its_rules_and_the_owner_confirms_or_declines_it', async () => {
  held.suggestions = [{ n: 4, relation: 'same', learnings: [member(1), member(2, 'dismissed')] }];
  const { sent } = await page([learning(1)]);
  held.suggestions = [];
  const words = byId('learnings-body').textContent;
  for (const part of ['LN-1 and LN-2 may say the same thing', 'Rule 1.', 'Rule 2.', 'dismissed']) assert.ok(words.includes(part), part);
  await press('learnings-body', 'Confirm');
  assert.deepEqual(sent[0], ['group', 4, 'confirm']);
});

test('a_confirmed_group_is_one_row_that_can_be_split_and_marks_are_shown', async () => {
  const { sent } = await page([learning(1, { also: [{ ...member(2), group: 4 }], contradicts: ['LN-3'], replaced_by: ['LN-5'] })]);
  const words = byId('learnings-body').textContent;
  for (const part of ['Also said as', 'LN-2', 'Contradicts LN-3', 'Replaced by LN-5']) assert.ok(words.includes(part), part);
  await press('learnings-body', 'Split apart');
  assert.deepEqual(sent, [['group', 4, 'decline']]);
});

test('the_page_may_judge_a_group_and_cannot_run_the_pass', () => {
  const none = new URLSearchParams();
  assert.equal(resolveApiRoute('POST', '/v1/learnings/groups/3/confirm', none).keyRole, 'approver');
  assert.equal(resolveApiRoute('POST', '/v1/learnings/groups/3/decline', none).upstreamPath, '/v1/learnings/groups/3/decline');
  assert.equal(resolveApiRoute('POST', '/v1/learnings/grouping', none).allowed, false);
  assert.equal(resolveApiRoute('GET', '/v1/learnings/grouping', none).allowed, false);
});
