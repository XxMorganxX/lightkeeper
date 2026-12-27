// The first steps over Today: one is next at a time, and it says the one thing to do. And what a page says while
// there is nothing on it yet.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';

const { firstRunSteps, firstRunView, hasComeBack } = await import('../web/lib/first_run.js');
const { newPageNote } = await import('../web/lib/new_pages.js');
const { loadConfig } = await import('../server.js');

const here = { machine: 'desk' };
const worker = (fields) => ({ machine: 'desk', online: true, state: 'ready', reason: null, repos: [], ...fields });
const steps = (workers, jobs = [], proposed = false) => firstRunSteps({ here, workers, jobs, proposed });
const states = (list) => list.map((step) => step.state);

test('a_machine_that_has_not_proved_itself_comes_first_with_its_own_reason_and_how_to_test_again', () => {
  const list = steps([worker({ state: 'blocked', reason: 'Claude Code is not signed in' })]);
  assert.deepEqual(states(list), ['next', 'later', 'later', 'later']);
  assert.match(list[0].text, /No agent may run on desk yet\. It says: Claude Code is not signed in\.$/);
  assert.deepEqual(list[0].commands, ['check_here', 'prove']);
  assert.equal(list[1].commands, undefined); // only the next step has something to do
});

test('no_machine_and_one_that_is_off_say_what_to_look_at', () => {
  assert.match(steps([])[0].text, /has not checked in yet/);
  assert.match(steps([worker({ online: false })])[0].text, /no answer/);
  assert.deepEqual(steps([])[0].commands, ['check_here']);
});

test('without_code_the_next_step_names_the_folder', () => {
  const list = steps([worker()]);
  assert.deepEqual(states(list), ['done', 'next', 'later', 'later']);
  assert.deepEqual(list[1].commands, ['code_folder', 'restart']);
});

test('with_code_there_are_ways_to_give_it_something_to_do', () => {
  const list = steps([worker({ repos: ['octo/demo', 'local.desk/scratch', 'octo/a', 'octo/b'] })]);
  assert.deepEqual(states(list), ['done', 'done', 'next', 'later']);
  assert.equal(list[1].text, '4 repositories found: octo/a, octo/b, octo/demo and 1 more.');
  assert.equal(list[2].acts, true);
});

test('once_something_is_there_only_your_decision_is_left', () => {
  const ready = [worker({ repos: ['octo/demo'] })];
  assert.deepEqual(states(steps(ready, [{ status: 'held' }])), ['done', 'done', 'done', 'next']);
  assert.deepEqual(states(steps(ready, [], true)), ['done', 'done', 'done', 'next']);
});

test('the_steps_are_over_when_a_job_has_come_back_however_it_went', () => {
  assert.equal(hasComeBack([{ status: 'held' }, { status: 'running' }]), false);
  for (const status of ['in_review', 'failed', 'cancelled']) assert.equal(hasComeBack([{ status }]), true);
});

test('the_promise_is_in_its_fixed_words', () => {
  const { page, commands } = loadConfig();
  assert.equal(page.promise, 'Nothing an agent made is published until you accept it: no branch, no pull request, no comment. Until then it stays on your own machines.');
  const shown = firstRunView(steps([]), { promise: page.promise, command: (name) => commands[name], onNewJob() {}, onHide() {} });
  assert.ok(shown.textContent.includes(page.promise));
  assert.ok(shown.textContent.includes('lightkeeper check'));
});

test('a_page_says_what_it_is_for_only_while_it_has_nothing', () => {
  const nothing = { jobs: [], tasks: [], watching: false };
  for (const page of ['overview', 'jobs', 'log', 'research']) assert.ok(newPageNote(page, nothing, () => {}).textContent.length > 80, page);
  assert.equal(newPageNote('jobs', { ...nothing, jobs: [{ status: 'held' }] }), null);
  assert.equal(newPageNote('research', { ...nothing, watching: true }), null);
  assert.equal(newPageNote('trash', nothing), null); // it says so itself
});
