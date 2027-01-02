import assert from 'node:assert/strict';
import test from 'node:test';

import { aimAt, seenCards } from '../web/lib/scenery/lamp.js';

const box = (left, top, right, bottom) => ({ left, top, right, bottom });

test('the_beam_aims_at_the_title_side_of_a_row', () => {
  assert.equal(aimAt({ x: 0, y: 100 }, { left: 100, width: 100, top: 90, height: 20 }), 0);
});

test('a_card_that_something_else_covers_gets_no_lit_edge', () => {
  const row = box(0, 0, 200, 80), covered = box(300, 0, 640, 40), pane = box(280, 0, 1000, 600);
  const hit = (x) => (x < 200 ? box(20, 30, 180, 50) : pane);
  assert.deepEqual(seenCards([row, covered, pane], hit), [row, pane]);
});

test('a_card_with_nothing_at_its_middle_gets_no_lit_edge', () => {
  assert.deepEqual(seenCards([box(0, 0, 100, 50)], () => null), []);
});
