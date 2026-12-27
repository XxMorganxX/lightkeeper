// The Trash page (SPEC, Trash, bell and what needs you): restore and empty act on exactly what is shown, and
// emptying asks first.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { resolveApiRoute } from '../server/route_allowlist.js';

const { createTrash } = await import('../web/lib/trash_page.js');
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const click = async (root, text, which = 0) => {
  const button = all(root).filter((node) => node.nodeName === 'BUTTON' && node.textContent === text)[which];
  assert.ok(button, text);
  button.listeners.click[0]();
  await settle();
};
const item = (n, fields) => ({ n, kind: 'task', ref: `task-tracker:ITEM-${n}`, title: `Task ${n}`, repo: 'octo/app', put_at: 1, note: null, text: 'Why it was asked.', ...fields });

async function page(items, fail) {
  byId('trash-body').replaceChildren();
  const sent = [];
  const said = [];
  const api = {
    trash: async () => ({ items, count: items.length }),
    restoreFromTrash: async (n) => { sent.push(['restore', n]); if (fail) throw fail; return { restored: items.find((one) => one.n === n) }; },
    emptyTrash: async (numbers) => { sent.push(['empty', numbers]); return { emptied: numbers }; },
  };
  let restored = 0;
  const dialogs = [];
  document.body = { append: (dialog) => dialogs.push(dialog) };
  const trash = createTrash({ api, toast: (text) => said.push(text), onError() {}, onRestored: () => { restored += 1; } });
  await trash.load();
  return { sent, said, dialogs, restored: () => restored };
}

test('each item says what it is and why, and restoring one says where it went', async () => {
  const { sent, said, restored } = await page([item(2), item(1, { kind: 'idea', note: 'Not now.' })]);
  const words = byId('trash-body').textContent;
  for (const part of ['Task 2', 'Idea', 'app', 'Why it was asked.', 'Not now.']) assert.ok(words.includes(part), part);
  assert.equal(byId('nav-trash-count').textContent, '2');
  await click(byId('trash-body'), 'Restore', 1);
  assert.deepEqual([sent, restored()], [[['restore', 1]], 1]);
  assert.match(said[0], /^Restored Task 1\. It waits in Task Lake\.$/);
});

test('nothing is emptied before the question is answered, and then only one or what was shown', async () => {
  const { sent, dialogs } = await page([item(2), item(1)]);
  await click(byId('trash-body'), 'Delete for good', 1);
  assert.deepEqual(sent, []);
  assert.match(dialogs[0].textContent, /can't restore it/);
  await click(dialogs[0], 'Cancel');
  assert.deepEqual(sent, []);
  await click(dialogs[0], 'Delete for good');
  byId('trash-empty').listeners.click.at(-1)();
  assert.match(dialogs[1].textContent, /Empty 2 items/);
  await click(dialogs[1], 'Empty Trash');
  assert.deepEqual(sent, [['empty', [1]], ['empty', [2, 1]]]);
});

test('a restore that fails says why and leaves the rest of the app alone', async () => {
  const { said, restored } = await page([item(1)], Object.assign(new Error('x'), { plain: 'It stays in the Trash.' }));
  await click(byId('trash-body'), 'Restore');
  assert.deepEqual([said, restored()], [['It stays in the Trash.'], 0]);
});

test('an empty trash says so and offers nothing to empty', async () => {
  await page([]);
  assert.equal(byId('trash-empty').hidden, true);
  assert.match(byId('trash-body').textContent, /The Trash is empty/);
});

test('the page reads, restores and empties through the api', () => {
  const none = new URLSearchParams();
  assert.equal(resolveApiRoute('POST', '/v1/trash/empty', none).keyRole, 'approver');
  assert.equal(resolveApiRoute('GET', '/v1/trash', none).keyRole, 'approver');
  assert.equal(resolveApiRoute('POST', '/v1/trash/3/restore', none).upstreamPath, '/v1/trash/3/restore');
  for (const path of ['/v1/trash/0/restore', '/v1/trash/x/restore', '/v1/trash/3']) assert.equal(resolveApiRoute('POST', path, none).allowed, false, path);
});
