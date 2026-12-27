// The shore's frames: as many a second as are wanted now. Between two it asks the browser for nothing, not
// even the next animation frame, which alone costs a computer that draws in software.

const FRAME_MS = 8; // What waiting for the next animation frame adds, on average.

export function createPace({ rate, step, timers = globalThis }) {
  let running = false;
  let timer = null;
  let frame = null;
  let last = 0;
  function wait() {
    timer = timers.setTimeout(() => {
      frame = timers.requestAnimationFrame(run);
    }, Math.max(0, 1000 / rate() - FRAME_MS));
  }
  function run(now) {
    if (!running) return;
    const seconds = Math.max(0, now - last) / 1000;
    last = now;
    wait();
    step(seconds);
  }
  return {
    running: () => running,
    start() {
      if (running) return;
      running = true;
      last = timers.now ? timers.now() : performance.now();
      wait();
    },
    stop() {
      running = false;
      timers.clearTimeout(timer);
      timers.cancelAnimationFrame(frame);
    },
  };
}
