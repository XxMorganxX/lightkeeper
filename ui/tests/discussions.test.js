// The Discuss window (SPEC, Discussions): what a press sends of it, what the page may call, and the window itself.
import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { projectText } from '../server/discussions.js';
import { pageTask } from './service_tasks.js';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { discussionAbout, pickedFor, talkFacts, turnWords } from '../web/lib/discussion_words.js';

const { createDiscussions } = await import('../web/lib/discussion_page.js');
const REF = 'task-tracker:ITEM-7';
const talk = (fields) => ({ n: 3, kind: 'task', about_ref: REF, repo: 'octo/app', title: 'Add an export', about: '# Add', state: 'open', changed_at: 1, kept: [], reads_code: true, listening: true, read_sha: null, ...fields });
const detail = (n, fields) => ({ n, turn_id: 'dt_1', author: 'claude', text: `Detail ${n}`, replaces: null, state: 'suggested', job_id: null, ...fields });
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const body = () => all(document.getElementById('talk-body'));
const find = (text, role = 'BUTTON') => body().find((node) => node.nodeName === role && node.textContent.includes(text));
const click = async (text) => { const node = find(text); assert.ok(node, text); node.listeners.click[0](); await new Promise((done) => setTimeout(done, 5)); };

// The window asks again every two seconds while it is open.
after(() => { document.getElementById('talk-dialog').open = false; });

function open(answer, { startOf = () => null } = {}) {
  const sent = [];
  let now = answer;
  const reply = (name) => async (...args) => { sent.push([name, ...args]); return now; };
  const api = { discussions: async () => [now.discussion], discussion: async () => now, openDiscussion: reply('open'), actOnDiscussion: reply('act'), pickDetail: reply('pick') };
  const page = createDiscussions({ api, onError() {}, onChange() {}, startOf, projects: () => ({ repos: ['octo/app'] }) });
  document.getElementById('talk-dialog').open = false;
  return { page, sent, become: (next) => { now = next; } };
}

test('only an open discussion with something picked adds to a press', () => {
  const list = [talk({ kept: [4, 6] }), talk({ n: 4, about_ref: 'jb_aaaaaaaaaaaa' }), talk({ n: 5, about_ref: 'x:ITEM-9', state: 'closed', kept: [1] })];
  assert.deepEqual(pickedFor(list, [REF]), { details: [4, 6] });
  for (const refs of [['jb_aaaaaaaaaaaa'], ['x:ITEM-9'], [null, undefined], []]) assert.equal(pickedFor(list, refs), null);
  assert.equal(discussionAbout([talk({ kind: 'project', about_ref: null })], [null]), null);
});

test('every call that starts work sends what is picked, and no other call does', async () => {
  const { page } = open({ discussion: talk({ kept: [4] }), turns: [], details: [] });
  await page.load();
  const sent = [];
  const record = (name) => async (...args) => { sent.push([name, ...args]); };
  const starts = page.startsWithPicked({ approveTask: record('approve'), act: record('act') }, () => [{ id: 'jb_1', task_ref: REF }]);
  const [seven, eight] = ['ITEM-7', 'ITEM-8'].map((ref) => pageTask({ ref }));
  await starts.approveTask(seven);
  await starts.approveTask(eight);
  await starts.act('jb_1', 'release', { preflight_digest: 'd' });
  await starts.act('jb_1', 'cancel', {});
  assert.deepEqual(sent, [['approve', seven, { details: [4] }], ['approve', eight, null],
    ['act', 'jb_1', 'release', { preflight_digest: 'd', details: [4] }], ['act', 'jb_1', 'cancel', {}]]);
});

test('a plan and a proposal are approved with what was picked for each, and dismissed without', async () => {
  const sent = [];
  const record = (name) => async (...args) => { sent.push([name, ...args]); };
  for (const about_ref of ['jb_1', 'scouts:SC-2']) {
    const { page } = open({ discussion: talk({ about_ref, kept: [4] }), turns: [], details: [] });
    await page.load();
    const starts = page.startsWithPicked({ approvePlan: record('plan'), decideScoutTask: record('decide') }, () => []);
    await starts.approvePlan('jb_1', 'sha');
    await starts.decideScoutTask(2, 'approve');
    await starts.decideScoutTask(2, 'dismiss');
  }
  const picked = { details: [4] };
  assert.deepEqual(sent, [['plan', 'jb_1', 'sha', picked], ['decide', 2, 'approve', {}], ['decide', 2, 'dismiss', {}],
    ['plan', 'jb_1', 'sha', null], ['decide', 2, 'approve', { details: [4] }], ['decide', 2, 'dismiss', {}]]);
});

test('the page may use a discussion, but not open one with text of its own or claim a turn', () => {
  const route = (method, path) => resolveApiRoute(method, path, new URLSearchParams());
  for (const [method, path] of [['GET', '/v1/discussions'], ['GET', '/v1/discussions/3'], ['POST', '/v1/discussions/3/ask'], ['POST', '/v1/discussions/details/4/keep']]) {
    assert.equal(route(method, path).upstreamPath, path);
    assert.equal(route(method, path).keyRole, 'approver');
  }
  for (const [method, path] of [['POST', '/v1/discussions'], ['POST', '/v1/discussions/claims'], ['POST', '/v1/discussions/turns/dt_0123456789ab/finish'], ['POST', '/v1/discussions/details/4/send']]) assert.equal(route(method, path).allowed, false, path);
});

test('a project is described by its own open tasks, of every source', () => {
  const task = (ref, fields) => pageTask({ ref, title: 'A\n# title', repo: 'Octo/App', ...fields });
  const text = projectText([task('ITEM-1'), task('ITEM-2', { state: 'closed' }), task('ITEM-3', { repo: 'octo/lib' }), task('ITEM-4', { why_not: 'It is blocked.' }), task('ITEM-5')], 'octo/app', 2);
  assert.equal(text, '- task-tracker:ITEM-1 (can start): A # title\n- task-tracker:ITEM-4 (It is blocked.): A # title\n- and 1 more');
});

test('a turn says what it is doing, and why it is stuck', () => {
  assert.equal(turnWords({ state: 'running', doing: 'Reading list.py' }), 'Reading list.py…');
  assert.match(turnWords({ state: 'waiting' }, { listening: false }), /No machine is listening/);
  assert.match(turnWords({ state: 'failed', note: 'It timed out.' }), /It timed out/);
  assert.deepEqual(talkFacts(talk({ read_sha: 'a'.repeat(40) })), ['ITEM-7', 'octo/app', 'reading commit aaaaaaa']);
});

test('asking sends the question and clears the box only when it was taken', async () => {
  const { page, sent } = open({ discussion: talk(), turns: [], details: [] });
  await page.openAbout({ task: REF });
  const box = document.getElementById('talk-ask');
  box.value = ' How far? ';
  await click('Ask');
  assert.deepEqual(sent, [['open', { task: REF }], ['act', 3, 'ask', { text: 'How far?' }]]);
  assert.equal(box.value, '');
});

test('ticking keeps a detail, and what starts the work says how many go along', async () => {
  let started = 0;
  const startOf = () => ({ label: 'Approve and run', note: '', run: () => { started += 1; } });
  const turns = [{ id: 'dt_1', seq: 1, question: 'q', state: 'answered', answer: '**Yes**' }];
  const { page, sent, become } = open({ discussion: talk(), turns, details: [detail(4), detail(5, { state: 'dropped' }), detail(6, { replaces: 5, author: 'owner', state: 'kept' })] }, { startOf });
  await page.openAbout({ task: REF });
  assert.ok(!find('Detail 5'), 'a rewritten one is gone');
  assert.equal(find('Detail 4').getAttribute('aria-checked'), 'false');
  become({ discussion: talk({ kept: [4, 6] }), turns, details: [detail(4, { state: 'kept' }), detail(6, { state: 'kept' })] });
  await click('Detail 4');
  assert.deepEqual(sent[1], ['pick', 4, true]);
  assert.equal(find('Detail 4').getAttribute('aria-checked'), 'true');
  assert.ok(find('With 2 details', 'P'));
  await click('Approve and run');
  assert.equal(started, 1);
});
