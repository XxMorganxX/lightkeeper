import assert from 'node:assert/strict';
import test from 'node:test';

import { fitted, resolution } from '../web/lib/scenery/coast.js';
import { heapBank, reachOver } from '../web/lib/scenery/seam.js';
import { SPARE, torn } from '../web/lib/scenery/torn.js';

const CREST = [[0, 100], [200, 60], [400, 100]];

test('a_torn_crest_spans_the_width_and_is_the_same_every_time', () => {
  const line = torn(CREST, 5, 3, 400);
  assert.equal(line[0][0], -SPARE);
  assert.ok(line.at(-1)[0] > 400 + SPARE - 3);
  assert.ok(line.every(([, y]) => y > 40 && y < 120));
  assert.deepEqual(torn(CREST, 5, 3, 400), line);
});

test('a_headland_is_laid_out_for_the_window', () => {
  const land = fitted({ crest: [[0, 900], [1440, 450]], rough: 4, foot: 900, pines: [[720, 1440]] }, 720, 450);
  assert.deepEqual(land, { crest: [[0, 450], [720, 225]], rough: 4, foot: 450, pines: [[360, 720]] });
});

test('a_sheet_of_the_window_never_holds_more_than_its_share_of_pixels', () => {
  assert.equal(resolution(800, 600, 1), 1);
  assert.equal(resolution(800, 600, 2), 1.5);
  const scale = resolution(3000, 2000, 2);
  assert.ok(3000 * scale * 2000 * scale <= 2_200_001);
});

test('the_bank_of_cloud_covers_the_whole_height', () => {
  const heap = heapBank(700, 520);
  assert.ok(heap.some(({ y }) => y < 0));
  assert.ok(heap.some(({ y }) => y > 690));
});

test('the_cloud_stops_where_the_page_begins', () => {
  assert.equal(reachOver(200, []), 47);
  assert.equal(reachOver(200, [{ left: 300 }, { left: 0 }]), 47);
  assert.equal(reachOver(200, [{ left: 224 }]), 28);
  assert.equal(reachOver(200, [{ left: 200 }]), 8);
});
