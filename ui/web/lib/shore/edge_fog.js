// A little fog around the borders of the shore in the sidebar. The fog that later grows
// over the page (fog.js) comes out of it. Drawn small and stretched by the page, so it costs next to
// nothing. Only drawing: it never takes a click.
import { makeBillow, makeMist, tiled } from './billow.js';
import { hexRgb, smooth } from './brushes.js';
import { LIGHT } from './light.js';

const CELL = 4; // Window pixels to a point.
const SPILL = 38; // How far past the borders it can reach, in window pixels. The page is empty there.
const DEEP = 40; // And how far in.
const ROUND = 60; // How round the corner is.
const MOST = { day: 0.72, night: 0.5 };
const DRAW_SECONDS = 1 / 12;

export function createEdgeFog(container) {
  const canvas = document.createElement('canvas');
  canvas.className = 'shore-edge';
  canvas.setAttribute('aria-hidden', 'true');
  const c = canvas.getContext('2d');
  container.append(canvas);
  let billow = null;
  let mist = null;
  let time = 0;
  let owed = DRAW_SECONDS;

  function draw(look, { left, right, top, bottom }) {
    billow ||= makeBillow();
    mist ||= makeMist();
    const width = Math.ceil((right - left + SPILL) / CELL);
    const height = Math.ceil((bottom - top + SPILL) / CELL);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      canvas.style.width = `${width * CELL}px`;
      canvas.style.height = `${height * CELL}px`;
    }
    canvas.style.left = `${left}px`;
    canvas.style.top = `${bottom - height * CELL}px`;
    const [lit, shade] = [LIGHT[look].cloud.lit, LIGHT[look].cloud.shade].map(hexRgb);
    const picture = c.createImageData(width, height);
    for (let j = 0, k = 0; j < height; j++)
      for (let i = 0; i < width; i++, k += 4) {
        const x = (i + 0.5) * CELL;
        const up = (height - j - 0.5) * CELL;
        const puff = tiled(billow, x * 0.46 + time * 1.1, -up * 0.46 + time * 0.5) * 0.65 + tiled(billow, x * 0.9 - time * 0.9 + 31, -up * 0.9 + time * 1.6 + 57) * 0.35;
        const bank = tiled(mist, x * 0.2 + time * 1.2, -up * 0.3 + 40);
        // Past the nearer border is above 0, inside it below. Puffs and banks push the fog about.
        const [east, north] = [x - (right - left) + ROUND, up - (bottom - top) + ROUND].map((v) => Math.max(0, v));
        const past = Math.sqrt(east * east + north * north) - ROUND + (0.5 - smooth(0.2, 0.8, puff)) * 34 + (0.5 - bank) * 22;
        const there = past > 0 ? smooth(SPILL * 0.55, 0, past) : smooth(-DEEP * (0.6 + bank * 0.9), 0, past);
        const ends = smooth(4, 60, up) * smooth(0, 22, (width - i - 0.5) * CELL) * smooth(0, 22, (j + 0.5) * CELL);
        const light = smooth(0.15, 0.85, puff);
        for (let channel = 0; channel < 3; channel++) picture.data[k + channel] = shade[channel] + (lit[channel] - shade[channel]) * light;
        picture.data[k + 3] = 255 * there * ends * (0.45 + bank * 0.55) * MOST[look];
      }
    c.putImageData(picture, 0, 0);
  }

  return {
    draw,
    /** Drift on, around a `{ left, right, top, bottom }` box in the window. */
    step(seconds, look, box) {
      time += seconds;
      if ((owed += seconds) < DRAW_SECONDS) return;
      owed = 0;
      draw(look, box);
    },
  };
}
