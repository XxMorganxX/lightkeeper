// The lamp's beam across the page, behind its cards. At rest it lies on Today's first waiting row; on news
// (news.js) it sweeps there once, in the news's colour, and the row gets a ring and a word (scenery.css).
import { hexRgb, randomFrom, smooth } from '../shore/brushes.js';
import { hazeTile } from '../shore/light.js';
import { resting } from './loop.js';
import { createNews, fold } from './news.js';

const HALF = 0.2; // Half the beam's angle, as the storm scene's own.
const REACH = 1760; // Window pixels the beam is painted for.
const FINE = 0.25; // Sprite pixels to a window pixel: lit air has no sharp edge.
const SCALE = 0.5; // The same for the canvas behind the page.
const FROM = -1.62; // Where a sweep starts: straight up.
const REST = -0.22; // Where it lies with no row to lie on.
const TIMES = { sweep: 1.1, flash: 0.5, rest: 2.5, back: 3.6 }; // Seconds.
const FLARE = 120; // The light at the lens, a square of this many pixels.
const LINE = 1.8; // How thick the lit edge of a card is.
const LOOK_AGAIN_MS = 3000; // The scene, and with it the lamp, changes without the page doing so.
const COLOURS = {
  amber: { day: ['#FFE9A6', '#F5AE33'], night: ['#FFF3CF', '#FFC052'] },
  green: { day: ['#CDEFD9', '#27925F'], night: ['#DDF6E6', '#5CC08D'] },
  red: { day: ['#FFD6D3', '#C33A45'], night: ['#FFE1E0', '#FF7E86'] },
};

/** The angle from the lamp to a row's box: where its title is, not its middle. */
export const aimAt = (lamp, box) => Math.atan2(box.top + box.height / 2 - lamp.y, box.left + box.width * 0.42 - lamp.x);

/**
 * The cards that show. The page read also lists what lies under something else, or in a closed fold, and a
 * lit edge would then run across whatever is there. `hit(x, y)` gives the box of what is on top at a point.
 */
export const seenCards = (cards, hit) => cards.filter((card) => {
  const top = hit((card.left + card.right) / 2, (card.top + card.bottom) / 2);
  return Boolean(top) && top.left >= card.left - 1 && top.top >= card.top - 1 && top.right <= card.right + 1 && top.bottom <= card.bottom + 1;
});

/** One soft cone with a hot core, pointing right from the middle of the left side. */
function beamSprite(document, [core, far]) {
  const width = Math.round(REACH * FINE);
  const height = Math.round(REACH * Math.tan(HALF * 1.35) * 2 * FINE);
  const canvas = Object.assign(document.createElement('canvas'), { width, height });
  const c = canvas.getContext('2d');
  const img = c.createImageData(width, height);
  const [hot, cool] = [core, far].map(hexRgb);
  const random = randomFrom(19);
  for (let j = 0, o = 0; j < height; j++)
    for (let i = 0; i < width; i++, o += 4) {
      const dx = i / FINE + 46; // The cone's point sits behind the lens.
      const dy = (j - height / 2) / FINE;
      const d = Math.hypot(dx, dy);
      const u = Math.atan2(dy, dx) / HALF;
      if (Math.abs(u) > 1.35) continue;
      const heart = Math.exp(-((u * 2.3) ** 2)), near = Math.exp(-d / 170);
      const v = (smooth(1.32, 0.35, Math.abs(u)) * 0.8 + heart * (0.34 + near * 0.42)) / (1 + (d / 640) ** 1.5) * smooth(REACH, REACH * 0.8, d);
      const white = Math.min(1, heart * 0.45 + near * 0.7);
      for (let k = 0; k < 3; k++) img.data[o + k] = cool[k] + (hot[k] - cool[k]) * white;
      img.data[o + 3] = Math.min(1, v) * 255 + random() - 0.5;
    }
  c.putImageData(img, 0, 0);
  return canvas;
}

export function createLamp(context) {
  const { document, window } = context;
  const news = createNews();
  const under = context.layer('lamp');
  const rims = context.layer('lamp-rims', 'front');
  const flare = context.layer('lamp-flare', 'front');
  const sprites = new Map();
  const haze = hazeTile();
  let shown = null; // `{ news, from, age }` while there is news.
  let at = null; // The lamp, `{x, y}`, or null when no scene shows.
  let timer = null, watch = null, marked = '';
  let cards = []; // Read when the page moves, never for a frame.
  let rest = REST; // The angle to the first waiting row, read likewise.
  let rung = null; // The news whose mark is on the page.

  const sprite = (colour) => {
    const name = colour + ' ' + context.look();
    if (!sprites.has(name)) sprites.set(name, beamSprite(document, COLOURS[colour][context.look()]));
    return sprites.get(name);
  };
  const rowOf = (key) => {
    const rows = [...document.querySelectorAll('#queue li:not(.leaving)')];
    const row = key ? rows.find((one) => one.dataset.key === key) : rows[0];
    return row?.getClientRects().length ? row : null;
  };
  const aim = (key) => {
    const target = rowOf(key) || (key && document.querySelector('#harbour h1'));
    return at && target ? aimAt(at, target.getBoundingClientRect()) : REST;
  };

  // A redraw takes away what it did not write (reconcile.js), so the mark is put back as soon as it goes,
  // before anything is painted.
  function mark() {
    const row = marked && rowOf(marked);
    for (const other of document.querySelectorAll('#queue li[data-news]')) if (other !== row) { delete other.dataset.news; delete other.dataset.newsTone; }
    if (!row || !shown) return;
    if (row.dataset.news !== shown.news.word) row.dataset.news = shown.news.word;
    if (row.dataset.newsTone !== shown.news.colour) row.dataset.newsTone = shown.news.colour;
  }
  function ring(key) {
    // A mark that is already on is kept there by the watcher, without reading the page for every frame.
    if (key === marked && (!key || rung === shown?.news)) return;
    rung = shown?.news;
    marked = key;
    if (key && !watch && window.MutationObserver) {
      watch = new window.MutationObserver(mark);
      const queue = document.getElementById('queue');
      if (queue) watch.observe(queue, { subtree: true, childList: true, attributeFilter: ['data-news', 'data-news-tone'] });
    }
    if (!key) { watch?.disconnect(); watch = null; }
    mark();
  }

  /** What is drawn now: the colour, where the beam points and how bright, by the age of the news. */
  function now() {
    const still = { colour: 'amber', angle: rest, glow: 1 };
    if (!shown) return still;
    const { news: { colour }, from, to, age } = shown;
    if (context.still()) return { colour, angle: to, glow: 1.15 };
    const flash = colour === 'amber';
    if (age < TIMES.rest) {
      const t = smooth(0, flash ? TIMES.flash : TIMES.sweep, age);
      const beat = Math.sin(Math.PI * Math.max(0, Math.min(1, (age - 0.15) / 0.75)));
      return { colour, angle: from + (to - from) * t, glow: flash ? 1 + beat * 0.9 : 0.55 + 0.6 * t };
    }
    // Its colour dims out as it turns back, and the amber comes up where it lies at rest.
    const t = smooth(TIMES.rest, TIMES.back, age);
    const angle = to + (still.angle - to) * t;
    return t < 0.5 ? { colour, angle, glow: 1.15 * (1 - t * 2) } : { ...still, angle, glow: t * 2 - 1 };
  }

  const size = (canvas, width, height) => {
    if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, { width, height });
    const c = canvas.getContext('2d');
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.globalCompositeOperation = 'source-over';
    c.globalAlpha = 1;
    c.clearRect(0, 0, width, height);
    return c;
  };
  function beam(c, { colour, angle }, alpha, x, y) {
    if (alpha <= 0.003) return;
    const image = sprite(colour);
    c.save();
    c.globalAlpha = Math.min(1, alpha);
    c.translate(x, y);
    c.rotate(angle);
    c.drawImage(image, 0, -image.height / FINE / 2, REACH, image.height / FINE);
    c.restore();
  }

  function draw() {
    const on = at && context.page() !== 'flow';
    for (const canvas of [under, rims, flare]) canvas.hidden = !on;
    if (!on) return;
    const light = now();
    const night = context.look() === 'night';
    const calm = context.mode() === 'calm' ? 0.55 : 1;
    const width = window.innerWidth, height = window.innerHeight;

    const c = size(under, Math.round(width * SCALE), Math.round(height * SCALE));
    c.scale(SCALE, SCALE);
    beam(c, light, (night ? 0.25 : 0.5) * calm * light.glow, at.x, at.y);
    // Haze in the lit air thins it in places.
    c.globalCompositeOperation = 'destination-out';
    c.globalAlpha = 0.14;
    c.scale(6, 6);
    c.fillStyle = c.createPattern(haze, 'repeat');
    c.fillRect(0, 0, width / 6 + 1, height / 6 + 1);

    // Where the beam passes behind a card, the edges towards the lamp catch it.
    const o = size(rims, width, height);
    const edges = new window.Path2D();
    for (const { left, top, right, bottom } of cards) {
      if (right - left < 60 || bottom - top < 24) continue;
      edges.rect(left, top + 8, LINE, bottom - top - 16);
      edges.rect(left + 8, bottom - LINE, right - left - 16, LINE);
    }
    o.save();
    o.clip(edges);
    beam(o, light, light.glow * 1.5 * calm, at.x, at.y);
    if (!night) { // Pale light does not show on white: the line takes the beam's deeper colour.
      o.globalCompositeOperation = 'source-atop';
      o.globalAlpha = 0.7;
      o.fillStyle = COLOURS[light.colour].day[1];
      o.fillRect(0, 0, width, height);
    }
    o.restore();

    // The lamp itself, over the sidebar's picture of the shore.
    flare.style.left = at.x - FLARE / 2 + 'px';
    flare.style.top = at.y - FLARE / 2 + 'px';
    const f = size(flare, FLARE, FLARE);
    const mid = FLARE / 2;
    beam(f, light, 0.55 * light.glow, mid, mid);
    const [core, far] = COLOURS[light.colour][context.look()];
    const lens = f.createRadialGradient(mid, mid, 0, mid, mid, 20);
    lens.addColorStop(0, core);
    lens.addColorStop(0.3, far);
    lens.addColorStop(1, `rgba(${hexRgb(far).join(',')},0)`);
    f.globalAlpha = Math.min(1, 0.85 * light.glow);
    f.fillStyle = lens;
    f.fillRect(mid - 20, mid - 20, 40, 40);
    const fade = f.createRadialGradient(mid, mid, 20, mid, mid, mid);
    fade.addColorStop(0, '#000');
    fade.addColorStop(1, 'rgba(0,0,0,0)');
    f.globalAlpha = 1;
    f.globalCompositeOperation = 'destination-in';
    f.fillStyle = fade;
    f.fillRect(0, 0, FLARE, FLARE);
  }

  const hit = (x, y) => document.elementFromPoint(x, y)?.getBoundingClientRect();
  /** Where the rows are. The layout is read here and when news comes, and in no frame. */
  function take() {
    rest = aim();
    if (shown) shown.to = aim(shown.news.key);
  }
  function paint() {
    at = context.lamp();
    take();
    cards = seenCards(context.places().cards, hit);
    draw();
  }
  function over() {
    window.clearTimeout(timer);
    shown = null;
    ring('');
    draw();
    context.wake();
  }

  const again = window.setInterval(() => {
    if (resting() || document.hidden) return;
    const next = context.lamp();
    if (next?.x !== at?.x || next?.y !== at?.y) paint();
  }, LOOK_AGAIN_MS);

  function show(next) {
    if (!next) return;
    at = context.lamp();
    take();
    const from = shown || next.colour === 'amber' ? now().angle : FROM;
    window.clearTimeout(timer);
    const said = fold(shown?.news, next);
    shown = { news: said, from, to: aim(said.key), age: 0 };
    // Nothing moves for who spares motion or is not looking: they get the still glow and the mark.
    if (context.still() || resting()) ring(shown.news.key);
    if (context.still()) timer = window.setTimeout(over, TIMES.rest * 1000);
    draw();
  }

  return {
    paint,
    placed: paint,
    page: paint,
    busy: () => Boolean(shown) && !context.still(),
    step(seconds) {
      shown.age += seconds;
      if (shown.age >= TIMES.back) { over(); return; }
      ring(shown.age < TIMES.rest && shown.age > TIMES.flash ? shown.news.key : '');
      draw();
    },
    news: (jobs) => show(news.read(jobs)),
    asks: (kind, ids) => show(news.asked(kind, ids)),
    stop() {
      window.clearInterval(again);
      window.clearTimeout(timer);
      watch?.disconnect();
      for (const canvas of [under, rims, flare]) canvas.remove();
    },
  };
}
