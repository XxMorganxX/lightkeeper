// Where the pointer has wiped the fog away: a coarse grid over the scene. Numbers only;
// fog.js draws it. 0 is untouched and 1 is clear; past 1, it takes a little longer to close.
import { smooth } from './brushes.js';

const MOST = 1.3;
const ONE_PASS = 1.3; // What one straight pass does along its middle.
const LEAD = 0.5; // How far ahead of the pointer it wipes, in brush radii, so that the pointer is inside its hole and not at the edge.
const CLOSES_PER_SECOND = 0.08;
const GATHERS = 6; // How fast the fog draws together, as a rate.
const KEPT_OPEN = 1.4; // Around a resting pointer, in brush radii.
const AROUND = 0.77; // How far off counts as around a place, in brush radii.
const LOOSE = { from: 0.42, all: 0.65, rate: 2.5 }; // How clear it must be around fog for it to come loose, and how fast it then melts.
const FRESH_SECONDS = 1.5; // For how long after a stroke fog comes loose. Always, and one hole would eat all of it.
const SHELTER = { from: 0.45, all: 0.9, most: 0.7 }; // How clear it must be around cleared air for it to close slower, and how much slower.
const RELEASE = { rate: 5, soft: 120 }; // How fast fog goes once it is let go, and over how many pixels that begins.

/** `radius` is the brush, in the pixels that `size` is given in. */
export function createWorn({ columns, rows, radius }) {
  const cells = new Float32Array(columns * rows);
  const before = new Float32Array(columns * rows);
  const around = new Float32Array(columns * rows); // How clear it is around each place.
  const sums = new Float32Array(Math.max(columns, rows) + 1);
  let any = false;
  let fresh = 0; // 1 at a stroke, and 0 a moment after it.
  const perPixel = ONE_PASS / ((4 / 3) * radius); // The brush is 1 - r², whose middle line sums to 4/3 radii.

  function dab({ x, y }, amount, { width, height }) {
    const wide = width / columns;
    const high = height / rows;
    const [left, right] = [x - radius, x + radius].map((v) => Math.min(columns, Math.max(0, Math.round(v / wide))));
    const [top, bottom] = [y - radius, y + radius].map((v) => Math.min(rows, Math.max(0, Math.round(v / high))));
    for (let j = top; j < bottom; j++)
      for (let i = left; i < right; i++) {
        const far = (((i + 0.5) * wide - x) ** 2 + ((j + 0.5) * high - y) ** 2) / radius ** 2;
        if (far < 1) cells[j * columns + i] = Math.min(MOST, cells[j * columns + i] + amount * (1 - far));
      }
    any = true;
  }

  /** The mean of each line of `around`, over `reach` cells to each side. */
  function spread(lines, nextLine, count, next, reach) {
    for (let line = 0; line < lines; line++) {
      const start = line * nextLine;
      for (let i = 0; i < count; i++) sums[i + 1] = sums[i] + around[start + i * next];
      for (let i = 0; i < count; i++) {
        const from = Math.max(0, i - reach);
        const to = Math.min(count, i + reach + 1);
        around[start + i * next] = (sums[to] - sums[from]) / (to - from);
      }
    }
  }

  return {
    cells,
    /** The pointer went from one `{ x, y }` to another, over a scene of `size` `{ width, height }`. */
    wipe(from, to, size) {
      fresh = 1;
      const length = Math.hypot(to.x - from.x, to.y - from.y);
      const steps = Math.ceil(length / (radius / 4));
      const ahead = (LEAD * radius) / (length || 1);
      for (let k = 0; k < steps; k++) {
        const t = (k + 0.5) / steps + ahead;
        dab({ x: from.x + (to.x - from.x) * t, y: from.y + (to.y - from.y) * t }, (length / steps) * perPixel, size);
      }
    },
    any: () => any,
    /** The holes drift with the fog, `flow(from, to)`, but the one under the pointer stays open. */
    carry(flow, pointer, { width, height }) {
      if (!any) return;
      before.set(cells);
      flow(before, cells);
      if (!pointer) return;
      for (let k = 0; k < cells.length; k++) {
        if (before[k] <= cells[k]) continue;
        const x = (((k % columns) + 0.5) * width) / columns;
        const y = ((Math.floor(k / columns) + 0.5) * height) / rows;
        if (Math.hypot(x - pointer.x, y - pointer.y) < radius) cells[k] = before[k];
      }
    },
    /** The fog holds together: thin tears close and thin strands go back into the whole. */
    gather(seconds) {
      if (!any) return;
      before.set(cells);
      const share = (1 - Math.exp(-GATHERS * seconds)) / 4;
      for (let j = 1; j < rows - 1; j++)
        for (let i = 1, k = j * columns + 1; i < columns - 1; i++, k++)
          cells[k] += (before[k - 1] + before[k + 1] + before[k - columns] + before[k + columns] - 4 * before[k]) * share;
    },
    /** Scraps left between strokes come loose and melt, for a moment after a stroke. */
    loosen(seconds, { width, height }) {
      if (!any) return;
      for (let k = 0; k < cells.length; k++) around[k] = Math.min(1, cells[k]);
      for (let round = 0; round < 2; round++) {
        spread(rows, columns, columns, 1, Math.round((radius * AROUND * columns) / width));
        spread(columns, 1, rows, columns, Math.round((radius * AROUND * rows) / height));
      }
      if (!(fresh = Math.max(0, fresh - seconds / FRESH_SECONDS))) return;
      for (let k = 0; k < cells.length; k++)
        if (cells[k] < 1 && around[k] > LOOSE.from) cells[k] = Math.min(1, cells[k] + smooth(LOOSE.from, LOOSE.all, around[k]) * LOOSE.rate * fresh * seconds);
    },
    /** All the fog within `far` pixels of a place goes. */
    release({ x, y }, far, seconds, { width, height }) {
      any = true;
      for (let k = 0; k < cells.length; k++) {
        const away = Math.hypot((((k % columns) + 0.5) * width) / columns - x, ((Math.floor(k / columns) + 0.5) * height) / rows - y);
        if (away < far) cells[k] = Math.min(MOST, cells[k] + Math.min(1, (far - away) / RELEASE.soft) * RELEASE.rate * seconds);
      }
    },
    /** The fog closes again, except around the pointer, and from its banks inwards. */
    heal(seconds, pointer, { width, height }) {
      if (!any) return;
      any = false;
      const by = seconds * CLOSES_PER_SECOND;
      for (let k = 0; k < cells.length; k++) {
        if (!cells[k]) continue;
        any = true;
        const x = (((k % columns) + 0.5) * width) / columns;
        const y = ((Math.floor(k / columns) + 0.5) * height) / rows;
        if (pointer && Math.hypot(x - pointer.x, y - pointer.y) < radius * KEPT_OPEN) continue;
        cells[k] = Math.max(0, cells[k] - by * (1 - SHELTER.most * smooth(SHELTER.from, SHELTER.all, around[k])));
      }
    },
    clear() {
      cells.fill(0);
      around.fill(0);
      fresh = 0;
      any = false;
    },
  };
}
