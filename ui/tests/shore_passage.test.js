import test from 'node:test';
import assert from 'node:assert/strict';
import { birdShows } from '../web/lib/shore/passage.js';

const beyond = { width: 640, top: -134, wide: true };

test('a_bird_over_the_sidebar_part_is_solid_at_any_size', () => {
  for (const reach of [0, 0.3, 0.7, 1]) for (const x of [0, 120, 214]) assert.equal(birdShows({ x: x, y: 100 }, reach, beyond), 1);
});

test('a_bird_past_the_sidebar_part_comes_and_goes_with_the_scenery', () => {
  assert.equal(birdShows({ x: 400, y: 100 }, 0, beyond), 0);
  assert.equal(birdShows({ x: 400, y: 100 }, 1, beyond), 1);
});

test('a_bird_leaves_the_extended_scene_through_thin_air', () => {
  assert.equal(birdShows({ x: 640, y: 100 }, 1, beyond), 0);
});

test('a_bird_never_blinks_as_it_crosses_the_sidebar_edge', () => {
  let last = birdShows({ x: 210, y: 100 }, 0.5, beyond);
  for (let x = 210; x < 260; x += 0.5) {
    const now = birdShows({ x: x, y: 100 }, 0.5, beyond);
    assert.ok(Math.abs(now - last) < 0.08);
    last = now;
  }
});

test('a_bird_is_not_seen_where_the_scene_has_not_grown_to', () => {
  assert.equal(birdShows({ x: 560, y: 60 }, 0.5, beyond), 0);
  assert.equal(birdShows({ x: 260, y: 100 }, 0.6, beyond), 1);
  assert.equal(birdShows({ x: 100, y: -110 }, 0.5, beyond), 0);
});

test('kept_in_the_sidebar_a_bird_shows_as_high_as_the_scenery_has_come_and_right_up_to_its_edge', () => {
  const column = { width: 232, top: -640, wide: true, column: true };
  assert.equal(birdShows({ x: 120, y: 100 }, 0, column), 1);
  assert.equal(birdShows({ x: 120, y: -400 }, 0.3, column), 0);
  assert.equal(birdShows({ x: 231, y: -400 }, 1, column), 1);
});
