// A press on a job in Flow: its title glides into the heading of where the press goes, so the eye follows
// which job was opened. Only that line moves; the page beneath is drawn as always.
import { mayMove } from './flow_motion.js';
import { sceneryOn } from './picture.js';

const MOVE = { duration: 340, easing: 'cubic-bezier(.2, .7, .2, 1)', fill: 'both' };
const WAIT_MS = 900; // A job's page may still be reading; a title that comes later than this simply is there.

/** Where a press on Flow leads: a link's address, or null for an agent, whose way opens in place. */
export function headingFor(href) {
  if (href === null) return '.fl-details h3';
  if (href.startsWith('#job=')) return '#lantern-title-job';
  if (href.startsWith('#terminals=')) return '.terminals .term-window:not(.map-window) .term-title > span:not(.glyph)';
  return null;
}

// A terminal's title goes on with where the run is.
export const isHeading = (text, title) => Boolean(title) && text.startsWith(title);

export function flight(from, to) {
  if (!from.width || !to.width) return null;
  const size = Math.max(from.size, to.size);
  const at = (end) => `translate(${end.left}px, ${end.top}px) scale(${end.size / size})`;
  return { size, from: at(from), to: at(to) };
}

const measured = (node) => {
  const { left, top, width } = node.getBoundingClientRect();
  return { left, top, width, size: parseFloat(getComputedStyle(node).fontSize) };
};

function fly(from, node, title) {
  const path = flight(from, measured(node));
  if (!path) return;
  const line = document.createElement('span');
  line.textContent = title;
  line.setAttribute('aria-hidden', 'true');
  Object.assign(line.style, { position: 'fixed', left: '0', top: '0', zIndex: '30', whiteSpace: 'nowrap', transformOrigin: '0 0', pointerEvents: 'none',
    fontFamily: getComputedStyle(node).fontFamily, fontWeight: '600', lineHeight: getComputedStyle(node).lineHeight === 'normal' ? 'normal' : '1.25', fontSize: `${path.size}px`, color: getComputedStyle(node).color });
  document.body.append(line);
  node.style.visibility = 'hidden';
  const done = () => { node.style.visibility = ''; line.remove(); };
  line.animate([{ transform: path.from }, { transform: path.to }], MOVE).finished.then(done, done);
  setTimeout(done, MOVE.duration * 2); // an animation in a window that was left may never say it ended
}

/** Listens for presses inside `root`. It changes nothing about what a press does. */
export function glideTitles(root) {
  root.addEventListener('click', (event) => {
    try {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      if (!mayMove() || !sceneryOn()) return;
      const pressed = event.target.closest?.('.fl-agent, a[href^="#job="], a[href^="#terminals="]');
      if (!pressed || pressed.getAttribute('aria-pressed') === 'true') return; // pressing again closes
      const heading = headingFor(pressed.getAttribute('href'));
      const source = pressed.querySelector('strong') || pressed.closest('.fl-details')?.querySelector('h3');
      if (!heading || !source) return;
      const title = source.textContent, from = measured(source), until = performance.now() + WAIT_MS;
      const look = () => {
        const node = document.querySelector(heading);
        if (node?.getClientRects().length && isHeading(node.textContent, title)) fly(from, node, title);
        else if (performance.now() < until) requestAnimationFrame(look);
      };
      requestAnimationFrame(look);
    } catch { /* the press does what it does without the glide */ }
  }, true); // before the press redraws what was pressed
}
