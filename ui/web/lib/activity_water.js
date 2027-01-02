// The picture under the Activity chart: a still inlet, and the ink cuts its reflections are made of.
import { harbour } from './shore/harbour.js';
import { fillPoly, mix, randomFrom, rgba, vertical } from './shore/brushes.js';
import { makeBillow, makeMist, tiled } from './shore/billow.js';

const W = 1120, horizon = 96, foot = 168;
let mist, banks;

/** The inlet the Activity chart's bars stand in: sky above the waterline, still water below. */
export function paintWater(canvas, look) {
  mist ||= makeMist(28);
  banks ||= makeBillow(392);
  const k = Math.min(2, globalThis.devicePixelRatio || 1);
  const p = harbour.palette[look], r = randomFrom(62);
  canvas.width = Math.round(W * k);
  canvas.height = Math.round(foot * k);
  const c = canvas.getContext('2d');
  c.scale(k, k);
  c.fillStyle = vertical(c, 0, horizon, [[0, p.high], [.56, p.sky], [1, p.low]]);
  c.fillRect(0, 0, W, horizon);
  c.fillStyle = p.white;
  c.beginPath();
  c.arc(369, 51, 23, 0, Math.PI * 2);
  c.fill();

  // A thin veil across the light, then the same bank lower between the islands.
  const fog = document.createElement('canvas');
  fog.width = W / 2;
  fog.height = 36;
  const f = fog.getContext('2d');
  f.fillStyle = p.mist;
  for (let y = 0; y < fog.height; y++) for (let x = 0; x < fog.width; x++) {
    const cloud = tiled(banks, x * .45, y * 1.3) * .58 + tiled(mist, x * .27, y * 1.25) * .42;
    f.globalAlpha = Math.pow(Math.sin(y * Math.PI / fog.height), 2) * cloud;
    f.fillRect(x, y, 1, 1);
  }
  c.drawImage(fog, 0, 23, W, 58);
  const ridge = (points, depth, tree) => {
    const color = p.pines[depth];
    fillPoly(c, points, color);
    for (let i = 1; i < points.length; i++) {
      const [a, b] = points[i - 1], [end, y1] = points[i];
      for (let x = a; x < end; x += 1 + r() * tree * .3) {
        const y = b + (y1 - b) * (x - a) / (end - a);
        const h = Math.min(horizon - y, tree * (.23 + r()));
        const pine = [[x, y - h]];
        for (const side of [1, -1]) for (let k = 1; k <= 4; k++) {
          const t = (side > 0 ? k : 5 - k) / 4;
          pine.push([x + side * h * .21 * t, y - h * (1 - t)], [x + side * h * .08 * t, y - h * (1 - t)]);
        }
        fillPoly(c, pine, mix(color, p.mist, r() * .12));
      }
    }
  };
  ridge([[0,96],[0,55],[98,50],[159,60],[247,44],[327,70],[439,90],[529,82],[647,65],[729,85],[811,96]], 0, 7);
  ridge([[0,96],[0,57],[90,42],[141,64],[206,68],[263,82],[361,96]], 1, 15);
  c.drawImage(fog, -110, 57, W, 57);
  ridge([[445,96],[517,91],[565,84],[632,86],[657,93],[711,96]], 2, 9);
  ridge([[0,96],[0,48],[65,63],[105,61],[175,84],[220,89],[249,96]], 2, 22);
  ridge([[0,96],[0,66],[32,68],[78,85],[122,90],[144,96]], 3, 32);
  for (const [x,y,s] of [[465,37,1.1],[496,27,.73],[521,42,.48]]) {
    c.save();
    c.translate(x,y);
    c.scale(s,s);
    c.fillStyle = look === 'night' ? p.ice : p.metal;
    c.fill(new Path2D('M-15 -7 Q-6 -7 0 0 Q7 -7 17 -4 Q7 -4 2 3 L-2 3 Q-8 -5 -15 -7'));
    c.restore();
  }

  // Reuse the fog buffer for a single copy of the sky before cutting it into ripples.
  fog.width = canvas.width;
  fog.height = Math.round(horizon * k);
  f.drawImage(canvas, 0, 0);
  c.fillStyle = vertical(c, horizon, foot, p.sea.map((color, i) => [i / 4, color]));
  c.fillRect(0, horizon, W, foot - horizon);
  // Drag narrow, uneven slices of the land through the water, breaking the disk into glints.
  for (let i = 0; i < foot - horizon; i++) {
    c.globalAlpha = .55 * (1 - i / 85);
    c.drawImage(fog, 0, (horizon - 1 - i) * k, fog.width, k, (r() - .5) * (7 + i), horizon + i, W, 1);
  }
  c.globalAlpha = 1;
  for (let i = 0; i < 920; i++) {
    const d = r() * 71, y = horizon + d, sun = i < 120;
    const x = sun ? 365 + (r() - .5) * (45 + d) : r() * W;
    const w = 2 + r() ** 2 * (sun ? 23 : 30 + d), h = .35 + r() * d * .034;
    fillPoly(c, [[x-w/2,y],[x-w/5,y-h*.5],[x+w/2,y],[x+w/6,y+h]],
      rgba(sun || r() < .6 ? p.foam : p.sea[4], (sun ? .86 : .29) * r()));
  }
  c.fillStyle = rgba(p.foam, .86);
  c.fillRect(0, horizon, W, 1.4);
  const paper = c.createImageData(128, 128);
  for (let i = 0; i < paper.data.length; i += 4) {
    paper.data.fill(r() < .5 ? 255 : 0, i, i + 3);
    paper.data[i + 3] = r() * 31;
  }
  fog.width = fog.height = 128;
  f.putImageData(paper, 0, 0);
  c.fillStyle = c.createPattern(fog, 'repeat');
  c.fillRect(0, 0, W, foot);
}

export const CUTS = [
  'M-52 1 Q-35 -3 -10 -2 L-15 -3 Q8 -3 31 -1 L49 -2 L39 0 L54 1 Q39 4 13 2 L17 3 Q-19 4 -36 2 L-46 3 L-37 1Z',
  'M-46 -2 L-4 -2 L-11 -3 Q10 -3 25 -1 L52 1 L22 1 L38 3 Q15 4 -6 2 L-32 3 L-21 1 L-54 0 L-28 -1Z',
  'M-56 1 L-33 -1 L-44 -3 Q-5 1 19 -3 L43 -2 L32 0 L57 0 Q32 4 1 2 L-17 3 L-8 1 L-39 2Z',
];
