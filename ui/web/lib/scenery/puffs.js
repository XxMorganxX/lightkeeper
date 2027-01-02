// Puffs of painted cloud, which a bank of it is heaped from.
import { makeMist, tiled } from '../shore/billow.js';
import { TAU, hexRgb, randomFrom, smooth } from '../shore/brushes.js';

const CLOUD = {
  day: ['#FFFFFF', '#DFE8EF', '#A3B8CA'], // Lit from the upper left, turning away, and underneath.
  night: ['#6A829A', '#465E75', '#2A4055'],
};
export const KINDS = 9;

/** Lumpy rounds, each with a lit crown in flat steps of colour, dissolving towards its foot. */
export function paintPuffs(document, look, size = 150, colours = CLOUD[look]) {
  const mist = makeMist(61);
  const tones = colours.map(hexRgb);
  return Array.from({ length: KINDS }, (_, kind) => {
    const r = randomFrom(200 + kind);
    const lumps = [3, 5, 8, 13].map((n) => ({ n, at: r() * TAU, size: 0.1 / Math.sqrt(n) + 0.012 }));
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const c = canvas.getContext('2d');
    const picture = c.createImageData(size, size);
    for (let j = 0, k = 0; j < size; j++)
      for (let i = 0; i < size; i++, k += 4) {
        const x = (i + 0.5) / size * 2 - 1, y = (j + 0.5) / size * 2 - 1;
        const angle = Math.atan2(y, x);
        const rim = 0.86 + lumps.reduce((sum, l) => sum + Math.sin(angle * l.n + l.at) * l.size, 0);
        const d = Math.hypot(x, y * 1.12) / rim;
        if (d > 1) continue;
        const bristle = tiled(mist, i * 0.9 + kind * 17, j * 2.6 + i * 0.5) - 0.5; // Strokes run across and a little down.
        const facing = -x * 0.42 - y * 0.8 + (1 - d) * 0.25 + bristle * 0.26;
        const first = smooth(0.06, 0.4, facing); // Two soft steps and not a smooth ball: paint, not plastic.
        const second = smooth(-0.5, -0.12, facing);
        for (let n = 0; n < 3; n++) {
          const low = tones[2][n] + (tones[1][n] - tones[2][n]) * second;
          picture.data[k + n] = low + (tones[0][n] - low) * first;
        }
        const foot = smooth(-0.3, 0.7, y + bristle * 0.25);
        picture.data[k + 3] = 255 * smooth(1, 0.9 - foot * 0.8, d) * (1 - foot * 0.6);
      }
    c.putImageData(picture, 0, 0);
    return canvas;
  });
}
