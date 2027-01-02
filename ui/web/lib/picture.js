// A still picture of a page: painted once it is first seen, and again only when day turns to night.
// `page.scenery` is on the root as data-scenery before the first draw.

/** The one rule for all scenery: on only when the page said so. Unset is off. */
export const sceneryOn = () => ['full', 'calm'].includes(globalThis.document?.documentElement?.dataset?.scenery);

const held = new Set();
let watching = false;

function paint(one) {
  const look = document.documentElement?.dataset?.theme === 'night' ? 'night' : 'day';
  if (!one.seen || one.look === look || !one.canvas.getContext) return;
  // Nothing on the page depends on a picture.
  try {
    one.paint(one.canvas, look);
    one.look = look;
  } catch (err) {
    globalThis.console.debug('A picture was not painted.', err);
  }
}

function watchLook() {
  if (watching || !globalThis.MutationObserver) return;
  watching = true;
  new globalThis.MutationObserver(() => held.forEach(paint)).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
}

/** A canvas nobody is told about, which `paintIt(canvas, look)` draws. */
export function stillPicture(className, paintIt) {
  const canvas = document.createElement('canvas');
  canvas.className = className;
  canvas.setAttribute('aria-hidden', 'true');
  const one = { canvas, paint: paintIt, look: null, seen: !globalThis.IntersectionObserver };
  held.add(one);
  watchLook();
  if (one.seen) paint(one);
  else new globalThis.IntersectionObserver((entries) => {
    one.seen = entries.at(-1).isIntersecting;
    paint(one);
  }).observe(canvas);
  return canvas;
}
