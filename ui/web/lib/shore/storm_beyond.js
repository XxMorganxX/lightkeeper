// The storm's wider world: a thunderhead, cliffs behind the rain, basalt stacks and a ship.
import { BEYOND_AREA, basalt } from './beyond.js';
import { TAU, clamp, fillPoly, mix, randomFrom, rgba, smooth, vertical } from './brushes.js';
import { soften } from './lighthouse.js';
const { width: W, top: TOP } = BEYOND_AREA;

/** Columns side by side from `x` to `end`; `rise(middle)` is how high each one stands. */
function columns(seed, x, end, rise) {
  const r = randomFrom(seed);
  const out = [];
  while (x < end) {
    const w = 5.2 + r() * 2.8;
    out.push({ x, w, top: rise(x + w / 2) + (r() - 0.5) * 11, k: Math.floor(r() * 4) });
    x += w;
  }
  return out;
}
const STACKS = [
  ...columns(21, 292, 322, (x) => 92 + Math.abs(x - 304) * 1.5),
  ...columns(22, 338, 352, (x) => 120 + Math.abs(x - 345) * 1.1),
  ...columns(23, 508, 640, (x) => (x < 540 ? 104 - (x - 508) * 1.5 : 54 + Math.sin(x * 0.075) * 13 + Math.max(0, x - 600) * 0.5)),
];
const CLIFFS = [
  [[250, 113], [262, 101], [300, 96], [330, 84], [356, 81], [372, 88], [410, 86], [446, 99], [470, 113]],
  [[396, 113], [408, 88], [432, 74], [470, 66], [500, 50], [548, 46], [600, 34], [640, 32], [640, 113]],
];

export const stormBeyond = {
  area: BEYOND_AREA,
  rings: [],
  peaks: [[140, 113], ...CLIFFS[0], [470, 66], [500, 50], [640, 32], [640, 113]],
  lit: [[300, 92, 80, 0.5]],
  sky(c, p, rand, sky) {
    // Weather piles up to the right, lit along its upper edges.
    const heap = (c, x, y, size, body, edge) => {
      const puff = (px, py, r, colour, a) => {
        const g = c.createRadialGradient(px, py, 0, px, py, r);
        g.addColorStop(0, rgba(colour, a));
        g.addColorStop(0.72, rgba(colour, a * 0.9));
        g.addColorStop(1, rgba(colour, 0));
        c.fillStyle = g;
        c.fillRect(px - r, py - r, r * 2, r * 2);
      };
      const puffs = Array.from({ length: 46 }, () => {
        const u = rand() * 2 - 1;
        const v = rand();
        const crown = Math.sqrt(1 - u * u);
        return [x + u * size * 1.5, y + size * 0.42 - v * crown * size * 1.05, size * (0.17 + rand() * 0.17) * (0.6 + crown * 0.5)];
      }).sort((a, b) => a[1] - b[1]);
      puffs.forEach(([px, py, r]) => {
        const low = clamp((py - (y - size * 0.7)) / (size * 1.1), 0, 1);
        puff(px - r * 0.05, py - r * 0.17, r * 0.97, mix(edge, body, low), 0.6);
        puff(px + r * 0.04, py + r * 0.1, r * 1.06, mix(mix(edge, body, 0.55), body, low), 0.85);
      });
      soften(c, x, y + size * 0.45, size * 1.9, size * 0.3, body, 0.95); // A flat, dark foot.
    };
    sky.add({ z: -2.4, left: -74, right: W + 74, top: TOP, bottom: 92, period: W }, (c) => {
      for (let i = 0; i < 120; i++) soften(c, rand() * W, TOP + 40 + rand() * 170, 24 + rand() * 50, 5 + rand() * 11, rand() < 0.62 ? p.cloud : p.pale, 0.2 + rand() * 0.18);
    });
    sky.add({ z: -1.8, left: 160, right: W + 100, top: TOP, bottom: 40, period: W }, (c) => {
      heap(c, 268, -34, 48, p.cloud, p.pale);
      heap(c, 586, -34, 72, p.cloud, p.pale);
      heap(c, 430, -26, 82, p.cloud, p.pale);
    });
    soften(c, 392, 98, 130, 13, p.pale, 0.9); // The bright gap runs on under it.
    // Rain hangs from the cloud in curtains.
    for (let i = 0; i < 17; i++) {
      const x = 236 + i * 25 + rand() * 10;
      const w = 9 + rand() * 13;
      c.fillStyle = vertical(c, -8, 112, [
        [0, rgba(i % 2 ? p.pale : p.cloud, 0)],
        [0.4, rgba(i % 2 ? p.pale : p.cloud, 0.2)],
        [1, rgba(i % 2 ? p.pale : p.cloud, 0.1)],
      ]);
      c.beginPath();
      c.moveTo(x + 30, -8);
      c.lineTo(x + 30 + w, -8);
      c.lineTo(x + w - 6, 112);
      c.lineTo(x - 6, 112);
      c.fill();
    }
    fillPoly(c, [[232, 106], [240, 109], [252, 110], [262, 112], [232, 112]], rgba(p.cloud, 0.6)); // The first hills run down to the sea.
    CLIFFS.forEach((poly, i) => {
      const top = Math.min(...poly.map(([, y]) => y));
      fillPoly(c, poly, vertical(c, top, 113, [
        [0, rgba(p.cloud, i ? 0.95 : 0.7)],
        [1, rgba(p.pale, i ? 0.6 : 0.5)],
      ]));
    });
  },
  rock(c, p, rand) {
    basalt(c, p, rand, STACKS);
    // Grass where the wind leaves it, on the tallest columns.
    c.strokeStyle = rgba(p.glint, 0.55);
    c.lineWidth = 0.4;
    STACKS.filter(({ top }) => top < 62).forEach(({ x, w, top }) => {
      for (let i = 0; i < 5; i++) {
        const at = x + rand() * w;
        c.beginPath();
        c.moveTo(at, top - 1);
        c.quadraticCurveTo(at - 0.6, top - 3, at - 2.4, top - 3.6 - rand() * 1.4);
        c.stroke();
      }
    });
  },
  /** A ship under short sail, riding the second swell. `rise(x)` is that swell. */
  near(c, p, t, rise, water) {
    const x = 428 + Math.sin(t * 0.06) * 18;
    const y = 119.5 + rise(x);
    const slope = (rise(x + 7) - rise(x - 7)) / 14;
    c.save();
    c.beginPath(); // The third swell hides her foot.
    c.moveTo(x - 60, 40);
    for (let q = x - 60; q <= x + 60; q += 3) c.lineTo(q, water(q));
    c.lineTo(x + 60, 40);
    c.clip();
    c.translate(x, y);
    c.rotate(slope * 0.9 + 0.07 + Math.sin(t * 0.8) * 0.05);
    c.fillStyle = p.metal;
    [[-13, 31], [1, 38], [13, 28]].forEach(([mx, h]) => c.fillRect(mx, -h, 0.9, h));
    c.strokeStyle = rgba(p.metal, 0.8);
    c.lineWidth = 0.35;
    c.beginPath();
    c.moveTo(-23, -5);
    c.lineTo(-12.6, -31);
    c.lineTo(1.4, -38);
    c.lineTo(13.4, -28);
    c.lineTo(29, -7);
    c.stroke();
    [
      [-12.6, -25, 9, 8],
      [1.4, -32, 11, 9],
      [1.4, -21, 12, 9],
      [13.4, -23, 8, 8],
    ].forEach(([sx, sy, w, h]) => {
      c.fillStyle = p.white;
      c.beginPath();
      c.moveTo(sx - w / 2, sy);
      c.lineTo(sx + w / 2, sy);
      c.quadraticCurveTo(sx + w / 2 + 3, sy + h / 2, sx + w / 2, sy + h);
      c.lineTo(sx - w / 2, sy + h);
      c.quadraticCurveTo(sx - w / 2 + 3, sy + h / 2, sx - w / 2, sy);
      c.fill();
      c.fillStyle = rgba(p.shade, 0.7);
      c.fillRect(sx - w / 2, sy + h - 1.4, w, 1.4);
    });
    fillPoly(c, [[-25, -7], [-18, -5.4], [16, -4.6], [29, -7.4], [20, 5], [-20, 5]], p.front);
    fillPoly(c, [[-24, -4.6], [-18, -3.4], [16, -2.8], [26.6, -4.6], [25.4, -3], [16, -1.4], [-18, -1.8], [-23, -3]], p.band);
    c.restore();
    soften(c, x - 24, y - 8, 7, 7, '#FFCB62', 0.75);
    c.fillStyle = '#FFE7A6';
    c.beginPath();
    c.arc(x - 24, y - 8, 0.9, 0, TAU);
    c.fill();
  },
  /** Far lightning: one slow swell of light inside the cloud, never a flicker. */
  glow(c, p, t, look) {
    const at = (t + 9) % 19;
    const a = smooth(0, 0.35, at) * smooth(3.2, 0.5, at) * (look === 'night' ? 0.55 : 0.4);
    if (a <= 0.01) return;
    const n = Math.floor((t + 9) / 19);
    const r = randomFrom(n + 5);
    const x = 400 + r() * 150;
    c.save();
    c.globalCompositeOperation = look === 'night' ? 'screen' : 'source-over';
    soften(c, x, -38, 105, 52, '#E6ECFF', a);
    c.strokeStyle = rgba('#FFFDF2', clamp(a * 1.9, 0, 1));
    c.lineCap = c.lineJoin = 'round';
    c.lineWidth = 1.1;
    c.beginPath();
    let [bx, by] = [x, -34];
    c.moveTo(bx, by);
    while (by < 50) c.lineTo((bx += (r() - 0.55) * 15), (by += 6 + r() * 7));
    c.stroke();
    c.restore();
  },
  /** Seas that break on the stacks, as they do on the light's own rock. */
  spray: [
    [288, 0.2, -1],
    [326, 0.7, 1],
    [508, 0.5, -1],
  ],
};
