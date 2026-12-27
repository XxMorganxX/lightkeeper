// The lamp's light: its colours, the beam as lit air, and the haze that drifts through it.

import { clamp, hexRgb, randomFrom, smooth } from './brushes.js';
// `spill` is how strongly the lamp relights the rock, tower and mountain it falls on.
export const LIGHT = {
  day: { lamp: '#FFCB62', core: '#FFD87C', beam: '#F5AE33', strength: 0.95, spill: 0.3, haze: '#FFFFFF', hazeAlpha: 0.5, cloud: { lit: '#FFFFFF', shade: '#C0CEE0', mist: '#F6F9FD', lamp: '#FFDFA0' } },
  night: { lamp: '#FFDD8C', core: '#FFF3CF', beam: '#FFC052', strength: 1, spill: 0.95, haze: '#7FA2D0', hazeAlpha: 0.34, cloud: { lit: '#A3B9D9', shade: '#2B3C5A', mist: '#8AA3C4', lamp: '#FFD894' } },
};

/** The beam as lit air: a hot core, soft sides, falling off with distance, in each style's shafts. */
export function beamSprite(width, height, scale, light, shafts, { lamp: LAMP, beam: [BEAM_TOP, BEAM_BOTTOM] }, { width: W, top, wide }) {
  const fade = wide ? W * 0.4 : 58; // Picture units over which it gives out towards the right.
  const n = document.createElement('canvas');
  n.width = width;
  n.height = height;
  const x = n.getContext('2d');
  const img = x.createImageData(width, height);
  const core = hexRgb(light.core);
  const far = hexRgb(light.beam);
  const r = randomFrom(19);
  const blades = Array.from({ length: 8 }, () => 0.62 + r() * 0.6);
  const mid = (BEAM_TOP + BEAM_BOTTOM) / 2;
  const half = (BEAM_BOTTOM - BEAM_TOP) / 2;
  for (let j = 0; j < height; j++)
    for (let i = 0; i < width; i++) {
      const sx = i / scale;
      const dx = sx - LAMP.x + 9;
      const dy = j / scale + top - LAMP.y;
      if (sx < LAMP.x + 2) continue; // The cone's point sits behind the lens.
      const d = Math.hypot(dx, dy);
      const u = (Math.atan2(dy, dx) - mid) / half;
      const a = Math.abs(u);
      if (a > 1.35) continue;
      let body = smooth(1.3, 0.55, a);
      if (shafts === 'steps') body = body * 0.55 + 0.45 * [1, 0.72, 0.4, 0.14, 0][Math.min(4, Math.floor(a * 3.6))];
      if (shafts === 'streaks') body *= 0.84 + 0.16 * Math.sin(u * 17 + Math.sin(u * 7) * 2);
      if (shafts === 'blades') {
        const q = (u + 1.35) * 2.95;
        const k = Math.floor(q);
        const f = q - k;
        body *= blades[k % 8] + (blades[(k + 1) % 8] - blades[k % 8]) * smooth(0.8, 1, f);
      }
      const heart = Math.exp(-((u * 2.3) ** 2));
      const fall = (1 / (1 + (d / 135) ** 1.6)) * smooth(W + 2, W - fade, sx);
      const near = Math.exp(-d / 34);
      const v = clamp((body * 0.82 + heart * (0.34 + near * 0.42)) * fall * light.strength, 0, 1);
      const hot = clamp(heart * 0.45 + near * 0.7, 0, 1);
      const o = (j * width + i) * 4;
      for (let k = 0; k < 3; k++) img.data[o + k] = far[k] + (core[k] - far[k]) * hot;
      img.data[o + 3] = v * 255 + r() - 0.5;
    }
  x.putImageData(img, 0, 0);
  return n;
}

/** Tileable drifting haze, as opacity. */
export function hazeTile() {
  const n = 128;
  const r = randomFrom(8);
  const sum = new Float32Array(n * n);
  [
    [4, 0.5],
    [8, 0.28],
    [16, 0.15],
    [32, 0.07],
  ].forEach(([cells, weight]) => {
    const g = Array.from({ length: cells * cells }, r);
    for (let y = 0; y < n; y++)
      for (let x = 0; x < n; x++) {
        const u = (x / n) * cells;
        const v = (y / n) * cells;
        const i = Math.floor(u);
        const j = Math.floor(v);
        const a = smooth(0, 1, u - i);
        const b = smooth(0, 1, v - j);
        const at = (p, q) => g[(q % cells) * cells + (p % cells)];
        sum[y * n + x] += weight * ((at(i, j) * (1 - a) + at(i + 1, j) * a) * (1 - b) + (at(i, j + 1) * (1 - a) + at(i + 1, j + 1) * a) * b);
      }
  });
  const c = document.createElement('canvas');
  c.width = c.height = n;
  const x = c.getContext('2d');
  const img = x.createImageData(n, n);
  sum.forEach((v, i) => {
    img.data.fill(255, i * 4, i * 4 + 3);
    img.data[i * 4 + 3] = smooth(0.3, 0.72, v) * 255;
  });
  x.putImageData(img, 0, 0);
  return c;
}
