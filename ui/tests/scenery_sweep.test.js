// The sweep of a piece of news: how long it moves, and that no frame reads the page.
import test from 'node:test';
import assert from 'node:assert/strict';

import { createLamp } from '../web/lib/scenery/lamp.js';

test('a_sweep_ends_by_itself_and_reads_no_layout_in_its_frames', () => {
  let reads = 0;
  const pen = new Proxy({}, { get: (held, name) => held[name] ?? (() => ({ addColorStop() {}, data: new Uint8ClampedArray(4 * 500 * 300) })), set: (held, name, value) => { held[name] = value; return true; } });
  const canvas = () => ({ style: {}, getContext: () => pen, remove() {} });
  const row = { dataset: {}, getClientRects: () => { reads++; return [1]; }, getBoundingClientRect: () => { reads++; return { left: 0, top: 0, width: 10, height: 10 }; } };
  const document = { createElement: canvas, getElementById: () => null, querySelectorAll: (what) => (what.includes(':not') ? [row] : []), querySelector: () => null };
  const window = { innerWidth: 100, innerHeight: 100, setInterval: () => 1, clearInterval() {}, clearTimeout() {}, setTimeout: () => 1, Path2D: class { rect() {} } };
  globalThis.document = document;
  const lamp = createLamp({ document, window, layer: canvas, lamp: () => ({ x: 5, y: 5 }), look: () => 'night', mode: () => 'full', page: () => 'today', still: () => false, wake() {}, places: () => ({ cards: [] }) });
  lamp.asks('task', [1]);
  lamp.asks('task', [1, 2]);
  assert.ok(lamp.busy());
  lamp.step(1);
  const before = reads;
  for (let i = 0; i < 8; i++) lamp.step(0.125);
  assert.equal(reads, before);
  lamp.step(3);
  assert.ok(!lamp.busy());
});
