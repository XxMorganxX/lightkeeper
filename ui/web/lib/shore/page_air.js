// Draws a bird that is out over the page on two sheets as big as the window: one under
// everything on the page, one over it. The bird crosses between them only where nothing is in the
// way, so it goes behind a card and comes out from the other side. Neither sheet takes clicks.
import { clamp } from './brushes.js';
import { sizeAt } from './flock.js';
import { PAGE_DEPTH } from './outing.js';

const BIRD_REACH = 125; // Half a bird's box in the drawing's own units, wings out.
const FADE_MS = 1600;

/** Whether the page is bare here: no card, panel or dialog, though perhaps some text. */
export function isOpen(x, y) {
  let node = document.elementFromPoint(x, y);
  if (!node || !node.closest('main')) return false;
  for (; node.tagName !== 'MAIN'; node = node.parentElement) {
    const colour = getComputedStyle(node).backgroundColor;
    if (colour !== 'transparent' && !/[,/]\s*0\)$/.test(colour)) return false;
  }
  return true;
}

/** The boxes of the cards now on the page, found by looking at it rather than by name. */
export function cardsOnPage(left) {
  const found = new Set();
  for (let i = 0; i < 12; i++)
    for (let j = 0; j < 8; j++) {
      let card = null;
      let node = document.elementFromPoint(left + ((i + 0.5) / 12) * (window.innerWidth - left), ((j + 0.5) / 8) * window.innerHeight);
      if (!node?.closest('main')) continue;
      for (; node.tagName !== 'MAIN'; node = node.parentElement) {
        const colour = getComputedStyle(node).backgroundColor;
        if (colour !== 'transparent' && !/[,/]\s*0\)$/.test(colour)) card = node; // The outermost one.
      }
      if (card) found.add(card);
    }
  return [...found].map((node) => node.getBoundingClientRect()).filter((box) => box.width > 120 && box.height > 40);
}

export function createPageAir(bird, paintBird, frameNow) {
  const start = frameNow(); // Out here the bird keeps its place even if the scene moves.
  const sheets = ['under', 'over'].map((side) => {
    const canvas = document.createElement('canvas');
    canvas.className = `page-air ${side}`;
    canvas.setAttribute('aria-hidden', 'true');
    document.body.append(canvas);
    return { canvas, c: canvas.getContext('2d'), dirty: null };
  });
  const [under, over] = sheets;
  const sprite = document.createElement('canvas');
  const s = sprite.getContext('2d');
  let ratio = 1;
  let inFront = true;
  let place = null; // Where it was last drawn, while it can be seen.

  function fit() {
    ratio = Math.min(2, window.devicePixelRatio || 1);
    sheets.forEach((sheet) => {
      sheet.canvas.width = window.innerWidth * ratio;
      sheet.canvas.height = window.innerHeight * ratio;
      sheet.dirty = null;
    });
  }
  fit();
  window.addEventListener('resize', fit);

  function wipe(sheet) {
    if (sheet.dirty) sheet.c.clearRect(...sheet.dirty);
    sheet.dirty = null;
  }
  function draw() {
    sheets.forEach(wipe);
    place = null;
    if (!bird.out) return;
    const live = frameNow();
    const mixed = (key) => live[key] + (start[key] - live[key]) * bird.away;
    const scale = mixed('scale');
    const x = mixed('left') + bird.x * scale;
    const y = mixed('top') + (bird.y + bird.sag * sizeAt(bird.z) * 0.4) * scale;
    const half = bird.size * 0.1 * sizeAt(bird.z) * scale * BIRD_REACH;

    const wantFront = bird.z > PAGE_DEPTH || bird.away < 1;
    if (wantFront !== inFront) {
      const e = half * 0.45;
      const clear = [[0, 0], [-e, 0], [e, 0], [0, -e], [0, e]].every(([dx, dy]) => isOpen(x + dx, y + dy));
      if (clear) inFront = wantFront;
    }

    const box = Math.ceil(half * 2 * ratio);
    if (sprite.width < box) sprite.width = sprite.height = box + 32;
    s.setTransform(1, 0, 0, 1, 0, 0);
    s.clearRect(0, 0, sprite.width, sprite.height);
    s.setTransform(scale * ratio, 0, 0, scale * ratio, box / 2 - bird.x * scale * ratio, box / 2 - bird.y * scale * ratio);
    paintBird(s, bird);

    if (inFront || isOpen(x, y)) place = { species: bird.species, x, y, reach: half * 0.42 };
    const sheet = inFront ? over : under;
    const { c } = sheet;
    const px = x * ratio - box / 2;
    const py = y * ratio - box / 2;
    let margin = 2;
    if (inFront) {
      // Its shadow on the page: further off, softer and fainter the nearer the bird is to us.
      const lift = clamp(bird.z - PAGE_DEPTH, 0, 1.5) * bird.away;
      const drop = (5 + lift * 34) * ratio;
      const blur = (3 + lift * 14) * ratio;
      const aside = sprite.width + sheet.canvas.width; // Draw the bird out of sight, its shadow in it.
      c.save();
      c.shadowColor = `rgba(12, 22, 44, ${(0.26 - lift * 0.09) * bird.away})`;
      c.shadowBlur = blur;
      c.shadowOffsetX = aside + drop * 0.55;
      c.shadowOffsetY = drop;
      c.drawImage(sprite, 0, 0, box, box, px - aside, py, box, box);
      c.restore();
      margin = drop + blur * 2;
    }
    c.drawImage(sprite, 0, 0, box, box, px, py, box, box);
    sheet.dirty = [px - margin, py - margin, box + margin * 2, box + margin * 2];
  }
  function remove() {
    window.removeEventListener('resize', fit);
    sheets.forEach(({ canvas }) => canvas.remove());
  }
  return {
    draw,
    place: () => place,
    remove,
    fade() {
      sheets.forEach(({ canvas }) => canvas.classList.add('leaving'));
      setTimeout(remove, FADE_MS);
    },
  };
}
