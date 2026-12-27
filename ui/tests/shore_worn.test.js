import test from 'node:test';
import assert from 'node:assert/strict';
import { createWorn } from '../web/lib/shore/worn.js';

// One cell to a pixel, so cells read as places.
const make = () => createWorn({ columns: 200, rows: 100, radius: 20 });
const size = { width: 200, height: 100 };
const at = (worn, x, y) => worn.cells[y * 200 + x];

test('one_pass_clears_the_way_the_pointer_went_and_nothing_far_from_it', () => {
  const worn = make();
  worn.wipe({ x: 40, y: 50 }, { x: 160, y: 50 }, size);
  assert.ok(at(worn, 100, 50) >= 1);
  assert.ok(at(worn, 100, 66) < 0.5);
  assert.equal(at(worn, 100, 75), 0);
});

test('a_small_move_only_thins_it', () => {
  const worn = make();
  worn.wipe({ x: 100, y: 50 }, { x: 104, y: 50 }, size);
  assert.ok(at(worn, 100, 50) > 0 && at(worn, 100, 50) < 0.5);
});

test('how_fast_the_pointer_moves_makes_no_difference', () => {
  const fast = make();
  const slow = make();
  fast.wipe({ x: 40, y: 50 }, { x: 160, y: 50 }, size);
  for (let x = 40; x < 160; x += 2) slow.wipe({ x, y: 50 }, { x: x + 2, y: 50 }, size);
  assert.ok(Math.abs(at(fast, 100, 60) - at(slow, 100, 60)) < 0.1);
});

test('it_closes_again_but_not_under_the_pointer', () => {
  const worn = make();
  worn.wipe({ x: 40, y: 50 }, { x: 160, y: 50 }, size);
  for (let i = 0; i < 600; i += 1) worn.heal(1 / 30, { x: 150, y: 50 }, size);
  assert.equal(at(worn, 60, 50), 0);
  assert.ok(at(worn, 150, 50) >= 1);
});

test('clear_forgets_what_was_wiped', () => {
  const worn = make();
  worn.wipe({ x: 40, y: 50 }, { x: 160, y: 50 }, size);
  worn.clear();
  assert.ok(worn.cells.every((v) => v === 0));
});

test('gathering_closes_a_thin_tear_sooner_than_a_wide_hole', () => {
  const worn = make();
  for (let y = 10; y < 90; y += 1) {
    worn.cells[y * 200 + 30] = 1;
    for (let x = 90; x < 150; x += 1) worn.cells[y * 200 + x] = 1;
  }
  worn.wipe({ x: 180, y: 95 }, { x: 181, y: 95 }, size);
  for (let i = 0; i < 30; i += 1) worn.gather(1 / 30);
  assert.ok(at(worn, 30, 50) < 0.4);
  assert.ok(at(worn, 120, 50) > 0.95);
});

test('gathering_takes_up_a_thin_strand_left_inside_a_hole', () => {
  const worn = make();
  for (let y = 10; y < 90; y += 1) for (let x = 60; x < 140; x += 1) worn.cells[y * 200 + x] = x === 100 ? 0 : 1;
  worn.wipe({ x: 180, y: 95 }, { x: 181, y: 95 }, size);
  for (let i = 0; i < 30; i += 1) worn.gather(1 / 30);
  assert.ok(at(worn, 100, 50) > 0.6);
});

test('the_pointer_is_inside_its_hole_and_not_at_the_edge', () => {
  const worn = make();
  worn.wipe({ x: 40, y: 50 }, { x: 120, y: 50 }, size);
  assert.ok(at(worn, 120, 50) >= 1);
  assert.equal(at(worn, 152, 50), 0);
});

const settle = (worn, seconds) => {
  for (let t = 0; t < seconds; t += 1 / 30) worn.loosen(1 / 30, size);
};

test('a_scrap_left_between_strokes_melts', () => {
  const worn = make();
  for (const y of [15, 45, 75]) worn.wipe({ x: 20, y }, { x: 180, y }, size);
  assert.ok(at(worn, 100, 30) < 0.8);
  settle(worn, 1.5);
  assert.ok(at(worn, 100, 30) >= 0.99);
});

test('one_stroke_does_not_eat_the_fog_beside_it', () => {
  const worn = make();
  worn.wipe({ x: 20, y: 50 }, { x: 180, y: 50 }, size);
  settle(worn, 20);
  assert.equal(at(worn, 100, 78), 0);
  assert.equal(at(worn, 100, 22), 0);
});

test('fog_closes_sooner_at_a_bank_than_in_the_middle_of_cleared_air', () => {
  const worn = make();
  for (let y = 10; y < 90; y += 10) worn.wipe({ x: 20, y }, { x: 180, y }, size);
  worn.cells.forEach((v, k) => (worn.cells[k] = k % 200 < 100 ? 1 : 0));
  settle(worn, 0.1);
  const [bank, middle] = [97, 40].map((x) => at(worn, x, 50));
  worn.heal(4, null, size);
  assert.ok(bank - at(worn, 97, 50) > (middle - at(worn, 40, 50)) * 1.5);
});

test('let_go_it_clears_outward_from_a_place', () => {
  const worn = make();
  for (let i = 0; i < 30; i += 1) worn.release({ x: 0, y: 50 }, 100, 1 / 30, size);
  assert.ok(at(worn, 5, 50) >= 1);
  assert.equal(at(worn, 120, 50), 0);
});
