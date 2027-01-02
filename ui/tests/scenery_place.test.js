import assert from 'node:assert/strict';
import test from 'node:test';

import { createPlace, distanceMap } from '../web/lib/scenery/place.js';

test('distance_is_zero_inside_a_box_and_grows_outside_it', () => {
  const map = distanceMap(200, 100, [{ left: 0, top: 0, right: 50, bottom: 50 }], 10);
  assert.equal(map.at(25, 25), 0);
  assert.equal(map.at(85, 25), 35);
});

test('the_nearest_box_counts', () => {
  const map = distanceMap(200, 100, [{ left: 0, top: 0, right: 20, bottom: 100 }, { left: 180, top: 0, right: 200, bottom: 100 }], 10);
  assert.equal(map.at(165, 55), 15);
});

test('with_no_boxes_everywhere_is_far', () => {
  assert.equal(distanceMap(100, 100, [], 10).at(5, 5), Infinity);
});

test('what_is_put_away_while_scrolling_shows_again_even_when_nothing_moved', () => {
  const marks = new Set(), heard = {};
  let due = null, told = 0;
  const document = { hidden: false, getElementById: () => null, querySelector: () => null, addEventListener() {},
    documentElement: { setAttribute: (name) => marks.add(name), removeAttribute: (name) => marks.delete(name) } };
  const window = { innerWidth: 800, innerHeight: 600, addEventListener: (type, then) => { heard[type] = then; },
    setTimeout: (then) => { due = then; return 1; }, clearTimeout() {} };
  createPlace({ document, window, changed: () => told++ });
  for (let turn = 0; turn < 2; turn++) {
    heard.scroll();
    assert.ok(marks.has('data-scrolling'));
    due();
    assert.ok(!marks.has('data-scrolling'));
  }
  assert.equal(told, 1); // The second read found everything where it was.
});
