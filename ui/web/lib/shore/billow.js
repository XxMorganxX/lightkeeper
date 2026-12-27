// The shapes of the fog, each from 0 to 1 on a tile that repeats without a seam. Made once; fog.js
// only looks them up. Cloud is round puffs heaped on larger ones; mist is soft.
import { randomFrom, smooth } from './brushes.js';

export const BILLOW_TILE = 128;
const HEAPS = [
  // Puffs across the tile, and how much each size adds.
  { across: 5, weight: 0.6 },
  { across: 10, weight: 0.28 },
  { across: 21, weight: 0.12 },
];

export function makeBillow(seed = 21) {
  const n = BILLOW_TILE;
  const random = randomFrom(seed);
  const heights = new Float32Array(n * n);
  HEAPS.forEach(({ across, weight }) => {
    const puffs = Array.from({ length: across * across }, () => ({ x: random(), y: random(), size: 0.8 + random() * 0.35 }));
    for (let y = 0; y < n; y++)
      for (let x = 0; x < n; x++) {
        const u = (x / n) * across;
        const v = (y / n) * across;
        let top = 0;
        for (let j = Math.floor(v) - 1; j <= Math.floor(v) + 1; j++)
          for (let i = Math.floor(u) - 1; i <= Math.floor(u) + 1; i++) {
            const puff = puffs[((j + across) % across) * across + ((i + across) % across)];
            const far = ((u - i - puff.x) ** 2 + (v - j - puff.y) ** 2) / puff.size ** 2;
            if (far < 1) top = Math.max(top, Math.sqrt(1 - far) * puff.size); // A ball, seen from the front.
          }
        heights[y * n + x] += top * weight;
      }
  });
  return fullRange(heights);
}

/** Mist with no edges in it: a few sizes of smooth lumps, the largest strongest. */
export function makeMist(seed = 34) {
  const n = BILLOW_TILE;
  const random = randomFrom(seed);
  const amounts = new Float32Array(n * n);
  [
    [4, 0.56],
    [8, 0.29],
    [16, 0.15],
  ].forEach(([across, weight]) => {
    const lumps = Array.from({ length: across * across }, random);
    const at = (i, j) => lumps[(j % across) * across + (i % across)];
    for (let y = 0; y < n; y++)
      for (let x = 0; x < n; x++) {
        const i = Math.floor((x / n) * across);
        const j = Math.floor((y / n) * across);
        const a = smooth(0, 1, (x / n) * across - i);
        const b = smooth(0, 1, (y / n) * across - j);
        amounts[y * n + x] += weight * ((at(i, j) * (1 - a) + at(i + 1, j) * a) * (1 - b) + (at(i, j + 1) * (1 - a) + at(i + 1, j + 1) * a) * b);
      }
  });
  return fullRange(amounts);
}

function fullRange(values) {
  const low = values.reduce((a, b) => Math.min(a, b), Infinity);
  const high = values.reduce((a, b) => Math.max(a, b), -Infinity);
  return values.map((v) => (v - low) / (high - low));
}

/** A repeating tile's value, smooth between its points so that it drifts instead of ticking. */
export function tiled(tile, x, y) {
  const i = Math.floor(x);
  const j = Math.floor(y);
  const u = x - i;
  const v = y - j;
  const last = BILLOW_TILE - 1; // The tile is a power of two, so this wraps it.
  const [left, right, top, bottom] = [i & last, (i + 1) & last, (j & last) * BILLOW_TILE, ((j + 1) & last) * BILLOW_TILE];
  return (tile[top + left] * (1 - u) + tile[top + right] * u) * (1 - v) + (tile[bottom + left] * (1 - u) + tile[bottom + right] * u) * v;
}
