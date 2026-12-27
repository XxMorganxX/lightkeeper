// Open edge. Clouds follow the top and right of the picture. The coast runs
// uninterrupted to the left and bottom of the window. The top lifts with the rising fog.
// Drawn small and stretched by the page. Only drawing: it never takes a click.
import { makeBillow, makeMist, tiled } from './billow.js';
import { hexRgb, smooth } from './brushes.js';
import { LIGHT } from './light.js';

const CELL = 4; // Window pixels to a point.
const SPILL = 30; // How far above its place the fog can reach, in window pixels.
const WALL = 9; // How far inside its place the opening is at the right, and about half of it at the top.
const ROUND = 33; // How round its corners are, in a place tall enough for it.
const OUTWARD = 10; // How far the fog reaches from the opening over the sidebar.
const INWARD = 11; // And over the picture. Less in a low place, or fog would be all there is.
const LOW = 140; // Lower than this many pixels is low.
const DEPTH = 16; // How far in the shade of the rim falls on the world behind it.
const MOST = { day: 0.95, night: 0.48 };
const PUFFS = 0.6; // Points of the billow for each pixel: the largest puffs are some 40 pixels across.
const RELIEF = 4; // How many pixels further down a puff is looked at to tell which way it faces.
const SHADE = { day: { colour: '#2A4B70', most: 0.5 }, night: { colour: '#03070F', most: 0.7 } };
const WARM = 0.42; // How much of its light the lamp adds to the fog nearest to it.
const WARM_REACH = 90; // Over how many window pixels that fades.
const DRAW_SECONDS = 1 / 12;

/**
 * How far a place is outside the opening, in pixels: below 0 is inside it. The opening is `width` by
 * `height`, its corners `round`, with `x` from its left and `y` from its top.
 */
export function outsideOpening({ x, y }, { width, height, round }) {
  const across = Math.abs(x - width / 2) - width / 2 + round;
  const down = Math.abs(y - height / 2) - height / 2 + round;
  return Math.hypot(Math.max(0, across), Math.max(0, down)) + Math.min(0, Math.max(across, down)) - round;
}

/** How round the picture under the rim is cut, in a place of this height: as round as the opening, further out. */
export const cutRound = (height) => Math.min(ROUND + WALL, height / 2);
/** How slight the rim is around a low place, 1 being in full. */
const slightness = (height) => Math.min(1, Math.max(0.35, height / LOW));

export function createWindowFog(container) {
  const canvas = document.createElement('canvas');
  canvas.className = 'shore-edge';
  canvas.setAttribute('aria-hidden', 'true');
  const c = canvas.getContext('2d');
  container.append(canvas);
  let billow = null;
  let mist = null;
  let time = 0;
  let owed = DRAW_SECONDS;

  const puffAt = (x, up) => tiled(billow, x * PUFFS + time * 1.1, -up * PUFFS + time * 0.5) * 0.66 + tiled(billow, x * PUFFS * 1.9 - time * 0.9 + 31, -up * PUFFS * 1.9 + time * 1.4 + 57) * 0.34;

  /**
   * `box` is the shore's place in the window and `raised` how many pixels the fog has grown above
   * it. `lamp` is where the lamp is in the window, and `lean` how many pixels aside the rim is seen.
   * Above the shore's own place there is a rim only where `solidAt(x, y)` says the scene is: it is swept away with it.
   */
  function draw(look, { left, right, top, bottom }, { raised = 0, lamp = null, lean = 0, solidAt = () => 1 } = {}) {
    const width = Math.floor((right - left) / CELL);
    const height = Math.ceil((bottom - top + raised + SPILL) / CELL);
    // A resize can hide the whole sidebar between frames.
    if (!(width > 0 && height > 0 && bottom > top)) return;
    billow ||= makeBillow();
    mist ||= makeMist();
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
      canvas.style.width = `${width * CELL}px`;
      canvas.style.height = `${height * CELL}px`;
    }
    canvas.style.left = `${left}px`;
    canvas.style.top = `${bottom - height * CELL}px`;
    const { cloud } = LIGHT[look];
    const [lit, shade, warm, dark] = [cloud.lit, cloud.shade, cloud.lamp, SHADE[look].colour].map(hexRgb);
    const least = slightness(bottom - top);
    const front = top - raised;
    const open = smooth(0, 60, raised); // Once it grows, its top is the front of the fog, and the round corners are out of sight above that.
    const lip = WALL * least * 0.6; // Between its top and the opening's.
    const ceiling = front + lip - open * ROUND * 1.5; // In the window.
    const round = Math.min(ROUND, (bottom - top - lip) / 2); // The corners stay as they are while it grows.
    const high = bottom - ceiling + ROUND;
    const toSidebar = { width: right - left - WALL + ROUND, height: high, round }; // Goes on past the window's own edges, so its rim is at the top and the right.
    const picture = c.createImageData(width, height);
    const side = Math.ceil((WALL + round + DEPTH + 12) / CELL);
    for (let j = 0; j < height; j++) {
      const up = (height - j - 0.5) * CELL;
      const y = bottom - up;
      const risen = 1 - open * smooth(front + 50, front, y);
      if (risen <= 0) continue;
      const fine = least + (1 - least) * smooth(top + 10, top - 70, y); // Slight around a low place, and not above it.
      // Below the corner only the right bank can reach the picture.
      const start = y - ceiling > round + DEPTH + 12 ? Math.max(0, width - side) : 0;
      for (let i = start; i < width; i++) {
        const x = (i + 0.5) * CELL;
        const k = (j * width + i) * 4;
        const bank = tiled(mist, x * 0.3 + time * 1.2, -up * 0.36 + 40);
        const past = outsideOpening({ x: x + ROUND - lean, y: y - ceiling }, toSidebar);
        if (past < -DEPTH - 12 || past > OUTWARD + 24) continue;
        const there = y < top && raised ? risen * solidAt(left + x, y) : risen;
        if (there <= 0) continue;
        const puff = puffAt(x, up);
        // Whole along the opening's edge and less to each side of it; the puffs make its outline.
        const near = 1 - (past > 0 ? past / OUTWARD : -past / (INWARD * fine));
        const whole = near * 1.15 + (puff - 0.5) * 1.5 + (bank - 0.5) * 1.1 - 0.12;
        const within = smooth(3, 8, right - left - x); // Nothing of it reaches the page beside the sidebar.
        const fog = smooth(0, 0.85, whole) * within * there * MOST[look];
        const shaded = smooth(-DEPTH * fine, -2, past) * smooth(3, -3, past) * within * there * SHADE[look].most;
        const all = fog + shaded * (1 - fog);
        if (all <= 0) continue;
        const light = smooth(-0.1, 1, 0.1 + puff * 0.62 + (puff - puffAt(x, up - RELIEF)) * 2.2); // From above.
        const glow = lamp ? smooth(WARM_REACH, 0, Math.hypot(left + x - lamp.x, y - lamp.y)) * WARM : 0;
        for (let channel = 0; channel < 3; channel++) {
          const own = shade[channel] + (lit[channel] - shade[channel]) * light;
          picture.data[k + channel] = (Math.min(255, own + warm[channel] * glow) * fog + dark[channel] * shaded * (1 - fog)) / all;
        }
        picture.data[k + 3] = 255 * all;
      }
    }
    c.putImageData(picture, 0, 0);
  }

  return {
    draw,
    step(seconds, look, box, more, every = DRAW_SECONDS) {
      time += seconds;
      if ((owed += seconds) < every) return;
      owed = 0;
      draw(look, box, more);
    },
  };
}
