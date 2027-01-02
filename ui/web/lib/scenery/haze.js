// Behind a modal dialog the page draws back into haze, in place of the plain backdrop. Dialogs are only
// watched: how they open, close and hold focus stays theirs. A new request comes out of the same haze.
import { makeMist, tiled } from '../shore/billow.js';
import { hexRgb, smooth } from '../shore/brushes.js';

const CELL = 6; // Window pixels to one point of haze, which also caps the pixels of any screen.
// By night far things are bluer and dimmer, not brighter.
const HAZE = { day: { thin: '#DCE6F2', thick: '#FBFDFF', most: 0.86 }, night: { thin: '#18273F', thick: '#283B5C', most: 0.78 } };
const DRAW_SECONDS = 1 / 6; // It drifts very slowly.
const NEAR = [{ opacity: 0, transform: 'translateX(-14px) scale(.985)', filter: 'saturate(.3)' }, { opacity: 1, transform: 'none', filter: 'none' }];

export function createHaze(context) {
  const { document, window } = context;
  const root = document.documentElement;
  const canvas = context.layer('haze', 'front');
  let mist = null, open = false, drift = 0, owed = 0;
  let known = null; // Ids of the jobs at the last board read.
  const arriving = new Set();

  function paint() {
    const c = canvas.getContext('2d');
    canvas.width = Math.ceil(window.innerWidth / CELL);
    canvas.height = Math.ceil(window.innerHeight / CELL);
    const picture = c.createImageData(canvas.width, canvas.height);
    const { thin, thick, most } = HAZE[context.look()];
    const [far, near] = [thin, thick].map(hexRgb);
    mist ||= makeMist();
    for (let j = 0, k = 0; j < canvas.height; j++)
      for (let i = 0; i < canvas.width; i++, k += 4) {
        const x = (i + 0.5) * CELL, y = (j + 0.5) * CELL;
        const bank = tiled(mist, x * 0.1 + drift * 0.5, y * 0.22 + 11) * 0.6 + tiled(mist, x * 0.21 - drift * 0.3 + 60, y * 0.4 + 40) * 0.4;
        const lit = smooth(0.3, 0.8, bank);
        for (let channel = 0; channel < 3; channel++) picture.data[k + channel] = far[channel] + (near[channel] - far[channel]) * lit;
        picture.data[k + 3] = 255 * (most - 0.2 + lit * 0.2);
      }
    c.putImageData(picture, 0, 0);
  }

  /** The plain backdrop goes only once there is haze to stand in for it. */
  function show() {
    try {
      if (open) paint();
      root.classList.toggle('hazy', open);
    } catch (err) {
      root.classList.remove('hazy');
      globalThis.console.debug('The haze was not painted.', err);
    }
  }

  // An animation and no class: a redraw compares classes, and would replace a row that had one more.
  function comeNear() {
    for (const row of document.querySelectorAll('#queue li')) {
      const key = row.getAttribute('data-key') || ''; // `job:<id>` for a job's row.
      if (!key.startsWith('job:') || !arriving.delete(key.slice(4))) continue;
      if (!context.still()) row.animate?.(NEAR, { duration: 1400, easing: 'cubic-bezier(.2, .6, .2, 1)' });
    }
    arriving.clear(); // What is not on this list now did not just arrive when it is later.
  }

  // `open` covers showModal and close; children cover a dialog taken out while open.
  const observer = new window.MutationObserver(() => {
    const now = Boolean(document.querySelector('dialog:modal'));
    if (now !== open) {
      open = now;
      show();
      context.wake();
    }
    if (arriving.size) comeNear();
  });
  observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['open'] });

  return {
    paint() { if (open) show(); },
    news(jobs) {
      const ids = jobs.map((job) => String(job.id));
      if (known) for (const id of ids) if (!known.has(id)) arriving.add(id);
      known = new Set(ids);
    },
    busy: () => open,
    step(seconds) {
      if ((owed += seconds) < DRAW_SECONDS) return;
      drift += DRAW_SECONDS;
      owed = 0;
      show();
    },
    stop() {
      observer.disconnect();
      root.classList.remove('hazy');
      canvas.remove();
    },
  };
}
