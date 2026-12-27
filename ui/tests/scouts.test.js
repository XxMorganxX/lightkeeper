// The Scouts light, what counts towards its colour, and the panel behind it.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import './tiny_dom.js';
import { whenNext } from '../web/lib/format.js';
import { scoutsStatus } from '../web/lib/scouts_status.js';

const { panelBody, scoutsRow } = await import('../web/lib/scouts_light.js');

const NOW = new Date(2026, 11, 24, 12, 0).getTime() / 1000;
const HOUR = 3600;
const WORKERS = [{ machine: 'buildbox', online: true }, { machine: 'desk', online: true }];
const LEVELS = [{ key: 'weekly', every_hours: 168 }, { key: 'off', every_hours: null }];
const look = (status, fields) => ({ status, machine: 'buildbox', requested_at: NOW - 2 * HOUR, started_at: NOW - 2 * HOUR, ended_at: NOW - HOUR, note: null, ...fields });
const project = (name, fields) => ({ key: `a/${name}`, name, repo: `a/${name}`, level: 'weekly', machines: ['buildbox'], last_look: look('done'), next_look_at: NOW + 2 * HOUR, waiting: 0, held_back: false, ...fields });
const SHARED = { id: 1, name: 'Project scout', by_project: true, machine: '', enabled: true, held_back: false, waiting: 0, last_run: null, next_run_at: null };
const folder = (name, fields) => ({ id: name, name, by_project: false, machine: 'desk', enabled: true, held_back: false, waiting: 0, last_run: look('done', { machine: 'desk' }), next_run_at: NOW + 24 * HOUR, ...fields });
const status = (projects, { agents = [SHARED], workers = WORKERS, ...held } = {}) =>
  scoutsStatus({ agents, projects: { levels: LEVELS, projects }, error: null, unsupported: false, ...held }, workers, NOW);
const light = (...args) => { const { dot, words } = status(...args); return [dot, words]; };

test('green_when_all_are_up_yellow_when_some_failed_red_when_all_did', () => {
  const failed = { last_look: look('failed') };
  assert.deepEqual(light([project('one'), project('two')]), ['on', 'All 2 are up']);
  assert.deepEqual(light([project('one'), project('two', failed)]), ['lamp', '1 of 2 up']);
  assert.deepEqual(light([project('one', failed), project('two', failed)]), ['bad', 'All 2 are down']);
  assert.deepEqual(light([project('one', failed)]), ['bad', 'It is down']);
});

test('a_scout_is_down_only_when_every_machine_that_could_run_it_is_off', () => {
  const workers = [{ machine: 'buildbox', online: false }, { machine: 'desk', online: true }];
  assert.deepEqual(light([project('one'), project('two', { machines: ['buildbox', 'desk'] })], { workers }), ['lamp', '1 of 2 up']);
  const [one] = status([project('one', { next_look_at: NOW - 1 })], { workers }).scouts;
  assert.deepEqual([one.state, one.note, one.next], ['offline', 'buildbox is off', 'When buildbox is back']);
  // A machine the page has not heard of yet is not called off.
  assert.equal(light([project('one')], { workers: [] })[0], 'on');
});

test('a_look_asked_for_waits_on_the_one_machine_it_was_given_to', () => {
  const workers = [{ machine: 'buildbox', online: false }, { machine: 'desk', online: true }];
  const [one] = status([project('one', { machines: ['buildbox', 'desk'], last_look: look('queued') })], { workers }).scouts;
  assert.deepEqual([one.state, one.next], ['offline', 'When buildbox is back']);
});

test('what_is_paused_or_held_by_no_machine_is_listed_and_does_not_change_the_colour', () => {
  const none = project('none', { machines: [], last_look: null, next_look_at: null });
  const shown = status([project('one'), none]);
  assert.deepEqual([shown.dot, shown.words, shown.scouts.length], ['on', 'It is up', 2]);
  assert.deepEqual(light([none]), ['off', 'No machine can run them']);
  assert.deepEqual(light([project('one')], { agents: [{ ...SHARED, enabled: false }] }), ['off', 'Paused']);
  assert.deepEqual(light([project('one', { level: 'off' }), project('two', { level: null })]), ['off', 'None set up']);
});

test('a_look_under_way_counts_as_up_and_a_cancelled_one_is_no_failure', () => {
  const shown = status([project('one', { last_look: look('running', { started_at: NOW - 180, ended_at: null }) }), project('two', { last_look: look('cancelled') })]);
  assert.equal(shown.dot, 'on');
  assert.deepEqual([shown.scouts[0].state, shown.scouts[0].note], ['active', 'On buildbox for 3 min']);
});

test('a_failure_stays_until_a_look_works_not_until_one_is_asked_for', () => {
  const failed = { last_outcome: { status: 'failed', ended_at: NOW - HOUR, note: 'It stopped.' } };
  for (const now of ['queued', 'cancelled']) {
    const shown = status([project('one', { last_look: look(now), ...failed })]);
    assert.deepEqual([shown.dot, shown.scouts[0].note], ['bad', 'Failed 1 h ago. It stopped.'], now);
  }
  assert.equal(light([project('one', { last_look: look('cancelled'), last_outcome: { status: 'done', ended_at: 1, note: null } })])[0], 'on');
});

test('a_look_that_was_asked_for_shows_wherever_the_project_is_placed_and_though_paused', () => {
  const off = status([project('one', { level: 'off', last_look: look('running') }), project('two', { level: null, last_look: look('queued'), next_look_at: null })]);
  assert.deepEqual(off.scouts.map((scout) => [scout.state, scout.next]), [['active', ''], ['up', 'When buildbox is free']]);
  const [paused] = status([], { agents: [folder('Health', { enabled: false, last_run: look('queued', { machine: 'desk' }) })] }).scouts;
  assert.equal(paused.next, 'When desk is free');
});

test('a_scout_that_only_events_start_does_not_say_it_needs_a_press', () => {
  const next = (fields) => status([], { agents: [folder('Health', { next_run_at: null, events: ['commit'], ...fields })] }).scouts[0].next;
  assert.equal(next({}), 'When something happens there');
  assert.equal(next({ last_run: null }), 'When you press Run now'); // it has seen no repo to watch yet
});

test('a_directory_scout_stands_beside_the_project_scouts', () => {
  const shown = status([project('one')], { agents: [SHARED, folder('Health', { last_run: look('failed', { note: 'It stopped.' }) }), folder('Asked', { next_run_at: null })] });
  assert.deepEqual(shown.scouts.map((scout) => [scout.kind, scout.state, scout.next]), [['project', 'up', 'today 14:00'], ['directory', 'failed', 'tomorrow 12:00'], ['directory', 'up', 'When you press Run now']]);
  assert.equal(shown.scouts[1].note, 'Failed 1 h ago. It stopped.');
});

test('held_back_says_what_it_waits_on_and_gives_no_time', () => {
  const [one] = status([project('one', { held_back: true, waiting: 3 })]).scouts;
  assert.deepEqual([one.state, one.next, one.note], ['up', 'Held back', '3 tasks wait on you']);
  const [all] = status([project('one')], { agents: [{ ...SHARED, held_back: true, waiting: 9 }] }).scouts;
  assert.deepEqual([all.next, all.note], ['Held back', '9 tasks wait on you']);
});

test('what_cannot_be_read_is_red_and_what_is_not_read_yet_is_off', () => {
  assert.deepEqual(light([], { error: 'No answer.' }), ['bad', 'Cannot read the scouts. No answer.']);
  assert.deepEqual(light([], { error: 'Older.', unsupported: true }), ['off', 'Needs a newer service']);
  assert.deepEqual(light([], { agents: null }), ['off', 'Checking']);
});

test('the_next_time_says_the_day', () => {
  assert.equal(whenNext(NOW + HOUR, NOW), 'today 13:00');
  assert.equal(whenNext(NOW + 13 * HOUR, NOW), 'tomorrow 01:00');
  assert.match(whenNext(NOW + 72 * HOUR, NOW), /^\S+ 12:00$/);
  assert.match(whenNext(NOW + 240 * HOUR, NOW), /3.* 12:00$/);
});

const text = (nodes) => nodes.map((node) => node.textContent).join('|');

test('the_panel_lists_the_active_ones_then_when_each_other_one_is_next', () => {
  const shown = status([project('one', { last_look: look('running') }), project('two')], { agents: [SHARED, folder('Health')] });
  assert.equal(text(panelBody(shown)), 'All 3 are up|Looking nowoneOn buildbox for 2 h|Next looktwotoday 14:00Healthtomorrow 12:00Directory scout');
  assert.equal(text(panelBody(status([project('two')]))), 'It is up|Looking nowNone|Next looktwotoday 14:00');
  assert.equal(text(panelBody(status([], { error: 'x' }))), 'Cannot read the scouts. x');
});

test('the_row_shows_what_waits_to_be_decided_and_says_why_its_light_is_off', () => {
  assert.equal(scoutsRow({ status: { dot: 'lamp', words: '1 of 2 up' }, current: true, toDecide: 4 }).textContent, 'Scouts4');
  assert.equal(scoutsRow({ status: { dot: 'off', words: 'Paused' }, current: false, toDecide: 0 }).textContent, 'ScoutsPaused');
});
