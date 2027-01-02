// The coast behind every page: torn-paper headlands, two banks of far fog between them, a strip of sea at
// the foot and basalt off the far corner. All of it is painted once; the fog drifts by its transform and
// only the sea is drawn again as it moves.
import { makeBillow, makeMist, tiled } from '../shore/billow.js';
import { basalt } from '../shore/beyond.js';
import { TAU, brush, clamp, hexRgb, mix, randomFrom, rgba, smooth, vertical } from '../shore/brushes.js';
import { soften } from '../shore/lighthouse.js';
import { storm } from '../shore/storm.js';
import { SPARE, paintHeadland } from './torn.js';

const FOG_TURN = 1112; // The fog repeats after this many pixels: four tiles of billow.
const FOG_CELL = 3; // The fog is soft, so it is painted small.
const SEA = { height: 64, above: 58 };
const STACKS = { width: 200, height: 290, grow: 1.55 };
const MOST_PIXELS = 2_200_000; // For each sheet of the window's size, on any screen.
const SETTLE_MS = 250;
const SCROLLED_PX = 60;
const PAINT = {
  day: {
    sky: ['#D2E0E9', '#EAF0F1', '#F8F3E6'], pale: '#FFFEFA', cloud: '#B9CEDB', lip: '#FFFDF8', shadow: '#3E5A70',
    ridges: ['#C9DAE3', '#AFC7D3', '#8EADBC', '#688C9E'], mist: '#F5F8F7', fog: { lit: '#FFFFFF', shade: '#BCCBD9', most: 0.92 },
  },
  night: {
    sky: ['#101A28', '#1A2A3B', '#2C4454'], pale: '#3D5468', cloud: '#0E1723', lip: '#4E6A7F', shadow: '#03070D',
    ridges: ['#263B4C', '#1E3141', '#172735', '#101D29'], mist: '#324B5D', fog: { lit: '#587085', shade: '#22384A', most: 0.8 },
  },
};
// Each headland, as drawn for a window 1440 by 900: its crest from left to right and how ragged it is.
const DRAWN = { width: 1440, height: 900 };
const HEADLANDS = [
  { crest: [[0, 190], [240, 172], [430, 162], [640, 164], [684, 102], [800, 94], [900, 98], [1052, 92], [1130, 46], [1190, 30], [1250, 40], [1290, 86], [1380, 92], [1440, 74]], rough: 4.5, foot: 330 },
  { crest: [[0, 262], [222, 196], [262, 222], [405, 228], [520, 274], [640, 276], [690, 262], [860, 220], [1100, 250], [1300, 214], [1390, 168], [1440, 176]], rough: 6, foot: 540, pines: [[226, 262], [1384, 1440]] },
  { crest: [[0, 430], [222, 452], [270, 476], [420, 560], [600, 548], [655, 486], [690, 470], [900, 520], [1200, 500], [1400, 418], [1440, 396]], rough: 11, foot: 760, pines: [[640, 696], [1396, 1440]] },
  { crest: [[0, 690], [222, 676], [262, 690], [420, 770], [560, 812], [640, 786], [680, 752], [800, 800], [900, 838], [1040, 846], [1440, 846]], rough: 9, foot: 880, pines: [[222, 262], [648, 700]] },
];
const FOGS = [
  { top: 176, height: 190, speed: 1.1, seed: 0 },
  { top: 372, height: 210, speed: -0.8, seed: 40 },
];
const SEAS = [{ y: 10, long: 46, high: 1.5, speed: 4 }, { y: 21, long: 74, high: 2.6, speed: 6 }, { y: 36, long: 108, high: 4, speed: 8.5 }];

/** Canvas pixels for each window pixel: sharp where the screen is, and never past what one sheet may hold. */
export const resolution = (width, height, ratio) => Math.min(ratio || 1, 1.5, Math.sqrt(MOST_PIXELS / Math.max(1, width * height)));

/** A headland drawn for one window, laid out for another. */
export function fitted({ crest, rough, foot, pines = [] }, width, height) {
  const x = (at) => (at * width) / DRAWN.width, y = (at) => (at * height) / DRAWN.height;
  return { crest: crest.map(([a, b]) => [x(a), y(b)]), rough, foot: y(foot), pines: pines.map(([a, b]) => [x(a), x(b)]) };
}

function size(canvas, width, height, scale) {
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const c = canvas.getContext('2d');
  c.setTransform(scale, 0, 0, scale, 0, 0);
  return c;
}

function paintSky(c, width, height, p) {
  const r = randomFrom(5);
  c.fillStyle = vertical(c, 0, 420, p.sky.map((colour, i) => [[0, 0.3, 1][i], colour]));
  c.fillRect(0, 0, width, height);
  // Broad washes first, then drier strokes with the bristles showing.
  for (let i = 0; i < 46; i++) soften(c, r() * width, r() * 210, 70 + r() * 170, 7 + r() * 17, r() < 0.5 ? p.cloud : p.pale, 0.2 + r() * 0.3);
  const box = [[-SPARE, 0], [width + SPARE, 0], [width + SPARE, 300], [-SPARE, 300]];
  const lean = (x) => -0.1 + Math.sin(x / 190) * 0.13;
  brush(c, box, r, { count: 420, length: 120, width: 5, angle: lean, alpha: 0.16, pick: (x, y, k) => (k < 0.5 ? p.pale : p.cloud) });
  brush(c, box, r, { count: 900, length: 44, width: 1.1, angle: lean, alpha: 0.3, pick: (x, y, k) => (k < 0.62 ? p.pale : p.cloud) });
}

/** One bank of fog with round lit tops; it repeats every FOG_TURN pixels, so it can drift for ever. */
function paintFog(canvas, width, height, { fog }, seed, billow, mist) {
  canvas.width = Math.ceil((width + FOG_TURN + SPARE * 2) / FOG_CELL);
  canvas.height = Math.ceil(height / FOG_CELL);
  const c = canvas.getContext('2d');
  const picture = c.createImageData(canvas.width, canvas.height);
  const [lit, shade] = [fog.lit, fog.shade].map(hexRgb);
  const turn = 512 / FOG_TURN;
  for (let j = 0, k = 0; j < canvas.height; j++)
    for (let i = 0; i < canvas.width; i++, k += 4) {
      const x = i * FOG_CELL, y = j * FOG_CELL;
      const puffs = (dx, dy) => tiled(billow, (x + dx) * turn + seed, (y + dy) * 0.56 + seed) * 0.7 + tiled(billow, (x + dx) * turn * 2 + 31, (y + dy) * 1.05 + 57) * 0.3;
      const puff = puffs(0, 0);
      const bank = tiled(mist, x * turn * 0.25 + seed, y * 0.1 + seed);
      const crest = height * (0.62 - bank * 0.5) - (puff - 0.5) * 62;
      const there = smooth(-2, 15, y - crest) * smooth(height, height * 0.52, y) * smooth(0.1, 0.5, bank + y / height * 0.35);
      const light = clamp(0.35 + puff * 0.5 + (puff - puffs(5, 8)) * 2.1 - (y - crest) / height * 0.3, 0, 1);
      for (let n = 0; n < 3; n++) picture.data[k + n] = shade[n] + (lit[n] - shade[n]) * light;
      picture.data[k + 3] = 255 * there * fog.most;
    }
  c.putImageData(picture, 0, 0);
}

/** The sidebar's sea carried on across the page, as it stands `t` seconds in. */
function paintSea(c, width, t, look) {
  const p = storm.palette[look];
  c.clearRect(0, 0, width, SEA.height);
  c.fillStyle = vertical(c, 2, 14, [[0, mix(p.sea[0], p.pale, 0.5)], [1, p.sea[1]]]);
  c.fillRect(0, 3, width, SEA.height);
  SEAS.forEach(({ y, long, high, speed }, i) => {
    const wave = (x) => {
      const u = ((x - t * speed + i * 31) / long) * TAU;
      return y + Math.sin(u) * high * 0.5 - (0.5 + 0.5 * Math.sin(u + 0.5 * Math.cos(u))) ** 3 * high * 1.3 + Math.sin(x * 0.017 + t * 0.35 + i) * high * 0.7;
    };
    c.beginPath();
    c.moveTo(0, 90);
    for (let x = 0; x <= width; x += 4) c.lineTo(x, wave(x));
    c.lineTo(width, 90);
    c.fillStyle = vertical(c, y - 5, y + 24, [[0, mix(p.sea[i], p.foam, 0.2)], [0.35, p.sea[i + 1]], [1, p.sea[i + 2]]]);
    c.fill();
    for (let x = 0; x < width; x += 4) {
      const peak = clamp((y - wave(x) - high * 0.5) / high, 0, 1);
      if (peak <= 0) continue;
      c.strokeStyle = rgba(p.foam, 0.35 + peak * 0.6);
      c.lineWidth = 0.7 + peak * (0.9 + i * 0.5);
      c.beginPath();
      c.moveTo(x, wave(x));
      c.lineTo(x + 4.2, wave(x + 4.2));
      c.stroke();
    }
  });
}

/** The same basalt the lighthouse stands on, into a sheet at the window's lower right corner. */
function paintStacks(c, look) {
  const r = randomFrom(91);
  const columns = [];
  for (let x = 0; x < 92; ) {
    const w = 5.2 + r() * 2.6;
    const mid = x + w / 2;
    columns.push({ x, w, top: (mid < 20 ? 152 - mid * 0.3 : mid < 44 ? 138 - (mid - 20) * 0.5 : 112 - (mid - 44) * 0.55) + (r() - 0.5) * 9, k: Math.floor(r() * 4) });
    x += w;
  }
  c.translate(STACKS.width - 128, STACKS.height - 167 * STACKS.grow + 8);
  c.scale(STACKS.grow, STACKS.grow);
  basalt(c, storm.palette[look], r, columns);
}

export function createCoast(context) {
  const { document, window } = context;
  const root = document.documentElement;
  const view = document.createElement('div');
  view.className = 'scenery scenery-back scenery-coast';
  view.setAttribute('aria-hidden', 'true');
  const sheet = () => view.appendChild(document.createElement('canvas'));
  // In this order the fog lies between the headlands.
  const far = sheet(), farFog = sheet(), middle = sheet(), nearFog = sheet(), near = sheet(), sea = sheet(), stacks = sheet();
  const fogs = [farFog, nearFog].map((canvas, i) => ({ canvas, ...FOGS[i] }));
  let billow = null, mist = null, seaPen = null, painted = '', look = 'day', width = 0, height = 0, t = 0, timer = null;

  function drift() {
    for (const { canvas, speed } of fogs) {
      const x = ((((t * speed) % FOG_TURN) + FOG_TURN) % FOG_TURN) - FOG_TURN - SPARE;
      canvas.style.transform = `translate3d(${x.toFixed(2)}px,0,0)`;
    }
  }

  function draw() {
    const nextWidth = window.innerWidth, nextHeight = window.innerHeight;
    const scale = resolution(nextWidth, nextHeight, window.devicePixelRatio);
    const key = [context.look(), nextWidth, nextHeight, scale].join(' ');
    if (key === painted) return;
    look = context.look();
    width = nextWidth;
    height = nextHeight;
    const p = PAINT[look];
    billow ||= makeBillow();
    mist ||= makeMist();
    const lands = HEADLANDS.map((land) => fitted(land, width, height));
    const head = (c, i) => paintHeadland(c, width, p, lands[i], i, scale);
    const back = size(far, width, height, scale);
    paintSky(back, width, height, p);
    head(back, 0);
    head(size(middle, width, height, scale), 1);
    const front = size(near, width, height, scale);
    head(front, 2);
    head(front, 3);
    for (const fog of fogs) {
      const tall = (fog.height * height) / DRAWN.height;
      paintFog(fog.canvas, width, tall, p, fog.seed, billow, mist);
      Object.assign(fog.canvas.style, { width: `${fog.canvas.width * FOG_CELL}px`, height: `${tall}px`, top: `${(fog.top * height) / DRAWN.height}px` });
    }
    seaPen = size(sea, width, SEA.height, scale);
    Object.assign(sea.style, { top: `${height - SEA.above}px`, height: `${SEA.height}px` });
    paintSea(seaPen, width, t, look);
    paintStacks(size(stacks, STACKS.width, STACKS.height, scale), look);
    Object.assign(stacks.style, { left: `${width - STACKS.width}px`, top: `${height - STACKS.height}px`, width: `${STACKS.width}px`, height: `${STACKS.height}px` });
    drift();
    painted = key;
  }

  /** A change of look is painted at once; a window being resized is painted when it is still. */
  function paint() {
    window.clearTimeout(timer);
    if (painted && (window.innerWidth !== width || window.innerHeight !== height)) {
      timer = window.setTimeout(() => {
        try { draw(); } catch (err) { globalThis.console.debug('The coast was not painted.', err); }
      }, SETTLE_MS);
    } else draw();
  }

  // Rows pass under Today's selection bar once the page is scrolled, and its words need a ground then.
  const scrolled = () => root.toggleAttribute('data-coast-scrolled', window.scrollY > SCROLLED_PX);

  function stop() {
    window.clearTimeout(timer);
    window.removeEventListener('scroll', scrolled);
    root.removeAttribute('data-coast-scrolled');
    view.remove();
  }

  try {
    document.body.prepend(view);
    window.addEventListener('scroll', scrolled, { passive: true });
    scrolled();
    draw();
  } catch (err) {
    stop();
    throw err;
  }

  return {
    paint,
    // Flow is a dense diagram already: only a trace of the coast behind it.
    page(name) { view.toggleAttribute('data-faint', name === 'flow'); },
    busy: () => Boolean(seaPen),
    rate: () => 3, // The sea is slow and far off.
    step(seconds) {
      t += seconds;
      drift();
      paintSea(seaPen, width, t, look);
    },
    stop,
  };
}
