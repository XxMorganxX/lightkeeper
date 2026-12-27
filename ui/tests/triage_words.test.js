// What the page says about triage in each of its modes, and the ways from one to another.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { triageModes, triageView } from '../web/lib/triage_words.js';

const NOW = 1_800_000_000;
const view = (mode, options = {}) => triageView(mode, { armed: false, armedSeconds: 6, now: NOW, ...options });
const off = { mode: 'off', set_by: null, set_at: null, release_daily_max: 5 };
const shadow = { ...off, mode: 'shadow' };
const act = { mode: 'act', set_by: 'ui-approver', set_at: NOW - 7200, release_daily_max: 5 };
// Too much of what triage started was not worth it: the service pauses it, the owner resumes it.
const paused = { ...act, misses: { window: 10, allowed: 3, settled: 9, not_worth: 4, paused: true } };
const ways = (said) => said.buttons.map((button) => [button.mode, button.label]);

test('nothing_is_said_when_the_mode_is_not_known', () => {
  assert.equal(view(null), null);
  assert.equal(view({ ...off, mode: 'full' }), null);
});

test('off_has_no_chip_and_says_that_no_model_is_asked', () => {
  const said = view(off);
  assert.equal(said.chip, null);
  assert.match(said.text, /no model/);
  assert.deepEqual(ways(said), [['shadow', 'Let it suggest']]);
});

test('suggesting_says_nothing_runs_and_can_be_let_act_or_turned_off', () => {
  const said = view(shadow);
  assert.equal(said.chip, 'Triage: suggest only');
  assert.match(said.text, /starts nothing/);
  assert.deepEqual(ways(said), [['act', 'Let it start work'], ['off', 'Turn off']]);
  assert.equal(said.note, null);
});

test('armed_it_says_what_the_second_press_does_and_that_it_never_accepts', () => {
  const said = view(shadow, { armed: true });
  assert.deepEqual(ways(said)[0], ['act', 'Confirm: let it start work']);
  assert.match(said.note, /Press again within 6 s/);
  assert.match(said.note, /up to 5 jobs a day/);
  assert.match(said.note, /never accepts a result/);
});

test('acting_says_since_when_and_by_whom_and_always_has_the_way_back', () => {
  const said = view(act);
  assert.equal(said.chip, 'Triage: may start work');
  assert.match(said.text, /up to 5 jobs a day/);
  assert.match(said.text, /by ui-approver/);
  assert.match(said.text, /2 h ago|2h ago|2 hours ago/);
  assert.match(said.text, /never accepts a result/);
  assert.deepEqual(ways(said), [['shadow', 'Suggest only'], ['off', 'Turn off']]);
});

test('paused_it_says_why_and_offers_to_act_again_in_two_presses', () => {
  const said = view(paused);
  assert.equal(said.chip, 'Triage: paused');
  assert.match(said.text, /^Paused: 4 of the last 9 it started were not worth it\./);
  assert.deepEqual(ways(said), [['act', 'Let it start work again'], ['shadow', 'Suggest only'], ['off', 'Turn off']]);
  const armed = view(paused, { armed: true });
  assert.equal(armed.buttons[0].label, 'Confirm: let it start work again');
  assert.match(armed.note, /count starts again/);
});

test('only_letting_it_act_takes_two_presses', () => {
  for (const mode of [off, shadow, act, paused]) {
    for (const button of view(mode).buttons) assert.equal(button.twice, button.mode === 'act', `${mode.mode} to ${button.mode}`);
  }
});

test('not_paused_adds_nothing_and_an_older_service_without_misses_reads_the_same', () => {
  assert.deepEqual(view({ ...paused, misses: { ...paused.misses, paused: false } }), view(act));
});

test('each_mode_says_what_it_does_and_what_triage_can_never_do', () => {
  const modes = triageModes({ ...paused, release_daily_max: 7 });
  assert.deepEqual(modes.map((one) => one.mode), ['off', 'shadow', 'act']);
  const [offWords, suggest, may] = modes.map((one) => one.lines.join(' '));
  assert.match(offWords, /nothing starts by itself/);
  assert.match(suggest, /It starts nothing/);
  assert.match(may, /up to 7 a day/);
  assert.match(may, /cannot accept, merge or publish/);
  assert.match(may, /more than 3 of the last 10/);
});

test('with no daily limit nothing names a number', () => {
  const free = { ...act, release_daily_max: null };
  assert.doesNotMatch(triageView(free, { armed: false, armedSeconds: 6, now: NOW }).text, /null|a day/);
  assert.match(triageModes(free)[2].lines[0], /no daily limit/);
});
