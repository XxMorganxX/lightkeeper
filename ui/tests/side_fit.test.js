import { test } from 'node:test';
import assert from 'node:assert/strict';
import { restOf, rowsKept, sideLevels } from '../web/lib/side_fit.js';

const plain = (n) => Array(n).fill('');

test('keeps every row when nothing has to go', () => {
  assert.deepEqual(rowsKept([plain(2), plain(1)], 0), [[true, true], [true]]);
});

test('takes rows from the longest list first, from its end', () => {
  assert.deepEqual(rowsKept([plain(2), plain(4)], 2), [[true, true], [true, true, false, false]]);
});

test('keeps a row in trouble while a plain one can go', () => {
  assert.deepEqual(rowsKept([['', '', '', 'trouble']], 2), [[true, false, false, true]]);
  assert.deepEqual(rowsKept([plain(3), ['trouble']], 3), [[false, false, false], [true]]);
});

test('takes rows in trouble only when no plain row is left', () => {
  assert.deepEqual(rowsKept([['trouble', 'trouble', '']], 2), [[true, false, false]]);
});

test('never takes a pinned row', () => {
  assert.deepEqual(rowsKept([['', 'pin'], ['pin']], 9), [[false, true], [true]]);
});

test('leaves each list the rows it must still show, not counting the pinned ones', () => {
  assert.deepEqual(rowsKept([plain(3), plain(3)], 9, 1), [[true, false, false], [true, false, false]]);
  assert.deepEqual(rowsKept([['', '', 'trouble', 'pin']], 9, 1), [[false, false, true, true]]);
});

test('says how many are not shown, and how many of those are in trouble', () => {
  assert.equal(restOf(['', ''], [true, true]), null);
  assert.deepEqual(restOf(['', '', ''], [true, false, false]), { words: '2 more', trouble: false, label: '2 more' });
  assert.deepEqual(restOf(['trouble', 'trouble', ''], [true, false, false]), { words: '2 more', trouble: true, label: '2 more, 1 in trouble' });
});

test('closes up the spacing as far as it goes before it shortens a list', () => {
  assert.deepEqual(sideLevels(), [
    { fit: '', floor: null },
    { fit: 'tight', floor: null },
    { fit: 'tightest', floor: null },
    { fit: 'tightest', floor: 1 },
    { fit: 'tightest', floor: 0 },
  ]);
});
