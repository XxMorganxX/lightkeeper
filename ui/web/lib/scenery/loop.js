// The one loop all scenery moves by: a few frames a second, no more than what moves now asks for, and none while the page is hidden or not in
// focus, while motion is to be spared, or while no part says it has something moving.
import { createAwake } from '../awake.js';
import { createPace } from '../shore/pace.js';

const FRAMES = 8;
const parts = new Set();
let pace = null, awake = null, still = null, paced = 0;

const moves = (part) => { try { return part.busy(); } catch { parts.delete(part); return false; } };

const wanted = () => Math.max(0, ...[...parts].filter(moves).map((part) => part.rate?.() ?? FRAMES));

/** Starts or stops the loop. A part calls it when `busy()` or `rate()` may have changed. */
export function wake() {
  if (!pace) return;
  const rate = awake.is() && !still.matches ? wanted() : 0;
  // The next frame of a slow loop is far off: a quicker part does not wait for it.
  if (!rate || rate > paced) pace.stop();
  paced = rate;
  if (rate) pace.start();
}

function step(seconds) {
  // A long gap (a computer that slept) is not a long movement.
  const span = Math.min(seconds, 0.5);
  for (const part of parts) {
    if (!moves(part)) continue;
    try { part.step(span); } catch (err) { parts.delete(part); globalThis.console.debug('A part of the scenery stopped.', err); }
  }
  wake();
}

/** Whether nobody can be looking, once anything has joined. */
export const resting = () => Boolean(awake) && !awake.is();

/** @param part `{busy(), step(seconds), rate?()}`, the rate in frames a second. Returns a function that takes it out again. */
export function join(part) {
  if (!pace) {
    awake = createAwake({ document, window });
    awake.onChange(wake);
    still = window.matchMedia('(prefers-reduced-motion: reduce)');
    still.addEventListener('change', wake);
    pace = createPace({ rate: () => paced || FRAMES, step });
  }
  parts.add(part);
  wake();
  return () => { parts.delete(part); wake(); };
}
