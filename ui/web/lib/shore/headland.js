// The headland: a layered paper coast, mountain and cottage, over a gouache sea.

import { TAU, fillPoly, inside, randomFrom, rgba, trace, vertical } from './brushes.js';
import { headlandBeyond } from './headland_beyond.js';
const H = 166;
const HORIZON = 113;

const RIDGE = [
  [102, 113],
  [117, 105],
  [127, 99],
  [137, 86],
  [145, 91],
  [158, 68],
  [163, 74],
  [171, 86],
  [180, 77],
  [191, 92],
  [203, 97],
  [215, 106],
  [232, 110],
  [232, 114],
  [102, 114],
];
const SPINES = [
  [
    [137, 86],
    [140, 94],
    [137, 102],
    [142, 114],
  ],
  [
    [158, 68],
    [160, 77],
    [155, 86],
    [162, 96],
    [157, 105],
    [163, 114],
  ],
  [
    [180, 77],
    [182, 87],
    [178, 95],
    [185, 104],
    [183, 114],
  ],
];
const SHADES = [
  [...SPINES[0], [150, 114], [148, 102], [145, 91]],
  [...SPINES[1], [174, 114], [169, 97], [171, 86], [163, 74]],
  [...SPINES[2], [232, 114], [232, 110], [215, 106], [203, 97], [191, 92]],
];
const ROCK_BACK = [
  [0, 104],
  [14, 99],
  [28, 97],
  [42, 100],
  [58, 101],
  [74, 102],
  [90, 104],
  [100, 109],
  [112, 118],
  [122, 124],
  [140, 131],
  [152, 141],
  [172, 148],
  [186, 158],
  [198, 167],
  [0, 167],
];
const ROCK_MID = [
  [0, 109],
  [20, 105],
  [36, 108],
  [54, 106],
  [76, 110],
  [94, 115],
  [106, 125],
  [126, 132],
  [138, 142],
  [158, 150],
  [170, 160],
  [178, 167],
  [0, 167],
];
const ROCK_FRONT = [
  [0, 120],
  [18, 123],
  [34, 119],
  [52, 128],
  [74, 131],
  [88, 142],
  [110, 147],
  [124, 158],
  [138, 167],
  [0, 167],
];
const STACK = [
  [186, 142],
  [190, 134],
  [196, 129],
  [202, 131],
  [207, 137],
  [212, 142],
];
const PERCHES = [
  [24, 96.6],
  [198, 129],
  [70.5, 82.6],
  [83, 82.6],
  [57.5, 35.5],
  [104, 111],
];

/** Where things are, so birds, light and foam find their way round. */
const HEADLAND = {
  horizon: HORIZON,
  lamp: { x: 57.5, y: 50.5 },
  beam: [-0.3, 0.165],
  tower: [
    [51, 56],
    [64, 56],
    [69, 104],
    [46, 104],
  ],
  sea: { x: [142, 220], y: [120, 135], shy: [176, 220, 123] },
  perches: PERCHES,
  land: [ROCK_BACK, STACK],
  shore: ROCK_BACK.slice(7, -1),
  rings: [[199, 141.4, 14.5]],
  peaks: RIDGE,
  reflection: [159, 17],
  window: [75, 96.5],
  contact: [76, 105],
  fireflies: [{ ground: [[4, 108], [36, 108], [76, 110], [94, 115], [112, 126]], count: 7 }],
};

const PALETTE = {
  day: {
    sky: '#CFE3F2',
    ice: '#FCFEFF',
    iceMid: '#DCECF7',
    iceDark: '#8FB6D8',
    hill: '#B7CEE3',
    sea: ['#8CC7CB', '#5FAFC0', '#3F93AE', '#2F7899', '#27607F'],
    foam: '#FFFBF0',
    back: '#8A5B49',
    mid: '#B3423A',
    front: '#6E2028',
    crack: '#4F171F',
    glint: '#D9705C',
    white: '#FDFCF8',
    shade: '#D3DCE8',
    band: '#CB3E3B',
    metal: '#33506F',
    wall: '#F6EFE2',
    roof: '#5A7899',
    shadow: 'rgba(28,44,70,.38)',
  },
  night: {
    sky: '#1B3150',
    ice: '#DCEBFA',
    iceMid: '#A9C6E3',
    iceDark: '#4A6C97',
    hill: '#22395A',
    sea: ['#2C5472', '#234663', '#1C3A57', '#162E49', '#11243B'],
    foam: '#BFD6E2',
    back: '#5A3A35',
    mid: '#7F2C2D',
    front: '#43141D',
    crack: '#2A0B13',
    glint: '#B0503F',
    white: '#E9EDF3',
    shade: '#98A9C0',
    band: '#B23437',
    metal: '#1B2D45',
    wall: '#C9C6C2',
    roof: '#33496A',
    shadow: 'rgba(0,4,12,.55)',
  },
};

/** The tower, the lamp room and the cottage. */
function buildings(c, p) {
  const tower = [
    [51, 56],
    [64, 56],
    [69, 104],
    [46, 104],
  ];
  const band = (y0, y1) => {
    const w = (y) => ((y - 56) / 48) * 5;
    return [
      [51 - w(y0), y0],
      [64 + w(y0), y0 + 0.6],
      [64 + w(y1), y1 + 0.6],
      [51 - w(y1), y1],
    ];
  };
  fillPoly(
    c,
    [
      [69, 90],
      [86, 90],
      [86, 104],
      [69, 104],
    ],
    p.wall,
  );
  fillPoly(
    c,
    [
      [80, 90],
      [86, 90],
      [86, 104],
      [80, 104],
    ],
    rgba(p.shade, 0.75),
  );
  fillPoly(
    c,
    [
      [66.5, 90.6],
      [70.5, 82.6],
      [83.5, 82.6],
      [89, 90.6],
    ],
    p.roof,
  );
  fillPoly(
    c,
    [
      [73, 94.5],
      [76.5, 94.5],
      [76.5, 98.5],
      [73, 98.5],
    ],
    '#FFCB62',
  );
  fillPoly(c, tower, p.white);
  [
    [66, 78],
    [88, 97],
  ].forEach(([a, b]) => fillPoly(c, band(a, b), p.band));
  c.save();
  trace(c, tower);
  c.clip();
  fillPoly(
    c,
    [
      [59.5, 56],
      [66, 56],
      [72, 104],
      [61, 104],
    ],
    rgba(p.metal, 0.2),
  );
  c.restore();
  c.fillStyle = p.metal;
  c.beginPath();
  c.roundRect(55, 96, 5, 8, [2.5, 2.5, 0, 0]);
  c.fill();
  c.fillRect(56, 60.4, 3, 3.6);
  c.fillRect(56.2, 81.5, 3, 3.6);
  c.fillRect(47, 55, 21, 2.2);
  c.fillRect(50.5, 45, 1.5, 10);
  c.fillRect(63, 45, 1.5, 10);
  c.strokeStyle = p.metal;
  c.lineWidth = 0.6;
  c.beginPath();
  c.moveTo(47.4, 51.6);
  c.lineTo(67.6, 51.6);
  for (let x = 47.4; x < 68; x += 3.36) {
    c.moveTo(x, 51.6);
    c.lineTo(x, 55);
  }
  c.stroke();
  fillPoly(
    c,
    [
      [49, 45.4],
      [57.5, 38],
      [66, 45.4],
    ],
    p.metal,
  );
  c.fillStyle = p.metal;
  c.fillRect(57, 35.5, 1, 3.4);
}

export const headland = {
  palette: PALETTE,
  place: HEADLAND,
  beyond: headlandBeyond,
  shafts: 'steps',
  fade: true,
  grain: 0.085,
  birds: { count: 3, size: 1.3, speed: 26, plans: ['eight', 'dive', 'lamp', 'skim', 'perch', 'toward', 'beam', 'soar', 'exit'] },
  back(c, p, rand, S, sky, look, area) {
    if (area.wide) headlandBeyond.sky(c, p, sky, S, look, area);
    const lift = (blur, dy) => {
      c.shadowColor = p.shadow;
      c.shadowBlur = blur * S;
      c.shadowOffsetY = dy * S;
    };
    c.save();
    lift(2.4, 0.5);
    fillPoly(c, RIDGE, p.iceMid);
    SHADES.forEach((s) => {
      c.save();
      trace(c, RIDGE);
      c.clip();
      fillPoly(c, s, p.iceDark);
      c.restore();
    });
    // Snow caps, cut as separate sheets.
    lift(1.4, 0.4);
    fillPoly(
      c,
      [
        [158, 68],
        [163, 74],
        [167, 80],
        [163, 79.5],
        [161, 84],
        [157.5, 80],
        [153, 85],
        [150, 82],
      ],
      p.ice,
    );
    fillPoly(
      c,
      [
        [180, 77],
        [185, 84],
        [188, 88],
        [183.5, 87],
        [180, 91],
        [177, 87],
        [173, 88.5],
        [172.5, 85],
      ],
      p.ice,
    );
    fillPoly(
      c,
      [
        [137, 86],
        [141, 88.5],
        [143, 91],
        [139, 91.5],
        [136, 95],
        [133, 92],
        [130.5, 94],
      ],
      p.ice,
    );
    lift(2, 0.4);
    fillPoly(
      c,
      [
        [80, 114],
        [96, 108],
        [116, 111],
        [138, 109.5],
        [160, 112],
        [186, 110],
        [210, 111.5],
        [232, 109],
        [232, 116],
        [80, 116],
      ],
      p.hill,
    );
    c.restore();
  },
  rock(c, p, rand, S, look, area) {
    [
      [ROCK_BACK, p.back],
      [ROCK_MID, p.mid],
      [ROCK_FRONT, p.front],
    ].forEach(([poly, col], i) => {
      c.save();
      c.shadowColor = p.shadow;
      c.shadowBlur = 3 * S;
      c.shadowOffsetY = -0.4 * S;
      fillPoly(c, poly, col);
      c.restore();
      c.save();
      trace(c, poly);
      c.clip();
      const next = [ROCK_MID, ROCK_FRONT, null][i];
      for (let k = 0; k < 13; k++) {
        // Strata: long thin slips that fall with the headland.
        const x = rand() * (i === 2 ? 110 : 165);
        const y = 98 + rand() * 66;
        const w = 16 + rand() * 26;
        const fall = w * 0.3;
        if (next && inside(next, x, y)) continue;
        fillPoly(
          c,
          [
            [x, y],
            [x + w * 0.45, y + fall * 0.25],
            [x + w, y + fall],
            [x + w * 0.5, y + fall * 0.6 + 1.2 + rand() * 1.6],
          ],
          rand() < 0.5 ? rgba(p.glint, 0.3) : rgba(p.crack, 0.32),
        );
      }
      c.restore();
    });
    c.save();
    c.shadowColor = p.shadow;
    c.shadowBlur = 2 * S;
    fillPoly(c, STACK, p.back);
    fillPoly(
      c,
      [
        [188, 142],
        [193, 136],
        [199, 134],
        [204, 138],
        [208, 142],
      ],
      p.mid,
    );
    c.restore();
    if (area.wide) headlandBeyond.rock(c, p, rand, S);
  },
  sea(c, p, t, S, memo, look, { width: W, wide }) {
    c.fillStyle = vertical(c, HORIZON, H, [
      [0, p.sea[0]],
      [0.3, p.sea[1]],
      [0.65, p.sea[2]],
      [1, p.sea[3]],
    ]);
    c.fillRect(0, HORIZON, W, H - HORIZON);
    if (!memo.dabs) {
      const r = randomFrom(77);
      memo.dabs = Array.from({ length: Math.round((330 * W) / 232) }, () => {
        const u = r() ** 1.35;
        return { x: r() * (W + 20) - 10, u, len: 4 + r() * 9, ph: r() * TAU, k: r() };
      });
    }
    c.lineCap = 'round';
    memo.dabs.forEach((d) => {
      const y = HORIZON + 1.5 + d.u * 53 + Math.sin(t * 0.8 + d.x * 0.045 + d.u * 9) * (0.4 + d.u * 1.5);
      const x = d.x + Math.sin(t * 0.45 + d.ph) * (1.5 + d.u * 4);
      const tone = d.k < 0.3 ? p.sea[1] : d.k < 0.55 ? p.sea[3] : d.k < 0.74 ? p.sea[4] : d.k < 0.9 ? p.sea[0] : p.foam;
      const l = d.len * (0.55 + d.u);
      c.strokeStyle = rgba(tone, (d.k > 0.9 ? 0.85 : 0.5) * (0.6 + 0.4 * Math.sin(t * 0.9 + d.ph)));
      c.lineWidth = 0.6 + d.u * 1.7;
      c.beginPath();
      c.moveTo(x - l / 2, y + 0.4);
      c.quadraticCurveTo(x, y - 0.7 - d.u, x + l / 2, y + 0.3);
      c.stroke();
    });
    // Swells that roll in from the horizon and break up into dry strokes.
    for (let k = 0; k < 3; k++) {
      const u = (t * 0.045 + k / 3) % 1;
      const y0 = HORIZON + 2 + u ** 1.5 * 52;
      const a = Math.sin(u * Math.PI);
      for (let i = 0; i < W / 15; i++) {
        const gap = Math.sin(i * 2.3 + k * 4.1);
        if (gap < -0.25) continue;
        const x = i * 15 + Math.sin(k * 3 + i) * 5;
        const y = y0 + Math.sin(x * 0.045 + k * 2 + t * 0.2) * (1 + u * 3);
        c.strokeStyle = rgba(p.foam, a * (0.35 + gap * 0.4));
        c.lineWidth = 0.5 + u * 1.8;
        c.beginPath();
        c.moveTo(x, y);
        c.quadraticCurveTo(x + 5, y - 1 - u, x + 9 + gap * 3, y + 0.4);
        c.stroke();
      }
    }
    if (wide) headlandBeyond.sea(c, p, t);
  },
  front(c, p, rand, area) {
    buildings(c, p);
    if (area.wide) headlandBeyond.front(c, p);
  },
  near(c, p, t, S, memo, look, area) {
    if (area.wide) headlandBeyond.near(c, p, t);
  },
};
