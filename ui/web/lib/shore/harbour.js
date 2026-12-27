// The harbour in the fog: pine islands, still water, two small boats and a jetty.

import { TAU, brush, clamp, fillPoly, mix, randomFrom, rgba, vertical } from './brushes.js';
import { harbourBeyond } from './harbour_beyond.js';
import { lighthouse, soften, towerShape } from './lighthouse.js';
const H = 166;

const HARBOUR = {
  day: {
    sky: '#DCE6E2',
    high: '#C9D9DC',
    low: '#F6EBDD',
    mist: '#F3F1EA',
    pines: ['#C3D1CF', '#9DB5B3', '#6F9190', '#3F6664'],
    ice: '#F7F4EC',
    sea: ['#CFDDDB', '#AEC6C7', '#8AACB0', '#668E96', '#4A737D'],
    foam: '#FBFBF6',
    back: '#A5695A',
    mid: '#A5463C',
    front: '#5E262C',
    crack: '#3B171E',
    glint: '#DB8A6E',
    moss: '#6F8459',
    white: '#FBF9F2',
    shade: '#CFD3D2',
    band: '#BC3F37',
    metal: '#34474F',
    wall: '#B5433A',
    roof: '#4B5D63',
    wood: '#8A6B56',
    woodDark: '#54403A',
    hull: ['#2F6E7C', '#E3A73F'],
  },
  night: {
    sky: '#223A4B',
    high: '#1A2F42',
    low: '#3F5663',
    mist: '#5C7785',
    pines: ['#35505F', '#284352', '#1C3442', '#112430'],
    ice: '#CBDADF',
    sea: ['#3A5563', '#2D4756', '#223A49', '#192E3C', '#11222E'],
    foam: '#B7D0D6',
    back: '#553A3A',
    mid: '#632B2C',
    front: '#2F141C',
    crack: '#190A10',
    glint: '#A65A4A',
    moss: '#33473F',
    white: '#E4E8E6',
    shade: '#8295A0',
    band: '#982F2D',
    metal: '#121F29',
    wall: '#7B2D2B',
    roof: '#22323B',
    wood: '#54463F',
    woodDark: '#2A2324',
    hull: ['#1E4C5A', '#A8782F'],
  },
};
const harbourLamp = { x: 54, y: 52 };
const ISLET = [
  [0, 112],
  [8, 107],
  [22, 104],
  [38, 103],
  [66, 103],
  [78, 106],
  [90, 112],
  [98, 120],
  [112, 124],
  [116, 130],
  [104, 134],
  [84, 137],
  [60, 141],
  [34, 143],
  [12, 147],
  [0, 149],
];
const pine = (c, x, y, h, col, r) => {
  c.fillStyle = col;
  c.fillRect(x - h * 0.03, y - h * 0.2, h * 0.06, h * 0.22);
  const tiers = 5;
  c.beginPath();
  c.moveTo(x, y - h);
  for (let i = 1; i <= tiers; i++) {
    const u = i / tiers;
    const w = h * (0.05 + u * 0.2) * (0.86 + r() * 0.28);
    c.lineTo(x + w, y - h + h * 0.88 * u);
    c.lineTo(x + w * 0.45, y - h + h * 0.88 * u - h * 0.02);
  }
  for (let i = tiers; i >= 1; i--) {
    const u = i / tiers;
    const w = h * (0.05 + u * 0.2) * (0.86 + r() * 0.28);
    c.lineTo(x - w * 0.45, y - h + h * 0.88 * u - h * 0.02);
    c.lineTo(x - w, y - h + h * 0.88 * u);
  }
  c.closePath();
  c.fill();
};
const ISLES = [
  // Four depths of island, each darker than the one behind.
  [[60, 232, 101, 7, 0]],
  [
    [112, 190, 101.5, 11, 1],
    [206, 250, 101.5, 13, 1],
  ],
  [
    [84, 128, 103, 13, 2],
    [168, 214, 103, 17, 2],
  ],
  [[186, 246, 106, 27, 3]],
];
export const harbour = {
  palette: HARBOUR,
  beyond: harbourBeyond,
  shafts: 'streaks',
  grain: 0.055,
  mist: 1.25,
  light: { day: { beam: '#FFC15A', core: '#FFE7A6', haze: '#FFFFFF', hazeAlpha: 0.7 }, night: { haze: '#8FAAB6', hazeAlpha: 0.5 } },
  place: {
    horizon: 102,
    lamp: harbourLamp,
    beam: [-0.26, 0.17],
    tower: towerShape(harbourLamp, 104, 6.2, 9.8),
    sea: { x: [122, 172], y: [114, 146] },
    perches: [
      [178.6, 121.5],
      [199.6, 125.5],
      [84, 107],
      [54, 36],
      [20, 90],
    ],
    land: [
      ISLET,
      [
        [170, 128],
        [232, 128],
        [232, 166],
        [176, 166],
      ],
    ],
    shore: ISLET.slice(7, 12),
    rings: [],
    peaks: [
      [100, 104],
      [232, 104],
      [232, 78],
      [100, 88],
    ],
    reflection: null,
    window: [21.5, 97],
    contact: [58, 105],
    fireflies: [{ ground: [[3, 113], [22, 108], [66, 108], [90, 113], [108, 125]], count: 8 }],
  },
  birds: { count: 3, size: 1.3, speed: 24, plans: ['eight', 'perch', 'toward', 'dive', 'soar', 'lamp', 'skim', 'beam', 'exit'] },
  skyFade: 58,
  back(c, p, rand, S, sky, look, { width: W, top, wide }) {
    sky.base.fillStyle = vertical(sky.base, top, 102, [
      [0, p.high],
      [0.5, p.sky],
      [1, p.low],
    ]);
    sky.base.fillRect(0, top, W, 103 - top);
    if (look === 'day') sky.add({ z: -2, top: 18, bottom: 32 }, (c) => soften(c, 112, 25, 86, 7, p.mist, 0.6));
    if (wide) harbourBeyond.sky(c, p, randomFrom(28), sky, look, pine);
    ISLES.forEach((row) => {
      row.forEach(([x0, x1, y, h, k]) => {
        const mid = (x0 + x1) / 2;
        const half = (x1 - x0) / 2;
        const rise = (x) => Math.max(0, 1 - ((x - mid) / half) ** 2) ** 0.5;
        const col = p.pines[k];
        c.beginPath();
        c.moveTo(x0, y + 1);
        for (let x = x0; x <= x1; x += 2) c.lineTo(x, y - rise(x) * h * 0.42);
        c.lineTo(x1, y + 1);
        c.closePath();
        c.fillStyle = col;
        c.fill();
        for (let x = x0 + 2; x < x1 - 1; x += h * (0.17 + rand() * 0.18))
          pine(c, x, y - rise(x) * h * 0.36 + h * 0.1, h * (0.62 + rand() * 0.6) * (0.55 + rise(x) * 0.5), mix(col, p.mist, rand() * 0.12), rand);
      });
      c.fillStyle = vertical(c, 84, 103, [
        [0, rgba(p.mist, 0)],
        [1, rgba(p.mist, 0.55)],
      ]);
      c.fillRect(0, 84, W, 19);
    });
    if (wide) harbourBeyond.village(c, p, randomFrom(29));
  },
  sea(c, p, t, S, memo, look, { width: W, wide }) {
    c.fillStyle = vertical(c, 102, H, [
      [0, p.sea[0]],
      [0.3, p.sea[1]],
      [0.65, p.sea[2]],
      [1, p.sea[4]],
    ]);
    c.fillRect(0, 101, W, H);
    c.lineCap = 'round';
    if (!memo.glass) {
      const r = randomFrom(48);
      memo.glass = Array.from({ length: Math.round((210 * W) / 232) }, () => ({ x: r() * W, u: r(), k: r(), s: r() * TAU }));
    }
    memo.glass.forEach((g) => {
      // The dark of the pines hangs in the water, combed level by it.
      const right = g.x > 176 && g.x < 246;
      const reach = right ? 0.62 : g.x > 84 ? 0.24 : 0.12;
      const y = 103 + g.u ** 1.2 * 60;
      const dark = g.u < reach;
      const x = g.x + Math.sin(t * 0.55 + g.s + y * 0.2) * (0.5 + g.u * 2.4);
      const l = 3 + g.k * 6 + g.u * 7;
      c.strokeStyle = rgba(
        dark ? p.pines[right ? 3 : 2] : g.k < 0.5 ? p.sea[3] : p.foam,
        (dark ? 0.42 : 0.24) * (0.7 + 0.3 * Math.sin(t * 0.8 + g.s)),
      );
      c.lineWidth = 0.6 + g.u * 1.1;
      c.beginPath();
      c.moveTo(x - l, y);
      c.quadraticCurveTo(x, y + Math.sin(t + g.s) * 0.4, x + l, y);
      c.stroke();
    });
    for (let i = 0; i < 12; i++) {
      const y = 143 + i * 1.8;
      const x = harbourLamp.x + Math.sin(t * 0.9 + i * 1.4) * (0.7 + i * 0.25);
      c.strokeStyle = rgba(i % 5 < 2 ? p.band : p.white, 0.4 - i * 0.026);
      c.lineWidth = 1.2;
      c.beginPath();
      c.moveTo(x - 8 + i * 0.3, y);
      c.lineTo(x + 8 - i * 0.3, y);
      c.stroke();
    }
    if (wide) harbourBeyond.sea(c, p, t);
  },
  front(c, p, rand, area, S) {
    if (area.wide) harbourBeyond.front(c, p, randomFrom(30), S, pine);
    [
      [6, 107, 30],
      [13, 106, 22],
      [82, 108, 19],
      [89, 112, 13],
    ].forEach(([x, y, h]) => pine(c, x, y, h, p.pines[3], rand));
    fillPoly(
      c,
      [
        [14, 91],
        [33, 91],
        [33, 104.5],
        [14, 104.5],
      ],
      p.wall,
    );
    c.strokeStyle = rgba(p.crack, 0.25);
    c.lineWidth = 0.35;
    for (let y = 93; y < 104; y += 2) {
      c.beginPath();
      c.moveTo(14, y);
      c.lineTo(33, y);
      c.stroke();
    }
    fillPoly(
      c,
      [
        [11.5, 92],
        [17, 83.5],
        [30, 83.5],
        [35.5, 92],
      ],
      p.roof,
    );
    c.fillStyle = p.roof;
    c.fillRect(27, 80, 2.6, 5);
    c.fillStyle = p.white;
    c.fillRect(18.4, 94, 6.2, 6);
    c.fillStyle = '#FFCB62';
    c.fillRect(19, 94.6, 5, 4.8);
    c.fillStyle = p.white;
    c.fillRect(21.2, 94, 0.6, 6);
    c.fillRect(27.4, 96, 4, 8.6);
    lighthouse(c, p, harbourLamp, harbour.place.tower, {
      bands: [[90, 97]],
      windows: [
        [0.3, 64],
        [0.5, 79],
      ],
      roofColour: p.band,
    });
  },
  rock(c, p, rand, S, look, area) {
    if (area.wide) harbourBeyond.rock(c, p, randomFrom(31));
    fillPoly(c, ISLET, p.mid);
    brush(c, ISLET, rand, {
      count: 900,
      length: 8,
      width: 2,
      alpha: 0.7,
      angle: (x) => 0.12 + Math.sin(x * 0.1) * 0.35,
      pick: (x, y, r) => {
        const low = clamp((y - 104) / 40, 0, 1);
        return r < 0.35 ? mix(p.back, p.front, low) : r < 0.6 ? mix(p.mid, p.crack, low * 0.8) : r < 0.8 ? mix(p.glint, p.mid, low) : p.front;
      },
    });
    const turf = [
      [0, 112],
      [8, 107],
      [22, 104],
      [38, 103],
      [66, 103],
      [78, 106],
      [90, 112],
      [80, 111],
      [70, 108.5],
      [58, 110],
      [44, 107.5],
      [30, 110],
      [16, 111],
      [6, 116],
      [0, 117],
    ];
    fillPoly(c, turf, p.moss);
    brush(c, turf, rand, {
      count: 240,
      length: 3,
      width: 0.8,
      alpha: 0.7,
      angle: () => 1.4,
      pick: (x, y, r) => (r < 0.5 ? p.moss : r < 0.8 ? p.pines[3] : p.glint),
    });
    // The jetty.
    const post = (x, y, b) => {
      c.fillStyle = p.woodDark;
      c.fillRect(x - 1.1, y, 2.6, b - y);
      c.fillStyle = mix(p.wood, p.glint, 0.3);
      c.fillRect(x - 1.1, y, 0.9, b - y);
    };
    [
      [182, 146],
      [204, 152],
      [226, 160],
    ].forEach(([x, b]) => post(x, 130, b));
    fillPoly(
      c,
      [
        [174, 130],
        [232, 137],
        [232, 146],
        [174, 135],
      ],
      p.wood,
    );
    c.strokeStyle = rgba(p.woodDark, 0.7);
    c.lineWidth = 0.4;
    for (let x = 176; x < 232; x += 3.4) {
      const u = (x - 174) / 58;
      c.beginPath();
      c.moveTo(x, 130 + u * 7);
      c.lineTo(x - 0.6, 135 + u * 11);
      c.stroke();
    }
    fillPoly(
      c,
      [
        [174, 135],
        [232, 146],
        [232, 148.4],
        [174, 136.6],
      ],
      p.woodDark,
    );
    [
      [178, 121.5, 150],
      [199, 125.5, 156],
      [221, 129.5, 164],
    ].forEach(([x, y, b]) => {
      post(x, y, b);
      c.strokeStyle = '#D9C6A4';
      c.lineWidth = 0.9;
      c.beginPath();
      c.moveTo(x - 1.2, y + 4);
      c.lineTo(x + 1.6, y + 4.5);
      c.moveTo(x - 1.2, y + 5.4);
      c.lineTo(x + 1.6, y + 5.9);
      c.stroke();
    });
  },
  /** Two small boats, and fog that slides across everything behind them. */
  near(c, p, t, S, memo, look, { width: W, wide }) {
    const banks = wide ? 9 : 4;
    for (let i = 0; i < banks; i++) {
      const k = i % 4;
      const x = ((i * 88 + t * (1.4 + k * 0.5)) % (W + 108)) - 54;
      soften(c, x, 101 + k * 5.5, 58, 5 + k * 1.3, p.mist, 0.5);
    }
    if (wide) harbourBeyond.near(c, p, t);
    [
      [151, 153, 1, 0],
      [134, 124, 0.56, 1],
    ].forEach(([x, y, k, hull], i) => {
      c.save();
      c.translate(x, y + Math.sin(t * 0.9 + i * 2) * 0.7 * k);
      c.rotate(Math.sin(t * 0.7 + i) * 0.035);
      c.scale(k, k);
      soften(c, 0, 4, 21, 3, p.sea[4], 0.7);
      c.fillStyle = p.woodDark;
      c.fillRect(-1.6, -24, 1.2, 22);
      fillPoly(
        c,
        [
          [0.4, -22.5],
          [0.4, -4],
          [12, -4.6],
        ],
        rgba(p.white, 0.95),
      );
      fillPoly(
        c,
        [
          [-2.4, -20],
          [-2.4, -4.4],
          [-10, -4.4],
        ],
        rgba(p.shade, 0.95),
      );
      c.beginPath();
      c.moveTo(-17, -3);
      c.quadraticCurveTo(-13, 4.6, -6, 4.6);
      c.lineTo(9, 4.6);
      c.quadraticCurveTo(15, 3, 17.5, -4);
      c.quadraticCurveTo(0, -0.4, -17, -3);
      c.closePath();
      c.fillStyle = p.hull[hull];
      c.fill();
      c.strokeStyle = p.white;
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(-16.6, -2.2);
      c.quadraticCurveTo(0, 0.6, 17, -3.1);
      c.stroke();
      c.restore();
    });
  },
};
