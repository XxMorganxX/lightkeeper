// The seam: the sidebar ends in a torn bank of cloud, which breathes, and leans where the pointer goes
// through it. It is painted in a narrow sheet of its own that is moved along with the sidebar's edge.
import { clamp, randomFrom, smooth } from '../shore/brushes.js';
import { KINDS, paintPuffs } from './puffs.js';

const HALF = 52; // The sheet reaches this far to each side of the edge.
const REACH = 47; // No cloud goes farther over the page than this,
const NEAR = 8; // and never less far, however close to the edge the page begins.
const LEAN = 24; // How much farther the bank leans where the pointer goes through.
const NARROW = 0.6; // A sidebar this share of the window lies across the top: it has no edge for a seam.
const SETTLE_MS = 250;
const BREATHS = 3; // Pictures a second: it breathes so slowly that a few do.
const SCENE = 220; // How high the sidebar's picture is taken to be when it cannot be found.

/** How far over the page the cloud may go before it would lie on a card or on words. */
export function reachOver(edge, boxes) {
  const begins = Math.min(...boxes.map(({ left }) => left).filter((left) => left >= edge));
  return clamp(begins - edge + 4, NEAR, REACH);
}

/** The puffs of a bank `height` pixels high, from back to front; `sea` is where the sidebar's picture starts. */
export function heapBank(height, sea) {
  const r = randomFrom(8);
  const low = (y) => smooth(sea - 210, height - 50, y); // 0 along the lists, 1 beside the sea.
  const heap = [];
  // The ranks behind stand farther out.
  for (let rank = 0; rank < 3; rank++)
    for (let y = -10; y < height + 30; y += 21 + r() * 19)
      heap.push({ rank, y, low: low(y), size: 23 + r() * 17 + low(y) * (4 + r() * 8), out: (1 - rank) * 7 - 4 + (r() - 0.5) * 11 + low(y) * (16 - rank * 5), kind: Math.floor(r() * KINDS), at: r() * Math.PI * 2, pace: 0.25 + r() * 0.35 });
  // A few more close over the corner of the sidebar's picture.
  for (let y = sea + 16; y < height + 30; y += 17)
    heap.push({ rank: 2, y, low: low(y), size: 26 + r() * 12, out: -19 - r() * 9, kind: Math.floor(r() * KINDS), at: r() * Math.PI * 2, pace: 0.3 });
  return heap;
}

export function createSeam(context) {
  const { document, window } = context;
  const sidebar = document.querySelector('.sidebar');
  const canvas = document.createElement('canvas');
  canvas.className = 'scenery scenery-front scenery-seam';
  canvas.setAttribute('aria-hidden', 'true');
  canvas.hidden = true;
  let pen = null, heap = [], puffs = [], thinning = null, painted = '';
  let edge = 0, height = 0, sea = 0, t = 0, timer = null, watcher = null, wasLeft = null;
  let reach = REACH, owed = 0;
  const lean = { y: 0, now: 0, to: 0 };

  const shown = () => edge > 0 && edge < window.innerWidth * NARROW;

  function draw() {
    if (!pen) return;
    pen.globalCompositeOperation = 'source-over';
    pen.clearRect(0, 0, HALF * 2, height);
    for (const { rank, y, low, size, out, kind, at, pace } of heap) {
      const breath = Math.sin(t * pace + at) * (1.6 + low * 2.5);
      const near = Math.exp(-(((y - lean.y) / 85) ** 2)) * lean.now * LEAN;
      const s = size + breath * 0.7;
      const x = Math.min(HALF + out - 5 + breath + near, HALF + reach - s * 0.86);
      pen.globalAlpha = 0.8 + rank * 0.1;
      pen.drawImage(puffs[kind], x - s, y - s + Math.cos(t * pace + at) * 1.5, s * 2, s * 2);
    }
    // Towards the sidebar's words it thins out. Beside the sea there are none, so there it comes in farther.
    pen.globalCompositeOperation = 'destination-out';
    pen.globalAlpha = 1;
    pen.fillStyle = thinning;
    for (let y = 0; y < height; y += 6) {
      const inner = HALF - 11 - smooth(sea + 2, sea + 60, y) * 27;
      pen.save();
      pen.translate(inner, 0);
      pen.fillRect(-60, y, 84, 6);
      pen.restore();
    }
  }

  /** Paints again only when the look or the height changed: the sidebar's width only moves the sheet. */
  function paint() {
    if (!shown()) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const tall = window.innerHeight;
    const scene = document.querySelector('.coast')?.getBoundingClientRect();
    const top = Math.round(scene?.height ? scene.top : tall - SCENE);
    const look = context.look();
    const key = [look, tall, ratio, top].join(' ');
    if (key === painted) return;
    puffs = paintPuffs(document, look);
    height = tall;
    sea = top;
    heap = heapBank(height, sea);
    canvas.width = HALF * 2 * ratio;
    canvas.height = Math.round(height * ratio);
    canvas.style.width = `${HALF * 2}px`;
    canvas.style.height = `${height}px`;
    pen = canvas.getContext('2d');
    pen.setTransform(ratio, 0, 0, ratio, 0, 0);
    thinning = pen.createLinearGradient(0, 0, 21, 0);
    thinning.addColorStop(0, '#000');
    thinning.addColorStop(1, '#0000');
    draw();
    painted = key;
  }

  function later() {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      try { paint(); } catch (err) { globalThis.console.debug('The seam was not painted.', err); }
    }, SETTLE_MS);
  }

  /** Keeps the sheet on the edge. A size is all it needs, so it follows while the edge is dragged. */
  function follow(width) {
    edge = width;
    canvas.hidden = !shown();
    if (shown()) {
      canvas.style.transform = `translate3d(${edge - HALF}px,0,0)`;
      if (!painted) paint(); else later();
    }
    context.wake();
  }

  const pointed = ({ clientX, clientY }) => {
    const isLeft = clientX < edge;
    if (wasLeft !== null && isLeft !== wasLeft && shown()) {
      lean.y = clientY;
      lean.to = 1;
    }
    wasLeft = isLeft;
    if (lean.to) context.wake();
  };

  function stop() {
    window.clearTimeout(timer);
    window.removeEventListener('pointermove', pointed);
    watcher?.disconnect();
    canvas.remove();
  }

  try {
    if (sidebar && window.ResizeObserver) {
      document.body.append(canvas);
      watcher = new window.ResizeObserver((entries) => {
        try { follow(entries.at(-1).borderBoxSize?.[0]?.inlineSize ?? sidebar.offsetWidth); }
        catch (err) { globalThis.console.debug('The seam lost the edge.', err); stop(); }
      });
      watcher.observe(sidebar, { box: 'border-box' });
      window.addEventListener('pointermove', pointed, { passive: true });
    }
  } catch (err) {
    stop();
    throw err;
  }

  return {
    paint,
    // A narrow window leaves the page closer to the edge.
    placed({ cards, words }) {
      const next = reachOver(edge, [...cards, ...words]);
      if (next === reach) return;
      reach = next;
      draw();
    },
    busy: () => !canvas.hidden && Boolean(pen),
    // Leaning under the pointer is quicker than breathing.
    rate: () => (lean.to || lean.now >= 0.02 ? undefined : BREATHS),
    step(seconds) {
      t += seconds;
      lean.now += (lean.to - lean.now) * Math.min(1, seconds * 3.5);
      if (lean.now > 0.9) lean.to = 0;
      owed += seconds;
      if (!lean.to && lean.now < 0.02 && owed < 0.8 / BREATHS) return;
      owed = 0;
      draw();
    },
    stop,
  };
}
