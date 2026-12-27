// The shore's frames: as many a second as are wanted now, and none between them.
import test from 'node:test';
import assert from 'node:assert/strict';

import { createPace } from '../web/lib/shore/pace.js';

/** Timers and animation frames on a clock that only moves when told to; a frame every 16 ms. */
function clock() {
  let now = 0;
  let id = 0;
  const waiting = new Map();
  const later = (at, fn) => {
    waiting.set(++id, { at, fn });
    return id;
  };
  return {
    now: () => now,
    setTimeout: (fn, ms) => later(now + ms, fn),
    clearTimeout: (n) => waiting.delete(n),
    requestAnimationFrame: (fn) => later((Math.floor(now / 16) + 1) * 16, () => fn(now)),
    cancelAnimationFrame: (n) => waiting.delete(n),
    run(ms) {
      const end = now + ms;
      for (;;) {
        const next = [...waiting].sort((a, b) => a[1].at - b[1].at)[0];
        if (!next || next[1].at > end) break;
        waiting.delete(next[0]);
        now = next[1].at;
        next[1].fn();
      }
      now = end;
    },
    pending: () => waiting.size,
  };
}

test('steps_at_the_rate_wanted_now', () => {
  const time = clock();
  let fps = 8;
  const steps = [];
  const pace = createPace({ rate: () => fps, step: (seconds) => steps.push(seconds), timers: time });
  pace.start();
  time.run(10000);
  assert.ok(steps.length >= 70 && steps.length <= 82, `about 8 a second, not ${steps.length / 10}`);
  assert.ok(Math.max(...steps) < 0.16 && Math.min(...steps) > 0.1, 'evenly');
  fps = 30;
  time.run(200); // The new rate is taken up after the frame already waited for.
  steps.length = 0;
  time.run(10000);
  assert.ok(steps.length >= 270 && steps.length <= 320, `about 30 a second, not ${steps.length / 10}`);
});

test('a_stopped_pace_leaves_nothing_waiting_and_starts_again_without_a_jump', () => {
  const time = clock();
  const steps = [];
  const pace = createPace({ rate: () => 10, step: (seconds) => steps.push(seconds), timers: time });
  pace.start();
  pace.start();
  time.run(1000);
  pace.stop();
  assert.equal(time.pending(), 0);
  assert.equal(pace.running(), false);
  steps.length = 0;
  time.run(60000);
  pace.start();
  time.run(200);
  assert.ok(steps.length >= 1 && steps[0] < 0.2);
});
