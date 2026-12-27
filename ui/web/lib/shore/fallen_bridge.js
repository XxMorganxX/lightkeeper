// The Golden Gate Bridge, long fallen, far out behind the storm's lighthouse.
// `still` is what stands behind the beam and the mist, painted once with the sky. `afloat` is the
// wreckage in the water, painted every frame. It stays low and pale, so the light is what you see.

import { fillPoly, mix, randomFrom, rgba } from './brushes.js';
import { soften } from './lighthouse.js';

const WATER = 113; // Where the far sea meets what stands in it.
const STEEL = {
  day: { lit: '#CB5A3C', face: '#AE4630', side: '#74312B', air: '#A9B8C1' },
  night: { lit: '#8F4638', face: '#6E352F', side: '#3B2127', air: '#22344A' },
};
/** Steel seen through `far` (0 to 1) of wet air. */
const steelAt = (look, far) => {
  const { air, ...tones } = STEEL[look];
  return Object.fromEntries(Object.entries(tones).map(([k, v]) => [k, mix(v, air, far)]));
};
const line = (c, pts, colour, width) => {
  c.strokeStyle = colour;
  c.lineWidth = width;
  c.beginPath();
  pts.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
  c.stroke();
};

// Each stage of a tower's legs, as shares of its height: from, to, and the leg's width.
const STAGES = [
  [0, 0.3, 0.064],
  [0.3, 0.5, 0.056],
  [0.5, 0.68, 0.049],
  [0.68, 0.85, 0.042],
  [0.85, 1, 0.036],
];
const SPREAD = 0.105; // From the middle of a tower to the middle of a leg.

/** Where a point `up` a leaning tower is; `leg` is -1, 0 or 1. */
const onTower = ({ x, foot = WATER, h, lean = 0 }, up, leg = 0) => {
  const [dx, dy] = [leg * SPREAD * h, -up * h];
  return [x + dx * Math.cos(lean) - dy * Math.sin(lean), foot + dx * Math.sin(lean) + dy * Math.cos(lean)];
};

/** One tower: two stepped legs, the portals between them, cross-bracing under the road. `from` and `to` leave only a part of it, torn at that end. */
function tower(c, s, t, seed = 1) {
  const { x, foot = WATER, h, lean = 0, from = 0, to = 1 } = t;
  const r = randomFrom(seed);
  const half = SPREAD * h;
  c.save();
  c.translate(x, foot);
  c.rotate(lean);
  c.save();
  const tear = (up) => Array.from({ length: 9 }, (_, i) => [(-0.24 + i * 0.06) * h, -(up + (r() - 0.5) * 0.075) * h]);
  const low = from > 0 ? tear(from) : [[-0.24 * h, 0.3 * h], [0.24 * h, 0.3 * h]];
  const high = to < 1 ? tear(to) : [[-0.24 * h, -1.2 * h], [0.24 * h, -1.2 * h]];
  c.beginPath();
  [...low, ...high.reverse()].forEach(([a, b], i) => (i ? c.lineTo(a, b) : c.moveTo(a, b)));
  c.closePath();
  c.clip();
  // Under the road: two crosses.
  [[0.02, 0.15], [0.15, 0.285]].forEach(([a, b]) => {
    line(c, [[-half, -a * h], [half, -b * h]], s.side, h * 0.017);
    line(c, [[half, -a * h], [-half, -b * h]], s.face, h * 0.017);
  });
  // Over it: a deep strut closes each portal, with a stepped haunch at both ends.
  STAGES.forEach(([, top], i) => {
    const deep = (i === 4 ? 0.04 : 0.05) * h;
    const y = -top * h + (i === 4 ? h * 0.02 : 0);
    c.fillStyle = s.face;
    c.fillRect(-half, y, half * 2, deep);
    c.fillStyle = s.lit;
    c.fillRect(-half, y, half * 2, deep * 0.28);
    if (i) {
      c.fillStyle = s.face;
      [-1, 1].forEach((k) => c.fillRect(k > 0 ? half * 0.52 : -half * 0.78, y + deep, half * 0.26, h * 0.016));
    }
  });
  [-1, 1].forEach((k) =>
    STAGES.forEach(([a, b, w]) => {
      const [left, wide, y, tall] = [k * half - (w * h) / 2, w * h, -b * h, (b - a) * h + 0.2 + (a ? 0 : h * 0.3)];
      c.fillStyle = s.face;
      c.fillRect(left, y, wide, tall);
      c.fillStyle = s.lit;
      c.fillRect(left, y, wide * 0.34, tall);
      c.fillStyle = s.side;
      c.fillRect(left + wide * 0.7, y, wide * 0.3, tall);
      c.fillStyle = s.lit;
      c.fillRect(left - wide * 0.06, y, wide * 1.12, h * 0.008);
    }),
  );
  c.restore();
  // Bars left standing out of a tear.
  [from > 0 && [from, 1], to < 1 && [to, -1]].filter(Boolean).forEach(([up, way]) =>
    [-1.14, 0.86, 1.1].forEach((k) => {
      const [bx, by] = [k * half, -up * h];
      c.strokeStyle = s.side;
      c.lineWidth = h * 0.009;
      c.beginPath();
      c.moveTo(bx, by - way * h * 0.03);
      c.quadraticCurveTo(bx, by + way * h * 0.02, bx + (r() - 0.5) * h * 0.08, by + way * h * (0.012 + r() * 0.035));
      c.stroke();
    }),
  );
  c.restore();
}

/** A length of road on its truss, from `a` to `b`, `deep` at each end. `torn` says which ends are broken. */
function road(c, s, a, b, deep, { torn = [false, true], seed = 5 } = {}) {
  if (b[0] < a[0]) return road(c, s, b, a, [].concat(deep).reverse(), { torn: [...torn].reverse(), seed }); // The truss hangs below.
  const [[ax, ay], [bx, by]] = [a, b];
  const r = randomFrom(seed);
  const long = Math.hypot(bx - ax, by - ay);
  const [d0, d1] = [].concat(deep, deep);
  const depth = (u) => d0 + (d1 - d0) * u;
  c.save();
  c.translate(ax, ay);
  c.rotate(Math.atan2(by - ay, bx - ax));
  const bays = Math.max(3, Math.round(long / (Math.max(d0, d1) * 1.15)));
  for (let i = 0; i < bays; i++) {
    const [u, v] = [i / bays, (i + 1) / bays];
    line(c, [[u * long, 0], [((u + v) / 2) * long, depth(u)], [v * long, 0]], s.side, d0 * 0.15);
  }
  line(c, [[0, d0], [long * (torn[1] ? 0.93 : 1), depth(1)]], s.face, d0 * 0.2);
  fillPoly(c, [[0, -d0 * 0.2], [long, -d1 * 0.2], [long, d1 * 0.24], [0, d0 * 0.24]], s.face);
  line(c, [[0, -d0 * 0.2], [long, -d1 * 0.2]], s.lit, d0 * 0.14);
  // A torn end: slivers of road and bent bars.
  torn.forEach((is, end) => {
    if (!is) return;
    const [at, way, d] = end ? [long, 1, d1] : [0, -1, d0];
    fillPoly(c, [[at, -d * 0.24], [at + way * d * 0.9, -d * 0.02], [at + way * d * 0.3, d * 0.06], [at + way * d * 0.55, d * 0.3], [at, d * 0.24]], s.face);
    for (let i = 0; i < 3; i++) {
      const y = d * (0.1 + i * 0.4);
      c.strokeStyle = s.side;
      c.lineWidth = d * 0.1;
      c.beginPath();
      c.moveTo(at - way * d * 0.3, y);
      c.quadraticCurveTo(at + way * d * 0.5, y, at + way * d * (0.6 + r() * 0.5), y + d * (0.4 + r() * 0.7));
      c.stroke();
    }
  });
  c.restore();
}

/** A main cable from `a` to `b` through `bend`, with what is left of its hangers: `hang(x, y, u)` is where each ends, or null. */
function cable(c, s, a, bend, b, width, hang) {
  c.strokeStyle = s.face;
  c.lineWidth = width;
  c.beginPath();
  c.moveTo(...a);
  c.quadraticCurveTo(...bend, ...b);
  c.stroke();
  if (!hang) return;
  const n = Math.round(Math.hypot(b[0] - a[0], b[1] - a[1]) / 2.5);
  for (let i = 1; i < n; i++) {
    const u = i / n;
    const [x, y] = [0, 1].map((k) => (1 - u) ** 2 * a[k] + 2 * u * (1 - u) * bend[k] + u * u * b[k]);
    const end = hang(x, y, u);
    if (end !== null && end > y) line(c, [[x, y], [x, end]], rgba(s.face, 0.75), width * 0.36);
  }
}

/** Broken water round something that stands in the sea at `x`, `wide` to each side. */
function wash(c, p, t, x, y, wide, strength = 1) {
  soften(c, x, y + 1.2, wide * 1.5, 1.8, p.sea[3], 0.5 * strength);
  c.lineCap = 'round';
  for (let i = 0; i < 3; i++) {
    const w = wide * (1.15 - i * 0.22) * (0.86 + 0.14 * Math.sin(t * 0.9 + i * 2 + x));
    const at = x + Math.sin(t * 0.6 + i * 1.7 + x) * 0.8;
    c.strokeStyle = rgba(p.foam, (0.62 - i * 0.17) * strength);
    c.lineWidth = 0.55 - i * 0.1;
    c.beginPath();
    c.moveTo(at - w, y + i * 1.05);
    c.quadraticCurveTo(at, y + i * 1.05 - 0.7, at + w * 0.9, y + i * 1.05 + 0.1);
    c.stroke();
  }
}
/** Something in the nearer water, cut off where the sea covers it. */
function afloat(c, y, t, paint) {
  c.save();
  c.beginPath();
  c.moveTo(90, 40);
  for (let x = 90; x <= 236; x += 3) c.lineTo(x, y + Math.sin(x * 0.22 + t * 0.8) * 0.45);
  c.lineTo(236, 40);
  c.clip();
  paint();
  c.restore();
}
const scraps = (seed, most) => {
  const r = randomFrom(seed);
  return (x, y) => (r() < 0.25 ? null : y + r() * most);
};

// Where the last of the road comes ashore, past the sidebar's part of the world.
const ASHORE = [264, 103];

/** The block of stone on the far shore that the road and its cables run into. */
function anchorage(c, p, look) {
  const [x, y] = ASHORE;
  const stone = mix(p.pale, STEEL[look].air, 0.45);
  fillPoly(c, [[x - 4, y - 3.4], [x + 5, y - 3.4], [x + 6.5, WATER], [x - 5.5, WATER]], stone);
  fillPoly(c, [[x + 1.6, y - 3.4], [x + 5, y - 3.4], [x + 6.5, WATER], [x + 2, WATER]], mix(stone, p.cloud, 0.35));
  c.fillStyle = mix(stone, p.cloud, 0.2);
  c.fillRect(x - 4.8, y - 4.2, 10.6, 1.3);
}

/** The near tower has snapped: its top lies in the water beside its stump. The far one still stands. */
export const fallenBridge = (() => {
  const stump = { x: 125, h: 50, lean: -0.05, to: 0.575 };
  const head = { x: 136, foot: 131, h: 50, lean: 0.98, from: 0.4 };
  const far = { x: 210, h: 32, lean: -0.07 };
  return {
    still(c, p, look) {
      c.save();
      c.lineCap = c.lineJoin = 'round';
      const n = steelAt(look, 0.49);
      const f = steelAt(look, 0.63);
      const deckFar = onTower(far, 0.3);
      road(c, f, deckFar, ASHORE, [1.8, 1.5], { torn: [false, false] });
      road(c, f, deckFar, [198, 105.5], [1.8, 1.9], { seed: 8 });
      cable(c, f, onTower(far, 1, 1), [226, 101], ASHORE, 0.55, (x) => 103.3);
      cable(c, f, onTower(far, 1, -1), [205, 98], [194, 116], 0.55, scraps(6, 5));
      tower(c, f, far, 3);
      const deck = onTower(stump, 0.3);
      road(c, n, deck, [105, 103], [2.6, 2.8], { seed: 16 });
      road(c, n, deck, [136, 103], [2.6, 2.7], { seed: 14 });
      tower(c, n, stump, 6);
      soften(c, 170, 112, 95, 9, p.pale, look === 'day' ? 0.42 : 0.3); // Spray hangs at its feet.
      anchorage(c, p, look);
      c.restore();
    },
    afloat(c, p, t, look) {
      c.save();
      c.lineCap = c.lineJoin = 'round';
      const s = steelAt(look, 0.44);
      wash(c, p, t, stump.x, 113.6, 8);
      wash(c, p, t, far.x, 112.9, 5, 0.75);
      afloat(c, 117, t, () => {
        cable(c, s, onTower(head, 0.98, -1), [184, 100], [190, 120], 0.65, scraps(3, 4));
        tower(c, s, head, 11);
      });
      wash(c, p, t, 163, 117.2, 12);
      afloat(c, 118.6, t, () => road(c, s, [194, 123], [203, 112], [2.5, 2.3], { seed: 23 }));
      wash(c, p, t, 198, 118.8, 5, 0.8);
      c.restore();
    },
  };
})();
