// The Sources page: where each source stands, what you let it do, and how one is connected from nothing.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { loadConfig } from '../server.js';
import { createCommands } from '../web/lib/commands.js';

const { createSourcesPage } = await import('../web/lib/sources_page.js');
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const find = (root, text) => all(root).find((node) => node.nodeName === 'BUTTON' && node.textContent === text);
const source = (id, fields) => ({ id, name: id, state: 'connected', settings: { paused: false, triage: 'never', repos: ['*'] }, detail: 'Working.', counts: { waiting: 2, working: 0, done: 1 }, refused: [], last_seen_at: Date.now() / 1000 - 60, ...fields });

async function page(list, { mode = 'off', keys = [], closed = false } = {}) {
  const sent = [];
  const opened = [];
  const dialogs = [];
  document.body = { append: (dialog) => dialogs.push(dialog) };
  const made = createSourcesPage({
    api: { keys: async () => ({ keys, roles: [] }), changeSource: async (...args) => sent.push(args), removeSource: async (id) => sent.push(['remove', id]) },
    dialog: { openNew: (about, given) => opened.push([about, given]) }, command: createCommands(loadConfig().commands, { elsewhere: '' }), here: { machine: 'desk', joined: null, keys_folder: '/keys/issued' }, address: 'http://127.0.0.1:8747', closed,
    sources: () => ({ list, loaded: true }), reload: async () => {}, repos: () => [], triage: { mode: () => mode, nodes: () => [] }, toast() {}, onError() {} });
  byId('sources-body').replaceChildren();
  await made.load();
  return { sent, opened, dialogs, body: byId('sources-body') };
}

test('with_no_source_it_says_that_none_is_needed_and_how_to_connect_one', async () => {
  const { body, opened } = await page([]);
  assert.match(body.textContent, /You need no source/);
  for (const words of ['A folder of files', 'GitHub issues', 'A program of your own', 'examples/folder_connector.py', '/v1/sources/home-tasks/sync']) assert.ok(body.textContent.includes(words), words);
  find(body, 'Make its key').listeners.click[0]();
  assert.deepEqual(opened[0][1], { role: 'source', name: 'folder', source: 'folder', can: ['tasks', 'results'] });
});

test('a_key_that_is_made_already_is_named_and_not_asked_for_again', async () => {
  const { body } = await page([], { keys: [{ name: 'folder-2', role: 'source', source: 'folder', state: 'active' }, { name: 'folder', role: 'source', source: 'folder', state: 'revoked' }] });
  assert.match(body.textContent, /Its key is made: folder-2/);
  assert.match(body.textContent, /\/keys\/issued\/folder-2\.env/);
});

test('a_source_is_paused_and_triage_is_set_for_it_alone', async () => {
  const { body, sent } = await page([source('home-tasks', { settings: { paused: false, triage: 'judge', repos: ['*'] } }), source('gone', { state: 'removed' })]);
  assert.match(body.textContent, /2 wait on you · 1 done · Heard from 1 min ago/);
  assert.doesNotMatch(body.textContent, /gone/);
  assert.match(body.textContent, /Triage is off, so/);
  find(body, 'Pause').listeners.click[0]();
  await settle();
  all(body).find((node) => node.nodeName === 'SELECT').listeners.change[0]({ target: { value: 'may_start' } });
  await settle();
  assert.deepEqual(sent, [['home-tasks', { paused: true }], ['home-tasks', { triage: 'may_start' }]]);
});

test('removing_a_source_takes_two_presses_and_says_what_ends', async () => {
  const { body, sent, dialogs } = await page([source('home-tasks')]);
  find(body, 'Edit').listeners.click[0]();
  const remove = find(dialogs[0], 'Remove it');
  remove.listeners.click[0]();
  assert.deepEqual(sent, []);
  assert.match(dialogs[0].textContent, /never used again/);
  remove.listeners.click[0]();
  await settle();
  assert.deepEqual(sent, [['remove', 'home-tasks']]);
});

test('its_name_and_repositories_are_saved_together', async () => {
  const { body, sent, dialogs } = await page([source('home-tasks', { settings: { paused: false, triage: 'never', repos: ['octo/demo'] } })]);
  find(body, 'Edit').listeners.click[0]();
  const [name, repos] = all(dialogs[0]).filter((node) => node.nodeName === 'INPUT');
  assert.equal(repos.value, 'octo/demo');
  name.value = 'Home';
  repos.value = '';
  find(dialogs[0], 'Save').listeners.click[0]();
  await settle();
  assert.deepEqual(sent, [['home-tasks', { name: 'Home', repos: ['*'] }]]);
});

test('a_closed_port_is_said_where_a_program_is_told_to_call_it', async () => {
  assert.match((await page([], { closed: true })).body.textContent, /service\.port is null/);
});
