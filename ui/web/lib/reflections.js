// What the water under the Activity chart shows: one stroke for each project on each day it ran. It adds
// no figure of its own; the days come from the chart and the runs from the project rows. No DOM in here.

/** How far below the waterline a stroke may lie, in the chart's pixels. */
export const WATER_DEPTH = 64;
const FIRST_DEPTH = 8;
const GAP = 9;

/** The projects that ran on each day, by the start of each day, oldest first. */
export function activeByDay(starts, projects) {
  return starts.map((start, index) => {
    const end = starts[index + 1] ?? Infinity;
    return projects.filter((project) => project.marks.some((mark) => mark.at >= start && mark.at < end));
  });
}

// A project's stroke is cut the same way each time the page is drawn.
const seedOf = (name) => [...String(name)].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)) % 9973, 7);

/** Where each stroke of one day lies: deeper ones shorter, and closer together when there are many. */
export function strokes(names) {
  const gap = Math.min(GAP, (WATER_DEPTH - FIRST_DEPTH) / Math.max(1, names.length - 1));
  return names.map((name, index) => {
    const seed = seedOf(name);
    return { name, depth: FIRST_DEPTH + index * gap, width: Math.max(0.35, 1 - index * 0.063) * (1 - (seed % 19) / 100),
      height: names.length === 1 ? 1.9 : 1, flip: index % 2 ? -1 : 1, shift: (seed % 17) - 8, cut: seed % 3 };
  });
}
