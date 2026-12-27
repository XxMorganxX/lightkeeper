import test from 'node:test';
import assert from 'node:assert/strict';
import { areaBox, columnArea, extendedArea, isNearExtension } from '../web/lib/shore/extent.js';

const home = { left: 0, right: 222, top: 600, bottom: 759, width: 222 };
const grown = { left: 0, right: 577, top: 346, bottom: 759 };
const near = (x, y) => isNearExtension({ x, y }, home, grown, 28);

const beyond = { width: 640, top: -134, wide: true };

test('shows_all_of_the_larger_world_when_the_window_has_room', () => {
  assert.deepEqual(extendedArea(home, { width: 1440 }, beyond, 2.8), beyond);
});

test('the_scale_limits_how_much_more_is_shown', () => {
  assert.equal(extendedArea(home, { width: 1440 }, beyond, 2).width, 464);
});

test('a_narrow_window_crops_the_right_and_a_short_one_the_top', () => {
  const narrow = extendedArea(home, { width: 900 }, beyond, 2.8);
  assert.ok(Math.abs(areaBox(home, narrow).right - 540) < 0.01);
  const short = extendedArea({ ...home, top: 141, bottom: 300 }, { width: 1440 }, beyond, 2.8);
  assert.ok(Math.abs(areaBox({ ...home, bottom: 300 }, short).top - 16) < 0.01);
});

test('it_never_shows_less_than_the_sidebar_does', () => {
  assert.equal(extendedArea(home, { width: 300 }, beyond, 2.8), null);
  assert.equal(extendedArea({ ...home, bottom: 60 }, { width: 1440 }, beyond, 2.8).top, 0);
});

test('the_sidebar_part_stays_where_it_is_and_the_size_it_is', () => {
  const box = areaBox(home, beyond);
  const unit = (box.right - box.left) / beyond.width;
  assert.equal(unit, home.width / 232);
  assert.equal(box.left, home.left);
  assert.equal(box.bottom, home.bottom);
});

test('kept_in_the_sidebar_it_is_as_wide_as_it_and_goes_to_the_top_of_the_window', () => {
  const box = areaBox(home, columnArea(home));
  assert.equal(box.left, home.left);
  assert.ok(Math.abs(box.right - home.right) < 0.01);
  assert.ok(Math.abs(box.top) < 0.01);
  assert.equal(box.bottom, home.bottom);
});

test('there_is_no_room_in_a_sidebar_the_scene_fills_already', () => {
  assert.equal(columnArea({ ...home, top: 0, bottom: 150 }), null);
});

test('the_pointer_over_the_usual_space_leaves_it_extended', () => {
  assert.equal(near(110, 700), false);
  assert.equal(near(221, 601), false);
});

test('the_pointer_on_or_close_to_the_extended_space_collapses_it', () => {
  assert.equal(near(400, 700), true);
  assert.equal(near(100, 500), true);
  assert.equal(near(577 + 20, 500), true);
  assert.equal(near(300, 346 - 20), true);
});

test('the_pointer_further_away_leaves_it_extended', () => {
  assert.equal(near(577 + 40, 500), false);
  assert.equal(near(300, 346 - 40), false);
});

test('the_foot_of_the_sidebar_under_the_usual_space_is_not_near', () => {
  assert.equal(near(60, 775), false);
});
