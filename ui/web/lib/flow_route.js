// The shape of a track on Flow's chart (lib/flow_chart.js): where its steps lie and the ways between them, as
// curves. Plain numbers for a chart that is `width` wide, in pixels.

export const HEIGHT = 196;
const BASE = 116; // the middle of the channel
const SWAY = 9; // how far a step lies above or below it, in turn
const BACK = 30; // what a way back bends towards
const NARROW = 640; // as in flow.css
const BOAT = 42;
const ROWS = 2;
const ROW_HEIGHT = 34;

/** Between two columns, the same as in flow.css. */
export const gapFor = (width) => (width < NARROW ? 6 : 34);

/** Each step of the track and its end, left to right: `{key, x, y}`. `spacing` is from one to the next. */
export function stationsOf(track, width) {
  const keys = [...track.steps.map((step) => step.key), track.ends.key];
  const gap = gapFor(width);
  const column = (width - gap * (keys.length - 1)) / keys.length;
  return { spacing: column + gap, stations: keys.map((key, i) => ({ key, x: column / 2 + i * (column + gap), y: BASE + (i % 2 ? SWAY : -SWAY) })) };
}

/** The curves of a track by the way they go, `from>to`: four points each. `line` is where waiting work comes from. */
export function curvesOf(track, width) {
  const { stations } = stationsOf(track, width);
  const at = new Map(stations.map((one) => [one.key, one]));
  const along = (a, b) => [[a.x, a.y], [(a.x + b.x) / 2, a.y], [(a.x + b.x) / 2, b.y], [b.x, b.y]];
  const curves = new Map();
  let before = { key: 'line', x: -30, y: BASE };
  for (const one of stations) { curves.set(`${before.key}>${one.key}`, along(before, one)); before = one; }
  for (const [from, to] of track.back) {
    const a = at.get(from), b = at.get(to), lean = (a.x - b.x) * 0.12;
    curves.set(`${from}>${to}`, [[a.x, a.y], [a.x - lean, BACK], [b.x + lean, BACK], [b.x, b.y]]);
  }
  return curves;
}

const round = (n) => Math.round(n * 10) / 10;
export const pathOf = ([a, b, c, d]) => `M${round(a[0])} ${round(a[1])}C${round(b[0])} ${round(b[1])} ${round(c[0])} ${round(c[1])} ${round(d[0])} ${round(d[1])}`;

export function pointAt([a, b, c, d], t) {
  const s = 1 - t;
  return [0, 1].map((i) => s * s * s * a[i] + 3 * s * s * t * b[i] + 3 * s * t * t * c[i] + t * t * t * d[i]);
}

/**
 * The curves from one step to another, for a boat to follow: the one way there is, or step by step along the
 * channel when the page missed some of them. Null when there is none.
 */
export function voyage(track, width, from, to) {
  const curves = curvesOf(track, width);
  if (curves.has(`${from}>${to}`)) return [curves.get(`${from}>${to}`)];
  const order = ['line', ...track.steps.map((step) => step.key), track.ends.key];
  const a = order.indexOf(from), b = order.indexOf(to);
  if (a < 0 || b <= a) return null;
  return order.slice(a, b).map((key, i) => curves.get(`${key}>${order[a + i + 1]}`));
}

/** Where the boats of one step lie, from its middle: rows of as many as fit. Those over `shown` have no place. */
export function moorings(count, spacing) {
  const perRow = Math.max(1, Math.floor((spacing - 8) / BOAT));
  const shown = Math.min(count, perRow * ROWS);
  return Array.from({ length: shown }, (_, i) => {
    const row = Math.floor(i / perRow);
    const inRow = Math.min(perRow, shown - row * perRow);
    return { x: ((i % perRow) - (inRow - 1) / 2) * BOAT, y: row ? -row * ROW_HEIGHT : 0 };
  });
}
