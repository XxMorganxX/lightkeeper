// The storm: a tall light on basalt columns, rain, and heavy seas that roll past the rock.
// Far behind it lies a fallen Golden Gate Bridge.

import { basalt } from './beyond.js';
import { TAU, clamp, fillPoly, mix, randomFrom, rgba, vertical } from './brushes.js';
import { fallenBridge } from './fallen_bridge.js';
import { lighthouse, soften, towerShape } from './lighthouse.js';
import { stormBeyond } from './storm_beyond.js';
const H = 166;

const STORM = {
  day: {
    sky: '#8FA3B4',
    high: '#6E8496',
    low: '#D6DDDC',
    cloud: '#5F7587',
    pale: '#C7D2D8',
    ice: '#E9EFF1',
    sea: ['#7E9CA4', '#5F838F', '#456C7B', '#315566', '#234252'],
    foam: '#F4F9F8',
    back: '#5B4044',
    mid: '#6B2E33',
    front: '#33222B',
    crack: '#1C1219',
    glint: '#B5584A',
    stone: ['#6A4A4B', '#7B3638', '#574047', '#8E4540'],
    white: '#F3F4F1',
    shade: '#AEBBC4',
    band: '#C0392F',
    metal: '#26323F',
    wall: '#E3DCCF',
    roof: '#46535F',
    rain: '#F2F7F8',
  },
  night: {
    sky: '#1D2C3D',
    high: '#141F2E',
    low: '#36505F',
    cloud: '#111B28',
    pale: '#3D5468',
    ice: '#B9CBD6',
    sea: ['#294655', '#213A49', '#1A2F3E', '#142533', '#0E1B27'],
    foam: '#BCD6DB',
    back: '#35262D',
    mid: '#4C2028',
    front: '#1D131B',
    crack: '#0D070D',
    glint: '#8E4037',
    stone: ['#46323A', '#562830', '#382932', '#663237'],
    white: '#DDE2E4',
    shade: '#7D8E9E',
    band: '#A42E2B',
    metal: '#0F1822',
    wall: '#A49E98',
    roof: '#26323F',
    rain: '#A9C2D0',
  },
};
const stormLamp = { x: 62, y: 40 };
/** The tops of the columns, stepping up to the tower and down again. */
const COLUMNS = (() => {
  const r = randomFrom(64);
  const out = [];
  let x = 8;
  while (x < 134) {
    const w = 5.4 + r() * 2.6;
    const mid = x + w / 2;
    const near = Math.abs(mid - 62);
    const top = near < 17 ? 108 : 108 + (near - 17) * (mid < 62 ? 0.78 : 0.62) + (r() - 0.5) * 7;
    out.push({ x, w, top, k: Math.floor(r() * 4) });
    x += w;
  }
  return out;
})();
const STACKS = [
  [8, 167],
  ...COLUMNS.flatMap(({ x, w, top }) => [
    [x, top],
    [x + w, top],
  ]),
  [134, 167],
];
const roller = (x, t, i) => {
  const L = 34 + i * 17;
  const a = 1.6 + i * 1.5;
  const u = ((x - t * (5 + i * 2.2) + i * 23) / L) * TAU;
  return Math.sin(u) * a * 0.55 + (0.5 + 0.5 * Math.sin(u + 0.5 * Math.cos(u))) ** 3 * -a * 1.5 + Math.sin(x * 0.021 + t * 0.4 + i) * a * 0.7;
};
const swell = (c, p, t, i, y, W) => {
  c.beginPath();
  c.moveTo(0, H + 2);
  for (let x = 0; x <= W; x += 2) c.lineTo(x, y + roller(x, t, i));
  c.lineTo(W, H + 2);
  c.closePath();
  c.fillStyle = vertical(c, y - 5, y + 16, [
    [0, mix(p.sea[Math.max(0, i - 1)], p.foam, 0.16)],
    [0.4, p.sea[i]],
    [1, p.sea[Math.min(4, i + 1)]],
  ]);
  c.fill();
  c.lineCap = 'butt';
  for (let x = 0; x < W; x += 3) {
    const v = roller(x, t, i);
    const peak = clamp((-v - (0.9 + i * 0.75)) / (1 + i * 0.8), 0, 1);
    if (peak <= 0) continue;
    c.strokeStyle = mix(p.sea[Math.max(0, i - 1)], p.foam, 0.45 + peak * 0.5);
    c.lineWidth = 0.5 + peak * (0.8 + i * 0.45);
    c.beginPath();
    c.moveTo(x, y + v + 0.3);
    c.lineTo(x + 3.06, y + roller(x + 3.06, t, i) + 0.3);
    c.stroke();
    if (i > 1 && peak > 0.3 && Math.sin(x * 2.3 + i) > 0.1) {
      c.lineWidth = 0.4;
      c.strokeStyle = rgba(p.foam, peak * 0.4);
      c.beginPath();
      c.moveTo(x, y + v + 1.5);
      c.quadraticCurveTo(x - 3, y + v + 4, x - 7, y + v + 5 + i);
      c.stroke();
    }
  }
};
export const storm = {
  palette: STORM,
  beyond: stormBeyond,
  shafts: 'blades',
  grain: 0.05,
  mist: 1,
  stars: false,
  light: { day: { beam: '#FFC24A', core: '#FFF2BE', haze: '#EFF3F2', hazeAlpha: 0.6 }, night: { haze: '#6E8CA0', hazeAlpha: 0.4 } },
  place: {
    horizon: 112,
    lamp: stormLamp,
    beam: [-0.2, 0.24],
    tower: towerShape(stormLamp, 109, 5.4, 10.5),
    sea: { x: [150, 222], y: [124, 140] },
    perches: [
      [62, 24],
      [48, 108],
      [82, 108],
      [COLUMNS[13].x + 3, COLUMNS[13].top],
      [COLUMNS[2].x + 3, COLUMNS[2].top],
    ],
    land: [STACKS],
    shore: [],
    rings: [],
    peaks: [
      [140, 112],
      [232, 112],
      [232, 104],
      [140, 104],
    ],
    reflection: null,
    window: [62, 84],
    contact: [64, 109],
  },
  birds: { count: 3, size: 1.35, speed: 29, plans: ['skim', 'dive', 'toward', 'lamp', 'eight', 'dive', 'beam', 'perch', 'exit'] },
  skyFade: 66,
  back(c, p, rand, S, sky, look, { width: W, top, wide }) {
    sky.base.fillStyle = vertical(sky.base, top, 112, [
      [0, p.high],
      [0.6, p.sky],
      [1, p.low],
    ]);
    sky.base.fillRect(0, top, W, 113 - top);
    if (wide) stormBeyond.sky(c, p, randomFrom(26), sky);
    sky.add({ z: -1.2, left: -46, right: 278, top: 14, bottom: 98, period: 232 }, (c) => {
      for (let i = 0; i < 60; i++) {
        const y = 26 + rand() * 60;
        soften(c, rand() * 232, y, 16 + rand() * 30, 4 + rand() * 8, rand() < 0.62 ? p.cloud : p.pale, 0.24 + rand() * 0.2);
      }
    });
    soften(c, 176, 101, 70, 10, p.pale, 0.9); // One bright gap, low down.
    for (let i = 0; i < 5; i++) {
      const x = 128 + i * 23;
      fillPoly(
        c,
        [
          [x, 60],
          [x + 13, 60],
          [x + 3, 112],
          [x - 14, 112],
        ],
        rgba(i % 2 ? p.pale : p.cloud, 0.13),
      );
    }
    fillPoly(
      c,
      [
        [150, 112],
        [158, 106],
        [170, 103],
        [178, 105],
        [190, 100],
        [206, 104],
        [222, 102],
        [232, 106],
        [232, 112],
      ],
      rgba(p.cloud, 0.6),
    );
    fallenBridge.still(c, p, look);
  },
  sea(c, p, t, S, memo, look, { width: W }) {
    c.fillStyle = p.sea[0];
    c.fillRect(0, 111, W, H);
    [
      [0, 114],
      [1, 119],
      [2, 127],
    ].forEach(([i, y]) => swell(c, p, t, i, y, W));
  },
  front(c, p) {
    lighthouse(c, p, stormLamp, storm.place.tower, {
      bands: [
        [56, 67],
        [79, 91],
      ],
      windows: [
        [0.4, 70],
        [0.6, 94],
      ],
      roofColour: p.band,
    });
    c.fillStyle = '#FFCB62';
    c.beginPath();
    c.roundRect(stormLamp.x - 1, 84, 2.8, 4, [1.4, 1.4, 0, 0]);
    c.fill();
  },
  rock(c, p, rand, S, look, area) {
    if (area.wide) stormBeyond.rock(c, p, randomFrom(27));
    basalt(c, p, rand, COLUMNS);
  },
  /** The big seas run in front of the rock and break on it. */
  near(c, p, t, S, memo, look, { width: W, wide }, gaze) {
    c.save();
    c.translate(gaze.x, gaze.y); // It is as far away as the rest of the bridge, and seen moved as much.
    fallenBridge.afloat(c, p, t, look); // Here and not in `sea`, which is cut off at the horizon.
    c.restore();
    if (wide) stormBeyond.near(c, p, t, (x) => roller(x, t, 1), (x) => 127 + roller(x, t, 2));
    swell(c, p, t, 3, 143, W);
    if (!memo.spray) {
      const r = randomFrom(33);
      memo.spray = Array.from({ length: 130 }, () => [r(), r(), r()]);
    }
    [
      [126, 0, 1],
      [14, 0.45, -1],
      ...(wide ? stormBeyond.spray : []),
    ].forEach(([x0, off, side]) => {
      const cycle = (t / 5.2 + off) % 1;
      const age = cycle * 5.2;
      if (age > 2.4) return;
      memo.spray.forEach(([a, b, k]) => {
        const up = 13 + a * 27;
        const x = x0 + side * ((b - 0.62) * 24 + (b - 0.5) * age * 9);
        const y = 143 - up * age + 15 * age * age;
        if (y > 147) return;
        c.fillStyle = rgba(p.foam, clamp(1.15 - age / 2.2, 0, 1) * 0.85);
        c.beginPath();
        c.arc(x, y, 0.22 + k * k * 0.85, 0, TAU);
        c.fill();
      });
      soften(c, x0, 138 - age * 4, 17 + age * 5, 7 + age * 4, p.foam, 0.6 * clamp(1 - age / 1.8, 0, 1));
    });
    swell(c, p, t, 4, 156, W);
  },
  air(c, p, t, S, memo, look, { width: W, top, wide }) {
    if (wide) stormBeyond.glow(c, p, t, look);
    const across = W + 48;
    const down = 180 - top;
    if (!memo.rain) {
      const r = randomFrom(12);
      memo.rain = Array.from({ length: Math.round((95 * across * down) / (280 * 180)) }, () => [r() * across, r() * (down - 10), r()]);
    }
    c.lineCap = 'round';
    memo.rain.forEach(([x, y, k]) => {
      const fall = ((y + t * (95 + k * 70)) % down) - 8;
      const at = (x - fall * 0.3 + across * 2) % across;
      const l = 3 + k * 5;
      c.strokeStyle = rgba(p.rain, (0.16 + k * 0.26) * clamp((fall - 14) / 46, 0, 1));
      c.lineWidth = 0.28 + k * 0.28;
      c.beginPath();
      c.moveTo(at, top + fall);
      c.lineTo(at - l * 0.3, top + fall + l);
      c.stroke();
    });
  },
};
