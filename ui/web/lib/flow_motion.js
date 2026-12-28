// Movement on Flow that tells of a change: a boat that sails to its next step, a card that glides to its next
// column. Each says once what happened and then stops. With reduced motion, or while nobody can be looking, things
// are simply where they belong.
import { pointAt } from './flow_route.js';

const SAMPLES = 18;
const LEG_MS = 2200;
const LONGEST_MS = 5200;

export const mayMove = () => !document.hidden && document.documentElement?.dataset.resting === undefined
  && typeof matchMedia === 'function' && !matchMedia('(prefers-reduced-motion: reduce)').matches;

/** The places along a voyage, from where the boat is to where it will lie: it leaves and reaches its mooring gently. */
export function placesAlong(curves, from, to) {
  const count = curves.length * SAMPLES;
  const start = pointAt(curves[0], 0), end = pointAt(curves.at(-1), 1);
  return Array.from({ length: count + 1 }, (_, i) => {
    const [x, y] = i === count ? end : pointAt(curves[Math.floor(i / SAMPLES)], (i % SAMPLES) / SAMPLES);
    const t = i / count;
    const off = [0, 1].map((n) => (from[n] - start[n]) * Math.max(0, 1 - t * 4) + (to[n] - end[n]) * Math.max(0, t * 4 - 3));
    return [x + off[0], y + off[1]];
  });
}

export const lasts = (curves) => Math.min(LONGEST_MS, LEG_MS * curves.length);

/** Where everything with a key is now, to glide from there after it is drawn again. */
export function positions(root) {
  const found = new Map();
  for (const node of root.querySelectorAll('li[data-key]')) if (node.dataset.key !== 'rest') found.set(node.dataset.key, node.getBoundingClientRect());
  return found;
}

/** Glides each row and card from where it was; one that is new fades in. */
export function glide(root, before) {
  for (const node of root.querySelectorAll('li[data-key]')) {
    if (node.dataset.key === 'rest') continue;
    const was = before.get(node.dataset.key);
    const is = node.getBoundingClientRect();
    if (!was) { node.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500 }); continue; }
    const x = was.left - is.left, y = was.top - is.top;
    if (Math.abs(x) + Math.abs(y) < 2) continue;
    // One that changes column is on its way as long as its boat; the others only close up.
    const far = Math.abs(x) > 40;
    if (far) node.dataset.gliding = '';
    node.animate([{ transform: `translate(${x}px, ${y}px)` }, { transform: 'none' }], { duration: far ? 1500 : 450, easing: 'cubic-bezier(.45, 0, .2, 1)' })
      .finished.then(() => { delete node.dataset.gliding; }, () => {});
  }
}
