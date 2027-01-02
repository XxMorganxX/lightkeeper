// Where things are on the page, so that scenery can keep off words and lap only the rims of cards. The page
// is read after a redraw, a scroll or a resize, once it has been still a moment, and never for a frame.

const SETTLE_MS = 200;
const MOST = 1500; // Elements looked at in one read.

/** How far each cell's middle is from the nearest box, in pixels; 0 inside one. */
export function distanceMap(width, height, boxes, cell = 16) {
  const cols = Math.ceil(width / cell), rows = Math.ceil(height / cell);
  const far = new Float32Array(cols * rows).fill(Infinity);
  for (let row = 0; row < rows; row++) {
    const y = (row + 0.5) * cell;
    for (let col = 0; col < cols; col++) {
      const x = (col + 0.5) * cell;
      for (const box of boxes) {
        const near = Math.hypot(Math.max(box.left - x, 0, x - box.right), Math.max(box.top - y, 0, y - box.bottom));
        if (near < far[row * cols + col]) far[row * cols + col] = near;
      }
    }
  }
  const inside = (n, most) => Math.max(0, Math.min(most - 1, Math.floor(n / cell)));
  return { cols, rows, cell, far, at: (x, y) => far[inside(y, rows) * cols + inside(x, cols)] ?? Infinity };
}

const box = ({ left, top, right, bottom }) => ({ left, top, right, bottom });

/** A card is anything with a ground of its own; bare words are text with no card under them. */
function read(document, window) {
  const cards = [], words = [];
  const width = window.innerWidth, height = window.innerHeight;
  let looked = 0;
  function walk(node) {
    if (++looked > MOST || node.hidden) return;
    const rect = node.getBoundingClientRect();
    const seen = rect.width && rect.height && rect.bottom > 0 && rect.top < height && rect.right > 0 && rect.left < width;
    if (seen) {
      const style = window.getComputedStyle(node);
      if (style.visibility !== 'hidden' && (style.backgroundImage !== 'none' || !/^(transparent|rgba\(.*, 0\))$/.test(style.backgroundColor))) { cards.push(box(rect)); return; }
      if ([...node.childNodes].some((child) => child.nodeType === 3 && child.textContent.trim())) { words.push(box(rect)); return; }
    }
    for (const child of node.children) walk(child);
  }
  const main = document.getElementById('harbour');
  if (main) for (const child of main.children) walk(child);
  const side = document.querySelector('.sidebar')?.getBoundingClientRect();
  // On the narrow layout the sidebar lies across the top: there is no edge for a seam.
  return { width, height, cards, words, sidebar: side && side.width < width * 0.6 ? box(side) : null };
}

/** Reads the page when asked, and tells `changed(places)` only when something moved. */
export function createPlace({ document, window, changed }) {
  let timer = null, last = '', places = { width: 0, height: 0, cards: [], words: [], sidebar: null };
  const root = document.documentElement;
  function now() {
    timer = null;
    if (document.hidden) return;
    try {
      const next = read(document, window);
      const said = JSON.stringify(next);
      if (said !== last) {
        last = said;
        places = next;
        changed(places);
      }
    } catch (err) { globalThis.console.debug('The page was not read for its scenery.', err); }
    // Whatever was read, what stands in front of the page may show again.
    root.removeAttribute('data-scrolling');
  }
  const soon = () => { window.clearTimeout(timer); timer = window.setTimeout(now, SETTLE_MS); };
  // What stands in front of the page is fixed to the window: while cards move under it, it is put away.
  window.addEventListener('scroll', () => { root.setAttribute('data-scrolling', ''); soon(); }, { passive: true, capture: true });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) soon(); });
  window.addEventListener('resize', soon);
  const main = document.getElementById('harbour'), side = document.querySelector('.sidebar');
  if (window.ResizeObserver) { // The sidebar being dragged, and a page growing as it is read.
    const grown = new window.ResizeObserver(soon);
    for (const node of [main, side]) if (node) grown.observe(node);
  }
  return { soon, get: () => places };
}
