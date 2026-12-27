import { test } from 'node:test';
import assert from 'node:assert/strict';
import '../web/zone_places.js';
import '../web/daylight.js';

const { lookAt } = globalThis.lightkeeperDaylight;
const at = (iso, zone) => lookAt(new Date(iso), zone);

// Published times, with ten minutes of room on each side.
test('new_york_in_december_turns_at_its_sunrise_and_sundown', () => {
  assert.equal(at('2026-12-21T07:06:00-05:00', 'America/New_York'), 'night'); // sunrise 7:16
  assert.equal(at('2026-12-21T07:26:00-05:00', 'America/New_York'), 'day');
  assert.equal(at('2026-12-21T16:21:00-05:00', 'America/New_York'), 'day'); // sundown 4:31
  assert.equal(at('2026-12-21T16:41:00-05:00', 'America/New_York'), 'night');
});

test('sundown_moves_with_the_season', () => {
  assert.equal(at('2026-06-21T20:20:00-04:00', 'America/New_York'), 'day'); // sundown 8:31
  assert.equal(at('2026-06-21T20:42:00-04:00', 'America/New_York'), 'night');
});

test('it_is_worked_out_for_the_readers_zone_not_the_servers', () => {
  const moment = '2026-03-20T22:00:00Z';
  assert.equal(at(moment, 'America/Los_Angeles'), 'day');
  assert.equal(at(moment, 'Europe/London'), 'night');
  assert.equal(at(moment, 'Australia/Sydney'), 'day'); // nine in the morning
});

test('far_north_the_sun_may_not_rise_or_set_at_all', () => {
  assert.equal(at('2026-12-21T12:00:00+01:00', 'Arctic/Longyearbyen'), 'night');
  assert.equal(at('2026-06-21T00:00:00+02:00', 'Arctic/Longyearbyen'), 'day');
});

test('every_zone_this_runtime_can_report_has_a_place', () => {
  const placed = new Set(Object.entries(globalThis.lightkeeperZonePlaces).flatMap(([region, list]) => list.map((entry) => `${region}/${entry.split(' ')[0]}`)));
  const cities = Intl.supportedValuesOf('timeZone').filter((zone) => zone.includes('/') && !zone.startsWith('Etc/'));
  assert.deepEqual(cities.filter((zone) => !placed.has(zone)), []);
});

test('an_unknown_zone_falls_back_to_seven_to_seven', () => {
  assert.equal(lookAt(new Date(2026, 5, 1, 6, 59), 'UTC'), 'night');
  assert.equal(lookAt(new Date(2026, 5, 1, 7, 0), 'Mars/Olympus'), 'day');
  assert.equal(lookAt(new Date(2026, 5, 1, 19, 0), ''), 'night');
});
