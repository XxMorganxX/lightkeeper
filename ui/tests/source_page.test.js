// A task source's page (SPEC, Sources and connectors): its tasks by where they stand, what was refused, and what it may do.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { pageTask } from './service_tasks.js';

const { sourcePage } = await import('../web/lib/source_page.js');
const { liveSources, sourceState, startable } = await import('../web/lib/source_words.js');
const { el } = await import('../web/lib/dom.js');
const { default: calls } = await import('../web/lib/calls/sources.js');

const NOW = 1_800_000_000;
const SOURCE = { id: 'github', name: 'GitHub issues', state: 'connected', detail: 'Working.', settings: { paused: false, triage: 'never', repos: ['*'] },
  keys: ['github'], refused: [], last_sync_at: NOW - 60, last_seen_at: NOW - 60 };
const task = (ref, fields) => pageTask({ ref, ...fields }, 'github', 'GitHub issues');

const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
function page({ source = {}, tasks = [], jobs = [] } = {}) {
  const pressed = [];
  const root = new Node('div');
  root.append(...sourcePage({ source: { ...SOURCE, ...source }, tasks, jobs, busy: () => false, changing: false, now: NOW,
    onApprove: (ref) => pressed.push(['approve', ref]), onChange: (changes) => pressed.push(changes),
    declineButton: (one) => el('button', { text: 'Decline ' + one.own_ref }), finishButton: () => null, discussButton: () => null, checkbox: (key) => el('button', { text: key }) }));
  const press = (text) => { const button = all(root).find((node) => node.nodeName === 'BUTTON' && node.textContent === text); assert.ok(button, text); button.listeners.click[0](); };
  return { text: root.textContent, pressed, press };
}

test('a_task_that_can_start_has_its_press_and_the_others_say_why_not_once_for_each_reason', () => {
  const paused = { why_not: 'It is not coding work.' };
  const { text, pressed, press } = page({ tasks: [task('demo-1', { title: 'Fix it' }), task('demo-2', paused), task('demo-3', paused), task('demo-4', { state: 'finished', why_not: 'It is done.' })] });
  assert.match(text, /Waiting for your approval1/);
  assert.equal(text.match(/It is not coding work\./g).length, 1);
  assert.match(text, /It is not coding work\.2 tasks/);
  assert.match(text, /Over1Finished/);
  press('Approve and run');
  assert.deepEqual(pressed, [['approve', 'github:demo-1']]);
});

test('what_its_source_says_is_wrong_with_a_task_stands_under_it_also_when_the_task_is_over', () => {
  const { text } = page({ tasks: [task('demo-1'), task('demo-2', { state: 'finished', why_not: 'It is done.', problem: 'The tracker asks for a pull request.' })] });
  assert.match(text, /demo-2.*The tracker asks for a pull request\./);
  assert.equal(text.match(/tracker asks/g).length, 1);
});

test('a_task_a_job_has_links_to_the_job_even_when_only_the_job_list_knows_it', () => {
  const { text } = page({ tasks: [task('demo-1')], jobs: [{ id: 'jb_000000000001', status: 'queued', task_ref: 'github:demo-1' }] });
  assert.match(text, /In Lightkeeper1demo-1/);
  assert.doesNotMatch(text, /Approve and run/);
});

test('a_source_that_is_silent_or_new_says_so_and_what_it_may_do_can_be_changed', () => {
  assert.match(page({ source: { state: 'silent', detail: 'Check that its program still runs.' } }).text, /Silent\. Last heard from.*Check that its program still runs/);
  assert.match(page({ source: { state: 'never', last_sync_at: null, last_seen_at: null } }).text, /It has sent no task yet/);
  const { pressed, press, text } = page();
  assert.match(text, /can never start work, approve or accept/);
  press('Pause');
  press('Suggest only');
  assert.deepEqual(pressed, [{ paused: true }, { triage: 'judge' }]);
});

test('what_was_refused_is_said_with_the_field_and_the_reason_as_text', () => {
  const { text } = page({ source: { refused: [{ ref: 'demo-3', field: 'repo', reason: 'is a repository that this key may not send tasks for', at: NOW - 5 }, { ref: null, field: 'title', reason: '<b>bad</b>', at: NOW }] } });
  assert.match(text, /demo-3repo is a repository that this key may not send tasks for/);
  assert.match(text, /no reftitle <b>bad<\/b>/);
});

test('a_removed_source_is_not_listed_and_has_nothing_to_set', () => {
  assert.deepEqual(liveSources([SOURCE, { ...SOURCE, id: 'old', state: 'removed' }]).map((one) => one.id), ['github']);
  assert.doesNotMatch(page({ source: { state: 'removed', detail: 'You removed it.' } }).text, /What it may do/);
  assert.deepEqual(sourceState({ state: 'something_new' }), { dot: 'off', words: 'something_new' });
  assert.deepEqual([0, 1, 3].map(startable), ['Nothing can start', 'One task can start', 'Three tasks can start']);
});

test('a_press_names_the_text_that_was_read_and_goes_to_the_tasks_own_source', async (t) => {
  const sent = [];
  t.mock.method(globalThis, 'fetch', async (path, init) => {
    sent.push([path, init.method, init.body && JSON.parse(init.body)]);
    return { ok: true, json: async () => ({ job: { id: 'jb_1' }, task: { ref: 'octo.demo-12', task_ref: 'github:octo.demo-12', source: 'github', blocked_by: ['octo.demo-9'] } }) };
  });
  const one = task('octo.demo-12');
  const { task: back } = await calls.approveTask(one, { details: [4] });
  await calls.declineTask(one, 'Not now');
  await calls.declineTask(one);
  await calls.finishTask(one);
  const at = '/api/v1/sources/github/tasks/octo.demo-12';
  assert.deepEqual(sent, [[`${at}/approve`, 'POST', { revision: one.revision, details: [4] }], [`${at}/decline`, 'POST', { revision: one.revision, reason: 'Not now' }],
    [`${at}/decline`, 'POST', { revision: one.revision }], [`${at}/finish`, 'POST', {}]]);
  assert.deepEqual([back.ref, back.own_ref, back.blocked_by], ['github:octo.demo-12', 'octo.demo-12', ['github:octo.demo-9']]);
});

test('a_follow_up_links_to_the_job_it_came_from', () => {
  const root = new Node('div');
  root.append(...sourcePage({ source: { ...SOURCE, id: 'followups', name: 'Follow-ups' }, tasks: [pageTask({ ref: 'F-1', links: ['jb_000000000007'] }, 'followups', 'Follow-ups'), pageTask({ ref: 'demo-9', links: ['ACME-1'] }, 'github', 'GitHub issues')],
    jobs: [], busy: () => false, changing: false, now: NOW, onApprove() {}, onChange() {}, declineButton: () => null, finishButton: () => null, discussButton: () => null, checkbox: () => null }));
  assert.deepEqual(all(root).filter((node) => node.nodeName === 'A' && node.textContent === 'Open the job it came from').map((node) => node.getAttribute('href')), ['#job=jb_000000000007']);
});
