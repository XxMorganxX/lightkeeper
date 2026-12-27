// The API keys page and its dialog (SPEC, API keys): a key is made only after what it could do was read and its name
// typed, no key is ever shown, and Lightkeeper's own keys are ended on the host only.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { loadConfig } from '../server.js';
import { createCommands } from '../web/lib/commands.js';

const { createKeyDialog } = await import('../web/lib/key_dialog.js');
const { createKeysPage } = await import('../web/lib/keys_page.js');
const byId = (id) => document.getElementById(id);
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const buttonOf = (root, text) => all(root).find((node) => node.nodeName === 'BUTTON' && node.textContent === text);
const click = async (root, text) => {
  const button = buttonOf(root, text);
  assert.ok(button, text);
  if (!button.attrs.has('disabled') && !button.disabled) button.listeners.click[0]();
  await settle();
};

const key = (name, role, fields = {}) => ({ name, role, machine: null, source: null, can: [], repos: null, tasks_per_day: null, expires_at: null, note: '', state: 'active', created_by: 'host', last_used_at: null, old_ends_at: null, revoked_at: null, ...fields });
const roles = [{ role: 'approver', label: 'You', for: 'The page.', cannot: [], page: false },
  { role: 'source', label: 'Connected software', for: 'One program.', cannot: ['Approve or accept anything'], page: true }, { role: 'reader', label: 'Read everything', for: 'Dashboards.', cannot: ['Change anything'], page: true }];

async function page({ fail } = {}) {
  const dialogs = [];
  document.body = { append: (dialog) => dialogs.push(dialog) };
  const sent = [];
  const said = [];
  const command = createCommands(loadConfig().commands, { elsewhere: '' });
  const api = {
    keys: async () => ({ keys: [key('desk-page', 'approver', { machine: 'desk' }), key('home-tasks', 'source', { source: 'home-tasks', can: ['tasks'], created_by: 'desk-page', note: '<b>note</b>' })], roles, used_here: ['desk-page'], this_machine: 'desk', folder: '/keys/issued' }),
    sources: async () => [{ id: 'home-tasks', state: 'connected' }, { id: 'gone', state: 'removed' }],
    askForKey: async (wanted) => { sent.push(['ask', wanted]); return { confirmation: 'kc_1', says: ['It can never approve or accept anything.'] }; },
    makeKey: async (spec, confirmation) => { sent.push(['make', spec, confirmation]); if (fail) throw fail; return { key: { ...key(spec.name, spec.role), ...spec }, file: `/keys/issued/${spec.name}.env` }; },
    replaceKey: async (name, seconds, confirmation) => { sent.push(['replace', name, seconds, confirmation]); return { key: key(name, 'source'), file: `/keys/issued/${name}.env` }; },
    takeKeyAway: async (name) => { sent.push(['away', name]); },
  };
  const address = 'http://127.0.0.1:8747';
  const dialog = createKeyDialog({ api, command, address, repos: () => ['octo/demo'], onError() {} });
  const made = createKeysPage({ api, dialog, command, here: { machine: 'desk', joined: null, port: 8747, keys_folder: '/keys/issued' }, address, closed: false, toast: (text) => said.push(text), onError() {} });
  byId('keys-body').replaceChildren();
  await made.load();
  return { sent, said, dialogs, body: byId('keys-body'), openNew: () => byId('new-key').listeners.click.at(-1)() };
}

test('a_key_is_made_after_what_it_could_do_was_read_and_its_name_typed', async () => {
  const { sent, dialogs, openNew } = await page();
  openNew();
  const [dialog] = dialogs;
  byId('key-name').value = 'meeting-notes';
  await click(dialog, 'Go on');
  assert.equal(sent[0][1].do, 'create');
  assert.deepEqual({ ...sent[0][1].key, expires_at: 0 }, { name: 'meeting-notes', role: 'source', source: 'meeting-notes', can: ['tasks', 'results'], expires_at: 0 });
  assert.match(dialog.textContent, /It can never approve or accept anything/);
  assert.equal(buttonOf(dialog, 'Make the key').disabled, true);
  const typed = byId('key-typed');
  for (const [text, stops] of [['meeting', true], ['meeting-notes', false]]) {
    typed.value = text;
    typed.listeners.input[0]();
    assert.equal(buttonOf(dialog, 'Make the key').disabled, stops);
  }
  await click(dialog, 'Make the key');
  // The very spec that was confirmed is sent again: the service refuses any other.
  assert.deepEqual(sent[1], ['make', sent[0][1].key, 'kc_1']);
  assert.match(dialog.textContent, /\/keys\/issued\/meeting-notes\.env/);
  assert.doesNotMatch(dialog.textContent, /lk_/);
});

test('a_confirmation_that_ran_out_leads_back_to_the_form_with_what_was_filled_in', async () => {
  const { dialogs, openNew } = await page({ fail: Object.assign(new Error(), { plain: 'This was not confirmed.' }) });
  openNew();
  byId('key-name').value = 'meeting-notes';
  await click(dialogs[0], 'Go on');
  byId('key-typed').value = 'meeting-notes';
  byId('key-typed').listeners.input[0]();
  await click(dialogs[0], 'Make the key');
  assert.equal(byId('key-name').value, 'meeting-notes');
  assert.equal(byId('key-error').textContent, 'This was not confirmed.');
});

test('replacing_says_when_the_old_one_stops', async () => {
  const { sent, dialogs, body } = await page();
  await click(body, 'Replace');
  await click(dialogs[0], 'Go on');
  assert.deepEqual(sent[0], ['ask', { do: 'rotate', name: 'home-tasks', overlap_seconds: 600 }]);
  byId('key-typed').value = 'home-tasks';
  byId('key-typed').listeners.input[0]();
  await click(dialogs[0], 'Replace the key');
  assert.deepEqual(sent[1], ['replace', 'home-tasks', 600, 'kc_1']);
});

test('taking_a_key_away_asks_once_and_then_does_it', async () => {
  const { sent, said, dialogs, body } = await page();
  await click(body, 'Take away');
  assert.deepEqual(sent, []);
  await click(dialogs[0], 'Take it away');
  assert.deepEqual([sent, said], [[['away', 'home-tasks']], ['home-tasks no longer works.']]);
});

test('lightkeepers_own_keys_have_no_press_only_the_command_of_the_host', async () => {
  const { body } = await page();
  assert.equal(all(body).filter((node) => node.nodeName === 'BUTTON' && node.textContent === 'Take away').length, 1);
  assert.match(body.textContent, /lightkeeper keys revoke desk-page/);
  assert.match(body.textContent, /<b>note<\/b>/); // text, never markup
});
