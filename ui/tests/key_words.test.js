// What the API keys page says of a key, and what its form asks for (SPEC, API keys).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { doesWords, freeName, keyFacts, keyGroups, specFrom } from '../web/lib/key_words.js';

const NOW = 1_800_000_000;
const DAY = 86400;
const key = (name, role, fields = {}) => ({ name, role, machine: null, source: null, can: [], repos: null, tasks_per_day: null, expires_at: null, note: '', state: 'active', created_by: 'host', last_used_at: null, old_ends_at: null, revoked_at: null, ...fields });
const roles = [{ role: 'approver', page: false, for: 'The page.' }, { role: 'worker', page: false, for: 'One machine.' }, ...['sender', 'reader', 'source'].map((role) => ({ role, page: true, for: role }))];
const form = (fields) => specFrom({ role: 'source', name: 'home-tasks', source: '', can: ['tasks'], repos: '', tasksPerDay: '', ends: '', ...fields }, NOW);

test('a_source_key_is_said_by_what_it_was_given', () => {
  assert.equal(doesWords(key('k', 'source', { source: 'home-tasks', can: ['tasks', 'results'] }), roles), 'Sends tasks and reads what became of them, as home-tasks.');
  assert.equal(doesWords(key('k', 'worker'), roles), 'One machine.');
  assert.equal(doesWords(key('k', 'later-role'), roles), 'later-role');
});

test('facts_say_every_limit_and_when_it_was_last_used', () => {
  const facts = keyFacts(key('k', 'source', { last_used_at: NOW - 120, expires_at: NOW + 40 * DAY, repos: ['octo/demo', 'octo/tools'], tasks_per_day: 10 }), NOW);
  assert.equal(facts[0], 'Last used 2 min ago');
  assert.match(facts[1], /^Ends /);
  assert.deepEqual(facts.slice(2), ['Only for octo/demo and octo/tools', 'At most 10 new a day']);
  assert.deepEqual(keyFacts(key('k', 'reader'), NOW), ['Never used', 'No end']);
  assert.match(keyFacts(key('k', 'reader', { old_ends_at: NOW + 60 }), NOW).join(), /The key before it works until/);
});

test('lightkeepers_own_keys_stand_apart_from_yours_and_from_those_that_are_over', () => {
  const groups = keyGroups([key('desk-page', 'approver'), key('desk-cli', 'sender'), key('far-shell', 'sender', { created_by: 'desk-page' }), key('home-tasks', 'source'),
    key('old', 'source', { state: 'revoked', revoked_at: NOW }), key('older', 'source', { state: 'expired', expires_at: NOW - 5 })], roles);
  assert.deepEqual(Object.values(groups).map((keys) => keys.map((one) => one.name)), [['far-shell', 'home-tasks'], ['desk-cli', 'desk-page'], ['old', 'older']]);
});

test('a_form_asks_for_no_more_than_was_filled_in', () => {
  assert.deepEqual(form({}).spec, { name: 'home-tasks', role: 'source', source: 'home-tasks', can: ['tasks'] });
  assert.deepEqual(form({ source: 'tracker', repos: 'octo/demo, octo/tools octo/demo', tasksPerDay: '10', ends: '90' }).spec,
    { name: 'home-tasks', role: 'source', source: 'tracker', can: ['tasks'], tasks_per_day: 10, repos: ['octo/demo', 'octo/tools'], expires_at: NOW + 90 * DAY });
  // What only a source key can have is not asked for another, whatever is still in the form.
  assert.deepEqual(form({ role: 'reader', repos: 'octo/demo', tasksPerDay: '10' }).spec, { name: 'home-tasks', role: 'reader' });
  assert.deepEqual(form({ role: 'reader', reads: 'results' }).spec, { name: 'home-tasks', role: 'reader', can: ['results'] });
  assert.match(doesWords(key('k', 'reader', { can: ['results'] }), roles), /No transcripts/);
});

test('a_form_that_cannot_be_right_says_so_before_the_service_is_asked', () => {
  assert.match(form({ name: ' ' }).problem, /name/);
  assert.match(form({ name: 'Home Tasks' }).problem, /small letters/);
  assert.match(form({ can: [] }).problem, /at least one/);
  for (const tasksPerDay of ['0', '1.5', 'many']) assert.match(form({ tasksPerDay }).problem, /whole number/);
});

test('a_name_that_was_ever_used_is_not_offered_again', () => {
  assert.equal(freeName('folder', []), 'folder');
  assert.equal(freeName('folder', [{ name: 'folder', state: 'revoked' }, { name: 'folder-2' }]), 'folder-3');
});
