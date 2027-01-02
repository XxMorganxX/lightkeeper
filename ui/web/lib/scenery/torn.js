// Headlands of torn paper: a crest in short uneven steps, and one painted sheet under it.
import { TAU, brush, clamp, mix, randomFrom, rgba, smooth, trace, vertical } from '../shore/brushes.js';

const STEP = 3; // Pixels between two points of a torn line.
export const SPARE = 24; // Paint past the window on each side, so that no edge shows its end.

/** A crest given as `[x, y]` points from left to right, torn into short steps across `width` pixels. */
export function torn(crest, rough, seed, width) {
  const r = randomFrom(seed);
  const waves = [[210, 1], [83, 0.6], [31, 0.34], [13, 0.18]].map(([length, size]) => ({ length, size, at: r() * TAU }));
  const first = crest[0][0], last = crest[crest.length - 1][0];
  const out = [];
  for (let x = -SPARE; x <= width + SPARE; x += STEP) {
    const at = clamp(x, first, last);
    let i = 0;
    while (i < crest.length - 2 && crest[i + 1][0] <= at) i++;
    const [[x0, y0], [x1, y1]] = [crest[i], crest[i + 1]];
    const y = y0 + (y1 - y0) * smooth(x0, x1, at);
    out.push([x, y + waves.reduce((sum, w) => sum + Math.sin((x / w.length) * TAU + w.at) * w.size, 0) * rough * 0.7 + (r() - 0.5) * 2.4]);
  }
  return out;
}

function pine(c, x, y, h, r, colour) {
  c.fillStyle = colour;
  c.fillRect(x - 0.6, y - h * 0.3, 1.2, h * 0.36);
  for (let k = 0; k < 5; k++) {
    const at = y - h * (0.16 + k * 0.17);
    const w = h * (0.25 - k * 0.043) * (0.8 + r() * 0.4);
    trace(c, [[x - w, at + r() * 1.5], [x + w * 0.94, at + r() * 1.5], [x + w * 0.2, at - h * 0.25], [x - w * 0.15, at - h * 0.25]]);
    c.fill();
  }
}

/** Headland number `i`, from the farthest. `crest`, `foot` and `pines` are already in window pixels. */
export function paintHeadland(c, width, palette, { crest, rough, foot, pines = [] }, i, scale = 1) {
  const r = randomFrom(50 + i);
  const line = torn(crest, rough, 11 + i * 7, width);
  const body = palette.ridges[i];
  const right = width + SPARE, under = foot + 40;
  const closed = (points) => [...points, [right, under], [-SPARE, under]];
  const nearest = (x) => clamp(Math.round((x + SPARE) / STEP), 0, line.length - 1);
  for (const [from, to] of pines) {
    for (let x = from; x < to; x += 5 + r() * 9) pine(c, x, line[nearest(x)][1] + 4, 15 + r() * 15 + i * 2, r, mix(body, palette.shadow, 0.3));
  }
  // The sheet lies on the one behind it: a soft shadow, the white core of the torn paper, then the painted face.
  c.save();
  c.shadowColor = rgba(palette.shadow, 0.34);
  // A shadow is measured in the canvas's own pixels, whatever the transform.
  c.shadowBlur = 11 * scale;
  c.shadowOffsetX = 3 * scale;
  c.shadowOffsetY = -scale;
  trace(c, closed(line));
  c.fillStyle = palette.lip;
  c.fill();
  c.restore();
  const face = line.map(([x, y], k) => [x, y + 1 + i * 0.3 + Math.abs(Math.sin(k * 0.37 + i) * 0.8 + Math.sin(k * 0.083) * (0.8 + i * 0.3)) + r() * 0.8]);
  const sheet = closed(face);
  trace(c, sheet);
  c.fillStyle = body;
  c.fill();
  const slope = (x) => {
    const k = clamp(Math.round((x + SPARE) / STEP), 4, face.length - 5);
    return Math.atan2(face[k + 4][1] - face[k - 4][1], 8 * STEP) * 0.8 + 0.25;
  };
  const tones = [mix(body, palette.pale, 0.34), mix(body, palette.shadow, 0.16), mix(body, palette.pale, 0.16), mix(body, palette.ridges[3], 0.3)];
  const pick = (x, y, k) => tones[Math.floor(k * 4)];
  brush(c, sheet, r, { count: 1500, length: 46, width: 6, angle: slope, alpha: 0.2, pick });
  brush(c, sheet, r, { count: 2200, length: 20, width: 1, angle: slope, alpha: 0.4, pick });
  // Towards its foot it is lost in mist.
  c.save();
  c.globalCompositeOperation = 'source-atop';
  const top = Math.min(...crest.map(([, y]) => y));
  c.fillStyle = vertical(c, top + 30, foot, [[0, rgba(palette.mist, 0)], [0.55, rgba(palette.mist, 0.5)], [1, rgba(palette.mist, 0.96)]]);
  c.fillRect(-SPARE, 0, width + SPARE * 2, foot + 60);
  c.restore();
}
