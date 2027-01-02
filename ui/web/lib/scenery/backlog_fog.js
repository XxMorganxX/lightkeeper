// Fog is the backlog: round heaped cloud banks up along the page's foot, in its margins and in the gaps,
// higher the more waits on the owner, and gone when nothing does. It lies behind the page, and only its
// crowns lap the very rims of cards, where nothing is written.
import { smooth } from '../shore/brushes.js';
import { fogThere, fogThick, fogTop, heapPuffs, rimmed } from './fog_height.js';
import { resting } from './loop.js';
import { KINDS, paintPuffs } from './puffs.js';

// Lit, turning away and underneath: darker than the air, so that a puff has a body.
const TONES = { day: ['#FFFFFF', '#CBD8E5', '#8EA5BD'], night: ['#6F88A1', '#465E75', '#26384C'] };
const RIM = 6; // How far a puff may lap over a card's edge.
const DRIFTS = 3; // Pictures a second while it only drifts.
const PIXELS = 1_500_000; // Cloud is soft: it needs no more of a canvas than this.

export function createBacklogFog(context) {
  const { document, window } = context;
  const under = context.layer('fog', 'back');
  const over = context.layer('fog-rim', 'front'); // The crowns that soften the rims of cards.
  let sprites = null, painted = '';
  let places = null, puffs = [], lapped = [], column = null;
  let waiting = 0, shown = 0, time = 6, told = false, owed = 0;

  const number = (id) => Number(document.getElementById(id)?.textContent) || 0;
  const none = () => context.page() === 'flow'; // Flow is a dense picture of its own.
  const working = () => number('nav-activity-count'); // With none at work the air stands still.

  function clear(canvas) {
    const k = Math.min(1, Math.sqrt(PIXELS / (window.innerWidth * window.innerHeight)));
    const w = Math.round(window.innerWidth * k), h = Math.round(window.innerHeight * k);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const c = canvas.getContext('2d');
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.clearRect(0, 0, w, h);
    c.setTransform(k, 0, 0, k, 0, 0);
    return c;
  }

  function draw() {
    const back = clear(under), front = clear(over);
    const thick = fogThick(shown);
    if (!places || none() || thick <= 0) return;
    if (painted !== context.look()) { painted = context.look(); sprites = paintPuffs(document, painted, 150, TONES[painted]); }
    const height = window.innerHeight;
    const top = fogTop({ height, waiting: shown, mode: context.mode(), list: context.page() === 'today' });
    front.save();
    front.beginPath();
    for (const card of lapped) front.rect(card.left, card.top, card.right - card.left, card.bottom - card.top);
    front.clip();
    for (const puff of puffs) {
      // In the list's own column the bank stays below the row of filters and the first heading.
      const roof = column && puff.x > column.left && puff.x < column.right ? Math.max(top, column.top) : top;
      const there = fogThere(puff, roof, height);
      if (there * thick < 0.02) continue;
      const heaped = puff.size * thick * (0.6 + 0.4 * there) * (0.82 + 0.4 * smooth(0, 460, puff.y - top));
      const size = Math.min(heaped, puff.most);
      const x = puff.x + Math.sin(time * 0.31 + puff.phase) * 6 - size * 1.2;
      const y = puff.y + Math.cos(time * 0.24 + puff.phase) * 2.5 - size * 0.85;
      back.globalAlpha = Math.min(1, there * 1.4);
      back.drawImage(sprites[puff.kind], x, y, size * 2.4, size * 1.8);
      if (!puff.laps) continue;
      front.globalAlpha = back.globalAlpha * 0.85;
      front.drawImage(sprites[puff.kind], x, y, size * 2.4, size * 1.8);
    }
    front.restore();
    // Only the rim is kept: what is written on a card stays clear.
    for (const card of lapped) front.clearRect(card.left + RIM, card.top + RIM, card.right - card.left - RIM * 2, card.bottom - card.top - RIM * 2);
  }

  /** On Needs attention the fog follows that page's own items. */
  function follow() {
    const count = context.page() === 'attention' ? number('nav-attention-count') : waiting;
    // Nobody to watch it rise or fall, or motion to be spared: it is simply there.
    if (!told || context.still() || resting()) shown = count;
    return count;
  }
  let target = 0;
  // The page says the count again at every redraw: only a change of the bank is drawn.
  function settle(moved) {
    const was = shown, before = target;
    target = follow();
    if (moved || shown !== was || target !== before) draw();
    context.wake();
  }

  function read(next) {
    places = next;
    lapped = rimmed(next.cards);
    // On the narrow layout the sidebar lies across the top: its words are no more to be covered than the page's.
    const side = !next.sidebar && document.querySelector('.sidebar')?.getBoundingClientRect();
    puffs = heapPuffs(side ? { ...next, words: [...next.words, side] } : next, KINDS);
    for (const puff of puffs) {
      const reach = puff.most * 1.2 + 6;
      puff.laps = lapped.some((card) => puff.x > card.left - reach && puff.x < card.right + reach && puff.y > card.top - reach && puff.y < card.bottom + reach);
    }
    const list = document.getElementById('queue');
    const first = context.page() === 'today' && list?.querySelector('.pick')?.getBoundingClientRect();
    column = first && first.width ? { left: list.getBoundingClientRect().left - 6, right: list.getBoundingClientRect().right + 2, top: first.top + 14 } : null;
  }

  return {
    paint: () => draw(),
    busy: () => !none() && (Math.abs(target - shown) > 0.05 || (shown > 0 && working() > 0)),
    rate: () => (shown === target ? DRIFTS : undefined), // Rising and falling takes every frame.
    step(seconds) {
      shown += (target - shown) * (1 - Math.exp(-seconds / 0.55));
      if (Math.abs(target - shown) <= 0.05) shown = target;
      time += seconds * (working() ? 0.35 + working() * 0.11 : 0);
      // While something else moves the loop faster, drifting still takes only a few pictures.
      owed += seconds;
      if (shown === target && owed < 0.8 / DRIFTS) return;
      owed = 0;
      draw();
    },
    stop() { under.remove(); over.remove(); },
    waiting(count) { waiting = count; const first = !told; told = true; if (first) shown = count; settle(); },
    page() { if (told) { shown = follow(); target = shown; } draw(); },
    placed(next) { read(next); settle(true); },
  };
}
