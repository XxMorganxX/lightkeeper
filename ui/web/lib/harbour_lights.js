// Harbour lights behind the Terminals map: each working session is a lantern whose reflection stirs when its
// terminal prints; a stalled one lies red and still. Decoration only: the cards say the same in words, and
// nothing here is needed for the map to work.
import { sceneryOn } from './picture.js';
import { clamp, randomFrom, rgba, smooth } from './shore/brushes.js';
import { join, resting, wake } from './scenery/loop.js';

const WATER = { ground: '#0A1019', bands: ['#142533', '#1A2F3E', '#213A49'], glint: '#3D5468' };
const LIGHTS = {
  amber: { bright: '#FFDD8C', core: '#F2B33D', deep: '#B4741C' },
  red: { bright: '#FFB9B4', core: '#E0605E', deep: '#8C3540' },
};
const LONGEST = 250; // Pixels a reflection runs down the water.
const ROW = 7;
const MOST_PIXELS = 2.5e6;

export const lightOf = (state) => (state === 'live' ? 'amber' : ['stalled', 'stalling', 'bad'].includes(state) ? 'red' : null);
/** How many of the lines now shown are new. The first sight of a session is not news. */
export const printed = (before, now) => (before ? now.filter((line) => !before.includes(line)).length : 0);
export const stirred = (energy, lines) => Math.min(1.6, energy + lines * 0.55);
export const calmed = (energy, seconds) => energy * Math.exp(-seconds / 1.1);
export const reach = (height, foot, calm) => Math.max(0, Math.min(LONGEST / (calm ? 2 : 1), height - foot - 4));
export const moving = (lanterns) => lanterns.some((one) => one.light === 'amber' && !one.dim);

/** A value between 0 and 1 that changes smoothly along `at`, and differently for every `seed`. */
function wander(seed, at) {
  const part = (n) => { const s = Math.sin(n * 127.1 + seed * 311.7) * 43758.5453; return s - Math.floor(s); };
  const whole = Math.floor(at);
  return part(whole) + (part(whole + 1) - part(whole)) * smooth(0, 1, at - whole);
}

function paintWater(c, width, height) {
  c.fillStyle = WATER.ground;
  c.fillRect(0, 0, width, height);
  const random = randomFrom(7);
  c.lineCap = 'round';
  for (let n = 0; n < 520; n++) {
    const depth = random() ** 0.8; // 0 far off at the top, 1 at our feet
    const long = 10 + depth * 70 * (0.4 + random());
    const x = random() * width, y = depth * height + (random() - 0.5) * 8;
    c.strokeStyle = rgba(random() < 0.06 ? WATER.glint : WATER.bands[Math.floor(random() * 3)], 0.35 + random() * 0.5);
    c.lineWidth = 1 + depth * 1.4 * random();
    c.beginPath();
    c.moveTo(x - long / 2, y);
    c.quadraticCurveTo(x, y + (random() - 0.5) * 2.4, x + long / 2, y);
    c.stroke();
  }
}

function paintReflection(c, { x, width, foot, light, phase, energy, seed, dim }, height, calm) {
  const colours = LIGHTS[light];
  const long = reach(height, foot, calm);
  for (let row = 0; row * ROW < long; row++) {
    const down = (row * ROW) / long; // 0 under the lantern, 1 where the reflection gives out
    const y = foot + 6 + row * ROW + (wander(seed + row, phase * 0.7) - 0.5) * 5;
    // Under the lantern one long stroke; further down the water breaks it into shorter ones that wander apart.
    for (let n = 0; n < (row < 2 ? 1 : 2); n++) {
      const own = seed * 31 + row * 7 + n * 3;
      const lit = wander(own, phase * 1.3 + n);
      if (row > 1 && lit < 0.08 + down * 0.46 + n * 0.2) continue;
      const wide = width * (1 - down * 0.62);
      const half = row < 2 ? wide * (0.47 - row * 0.05) : wide * (0.14 + 0.36 * wander(own + 90, phase * 0.9)) * (n ? 0.5 : 1);
      const middle = x + width / 2 + (wander(own + 50, phase) - 0.5) * (wide - half * 2 + 10 + down * 30 * (0.6 + energy * 0.5));
      c.strokeStyle = rgba(row < 2 || lit > 0.88 ? colours.bright : down > 0.5 ? colours.deep : colours.core, clamp((1 - down) ** 1.1 * (0.55 + lit * 0.6), 0, 1) * (dim ? 0.22 : 1));
      c.lineWidth = row < 2 ? 3 : 1.7 + 2.2 * wander(own + 20, phase * 0.6) * (1 - down * 0.5);
      c.beginPath();
      c.moveTo(middle - half, y);
      c.quadraticCurveTo(middle, y + (wander(own + 70, phase) - 0.5) * 2.4, middle + half, y);
      c.stroke();
    }
  }
}

/** @param {HTMLElement} view the map's window; the water is laid under everything in it */
export function createHarbourLights(view) {
  let canvas = null, water = null, size = '', visible = false, joined = false, broken = false;
  let wide = 0; // The view's width when last fitted: no frame reads the layout.
  let lanterns = [];
  const kept = new Map(); // by session: what the water remembers of it

  const draw = () => {
    const c = canvas.getContext('2d');
    const ratio = canvas.width / wide || 1;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.drawImage(water, 0, 0);
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.lineCap = 'round';
    for (const one of lanterns) if (one.light) paintReflection(c, { ...one, ...kept.get(one.id) }, canvas.height / ratio, document.documentElement.dataset.scenery === 'calm');
  };

  const step = (seconds) => {
    for (const one of lanterns) {
      const own = kept.get(one.id);
      own.energy = calmed(own.energy, seconds);
      if (one.light === 'amber') own.phase += seconds * (0.12 + own.energy * 2.6);
    }
    draw();
  };

  const busy = () => visible && !broken && Boolean(canvas?.parentNode) && moving(lanterns);

  function setUp() {
    canvas = document.createElement('canvas');
    if (!canvas.getContext?.('2d')) { canvas = null; broken = true; return; }
    canvas.setAttribute('aria-hidden', 'true');
    Object.assign(canvas.style, { position: 'absolute', left: '0', top: '0', width: '100%', height: '100%', pointerEvents: 'none' });
    water = document.createElement('canvas');
  }

  function fit() {
    const width = view.clientWidth, height = view.clientHeight;
    const ratio = Math.min(2, window.devicePixelRatio || 1, Math.sqrt(MOST_PIXELS / (width * height)));
    const next = `${width} ${height} ${ratio}`;
    if (next === size) return;
    size = next;
    wide = width;
    for (const sheet of [canvas, water]) Object.assign(sheet, { width: Math.round(width * ratio), height: Math.round(height * ratio) });
    const c = water.getContext('2d');
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    paintWater(c, width, height);
  }

  return {
    /** @param next the cards as they stand in the window: `{id, state, lines, dim, x, width, foot}` */
    set(next) {
      if (broken) return;
      try {
        if (!sceneryOn()) { canvas?.remove(); wake(); return; }
        if (!canvas) setUp();
        if (broken) return;
        lanterns = next.map((one) => ({ ...one, light: lightOf(one.state) }));
        const ids = new Set(lanterns.map((one) => one.id));
        for (const id of kept.keys()) if (!ids.has(id)) kept.delete(id);
        for (const one of lanterns) {
          const own = kept.get(one.id) || { seed: kept.size + 1, phase: (kept.size + 1) * 7.3, energy: 0, lines: null };
          own.energy = stirred(own.energy, printed(own.lines, one.lines));
          own.lines = one.lines;
          kept.set(one.id, own);
        }
        if (canvas.parentNode !== view) view.prepend(canvas);
        // With nobody looking the water stays as it was painted; only a first picture is made.
        if ((!size || !resting()) && view.clientWidth && view.clientHeight) { fit(); draw(); }
        if (!joined) { join({ busy, step }); joined = true; }
        wake();
      } catch { broken = true; canvas?.remove(); wake(); }
    },
    setVisible(on) { visible = on; wake(); },
  };
}
