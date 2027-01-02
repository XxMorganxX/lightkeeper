// The loop, the haze, a failing part and the sweep of news, with a stand-in page.
import test from 'node:test';
import assert from 'node:assert/strict';

import { createNews } from '../web/lib/scenery/news.js';
import { createBacklogFog } from '../web/lib/scenery/backlog_fog.js';
import { createHaze } from '../web/lib/scenery/haze.js';

const page = { hidden: false, focused: true, still: false, timers: [] };
const classes = new Set();
const root = { dataset: {}, classList: { toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)), remove: (name) => classes.delete(name) } };
let modal = null, mutated = null;
globalThis.document = { get hidden() { return page.hidden; }, hasFocus: () => page.focused, documentElement: root, addEventListener() {},
  body: {}, querySelector: () => modal, querySelectorAll: () => [], getElementById: () => null };
globalThis.window = { addEventListener() {}, innerWidth: 120, innerHeight: 60,
  matchMedia: () => ({ get matches() { return page.still; }, addEventListener() {} }),
  MutationObserver: class { constructor(told) { mutated = told; } observe() {} disconnect() {} } };
const real = globalThis.setTimeout;
globalThis.cancelAnimationFrame = () => {};
const { join, wake } = await import('../web/lib/scenery/loop.js');

/** Runs `work` and counts the frames asked for in it. */
function asked(work) {
  let count = 0;
  globalThis.setTimeout = () => { count++; return 0; };
  try { work(); } finally { globalThis.setTimeout = real; }
  return count;
}

test('the_loop_stays_stopped_with_motion_spared_and_when_no_part_moves', () => {
  let busy = false;
  page.still = true;
  assert.equal(asked(() => join({ busy: () => true, step() {} })()), 0);
  page.still = false;
  assert.equal(asked(() => { join({ busy: () => busy, step() {} }); }), 0);
  assert.equal(asked(() => { busy = true; wake(); }), 1);
  busy = false;
  wake();
});

test('a_part_that_throws_when_asked_is_dropped_and_the_others_go_on', () => {
  let asks = 0;
  join({ busy: () => { asks++; throw new Error('broken'); }, step() {} });
  const leave = join({ busy: () => true, step() {} });
  wake();
  assert.equal(asks, 1);
  leave();
});

test('the_haze_comes_and_goes_with_a_modal_dialog', () => {
  const pen = { createImageData: (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }), putImageData() {} };
  const haze = createHaze({ document: globalThis.document, window: globalThis.window, look: () => 'day', wake() {},
    layer: () => ({ getContext: () => pen, remove() {} }) });
  modal = {};
  mutated();
  assert.ok(classes.has('hazy') && haze.busy());
  modal = null;
  mutated();
  assert.ok(!classes.has('hazy') && !haze.busy());
});

test('the_same_count_said_again_draws_no_fog', () => {
  let cleared = 0;
  const pen = { setTransform() {}, clearRect: () => cleared++ };
  const fog = createBacklogFog({ document: globalThis.document, window: globalThis.window, page: () => 'today', still: () => false, wake() {},
    layer: () => ({ getContext: () => pen }) });
  fog.waiting(3);
  const drawn = cleared;
  fog.waiting(3);
  fog.waiting(3);
  assert.equal(cleared, drawn);
  fog.waiting(0);
  assert.ok(fog.busy());
});

test('a_new_task_is_amber_news_and_the_first_read_is_silent', () => {
  const news = createNews();
  assert.equal(news.asked('task', [1, 2]), null);
  assert.equal(news.asked('task', [1, 2]), null);
  assert.equal(news.asked('proposal', [9]), null);
  assert.deepEqual(news.asked('task', [1, 2, 3]), { colour: 'amber', word: 'Needs you', key: 'task:3' });
  assert.equal(news.asked('task', [3]), null);
});

test('the_loop_asks_for_no_more_frames_than_the_fastest_moving_part_wants', () => {
  const delays = [];
  const count = (work) => {
    delays.length = 0;
    globalThis.setTimeout = (_, ms) => { delays.push(Math.round(ms)); return 0; };
    try { work(); } finally { globalThis.setTimeout = real; }
    return delays;
  };
  let slow, quick;
  assert.deepEqual(count(() => { slow = join({ busy: () => true, rate: () => 3, step() {} }); }), [325]);
  // A quicker part is not kept waiting for the slow one's next frame.
  assert.deepEqual(count(() => { quick = join({ busy: () => true, step() {} }); }), [117]);
  quick();
  slow();
});
