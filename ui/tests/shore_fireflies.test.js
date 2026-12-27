import { test } from 'node:test';
import assert from 'node:assert/strict';
import { firefliesOver, glowOf, placeOf } from '../web/lib/shore/fireflies.js';
import { headland } from '../web/lib/shore/headland.js';
import { harbour } from '../web/lib/shore/harbour.js';
import { storm } from '../web/lib/shore/storm.js';

const BANK = { ground: [[0, 100], [50, 90], [100, 110]], count: 6 };
const seconds = Array.from({ length: 1200 }, (_, i) => i / 10);

test('they_come_out_at_night_and_not_by_day', () => {
  assert.equal(firefliesOver([BANK], 'night').length, 6);
  assert.deepEqual(firefliesOver([BANK], 'day'), []);
});

test('the_headland_and_the_harbour_have_them_and_the_storm_does_not', () => {
  assert.ok(headland.place.fireflies.length && harbour.place.fireflies.length);
  assert.ok(headland.beyond.fireflies.length && harbour.beyond.fireflies.length);
  assert.equal(storm.place.fireflies, undefined);
  assert.deepEqual(firefliesOver(undefined, 'night'), []);
});

test('each_stays_low_over_its_own_ground', () => {
  for (const fly of firefliesOver([BANK], 'night'))
    for (const t of seconds) {
      const { x, y } = placeOf(fly, t);
      assert.ok(x > -8 && x < 108, `x ${x}`);
      assert.ok(y > 65 && y < 114, `y ${y}`);
    }
});

test('each_is_dark_most_of_the_time_and_still_lights_up', () => {
  for (const fly of firefliesOver([BANK], 'night')) {
    const lit = seconds.filter((t) => glowOf(fly, t) > 0.05).length / seconds.length;
    assert.ok(lit > 0.1 && lit < 0.6, `lit ${lit}`);
  }
});

test('a_glow_never_jumps', () => {
  for (const fly of firefliesOver([BANK], 'night'))
    for (let t = 0; t < 60; t += 1 / 30) assert.ok(Math.abs(glowOf(fly, t + 1 / 30) - glowOf(fly, t)) < 0.2);
});

test('the_ones_by_the_lighthouse_are_the_same_when_more_of_the_world_shows', () => {
  const more = { ground: [[300, 90], [400, 90]], count: 4 };
  assert.deepEqual(firefliesOver([BANK, more], 'night').slice(0, 6), firefliesOver([BANK], 'night'));
});
