// The headland's wider world: an ice range behind the first peaks, cut-paper clouds, icebergs, a
// sail, and a red cape across the water.
import { BEYOND_AREA, skyDisc } from './beyond.js';
import { TAU, clamp, fillPoly, inside, mix, randomFrom, rgba, smooth, trace, vertical } from './brushes.js';
const HORIZON = 113;

// Far to near: [summit x, summit y, foot left, foot right, seed].
const FAR = [
  [262, 44, 196, 326, 3],
  [334, 22, 256, 420, 4],
  [486, 8, 396, 590, 5],
  [590, 34, 510, 700, 6],
];
const NEAR = [
  [296, 70, 236, 352, 11],
  [404, -18, 304, 512, 12],
  [470, 38, 408, 560, 13],
  [548, 58, 480, 622, 14],
  [628, 48, 560, 710, 15],
];
const CAPE_BACK = [
  [436, 126],
  [454, 119],
  [470, 116],
  [486, 107],
  [506, 101],
  [528, 98],
  [554, 91],
  [580, 88],
  [640, 84],
  [640, 167],
  [562, 167],
  [532, 152],
  [496, 143],
  [466, 135],
];
const CAPE_SHORE = [[454, 119], [436, 126], [466, 135], [496, 143], [532, 152], [562, 167]];
const CAPE_MID = [
  [478, 135],
  [496, 122],
  [518, 116],
  [546, 112],
  [572, 104],
  [640, 101],
  [640, 167],
  [566, 167],
  [538, 153],
  [506, 144],
];
const CAPE_FRONT = [
  [522, 148],
  [542, 134],
  [566, 129],
  [588, 121],
  [640, 119],
  [640, 167],
  [564, 167],
];
const BERGS = [
  [322, 131, 1],
  [418, 119, 0.5],
  [262, 121, 0.42],
];
const CLOUDS = [
  [92, -72, 46, 1],
  [226, -34, 30, 2],
  [252, -96, 38, 3],
  [474, -66, 54, 4],
  [584, -22, 34, 5],
];

/** A mountain's outline, summit first half and second half, broken the way torn paper breaks. */
function outline([x, y, left, right, seed]) {
  const r = randomFrom(seed);
  const side = (foot) => {
    const steps = 5;
    return Array.from({ length: steps }, (_, i) => {
      const u = (i + 1) / steps;
      const across = x + (foot - x) * u;
      const down = y + (HORIZON + 1 - y) * u ** 0.86;
      return i === steps - 1 ? [foot, HORIZON + 1] : [across + (r() - 0.5) * 7, down + (r() - 0.62) * 13];
    });
  };
  return { left: side(left), right: side(right) };
}
const SUMMITS = [...FAR, ...NEAR].map((m) => ({ m, ...outline(m) }));

function mountain(c, p, { m: [x, y, footLeft, footRight, seed], left, right }, S, distance) {
  const r = randomFrom(seed + 50);
  const all = [...left.slice().reverse(), [x, y], ...right];
  const height = HORIZON - y;
  c.save();
  c.shadowColor = p.shadow;
  c.shadowBlur = 2.6 * S;
  c.shadowOffsetY = 0.5 * S;
  fillPoly(c, all, p.iceMid);
  c.restore();
  c.save();
  trace(c, all);
  c.clip();
  // The shaded side starts at a spine that zigzags down from the summit.
  const spine = Array.from({ length: 7 }, (_, i) => [x + (i ? (i % 2 ? 1 : -0.7) * (2.5 + r() * 3.5) * (height / 60) : 0) + i * 0.8, y + (height * i) / 6]);
  fillPoly(c, [...spine, [footRight, HORIZON + 2], [footRight, y]], p.iceDark);
  // Ribs: slips of light on the dark side and of dark on the light one.
  for (let i = 0; i < 4; i++) {
    const u = 0.32 + i * 0.16 + r() * 0.05;
    const rx = x + (footRight - x) * u * 0.62;
    const lx = x + (footLeft - x) * u * 0.62;
    const ry = y + height * u;
    const l = height * (0.2 + r() * 0.16);
    fillPoly(c, [[rx, ry], [rx + l * 0.16, ry + l * 0.5], [rx + l * 0.62, ry + l], [rx + l * 0.12, ry + l * 0.8]], rgba(p.iceMid, 0.55));
    fillPoly(c, [[lx, ry], [lx + l * 0.1, ry + l * 0.55], [lx - l * 0.3, ry + l], [lx - l * 0.16, ry + l * 0.5]], rgba(p.iceDark, 0.5));
  }
  // The snow cap, its own sheet, with a torn hem.
  const cap = height * 0.34;
  const hem = Array.from({ length: 9 }, (_, i) => {
    const u = i / 8;
    const wide = 1.15;
    return [x + (u - 0.5) * cap * 2 * wide, y + cap * (0.72 + Math.abs(u - 0.5) * 0.75) + (i % 2 ? cap * 0.3 : 0) * (0.6 + r() * 0.7)];
  });
  c.shadowColor = p.shadow;
  c.shadowBlur = 1.4 * S;
  c.shadowOffsetY = 0.4 * S;
  fillPoly(c, [[x - cap * 1.5, y - 4], [x + cap * 1.5, y - 4], ...hem.reverse()], p.ice);
  c.shadowColor = 'transparent';
  fillPoly(c, [...spine.slice(0, 3), [x + cap * 0.7, y + cap * 0.75], [x + cap * 0.5, y]], rgba(p.iceDark, 0.2));
  // Distance: the further range sinks into the sky's own colour.
  c.fillStyle = vertical(c, y, HORIZON, [
    [0, rgba(p.sky, distance * 0.6)],
    [1, rgba(p.sky, distance)],
  ]);
  c.fillRect(footLeft - 2, y - 4, footRight - footLeft + 4, height + 8);
  c.restore();
}

function cloud(c, p, [x, y, size, seed], S, look) {
  const r = randomFrom(seed);
  // Three sheets of paper, each nearer, brighter and smaller, rounded above and flat underneath.
  [
    [1, 0, 0, 0.55],
    [0.8, 0.16, 0.13, 0.8],
    [0.52, -0.22, 0.25, 1],
  ].forEach(([wide, aside, down, a]) => {
    const half = size * wide;
    const cx = x + size * aside;
    const foot = y + size * down;
    const rounds = [
      [-0.68, 0.2],
      [-0.3, 0.34],
      [0.14, 0.42],
      [0.56, 0.27],
    ].map(([u, k]) => [cx + (u + (r() - 0.5) * 0.12) * half, k * half * (0.9 + r() * 0.2)]);
    c.save();
    c.beginPath();
    c.rect(x - size * 2, y - size * 2, size * 4, size * 2 + foot - y);
    c.clip();
    c.shadowColor = p.shadow;
    c.shadowBlur = 2.4 * S;
    c.shadowOffsetY = 0.5 * S;
    c.fillStyle = look === 'day' ? mix(p.sky, p.ice, a) : mix(p.sky, p.iceDark, 0.2 + a * 0.4);
    c.beginPath();
    rounds.forEach(([rx, radius]) => {
      c.moveTo(rx + radius, foot - radius * 0.55);
      c.arc(rx, foot - radius * 0.55, radius, 0, TAU);
    });
    c.roundRect(cx - half, foot - half * 0.2, half * 2, half * 0.4, half * 0.2);
    c.fill();
    c.restore();
  });
}

function berg(c, p, [x, y, k], S) {
  c.save();
  c.translate(x, y);
  c.scale(k, k);
  c.shadowColor = p.shadow;
  c.shadowBlur = 2 * S;
  const body = [[-32, 0], [-28, -12], [-18, -17], [-11, -33], [-3, -38], [5, -27], [13, -23], [19, -11], [29, -7], [34, 0]];
  fillPoly(c, body, p.iceMid);
  c.shadowColor = 'transparent';
  fillPoly(c, [[-3, -38], [-1, -26], [-6, -15], [1, 0], [34, 0], [29, -7], [19, -11], [13, -23], [5, -27]], p.iceDark);
  fillPoly(c, [[-11, -33], [-3, -38], [-1, -29], [-5, -23], [-9, -25], [-14, -19], [-17, -18]], p.ice);
  fillPoly(c, [[5, -27], [13, -23], [15, -17], [10, -19], [7, -15], [3, -21]], p.ice);
  fillPoly(c, [[-28, -12], [-18, -17], [-17, -12], [-23, -7], [-30, -5]], p.ice);
  c.restore();
}

export const headlandBeyond = {
  area: BEYOND_AREA,
  fireflies: [{ ground: [[480, 128], [518, 116], [572, 106], [632, 102]], count: 11 }],
  rings: [...BERGS.map(([x, y, k]) => [x + k, y - 0.4, 35 * k])],
  peaks: [...SUMMITS.flatMap(({ m, left, right }) => [[m[2], HORIZON], ...left.slice().reverse(), [m[0], m[1]], ...right])],
  lit: [
    [262, 62, 74, 0.4],
    [390, 42, 96, 0.2],
  ],
  sky(c, p, sky, S, look, area) {
    const top = Math.min(area.top, BEYOND_AREA.top); // In a tall sidebar there is more sky than that.
    sky.base.fillStyle = vertical(sky.base, top, HORIZON, [
      [0, rgba(p.sky, 0.25)],
      [0.5, rgba(p.sky, 0.6)],
      [1, rgba(p.sky, 0.35)],
    ]);
    sky.base.fillRect(0, top, BEYOND_AREA.width, HORIZON - top + 1);
    const [x, y] = [352, -84];
    const period = BEYOND_AREA.width;
    sky.add({ z: -2.8, left: x - 100, right: x + 100, top: y - 100, bottom: y + 100, period }, (c) => {
      const face = look === 'day' ? '#FFE9B8' : '#E9F0F8';
      [40, 31].forEach((radius, i) => {
        // Cut rings round it, as the beam is cut.
        c.fillStyle = rgba(face, (look === 'day' ? 0.3 : 0.07) + i * 0.08);
        c.beginPath();
        c.arc(x, y, radius, 0, TAU);
        c.fill();
      });
      skyDisc(c, x, y, 20, look, { face, glow: look === 'day' ? '#FFE3A0' : '#7FA2D0', strength: look === 'day' ? 0.95 : 0.9 });
    });
    CLOUDS.forEach((one) => {
      const [x, y, size] = one;
      const z = -2.2 + (size - 30) / 30; // Larger banks are closer.
      sky.add({ z, left: x - size - 6, right: x + size + 6, top: y - size, bottom: y + size * 0.3, period }, (c) => cloud(c, p, one, S, look));
    });
    // A lower bank passes through even the small daylight window.
    if (look === 'day') sky.add({ z: -2.3, left: 116, right: 176, top: 2, bottom: 34, period: 272 }, (c) => cloud(c, p, [146, 26, 23, 6], S, look));
    SUMMITS.slice(0, FAR.length).forEach((m) => mountain(c, p, m, S, 0.62));
    SUMMITS.slice(FAR.length).forEach((m) => mountain(c, p, m, S, 0.12));
    // Foothills along the water, on from the first ones.
    c.save();
    c.shadowColor = p.shadow;
    c.shadowBlur = 2 * S;
    fillPoly(c, [[200, 116], [200, 111], [232, 109], [262, 111], [290, 106], [326, 110], [360, 104], [398, 109], [440, 105], [476, 110], [520, 104], [580, 109], [640, 103], [640, 116]], p.hill);
    c.restore();
  },
  rock(c, p, rand, S) {
    BERGS.forEach((one) => berg(c, p, one, S));
    [
      [CAPE_BACK, p.back],
      [CAPE_MID, p.mid],
      [CAPE_FRONT, p.front],
    ].forEach(([poly, colour], i, all) => {
      c.save();
      c.shadowColor = p.shadow;
      c.shadowBlur = 3 * S;
      c.shadowOffsetY = -0.4 * S;
      fillPoly(c, poly, colour);
      c.restore();
      c.save();
      trace(c, poly);
      c.clip();
      for (let k = 0; k < 12; k++) {
        // Strata, falling to the left here: the cape faces the headland.
        const x = 640 - rand() * 184;
        const y = 92 + rand() * 72;
        const w = 14 + rand() * 24;
        if (all[i + 1] && inside(all[i + 1][0], x, y)) continue;
        fillPoly(c, [[x, y], [x - w * 0.45, y + w * 0.08], [x - w, y + w * 0.32], [x - w * 0.5, y + w * 0.2 + 1.2 + rand() * 1.6]], rand() < 0.5 ? rgba(p.glint, 0.3) : rgba(p.crack, 0.32));
      }
      c.restore();
    });
  },
  /** Three cabins on the cape, the last of the light in their windows. */
  front(c, p) {
    [
      [514, 101, 1, p.band],
      [537, 97, 1.15, p.wall],
      [568, 91, 0.95, p.band],
    ].forEach(([x, y, k, colour]) => {
      c.save();
      c.translate(x, y);
      c.scale(k, k);
      fillPoly(c, [[-7, -9], [7, -9], [7, 1.5], [-7, 1.5]], colour);
      fillPoly(c, [[3, -9], [7, -9], [7, 1.5], [3, 1.5]], rgba(p.metal, 0.25));
      fillPoly(c, [[-9, -8.4], [-5.5, -15], [5.5, -15], [9, -8.4]], p.roof);
      c.fillStyle = p.metal;
      c.fillRect(3, -18, 2, 4);
      c.fillStyle = '#FFCB62';
      c.fillRect(-4.6, -6, 3, 3.4);
      c.restore();
    });
  },
  /** Foam along the cape's foot. */
  sea(c, p, t) {
    c.lineJoin = 'round';
    [0, 1].forEach((k) => {
      const w = 2 + 1.5 * Math.sin(t * 0.7 + 1 + k * 0.6);
      c.strokeStyle = rgba(p.foam, k ? 0.8 : 0.25);
      c.lineWidth = k ? 1.4 + w * 0.5 : 4 + w * 1.4;
      c.beginPath();
      CAPE_SHORE.forEach(([x, y], i) => c.lineTo(x + Math.sin(i * 2.1 + t * 0.9) * 0.7, y + 0.4));
      c.stroke();
    });
  },
  /** A small sail working across, and now and then a whale's tail. */
  near(c, p, t) {
    const x = 392 + 14 * Math.sin(t * 0.05);
    const way = Math.cos(t * 0.05) < 0 ? -1 : 1;
    c.save();
    c.translate(x, 131 + Math.sin(t * 0.9) * 0.6);
    c.rotate(0.05 * way + Math.sin(t * 0.7) * 0.03);
    c.scale(way * 0.95, 0.95);
    fillPoly(c, [[-11, -2.6], [12, -3.4], [8, 2.4], [-8, 2.4]], p.band);
    fillPoly(c, [[-11, -2.6], [12, -3.4], [11.2, -2], [-10.4, -1.4]], p.white);
    c.fillStyle = p.metal;
    c.fillRect(-0.6, -25, 0.9, 22);
    fillPoly(c, [[1, -24], [1, -4.4], [10.5, -5]], p.white);
    fillPoly(c, [[-1.4, -21.5], [-1.4, -4.4], [-9, -4.2]], p.shade);
    c.restore();
    const at = (t % 34) - 5;
    if (at < 0 || at > 5.2) return;
    const up = smooth(0, 1.4, at) * smooth(5.2, 3.6, at);
    const [wx, wy] = [298 + at * 1.6, 153];
    c.save();
    c.beginPath();
    c.rect(wx - 30, wy - 40, 60, 40);
    c.clip();
    c.translate(wx, wy + 20 * (1 - up));
    c.rotate(0.12 - at * 0.05);
    c.fillStyle = p.metal;
    c.beginPath();
    c.moveTo(-3, 2);
    c.quadraticCurveTo(-2, -8, -1.4, -11);
    c.quadraticCurveTo(-7, -18, -15, -17.5);
    c.quadraticCurveTo(-8, -22, 0, -15.4);
    c.quadraticCurveTo(8, -22, 15, -17.5);
    c.quadraticCurveTo(7, -18, 1.4, -11);
    c.quadraticCurveTo(2, -8, 3, 2);
    c.closePath();
    c.fill();
    c.restore();
    c.strokeStyle = rgba(p.foam, 0.8 * clamp(up * 1.4, 0, 1));
    c.lineWidth = 0.9;
    c.beginPath();
    c.ellipse(wx, wy, 8 + at, 1.7, 0, 0, TAU);
    c.stroke();
  },
};
