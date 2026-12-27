import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BIRDS, SCENE_ORDER, nextBird, sceneAt } from '../web/lib/shore/rotation.js';
import { SPECIES } from '../web/lib/shore/birds.js';

/** Random numbers handed out in order. */
const dice = (...rolls) => () => rolls.shift();

test('each_scene_has_its_hour_and_the_three_come_round_again', () => {
  const hour = 3600000;
  const start = 480000 * hour;
  assert.equal(sceneAt(start, 60), sceneAt(start + hour - 1, 60));
  assert.deepEqual(new Set([0, 1, 2].map((n) => sceneAt(start + n * hour, 60))), new Set(SCENE_ORDER));
  assert.equal(sceneAt(start, 60), sceneAt(start + 3 * hour, 60));
});

test('day_and_night_share_no_birds_and_every_bird_can_be_drawn', () => {
  const list = ({ usual, rare }) => [...usual, rare];
  const all = [...list(BIRDS.day), ...list(BIRDS.night)];
  assert.equal(new Set(all).size, 8);
  all.forEach((bird) => assert.ok(SPECIES[bird], bird));
});

test('a_usual_bird_is_not_doubled_while_another_is_away', () => {
  for (const roll of [0, 0.5, 0.99]) assert.equal(nextBird('day', ['snowball', 'snowdown'], 0, dice(0.9, roll)), 'fledgling');
});

test('the_rare_bird_comes_only_on_a_roll_under_its_chance', () => {
  assert.equal(nextBird('day', [], 0.002, dice(0.0019)), 'rosy');
  assert.equal(nextBird('night', [], 0.002, dice(0.0019)), 'crystal');
  assert.notEqual(nextBird('night', [], 0.002, dice(0.002, 0)), 'crystal');
});

test('the_rare_bird_is_never_here_twice', () => {
  assert.notEqual(nextBird('night', ['crystal'], 1, () => 0), 'crystal');
});
