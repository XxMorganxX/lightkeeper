// The rules of the fog that stands for what waits on the owner: how high and thick it is, and where its
// puffs may lie. Drawing is in backlog_fog.js.
import { clamp, randomFrom, smooth } from '../shore/brushes.js';
import { distanceMap } from './place.js';

const STEP = 23; // Pixels from one puff of the bank to the next.
const RISE = 34; // How much higher the bank stands for each thing that waits.
const WORD_ROOM = 20; // Pixels of clear air kept round every word that stands on the bare page.
const DRIFT = 8; // A puff sways this far, and the map of words is this coarse, so both are kept off its size.
const LAPPED = { width: 120, height: 48 }; // A chip or a button is all words: only a larger card is lapped.

/** The y above which there is no fog. `list` is whether the page holds the list of what waits. */
export function fogTop({ height, waiting, mode, list }) {
  const ceiling = height * (mode === 'calm' ? 0.8 : list ? 0.5 : 0.68) - clamp(waiting - 12, 0, 10) * 8;
  return Math.max(ceiling, height - 34 - waiting * RISE);
}

export const fogThick = (waiting) => (0.82 + 0.4 * smooth(0, 22, waiting)) * smooth(0, 0.8, waiting);

/** How much of one puff shows, 0 to 1: small crowns on top, and thinning out above the sea. */
export const fogThere = (puff, roof, height) =>
  puff.lift > 0.3 ? smooth(0, 64, puff.y + puff.lift * 54 - 24 - roof) * smooth(height - 34, height - 120, puff.y) : 0;

export const rimmed = (cards) => cards.filter((card) => card.right - card.left >= LAPPED.width && card.bottom - card.top >= LAPPED.height);

/** A puff for every bare place. `most` is the largest it may be drawn without reaching a word. */
export function heapPuffs({ width, height, cards, words, sidebar }, kinds) {
  const room = distanceMap(width, height, words, 12);
  // Each keeps its own chance numbers, so that reading the page again moves none.
  const random = randomFrom(11);
  const puffs = [];
  for (let row = STEP / 2; row < height + STEP; row += STEP)
    for (let col = sidebar?.right ?? 0; col < width + STEP; col += STEP) {
      const x = col + (random() - 0.5) * STEP, y = row + (random() - 0.5) * STEP * 0.7;
      const kind = Math.floor(random() * kinds), phase = random() * 6.28, lift = random();
      if (cards.some((card) => x > card.left && x < card.right && y > card.top && y < card.bottom)) continue;
      // The map knows distances at the middles of its cells only, so a point is nearer than it says by up to one.
      const near = words.length ? room.at(x, y) - 12 : Infinity;
      if (near < WORD_ROOM) continue;
      const most = Math.min((near - DRIFT - 6) / 1.2, (30 + lift * 22) * 1.4);
      if (most < 4) continue;
      puffs.push({ x, y, kind, phase, lift, most, size: clamp((near - 6) / 1.2, 12, 30 + lift * 22) });
    }
  return puffs;
}
