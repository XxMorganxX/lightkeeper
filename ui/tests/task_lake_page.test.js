// The Task Lake page (SPEC, Task Lake): which list an idea is in, what a press sends, and the mark on a job.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { approveMeans, ideaStateWords, scoreWords, splitDumpIdeas, voiceMark } from '../web/lib/task_lake_words.js';
import { originOf } from '../web/lib/task_links.js';

const { createTaskLake, voiceTag } = await import('../web/lib/task_lake_page.js');

const idea = (n, fields) => ({ n, ref: `VI-${n}`, dump: 'BD-1', parent: null, title: `Idea ${n}`, kind: 'change', repo: 'octo/app', machines: ['buildbox'], state: 'ready', note: null, said: ['show the age'], job_id: null, job_status: null, reason: null, decision_note: null,
  result: { verdict: 'ready', why: 'w', outcome: 'o', approach: 'a', risk: 'r', done_when: ['d'], evidence: [] }, ...fields });
const proposal = (fields) => idea(2, { kind: 'proposal', result: { recommendation: 'drop', summary: 's', choice: 'c', today: 't', options: [], risks: [], questions: [], steps: [], evidence: [], ...fields } });
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const buttons = () => all(byId('lake-body')).filter((node) => node.nodeName === 'BUTTON');
const press = async (text) => { const one = buttons().find((node) => node.textContent === text); assert.ok(one, text); one.listeners.click[0](); await new Promise((done) => setTimeout(done, 5)); };

async function page(ideas, deleted = []) {
  byId('lake-body').replaceChildren(); // each test is a page of its own
  const sent = [];
  const api = {
    taskLake: async () => ({ dumps: [{ n: 1, ref: 'BD-1', title: 'Walk', text: 'the words', channel: 'voice', saved_at: 1, state: 'sorted', note: null, summary: 'x' }], deleted, ideas, runs: [], reasons: [{ key: 'misheard', label: 'Not what I meant' }], repos: ['octo/app'] }),
    taskLakeDecisions: async () => ({ counts: { approved: 1, rejected: 2, merged: 0, moved: 0 } }),
    saveDump: async (dump) => { sent.push(dump); return { duplicate: false }; },
    deleteDump: async (n) => { sent.push(['delete', n]); return {}; },
    restoreDump: async (n) => { sent.push(['restore', n]); return {}; },
    decideIdea: async (...args) => { sent.push(args); return { job: { status: 'queued' } }; },
  };
  const made = [];
  const dumps = createTaskLake({ api, toast() {}, onError: (err) => { throw err; }, onJobMade: () => made.push(1) });
  await dumps.load();
  return { sent, made };
}

test('ideas are listed by who has to act', () => {
  const lists = splitDumpIdeas(['ready', 'needs_repo', 'failed', 'waiting', 'looking', 'set_aside', 'kept', 'approved', 'rejected', 'new_state'].map((state) => ({ state })));
  assert.deepEqual(Object.values(lists).map((list) => list.length), [3, 2, 2, 1, 2]);
});

test('a thought typed here is saved as it came, titled by its first line', async () => {
  const { sent } = await page([]);
  byId('dump-new').value = '\n  Show how old each task is\nin the list, I mean';
  await press('Save');
  assert.deepEqual(sent, [{ title: 'Show how old each task is', text: 'Show how old each task is\nin the list, I mean' }]);
  assert.equal(byId('dump-new').value, '');
});

test('the words say what approving does before the press', () => {
  assert.match(approveMeans(idea(1)), /one coding agent/);
  assert.match(approveMeans(proposal({ steps: [{}, {}] })), /research on its first 2 steps\. No code/);
  assert.match(ideaStateWords(idea(1, { state: 'waiting', machines: [] })), /no machine holds app/);
  assert.equal(scoreWords({ approved: 0, rejected: 0 }), '');
});

test('approving a change sends the note and which result was read, and tells the board', async () => {
  const { sent, made } = await page([idea(1, { result_run: 'br_0123456789ab' })]);
  byId('dump-approve-note-1').value = 'Keep it small';
  await press('Approve');
  assert.deepEqual(sent, [[1, 'approve', { result_run: 'br_0123456789ab', note: 'Keep it small' }]]);
  assert.equal(made.length, 1);
  assert.equal(byId('nav-lake-count').textContent, '1');
});

test('rejecting asks for a reason first and sends the one pressed', async () => {
  const { sent } = await page([idea(1)]);
  assert.ok(!buttons().some((node) => node.textContent === 'Not what I meant'));
  await press('Reject');
  assert.equal(sent.length, 0);
  byId('dump-note-1').value = '';
  await press('Not what I meant');
  assert.deepEqual(sent, [[1, 'reject', { reason: 'misheard', note: null }]]);
});

test('deleting a brain dump asks first and says what goes with it', async () => {
  const { sent } = await page([idea(1), idea(2, { state: 'approved', job_id: 'jb_1' })]);
  await press('Delete');
  assert.deepEqual(sent, []);
  assert.match(byId('lake-body').textContent, /The idea in it that you have not decided on goes too/);
  await press('Delete this brain dump');
  assert.deepEqual(sent, [['delete', 1]]);
});

test('a deleted brain dump is listed with its words and can be restored', async () => {
  const { sent } = await page([], [{ n: 4, ref: 'BD-4', title: 'Old walk', text: 'old words', channel: 'voice', saved_at: 1, deleted_at: 2, deleted_by: 'ui-approver' }]);
  assert.match(byId('lake-body').textContent, /Old walk.*old words/s);
  await press('Restore');
  assert.deepEqual(sent, [['restore', 4]]);
});

test('a proposal with nothing to start has no Approve', async () => {
  await page([proposal()]);
  assert.ok(!buttons().some((node) => node.textContent === 'Approve'));
});

test('a job from a brain dump is marked and any other is not', () => {
  const job = { origin: { channel: 'voice', dump: 'BD-1', idea: 'VI-2' }, task_ref: 'task-lake:VI-2' };
  assert.equal(voiceMark(job).text, 'Voice');
  assert.equal(voiceTag(job).textContent, 'Voice');
  assert.equal(voiceTag({ origin: null, task_ref: 'task-lake:VI-2' }), null);
  assert.equal(originOf(job, {}).label, 'Voice brain dump, VI-2');
});

test('the page may read, decide and save what is typed with the key that only adds, and may not act as a worker', () => {
  const none = new URLSearchParams();
  for (const path of ['/v1/task_lake/ideas/3/approve', '/v1/task_lake/ideas/3/reject', '/v1/task_lake/2/retry', '/v1/task_lake/2/delete', '/v1/task_lake/2/restore']) assert.equal(resolveApiRoute('POST', path, none).keyRole, 'approver');
  for (const path of ['/v1/task_lake', '/v1/task_lake/decisions']) assert.equal(resolveApiRoute('GET', path, none).upstreamPath, path);
  assert.equal(resolveApiRoute('POST', '/v1/task_lake', none).keyRole, 'sender');
  for (const path of ['/v1/task_lake/claims', '/v1/task_lake/decisions', '/v1/task_lake/ideas/x/approve', '/v1/task_lake/runs/br_0123456789ab/finish']) assert.equal(resolveApiRoute('POST', path, none).allowed, false);
});
