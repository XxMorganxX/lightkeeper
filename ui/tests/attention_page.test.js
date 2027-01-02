// Needs attention (SPEC, When something fails): each failure says what, why and what to do, and one press does it.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { attentionNote } from '../web/lib/attention_rule.js';

const { createAttention, placeOf } = await import('../web/lib/attention_page.js');
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const buttons = () => all(byId('attention-body')).filter((node) => ['BUTTON', 'A'].includes(node.nodeName));
const click = async (text) => {
  const button = buttons().find((node) => node.textContent === text);
  assert.ok(button, text);
  button.listeners.click[0]();
  await settle();
};
const item = (fields) => ({ key: 'run_failed:jb_1:1', kind: 'run_failed', at: 1, title: 'Fix the thing', repo: 'octo/app', machine: 'buildbox', job: 'jb_1',
  what: 'The run failed.', why: 'claude <b>stopped</b>', next: 'Run it again, or dismiss it.', action: 'requeue', actions: ['requeue', 'dismiss'], head_sha: 'a'.repeat(40), ...fields });

async function page(items, { fail, fix } = {}) {
  byId('attention-body').replaceChildren();
  const sent = [];
  const said = [];
  const list = { items, count: items.length };
  const api = {
    attention: async () => { if (list.fail) throw list.fail; return { items: list.items, count: list.items.length }; },
    act: async (...given) => { sent.push(given); if (fail) throw fail; return { id: given[0], status: 'merged' }; },
    startFix: async (ids) => { sent.push(['fix', ids]); return fix || { jobs: [{ status: 'queued' }], handed: ids, left_out: [] }; },
  };
  const attention = createAttention({ api, toast: (text) => said.push(text), onError() {}, onChanged() {} });
  await attention.load();
  return { sent, said, list, attention };
}

test('an item says what happened, why and what to do, and its text is never markup', async () => {
  await page([item()]);
  const words = byId('attention-body').textContent;
  for (const part of ['Fix the thing', 'app', 'buildbox', 'The run failed.', 'claude <b>stopped</b>', 'Run it again, or dismiss it.']) assert.ok(words.includes(part), part);
  assert.equal(byId('nav-attention-count').textContent, '1');
  assert.equal(byId('nav-attention').getAttribute('data-waiting'), 'true');
  assert.deepEqual(buttons().map((node) => node.textContent), ['Run again', 'Dismiss', 'Open']);
});

test('each press makes its own call', async () => {
  const sha = 'a'.repeat(40);
  for (const [actions, label, expected] of [
    [['requeue'], 'Run again', ['jb_1', 'requeue', undefined]],
    [['dismiss'], 'Dismiss', ['jb_1', 'cancel', undefined]],
    [['recheck'], 'Check again', ['jb_1', 'release', { preflight_digest: 'd1' }]],
    [['fix'], 'Fix with a session', ['fix', ['jb_1']]],
    [['withdraw'], 'Take it back', ['jb_1', 'withdraw', undefined]],
  ]) {
    const { sent, said } = await page([item({ actions, digest: 'd1' })]);
    await click(label);
    assert.deepEqual(sent, [expected]);
    assert.equal(said.length, 1);
  }
  const { sent, said } = await page([item({ kind: 'merge_failed', actions: ['accept_base'], base: 'stage' })]);
  await click('Accept stage');
  assert.deepEqual(sent, []); // it cannot be undone, so it asks once more
  assert.match(byId('attention-body').textContent, /Press again to settle aaaaaaa into stage/);
  await click('Accept stage');
  assert.deepEqual(sent, [['jb_1', 'merge', { head_sha: sha, base_branch: 'stage' }]]);
  assert.equal(said[0], 'Merged.');
});

test('a press that did not work says so on its row until the next one', async () => {
  await page([item()], { fail: Object.assign(new Error('x'), { plain: 'The job moved on.' }) });
  await click('Run again');
  assert.match(byId('attention-body').textContent, /That did not work\. The job moved on\./);
});

test('a list that cannot be read is said, not shown as empty', async () => {
  const { list, attention } = await page([]);
  assert.match(byId('attention-body').textContent, /Nothing needs you/);
  assert.equal(byId('nav-attention').getAttribute('data-waiting'), 'false');
  list.fail = new Error('no answer');
  await attention.load();
  assert.match(byId('attention-error').textContent, /could not be refreshed/);
  assert.equal(byId('nav-attention').getAttribute('data-waiting'), 'true');
  assert.doesNotMatch(byId('attention-body').textContent, /Nothing needs you/);
});

test('after a refused merge the page starts nothing: it says where to look, or nothing when a session has it', async () => {
  const left = await page([item({ kind: 'merge_failed', action: 'fix', actions: ['fix'] })]);
  assert.match(await left.attention.afterRefusedMerge('jb_1'), /Needs attention/);
  assert.deepEqual(left.sent, []);
  const taken = await page([]);
  assert.equal(await taken.attention.afterRefusedMerge('jb_1'), '');
});

test('starting over gives up a result that was accepted, so it asks once more', async () => {
  const { sent } = await page([item({ kind: 'delivery_waiting', actions: ['withdraw', 'requeue', 'open'] })]);
  await click('Run again');
  assert.deepEqual(sent, []);
  assert.match(byId('attention-body').textContent, /give up the result you accepted/);
  await click('Run again');
  assert.deepEqual(sent, [['jb_1', 'requeue', undefined]]);
});

test('every item opens somewhere', () => {
  assert.equal(placeOf({ kind: 'delivery_failed', job: 'jb_1' }), '#job=jb_1');
  assert.equal(placeOf({ kind: 'task_open', ref: 'home-tasks:demo-1' }), '#source=home-tasks');
  assert.equal(placeOf({ kind: 'task_trouble', ref: 'home-tasks:demo-1' }), '#source=home-tasks');
  assert.equal(placeOf({ kind: 'source_trouble', ref: 'home-tasks' }), '#source=home-tasks');
  assert.equal(placeOf({ kind: 'key_ending', title: 'meeting-notes' }), '#keys');
  assert.equal(placeOf(item()), '#job=jb_1');
  assert.equal(placeOf({ kind: 'machine', machine: 'buildbox' }), '#machine=buildbox');
  assert.equal(placeOf({ kind: 'idea_failed' }), '#lake');
  assert.equal(placeOf({ kind: 'scout_failed' }), '#scouts');
});

test('a new item notifies once, several become one, and the first look is a summary', () => {
  const a = item();
  const b = item({ key: 'stalled:jb_2:1:0', kind: 'stalled', job: 'jb_2', title: 'Other', what: 'buildbox went quiet.' });
  const first = attentionNote([a], null);
  assert.deepEqual([first.note.title, first.note.jobId], ['The run failed.', 'jb_1']);
  assert.equal(attentionNote([a], first.seen).note, null);
  const second = attentionNote([a, b], first.seen);
  assert.deepEqual([second.note.title, second.note.body], ['buildbox went quiet.', 'Other. Run it again, or dismiss it.']);
  assert.equal(attentionNote([a, b], null).note.title, '2 things need your attention');
  assert.equal(attentionNote([item({ key: 'm', kind: 'merge_failed' })], new Set()).note, null); // its event already did
  assert.ok(attentionNote([a], attentionNote([], first.seen).seen).note); // gone and back is new
});

test('the page may read the list and nothing else through that path', () => {
  assert.equal(resolveApiRoute('GET', '/v1/attention', new URLSearchParams()).keyRole, 'approver');
  assert.equal(resolveApiRoute('POST', '/v1/attention', new URLSearchParams()).allowed, false);
});

test('a job with a stop has the same presses beside Review & merge, and running it again asks twice', async () => {
  const stopped = item({ kind: 'merge_stopped', key: 'merge_stopped:jb_1:conflicts:aaaaaaaa', actions: ['requeue', 'open'], next: 'Run it again.' });
  const { attention, sent } = await page([stopped]);
  const known = attention.forJob('jb_1');
  assert.deepEqual(known.buttons.map((one) => one.textContent), ['Run again']);
  assert.equal(known.next, 'Run it again.');
  known.buttons[0].listeners.click[0]();
  await settle();
  assert.deepEqual(sent, []);
  assert.match(attention.forJob('jb_1').waiting, /close this pull request/);
  attention.forJob('jb_1').buttons[0].listeners.click[0]();
  await settle();
  assert.deepEqual(sent, [['jb_1', 'requeue', undefined]]);
  assert.equal(attention.forJob('jb_2'), null);
});

const scenery = (value) => { document.documentElement = { dataset: { scenery: value } }; };
const inBody = (match) => all(byId('attention-body')).filter(match);
const tide = () => inBody((node) => node.getAttribute?.('class') === 'low-tide')[0];

test('an empty list is the low tide, with the way to what waits on Today', async () => {
  scenery('full');
  byId('nav-today-count').textContent = '3';
  byId('nav-today-count').title = '3 run requests';
  await page([]);
  assert.match(tide().textContent, /Nothing needs your attention.*tried again by themselves.*View 3 run requests/);
  const link = inBody((node) => node.nodeName === 'A')[0];
  assert.equal(link.getAttribute('href'), '#today');
  assert.equal(inBody((node) => node.getAttribute?.('data-lifting') !== null && node.nodeName === 'SECTION').length, 0);
  delete document.documentElement;
});

test('the fog lifts when the list empties, not on the first look', async () => {
  scenery('full');
  byId('nav-today-count').textContent = '';
  const { list, attention } = await page([item()]);
  assert.equal(tide(), undefined);
  list.items = [];
  await attention.load();
  assert.equal(tide().getAttribute('data-lifting'), '');
  assert.match(tide().textContent, /View Today/);
  for (const listener of tide().listeners.animationend) listener();
  assert.equal(tide().getAttribute('data-lifting'), null);
  delete document.documentElement;
});

test('with scenery off an empty list is the one line it was', async () => {
  scenery('off');
  await page([]);
  assert.equal(tide(), undefined);
  assert.match(byId('attention-body').textContent, /^Nothing needs you\./);
  delete document.documentElement;
});
