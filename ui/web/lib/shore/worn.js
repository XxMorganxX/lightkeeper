// Where the pointer has wiped the fog away: a coarse grid over the scene. Numbers only;
// fog.js draws it. 0 is untouched and 1 is clear; past 1, it takes a little longer to close.
const MOST = 1.3;
const ONE_PASS = 1.3; // What one straight pass does along its middle.
const LEAD = 0.5; // How far ahead of the pointer it wipes, in brush radii, so that the pointer is inside its hole and not at the edge.
const CLOSES_PER_SECOND = 0.08;
const GATHERS = 6; // How fast the fog draws together, as a rate.
const KEPT_OPEN = 1.4; // Around a resting pointer, in brush radii.

/** `radius` is the brush, in the pixels that `size` is given in. */
export function createWorn({ columns, rows, radius }) {
  const cells = new Float32Array(columns * rows);
  const before = new Float32Array(columns * rows);
  let any = false;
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

  return {
    cells,
    /** The pointer went from one `{ x, y }` to another, over a scene of `size` `{ width, height }`. */
    wipe(from, to, size) {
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
    /** The fog closes again, except around the pointer. */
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
        cells[k] = Math.max(0, cells[k] - by);
      }
    },
    clear() {
      cells.fill(0);
      any = false;
    },
  };
}
