import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readSize, sizeAfterKey, sizeCookie, toSize } from '../web/lib/side_size.js';

test('the_sidebar_is_never_narrower_than_usual_nor_more_than_three_tenths_wider', () => {
  assert.equal(toSize(0.6), 1);
  assert.equal(toSize(1.05), 1.05);
  assert.equal(toSize(1.27), 1.27);
  assert.equal(toSize(4), 1.3);
});

test('a_size_that_is_no_number_is_the_usual_size', () => {
  for (const junk of [undefined, null, '', 'wide', NaN, Infinity]) assert.equal(toSize(junk), 1);
});

test('the_size_comes_back_from_among_other_cookies', () => {
  const kept = sizeCookie(1.07).split(';')[0];
  assert.equal(readSize(`other=1; ${kept}; last=2`), 1.07);
  assert.equal(readSize('other=1.09'), 1);
});

test('arrow_keys_step_within_the_limits_and_other_keys_do_nothing', () => {
  assert.ok(sizeAfterKey(1, 'ArrowRight') > 1);
  assert.equal(sizeAfterKey(1, 'ArrowLeft'), 1);
  assert.equal(sizeAfterKey(1.3, 'ArrowRight'), 1.3);
  assert.equal(sizeAfterKey(1.3, 'Home'), 1);
  assert.equal(sizeAfterKey(1, 'End'), 1.3);
  assert.equal(sizeAfterKey(1, 'Tab'), null);
});
