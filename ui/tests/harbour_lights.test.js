// The Terminals map's lanterns (lib/harbour_lights.js): which light a session shows and when the water moves.
import test from 'node:test';
import assert from 'node:assert/strict';
import { lightOf, printed, stirred, calmed, reach, moving } from '../web/lib/harbour_lights.js';

test('working_is_amber_stalled_or_failed_is_red_and_the_rest_show_no_light', () => {
  assert.equal(lightOf('live'), 'amber');
  for (const state of ['stalled', 'stalling', 'bad']) assert.equal(lightOf(state), 'red');
  for (const state of ['quiet', 'starting', 'done', undefined]) assert.equal(lightOf(state), null);
});

test('only_lines_that_were_not_there_before_count_as_printed', () => {
  assert.equal(printed(null, ['a', 'b']), 0); // the first read is not news
  assert.equal(printed(['a', 'b'], ['a', 'b']), 0);
  assert.equal(printed(['a', 'b'], ['b', 'c', 'd']), 2);
});

test('printing_stirs_a_reflection_up_to_a_limit_and_it_settles_again', () => {
  assert.ok(stirred(0, 1) > 0);
  assert.equal(stirred(1.5, 10), 1.6);
  assert.ok(calmed(1, 1) < 0.5);
});

test('a_reflection_ends_at_the_foot_of_the_water_and_is_shorter_when_calm', () => {
  assert.equal(reach(600, 100, false), 250);
  assert.equal(reach(600, 100, true), 125);
  assert.equal(reach(200, 150, false), 46);
  assert.equal(reach(200, 400, false), 0);
});

test('the_water_moves_only_for_a_working_session', () => {
  assert.equal(moving([{ light: 'red' }, { light: null }]), false);
  assert.equal(moving([{ light: 'red' }, { light: 'amber' }]), true);
  assert.equal(moving([{ light: 'amber', dim: true }]), false);
});
