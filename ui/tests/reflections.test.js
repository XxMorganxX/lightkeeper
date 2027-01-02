// The Activity chart's water: which projects leave a stroke under which day, and where it lies.
import test from 'node:test';
import assert from 'node:assert/strict';
import { activeByDay, strokes, WATER_DEPTH } from '../web/lib/reflections.js';

const project = (name, ...at) => ({ name, marks: at.map((when) => ({ at: when })) });

test('a project has one stroke on each day it ran, however often', () => {
  const days = activeByDay([100, 200, 300], [project('web', 110, 120, 310), project('stock', 200), project('idle')]);
  assert.deepEqual(days.map((day) => day.map((one) => one.name)), [['web'], ['stock'], ['web']]);
});

test('what ran before the first day shown leaves no stroke', () => {
  assert.deepEqual(activeByDay([100], [project('web', 99)]), [[]]);
});

test('any number of strokes stays in the water, in the same places each time', () => {
  for (const count of [1, 3, 7, 30]) {
    const names = Array.from({ length: count }, (_, i) => `p${i}`);
    const placed = strokes(names);
    assert.equal(placed.length, count);
    assert.ok(placed.every((one) => one.depth > 0 && one.depth <= WATER_DEPTH && one.width > 0), String(count));
    assert.deepEqual(strokes(names), placed);
  }
});

test('a day with one project draws its stroke heavier', () => {
  assert.ok(strokes(['web'])[0].height > strokes(['web', 'stock'])[0].height);
});
