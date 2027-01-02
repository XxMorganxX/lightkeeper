import assert from 'node:assert/strict';
import test from 'node:test';

import { setUpScenery } from '../web/lib/scenery/scenery.js';

test('with_scenery_off_or_unset_nothing_is_set_up_or_touched', () => {
  const untouched = new Proxy({}, { get: () => { throw new Error('read'); } });
  for (const scenery of ['off', undefined]) {
    globalThis.document = { documentElement: { dataset: { scenery } } };
    assert.equal(setUpScenery({ lamp: () => null, document: untouched, window: untouched }), null);
  }
  delete globalThis.document;
});

test('a_part_that_throws_from_a_hook_is_left_out_and_the_page_goes_on', () => {
  // A stand-in that answers to anything: every call gives it back again.
  const any = new Proxy(function () {}, { get: (_, key) => (key === Symbol.toPrimitive ? () => 0 : key === 'then' ? undefined : any),
    apply: () => any, construct: () => any, set: () => true });
  const left = [], debug = console.debug;
  console.debug = (what) => left.push(what);
  globalThis.document = { documentElement: { dataset: { scenery: 'full' } } };
  try {
    const scenery = setUpScenery({ lamp: () => null, document: any, window: any });
    const before = left.length;
    scenery.news(null); // Not a list of runs: whoever reads it throws.
    assert.equal(left.length, before + 1);
    scenery.news(null);
    assert.equal(left.length, before + 1); // It is gone, not asked again.
    scenery.waiting(2);
  } finally {
    console.debug = debug;
    delete globalThis.document;
  }
});
