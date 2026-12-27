// Fireflies over the shore's grass and rock on a calm night. Each keeps to its own spot,
// drifts, and lights up for a moment every few seconds. A scene says where with `fireflies`: strips
// of `ground`, a line of points from left to right, and how many live on each.
import { TAU, randomFrom, rgba, smooth } from './brushes.js';

const GLOW = '#D6F27C'; // Greener than the lamp, whose colour means something on the page.
const HEART = '#FBFFDC';
const LOWEST = -2; // Heights over the ground, in picture units. Below it is on the rock's face.
const HIGHEST = 17;
const FLASH_SECONDS = 2.8;

/** The ground's height at `x`. */
function groundAt(ground, x) {
  const i = Math.max(1, ground.findIndex(([gx]) => gx >= x));
  const [[x0, y0], [x1, y1]] = [ground[i - 1], ground[i]];
  return y0 + ((y1 - y0) * (x - x0)) / (x1 - x0);
}

/** The same ones every time, so none jumps when the scene is drawn again at another size. */
export function firefliesOver(strips = [], look) {
  if (look !== 'night') return [];
  const r = randomFrom(153);
  return strips.flatMap(({ ground, count }) => {
    const from = ground[0][0];
    const step = (ground.at(-1)[0] - from) / count;
    return Array.from({ length: count }, (_, i) => {
      const x = from + (i + r()) * step; // One to each stretch, so they never bunch up.
      return {
        x,
        y: groundAt(ground, x) - (LOWEST + r() * (HIGHEST - LOWEST)),
        size: 0.75 + r() * 0.5,
        every: 5 + r() * 4,
        start: r() * 12,
        sway: r() * TAU,
        pace: 0.7 + r() * 0.6,
      };
    });
  });
}

/** Two slow waves each way, out of step, so the path never looks like a loop. */
export function placeOf({ x, y, sway, pace }, time) {
  const t = time * pace;
  return {
    x: x + 4.5 * Math.sin(t * 0.31 + sway) + 1.6 * Math.sin(t * 0.83 + sway * 2.3),
    y: y + 1.8 * Math.sin(t * 0.43 + sway * 1.7) + 0.9 * Math.sin(t * 1.07 + sway * 3.1),
  };
}

/** How bright it is, 0 to 1: quick to light, slow to fade, then dark until its next turn. */
export function glowOf({ every, start }, time) {
  const at = (time + start) % every;
  return smooth(0, 0.5, at) * smooth(FLASH_SECONDS, 0.9, at);
}

export function paintFireflies(c, flies, time) {
  c.save();
  c.globalCompositeOperation = 'lighter';
  flies.forEach((fly) => {
    const glow = glowOf(fly, time);
    if (glow < 0.02) return;
    const { x, y } = placeOf(fly, time);
    const reach = 6.5 * fly.size;
    const halo = c.createRadialGradient(x, y, 0, x, y, reach);
    halo.addColorStop(0, rgba(GLOW, 0.75 * glow));
    halo.addColorStop(0.35, rgba(GLOW, 0.22 * glow));
    halo.addColorStop(1, rgba(GLOW, 0));
    c.fillStyle = halo;
    c.fillRect(x - reach, y - reach, reach * 2, reach * 2);
    c.fillStyle = rgba(HEART, 0.9 * glow);
    c.beginPath();
    c.arc(x, y, 0.8 * fly.size, 0, TAU);
    c.fill();
  });
  c.restore();
}
