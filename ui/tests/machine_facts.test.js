import test from 'node:test';
import assert from 'node:assert/strict';
import { codexWords, loginWords, machineFacts, planWords, sharedRepos, windowWords } from '../web/lib/machine_facts.js';

const NOW = 1_800_000_000;
const DAY = 86400;
const login = (fields = {}) => ({ id: 'default', runs: true, state: 'ready', email: 'a@example.com', plan: 'max_20x', method: 'claude.ai', organization: "a@example.com's Organization", expires_at: NOW + 20 * DAY, windows: [], ...fields });

test('a working login shows its email and plan, not its personal organization', () => {
  const words = loginWords(login(), false, NOW);
  assert.deepEqual([words.name, words.title, words.detail, words.state, words.dot], ['Main login', 'a@example.com', 'Max 20x plan', 'Working', 'on']);
});

test('a team is named, so one email on two organizations can be told apart', () => {
  assert.equal(loginWords(login({ id: 'work', organization: 'Acme', plan: 'other' }), false, NOW).detail, 'Acme · Claude subscription');
});

test('an API key sign-in with no email says what it is', () => {
  const words = loginWords(login({ email: null, plan: null, organization: null, method: 'api_key', expires_at: null }), false, NOW);
  assert.equal(words.title, 'API key');
});

test('an ended sign-in that still has an email is not shown as working', () => {
  const words = loginWords(login({ state: 'expired', expires_at: NOW - DAY }), false, NOW);
  assert.deepEqual([words.state, words.dot, words.ends], ['Sign-in ended', 'bad', null]);
});

test('every state has its own words, and one not known is not called working', () => {
  const states = ['ready', 'limited', 'expired', 'signed_out', 'error', 'unknown'].map((state) => loginWords(login({ state }), false, NOW).state);
  assert.equal(new Set(states).size, 6);
  assert.equal(loginWords(login({ state: 'new' }), false, NOW).state, 'Could not check');
});

test('health from an old report is not shown as live', () => {
  const words = loginWords(login(), true, NOW);
  assert.deepEqual([words.state, words.dot], ['Working when last checked', 'off']);
});

test('a sign-in about to end says when', () => {
  assert.equal(loginWords(login({ expires_at: NOW + DAY }), false, NOW).ends, 'Sign-in ends in 24 h');
});

test('a plan window says how full it is and when it resets', () => {
  const words = windowWords({ name: 'seven_day', used: 0.66, resets_at: NOW + 3 * DAY, status: 'allowed' }, NOW);
  assert.deepEqual(words, { name: 'Week', share: 0.66, used: '66% used', resets: 'resets in 3 d', tone: null });
});

test('a nearly full window warns, a full one is bad, and the bar never overflows', () => {
  const at = (used) => windowWords({ name: 'x_y', used, resets_at: null, status: null }, NOW);
  assert.deepEqual([at(0.8).tone, at(1.3).tone, at(1.3).share, at(1.3).name], ['wait', 'bad', 1, 'x y']);
});

test('a window whose reset has passed is not shown as full', () => {
  const words = windowWords({ name: 'five_hour', used: 1, resets_at: NOW - 1, status: 'allowed' }, NOW);
  assert.deepEqual([words.share, words.used, words.tone], [0, 'reset since the last check', null]);
});

test('facts that are not known are left out', () => {
  assert.deepEqual(machineFacts({ last_seen: NOW - 60, about: null, about_at: null }, NOW), [['Last seen', '1 min ago']]);
});

test('a checkout with uncommitted worker changes says so', () => {
  const facts = Object.fromEntries(machineFacts({ last_seen: NOW, about: { commit: 'a'.repeat(40), dirty: true } }, NOW));
  assert.equal(facts.Lightkeeper, 'aaaaaaa, with local changes');
});

test('a plan is shown as named, and one Claude Code cannot name as nothing', () => {
  assert.deepEqual([planWords('team'), planWords('other'), planWords(null)], ['Team plan', null, null]);
});

test('a Codex login says what it is for, and how to sign in when it cannot be used', () => {
  const ready = codexWords({ state: 'ready', email: 'a@example.com', plan: 'plus', method: 'chatgpt', windows: [{ name: 'seven_day', used: 0.18, resets_at: null }] }, false, 1000);
  assert.deepEqual([ready.name, ready.title, ready.detail, ready.state, ready.runs, ready.windows[0].used],
    ['Codex', 'a@example.com', 'Plus plan', 'Working', false, '18% used']);
  for (const state of ['signed_out', 'expired', 'no_subscription']) {
    assert.match(codexWords({ state, windows: [] }, false).note, /codex login/, state);
  }
  assert.match(codexWords({ state: 'no_model', windows: [] }, false).note, /codex update/);
  assert.equal(codexWords({ state: 'not_installed', windows: [] }, false).title, 'No account');
  assert.equal(codexWords({ state: 'limited', windows: [] }, false).note, 'It works again when the limit resets.');
  assert.equal(codexWords({ state: 'unknown', windows: [] }, true).state, 'Could not check when last checked');
});

test('a machine that does several things at once says how many', () => {
  const fact = (sessions_at_once, has_room) => Object.fromEntries(machineFacts({ last_seen: NOW, sessions_at_once, has_room }, NOW))['At once'];
  assert.deepEqual([fact(3), fact(1), fact(undefined)], ['up to 3 sessions', undefined, undefined]);
  assert.deepEqual([fact(1000, true), fact(1000, false)], ['as many as it has room for', 'as many as it has room for, no room now']);
});

test('only repos that several machines hold can have a preferred one', () => {
  const workers = [{ machine: 'buildbox', repos: ['acme/web', 'Acme/Shop'] }, { machine: 'desk', repos: ['acme/shop', 'acme/media'] }];
  assert.deepEqual(sharedRepos(workers, { 'ACME/shop': 'desk' }), [{ repo: 'Acme/Shop', machines: ['buildbox', 'desk'], preferred: 'desk' }]);
  assert.equal(sharedRepos(workers, { 'acme/shop': 'spare' })[0].preferred, '');
  assert.deepEqual(sharedRepos([], {}), []);
});

test('a_worker_under_settings_from_before_says_so_while_it_is_on', () => {
  const said = (worker) => Object.fromEntries(machineFacts({ last_seen: NOW, ...worker }, NOW)).Settings;
  assert.match(said({ online: true, settings_current: false }), /From before/);
  for (const worker of [{ online: true, settings_current: true }, { online: true, settings_current: null }, { online: false, settings_current: false }]) assert.equal(said(worker), undefined);
});
