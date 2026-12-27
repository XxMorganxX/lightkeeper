import { test } from 'node:test';
import assert from 'node:assert/strict';
import { NAMES } from '../web/lib/shore/names.js';
import { BIRDS } from '../web/lib/shore/rotation.js';
import { addLives, livesCookie, pointsFrom, readLives, secondsOut, strengthOf } from '../web/lib/shore/stamina.js';

const HOUR = 3600;

test('a_bird_grows_stronger_with_its_life_and_with_finished_work_and_never_without_end', () => {
  assert.equal(strengthOf(0, 0), 0);
  assert.ok(strengthOf(10 * HOUR, 0) > strengthOf(HOUR, 0));
  assert.ok(strengthOf(HOUR, 30) > strengthOf(HOUR, 3));
  assert.ok(strengthOf(1e9, 1e9) <= 1);
  assert.ok(secondsOut(1) > 3 * secondsOut(0));
});

test('merged_work_earns_the_most_and_unfinished_work_nothing', () => {
  const points = (...statuses) => pointsFrom(statuses.map((status) => ({ status })));
  assert.ok(points('merged') > points('in_review'));
  assert.equal(points('held', 'queued', 'running', 'failed', 'rejected'), 0);
  assert.equal(points('merged', 'merged'), 2 * points('merged'));
});

test('lives_come_back_from_the_cookie_and_junk_is_dropped', () => {
  const kept = livesCookie({ tufted: 90.4, eagle: 5 }).split(';')[0];
  assert.deepEqual(readLives(`a=1; ${kept}`), { tufted: 90 });
  assert.deepEqual(readLives('lightkeeper_bird_lives=tufted.-4_crystal.x_rosy'), {});
  assert.deepEqual(readLives(''), {});
});

test('two_windows_add_to_the_same_lives', () => {
  assert.deepEqual(addLives({ tufted: 100, rosy: 5 }, { tufted: 20, crystal: 1 }), { tufted: 120, rosy: 5, crystal: 1 });
});

test('every_bird_has_a_name_of_its_own_and_a_story_with_a_source', () => {
  const birds = Object.values(BIRDS).flatMap(({ usual, rare }) => [...usual, rare]);
  assert.deepEqual(Object.keys(NAMES).sort(), birds.sort());
  assert.equal(new Set(Object.values(NAMES).map(({ name }) => name)).size, birds.length);
  for (const { name, title, story, from } of Object.values(NAMES)) assert.ok(name && title && story.length < 160 && from);
});
