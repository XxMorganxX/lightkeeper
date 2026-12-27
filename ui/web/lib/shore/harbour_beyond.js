// The harbour's wider world: hills in the fog, the village over the water, and the quay at the
// jetty's near end with its boathouse and pines.
import { BEYOND_AREA, skyDisc } from './beyond.js';
import { brush, clamp, fillPoly, mix, rgba } from './brushes.js';
import { soften } from './lighthouse.js';
const { width: W } = BEYOND_AREA;

const HILLS = [
  // [height, how far the fog hides it, waves]
  [92, 0.6, 0.0105, 1.2],
  [66, 0.5, 0.0145, 3.4],
  [40, 0.32, 0.019, 0.3],
];
const VILLAGE = { from: 268, to: 418, y: 104 };
const QUAY = [
  [386, 167],
  [398, 157],
  [420, 150],
  [446, 145],
  [478, 141],
  [520, 138],
  [566, 133],
  [604, 130],
  [640, 127],
  [640, 167],
];
const TURF = [[420, 150], [446, 145], [478, 141], [520, 138], [566, 133], [604, 130], [640, 127], [640, 137], [604, 139], [570, 144], [530, 145], [490, 149], [452, 150], [430, 154]];

const ridge = (x, [height, , pace, start]) => {
  const rise = clamp((x - 190) / 210, 0, 1);
  return 103 - rise * height * (0.62 + 0.26 * Math.sin(x * pace + start) + 0.12 * Math.sin(x * pace * 2.7 + start * 2));
};

function house(c, p, x, y, w, h, colour, { door = false } = {}) {
  c.fillStyle = colour;
  c.fillRect(x, y - h, w, h);
  c.fillStyle = rgba(p.crack, 0.14);
  c.fillRect(x + w * 0.62, y - h, w * 0.38, h);
  fillPoly(c, [[x - 1, y - h + 0.3], [x + w * 0.22, y - h - w * 0.42], [x + w * 0.78, y - h - w * 0.42], [x + w + 1, y - h + 0.3]], p.roof);
  c.fillStyle = '#FFCB62';
  const n = Math.max(1, Math.round(w / 5));
  for (let i = 0; i < n; i++) if (!(door && i === n - 1)) c.fillRect(x + (w * (i + 0.5)) / n - 0.9, y - h * 0.68, 1.8, 2.1);
}

export const harbourBeyond = {
  area: BEYOND_AREA,
  fireflies: [{ ground: [[424, 151], [478, 143], [566, 136], [634, 130]], count: 14 }],
  rings: [],
  peaks: [[100, 104], [100, 88], [232, 60], [330, 40], [640, 10], [640, 104]],
  lit: [[300, 84, 80, 0.4]],
  sky(c, p, rand, sky, look, pine) {
    sky.add({ z: -2.8, left: 240, right: 432, top: -168, bottom: 24, period: W }, (c) => {
      skyDisc(c, 336, -72, 19, look, { face: look === 'day' ? '#FFF6E2' : '#DCE8EC', glow: look === 'day' ? '#FFF0CF' : '#8FAAB6', strength: 0.85 });
    });
    // Thin cloud, combed level.
    for (let i = 0; i < 9; i++) {
      const x = 60 + rand() * 560;
      const y = -96 + rand() * 120;
      const rx = 60 + rand() * 80;
      const ry = 2.5 + rand() * 4;
      sky.add({ z: -2.4 + ry * 0.17, left: x - rx, right: x + rx, top: y - ry, bottom: y + ry, period: W }, (c) => soften(c, x, y, rx, ry, p.mist, 0.5));
    }
    HILLS.forEach((hill, k) => {
      const colour = mix(p.pines[Math.min(3, k + 1)], p.mist, hill[1]);
      c.fillStyle = colour;
      c.beginPath();
      c.moveTo(186, 104);
      for (let x = 186; x <= W + 3; x += 3) c.lineTo(x, ridge(x, hill));
      c.lineTo(W + 3, 104);
      c.fill();
      const tall = 6 + k * 4;
      for (let x = 200; x < W; x += tall * (0.28 + rand() * 0.3)) pine(c, x, ridge(x, hill) + tall * 0.22, tall * (0.7 + rand() * 0.6), colour, rand);
      // Trees down its face, a shade apart, so it reads as woods and not a wall.
      for (let i = 0; i < 90; i++) {
        const x = 210 + rand() * (W - 210);
        const y = ridge(x, hill);
        pine(c, x, y + (104 - y) * rand() + tall * 0.3, tall * (0.6 + rand() * 0.5), mix(colour, p.pines[3], 0.06 + rand() * 0.12), rand);
      }
      // Fog lies in the valley before it, and thins out to the left where the hills begin.
      for (let i = 0; i < 9; i++) soften(c, 262 + i * 46, 104 - k * 2, 58, hill[0] * (0.52 - k * 0.06), p.mist, 0.62);
    });
  },
  /** The village stands in front of the last hill and behind the fog on the water. */
  village(c, p, rand) {
    const { from, to, y } = VILLAGE;
    fillPoly(c, [[from - 22, y + 1], [from - 6, y - 3], [from + 40, y - 6], [to - 40, y - 7], [to + 8, y - 4], [to + 34, y + 1]], mix(p.pines[3], p.mist, 0.3));
    const colours = [p.wall, p.white, p.hull[1], p.wall, p.hull[0], p.white, p.wall];
    const row = (n, base, h, first) => {
      let x = first;
      for (let i = 0; i < n; i++) {
        const w = 9 + rand() * 6;
        house(c, p, x, base, w, h * (0.85 + rand() * 0.35), mix(colours[Math.floor(rand() * colours.length)], p.mist, 0.2));
        x += w + 2 + rand() * 3;
      }
    };
    row(7, y - 7, 8, from + 12);
    // The church, over the roofs.
    const [cx, cy] = [from + 78, y - 8];
    c.fillStyle = mix(p.white, p.mist, 0.1);
    c.fillRect(cx, cy - 20, 8, 20);
    fillPoly(c, [[cx - 1, cy - 19.6], [cx + 4, cy - 37], [cx + 9, cy - 19.6]], p.roof);
    c.fillStyle = '#FFCB62';
    c.fillRect(cx + 3, cy - 15, 2, 4);
    row(9, y, 8.5, from);
  },
  sea(c, p, t) {
    // The village's windows, drawn out on the water.
    for (let i = 0; i < 26; i++) {
      const x = VILLAGE.from + 4 + ((i * 37) % (VILLAGE.to - VILLAGE.from));
      const y = 106 + (i % 5) * 2.7;
      const l = 1.6 + (i % 3) + Math.sin(t * 1.1 + i) * 1;
      c.strokeStyle = rgba('#FFCB62', 0.42 - (i % 5) * 0.06);
      c.lineWidth = 0.8;
      c.beginPath();
      c.moveTo(x - l + Math.sin(t * 0.8 + i) * 0.6, y);
      c.lineTo(x + l + Math.sin(t * 0.8 + i) * 0.6, y);
      c.stroke();
    }
  },
  /** On from the sidebar's edge, the jetty comes towards us and lands on the quay. */
  rock(c, p, rand) {
    fillPoly(c, QUAY, p.mid);
    brush(c, QUAY, rand, {
      count: 1500,
      length: 8,
      width: 2,
      alpha: 0.7,
      angle: (x) => -0.14 + Math.sin(x * 0.09) * 0.3,
      pick: (x, y, r) => {
        const low = clamp((y - 134) / 30, 0, 1);
        return r < 0.35 ? mix(p.back, p.front, low) : r < 0.6 ? mix(p.mid, p.crack, low * 0.8) : r < 0.8 ? mix(p.glint, p.mid, low) : p.front;
      },
    });
    fillPoly(c, TURF, p.moss);
    brush(c, TURF, rand, { count: 520, length: 3, width: 0.8, alpha: 0.7, angle: () => 1.4, pick: (x, y, r) => (r < 0.5 ? p.moss : r < 0.8 ? p.pines[3] : p.glint) });
    const top = (x) => 137 + (x - 232) * 0.1207;
    const under = (x) => 146 + (x - 232) * 0.118;
    const post = (x, y, b, w) => {
      c.fillStyle = p.woodDark;
      c.fillRect(x - w / 2, y, w, b - y);
      c.fillStyle = mix(p.wood, p.glint, 0.3);
      c.fillRect(x - w / 2, y, w * 0.35, b - y);
    };
    const END = 418;
    [252, 284, 320, 360].forEach((x, i) => post(x, top(x), 167, 2.8 + i * 0.3));
    fillPoly(c, [[231.6, top(232)], [END, top(END)], [END, under(END)], [231.6, under(232)]], p.wood);
    c.strokeStyle = rgba(p.woodDark, 0.7);
    c.lineWidth = 0.45;
    for (let x = 235; x < END; x += 3.6 + (x - 232) * 0.006) {
      c.beginPath();
      c.moveTo(x, top(x));
      c.lineTo(x - 0.7, under(x));
      c.stroke();
    }
    fillPoly(c, [[231.6, under(232)], [END, under(END)], [END, under(END) + 3], [231.6, under(232) + 2.4]], p.woodDark);
    [246, 276, 310, 350, 392].forEach((x, i) => {
      const w = 2.8 + i * 0.35;
      post(x, top(x) - 8.5 - i, i < 4 ? 167 : under(x), w);
      c.strokeStyle = '#D9C6A4';
      c.lineWidth = 1;
      c.beginPath();
      [4, 5.6].forEach((d) => {
        c.moveTo(x - w / 2 - 0.2, top(x) - 8.5 - i + d);
        c.lineTo(x + w / 2 + 0.2, top(x) - 8 - i + d);
      });
      c.stroke();
    });
    // Crab pots and a coil of rope, left where the jetty ends.
    [[366, 0], [376, 0], [371, -7]].forEach(([x, up]) => {
      const y = top(x) + 3 + up;
      c.fillStyle = rgba(p.woodDark, 0.55);
      c.fillRect(x - 4.5, y - 7, 9, 7);
      c.strokeStyle = p.glint;
      c.lineWidth = 0.5;
      c.strokeRect(x - 4.5, y - 7, 9, 7);
      c.beginPath();
      for (let i = -3; i <= 3; i += 2) {
        c.moveTo(x + i, y - 7);
        c.lineTo(x + i, y);
      }
      c.moveTo(x - 4.5, y - 3.5);
      c.lineTo(x + 4.5, y - 3.5);
      c.stroke();
    });
  },
  front(c, p, rand, S, pine) {
    [[628, 130, 88], [600, 131, 70], [576, 134, 92], [552, 136, 60], [616, 133, 54], [566, 137, 44], [436, 148, 30], [424, 151, 20]].forEach(([x, y, h], i) => pine(c, x, y, h, i < 3 ? mix(p.pines[3], p.pines[2], 0.3) : p.pines[3], rand));
    // The boathouse: boards, a big door, a lamp over it.
    const [x0, x1, eave, foot] = [462, 530, 112, 143];
    c.fillStyle = p.wall;
    c.fillRect(x0, eave, x1 - x0, foot - eave);
    c.strokeStyle = rgba(p.crack, 0.28);
    c.lineWidth = 0.4;
    c.beginPath();
    for (let x = x0 + 2.6; x < x1; x += 2.6) {
      c.moveTo(x, eave);
      c.lineTo(x, foot);
    }
    c.stroke();
    c.fillStyle = rgba(p.crack, 0.16);
    c.fillRect(x1 - 20, eave, 20, foot - eave);
    fillPoly(c, [[x0 - 5, eave + 1.4], [x0 + 9, eave - 19], [x1 - 7, eave - 19], [x1 + 5, eave + 1.4]], p.roof);
    c.strokeStyle = rgba(p.crack, 0.25);
    c.beginPath();
    for (let k = 1; k < 6; k++) {
      const u = k / 6;
      c.moveTo(x0 + 9 - 14 * u, eave - 19 + 20 * u);
      c.lineTo(x1 - 7 + 12 * u, eave - 19 + 20 * u);
    }
    c.stroke();
    c.fillStyle = p.roof;
    c.fillRect(x1 - 20, eave - 27, 5, 10);
    c.fillStyle = p.white;
    c.fillRect(x0 + 6, foot - 21, 19, 21);
    c.fillStyle = p.woodDark;
    c.fillRect(x0 + 7.4, foot - 19.6, 16.2, 19.6);
    c.strokeStyle = rgba(p.wood, 0.9);
    c.lineWidth = 0.7;
    c.strokeRect(x0 + 8.6, foot - 18.4, 6.2, 17);
    c.strokeRect(x0 + 16.2, foot - 18.4, 6.2, 17);
    [x0 + 33, x0 + 48].forEach((x) => {
      c.fillStyle = p.white;
      c.fillRect(x - 1, foot - 21, 10, 11);
      c.fillStyle = '#FFCB62';
      c.fillRect(x, foot - 20, 8, 9);
      c.fillStyle = p.white;
      c.fillRect(x + 3.6, foot - 20, 0.8, 9);
      c.fillRect(x, foot - 16, 8, 0.8);
    });
    soften(c, x0 + 15, foot - 24, 11, 9, '#FFCB62', 0.6);
    // A dinghy drawn up on the grass.
    c.save();
    c.translate(446, 148);
    c.rotate(-0.1);
    c.fillStyle = p.hull[1];
    c.beginPath();
    c.moveTo(-12, -5);
    c.quadraticCurveTo(-9, 1.6, -4, 1.6);
    c.lineTo(6, 1.6);
    c.quadraticCurveTo(11, 0.6, 13, -5.6);
    c.quadraticCurveTo(0, -3, -12, -5);
    c.fill();
    c.strokeStyle = p.white;
    c.lineWidth = 0.8;
    c.beginPath();
    c.moveTo(-11.8, -4.4);
    c.quadraticCurveTo(0, -2.2, 12.6, -5);
    c.stroke();
    c.restore();
  },
  /** A fishing boat at her mooring. */
  near(c, p, t) {
    c.save();
    c.translate(306, 130 + Math.sin(t * 0.8 + 1) * 0.6);
    c.rotate(Math.sin(t * 0.6 + 2) * 0.02);
    soften(c, 0, 4, 32, 3.6, p.sea[4], 0.7);
    c.fillStyle = p.woodDark;
    c.fillRect(5, -29, 1.2, 25);
    c.strokeStyle = rgba(p.woodDark, 0.8);
    c.lineWidth = 0.4;
    c.beginPath();
    c.moveTo(-23, -5);
    c.lineTo(5.6, -29);
    c.lineTo(26, -8);
    c.moveTo(5.6, -20);
    c.lineTo(-10, -25);
    c.stroke();
    c.fillStyle = p.white;
    c.fillRect(-15, -14, 14, 10);
    c.fillStyle = p.band;
    c.fillRect(-16.4, -15.6, 16.8, 2);
    c.fillStyle = '#FFCB62';
    [-13, -8.6, -4.2].forEach((x) => c.fillRect(x, -11.6, 2.6, 3.2));
    c.beginPath();
    c.moveTo(-24, -5);
    c.quadraticCurveTo(-21, 4.6, -13, 4.6);
    c.lineTo(16, 4.6);
    c.quadraticCurveTo(24, 2.6, 28, -8.4);
    c.quadraticCurveTo(2, -2, -24, -5);
    c.closePath();
    c.fillStyle = p.hull[0];
    c.fill();
    c.strokeStyle = p.white;
    c.lineWidth = 1;
    c.beginPath();
    c.moveTo(-23.6, -4);
    c.quadraticCurveTo(2, -0.8, 27.4, -7.2);
    c.stroke();
    c.restore();
  },
};
