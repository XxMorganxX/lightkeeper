// The scenery behind the whole page (SPEC, The page). This starts the parts, gives each the same small
// context and moves them by one loop. Nothing on the page depends on any of it: a part that fails is dropped.
//
// A part is `create<Name>(context)`, returning any of:
//   paint()            draw what stands still; called when the look or a size changes
//   busy(), step(s)    whether something moves now, and move it on by `s` seconds
//   rate()             frames a second it needs now, when fewer than the loop's usual will do
//   stop()             take away what it added
//   placed(places)     the page moved: `{width, height, cards, words, sidebar}` in window pixels
//   page(name), waiting(count), news(jobs), asks(kind, ids)
// and calling context.wake() when busy() may have changed.
import { sceneryOn } from '../picture.js';
import { createBacklogFog } from './backlog_fog.js';
import { createCoast } from './coast.js';
import { createHaze } from './haze.js';
import { createLamp } from './lamp.js';
import { join, wake } from './loop.js';
import { createPlace } from './place.js';
import { createSeam } from './seam.js';

const PARTS = [createCoast, createSeam, createBacklogFog, createLamp, createHaze];

/** Null with `page.scenery` off: nothing is added, listened for or drawn. */
export function setUpScenery({ lamp, document = globalThis.document, window = globalThis.window }) {
  if (!sceneryOn()) return null;
  const live = new Set();
  let place = null, pageName = '';

  function drop(part, err) {
    live.delete(part);
    globalThis.console.debug('A part of the scenery was left out.', err);
    try { part.stop?.(); } catch { /* it is gone either way */ }
  }
  const tell = (what, ...args) => {
    for (const part of live) { try { part[what]?.(...args); } catch (err) { drop(part, err); } }
    wake();
  };
  const context = {
    document, window, lamp, wake,
    mode: () => document.documentElement.dataset.scenery, // 'full' or 'calm'
    look: () => (document.documentElement.dataset.theme === 'night' ? 'night' : 'day'),
    still: () => window.matchMedia('(prefers-reduced-motion: reduce)').matches,
    page: () => pageName,
    places: () => place.get(),
    /** A canvas of the window's size, `back` of the page or in `front` of its cards (scenery.css). */
    layer(name, side = 'back') {
      const canvas = document.createElement('canvas');
      canvas.className = `scenery scenery-${side} scenery-${name}`;
      canvas.setAttribute('aria-hidden', 'true');
      // First in the body, so that what else lies behind the page is painted above it.
      if (side === 'back') document.body.prepend(canvas); else document.body.append(canvas);
      return canvas;
    },
  };

  try {
    place = createPlace({ document, window, changed: (places) => tell('placed', places) });
    for (const create of PARTS) {
      try {
        const part = create(context);
        live.add(part);
        join({ busy: () => live.has(part) && Boolean(part.busy?.()), rate: () => part.rate?.(), step: (seconds) => { try { part.step(seconds); } catch (err) { drop(part, err); } } });
      } catch (err) { globalThis.console.debug('A part of the scenery was left out.', err); }
    }
    window.addEventListener('resize', () => tell('paint'));
  } catch (err) {
    globalThis.console.debug('There is no scenery.', err);
    return null;
  }

  return {
    look: () => tell('paint'),
    page(name) { pageName = name; tell('page', name); place.soon(); },
    waiting: (count) => tell('waiting', count),
    news: (jobs) => tell('news', jobs),
    asks: (kind, ids) => tell('asks', kind, ids),
    redrawn: () => place.soon(),
  };
}
