import test from 'node:test';
import assert from 'node:assert/strict';
import { fogTop, fogThick, heapPuffs, rimmed } from '../web/lib/scenery/fog_height.js';

const page = (more = {}) => ({ width: 1200, height: 900, cards: [], words: [], sidebar: null, ...more });

test('fog_is_gone_when_nothing_waits', () => assert.equal(fogThick(0), 0));

test('fog_stands_higher_the_more_waits', () => {
  const tops = [1, 4, 12, 22].map((waiting) => fogTop({ height: 900, waiting, mode: 'full', list: true }));
  assert.deepEqual(tops, [...tops].sort((a, b) => b - a));
  assert.ok(tops[0] > tops[3]);
});

test('calm_fog_keeps_to_the_foot', () => assert.ok(fogTop({ height: 900, waiting: 40, mode: 'calm', list: true }) >= 900 * 0.6));

test('no_puff_reaches_a_word', () => {
  const word = { left: 300, top: 600, right: 700, bottom: 630 };
  const puffs = heapPuffs(page({ words: [word] }), 9);
  assert.ok(puffs.length > 0);
  for (const { x, y, most } of puffs) {
    const near = Math.hypot(Math.max(word.left - x, 0, x - word.right), Math.max(word.top - y, 0, y - word.bottom));
    assert.ok(most * 1.2 + 6 <= near, `a puff at ${x},${y} reaches the word`);
  }
});

test('no_puff_starts_on_a_card_or_under_the_sidebar', () => {
  const card = { left: 400, top: 200, right: 900, bottom: 800 };
  const puffs = heapPuffs(page({ cards: [card], sidebar: { left: 0, top: 0, right: 220, bottom: 900 } }), 9);
  assert.ok(puffs.every(({ x, y }) => x >= 200 && !(x > 400 && x < 900 && y > 200 && y < 800)));
});

test('only_a_large_card_is_lapped_at_its_rim', () => {
  const large = { left: 0, top: 0, right: 300, bottom: 100 };
  assert.deepEqual(rimmed([large, { left: 0, top: 0, right: 80, bottom: 24 }]), [large]);
});
