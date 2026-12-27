import test from 'node:test';
import assert from 'node:assert/strict';
import { createIdleGrowth, createTimeAway, reachFor } from '../web/lib/shore/idle_growth.js';

const make = () => createIdleGrowth({ waitSeconds: 45, growSeconds: 180 });
const run = (growth, seconds, state = {}) => {
  let grown = null;
  for (let t = 0; t < seconds; t += 0.5) grown = growth.step(0.5, { used: false, held: false, ...state });
  return grown;
};

test('it_stays_small_until_the_wait_is_over', () => {
  const growth = make();
  assert.equal(run(growth, 44.5), null);
  assert.equal(run(growth, 0.5), 0);
});

test('it_grows_exponentially_from_a_slow_start', () => {
  const growth = make();
  const sizes = [run(growth, 45), run(growth, 45), run(growth, 45), run(growth, 45), run(growth, 45)];
  const added = sizes.slice(1).map((size, i) => size - sizes[i]);
  assert.ok(added[0] < 0.05);
  const ratios = added.slice(1).map((more, i) => more / added[i]);
  ratios.forEach((ratio) => assert.ok(ratio > 2 && Math.abs(ratio - ratios[0]) < 1e-6));
});

test('it_stays_at_its_largest', () => {
  const growth = make();
  assert.equal(run(growth, 225), 1);
  assert.equal(run(growth, 600), 1);
});

test('use_of_that_part_of_the_page_starts_the_wait_again', () => {
  const growth = make();
  run(growth, 100);
  assert.equal(run(growth, 0.5, { used: true }), null);
  assert.equal(run(growth, 44.5), null);
});

test('it_neither_grows_nor_goes_back_while_held', () => {
  const growth = make();
  const before = run(growth, 135);
  assert.equal(run(growth, 300, { held: true }), before);
  assert.ok(run(growth, 9) > before);
});

test('use_counts_even_while_held', () => {
  const growth = make();
  run(growth, 135);
  assert.equal(run(growth, 0.5, { used: true, held: true }), null);
});

test('it_starts_at_the_sidebar_edge_and_ends_all_the_way_out', () => {
  assert.equal(reachFor(0, 0.36), 0.36);
  assert.equal(reachFor(1, 0.36), 1);
  assert.ok(reachFor(0.5, 0.36) > 0.36 && reachFor(0.5, 0.36) < 1);
});

const awayClock = () => {
  const page = { now: 0, focused: true };
  return { page, away: createTimeAway({ now: () => page.now, hasFocus: () => page.focused }) };
};

test('there_is_no_time_away_while_the_app_is_in_focus', () => {
  const { page, away } = awayClock();
  page.now = 5000;
  assert.equal(away.take(), 0);
});

test('time_away_counts_even_when_no_frame_was_drawn', () => {
  const { page, away } = awayClock();
  page.focused = false;
  away.leave();
  page.now = 90000;
  page.focused = true;
  assert.equal(away.take(), 90);
  page.now = 95000;
  assert.equal(away.take(), 0);
});

test('time_away_is_counted_once_when_frames_go_on', () => {
  const { page, away } = awayClock();
  page.focused = false;
  away.leave();
  page.now = 1000;
  assert.equal(away.take(), 1);
  page.now = 1500;
  assert.equal(away.take(), 0.5);
});

test('a_page_that_opens_out_of_focus_is_away_from_the_start', () => {
  const page = { now: 0 };
  const away = createTimeAway({ now: () => page.now, hasFocus: () => false });
  page.now = 2000;
  assert.equal(away.take(), 2);
});
