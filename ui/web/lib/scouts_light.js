// The Scouts row among the sources, and the panel its light opens. The panel is a
// popover, so the scrolling sidebar cannot cut it off. Names and notes go through el() as text.
import { el } from './dom.js';
import { morphChildren } from './reconcile.js';
import { KINDS } from './scouts_status.js';

const CLOSE_MS = 150; // long enough to move the pointer from the row into the panel
const DOTS = { active: 'on', up: 'on', failed: 'bad', offline: 'bad', waiting: 'off', paused: 'off' };

/** The row. `toDecide` is how many proposed tasks wait on the owner. */
export function scoutsRow({ status, current, toDecide }) {
  // It is the way to the Scouts page, so a shortened sidebar always keeps it.
  return el('li', { dataset: { key: '#scouts', keep: 'pin' } },
    el('a', { href: '#scouts', 'aria-current': current ? 'page' : null, 'aria-describedby': 'scouts-panel', dataset: { scouts: 'true' } },
      el('span', { class: 'dot', dataset: { state: status.dot } }),
      el('span', { class: 'words' }, el('span', { text: 'Scouts' }), status.dot === 'off' ? el('span', { class: 'state', text: status.words }) : null),
      toDecide ? el('span', { class: 'count', title: `${toDecide} proposed, for you to decide on`, text: String(toDecide) }) : null));
}

function line(scout) {
  const note = [scout.kind === 'project' ? '' : KINDS[scout.kind], scout.note].filter(Boolean).join('. ');
  return el('li', { dataset: { key: scout.key } },
    el('span', { class: 'dot', dataset: { state: DOTS[scout.state] } }),
    el('span', { class: 'scout-name', text: scout.name }),
    scout.next ? el('span', { class: 'scout-next', text: scout.next }) : null,
    note ? el('span', { class: 'scout-note', text: note }) : null);
}

export function panelBody(status) {
  const active = status.scouts.filter((scout) => scout.state === 'active');
  const rest = status.scouts.filter((scout) => scout.state !== 'active');
  const part = (key, title, scouts, none) => el('section', { dataset: { key } }, el('h3', { text: title }),
    scouts.length ? el('ul', {}, scouts.map((scout) => line(scout))) : el('p', { class: 'scout-none', text: none }));
  return [
    el('p', { class: 'scouts-words', dataset: { key: 'words' } }, el('span', { class: 'dot', dataset: { state: status.dot } }), el('span', { text: status.words })),
    status.scouts.length ? part('active', 'Looking now', active, 'None') : null,
    rest.length ? part('next', 'Next look', rest, '') : null,
  ].filter(Boolean);
}

/** Opens the panel for the row in `list` while the pointer or the keyboard is on it. */
export function createScoutsPanel({ list, panel }) {
  let closing = null;
  let shown = null; // the row the panel is open for
  const rowOf = (target) => target?.closest?.('[data-scouts]');
  const stay = () => { clearTimeout(closing); closing = null; };

  const isOpen = () => panel.matches(':popover-open');

  function open(row) {
    stay();
    shown = row;
    if (!isOpen()) panel.showPopover();
    place(row);
  }
  function place(row) {
    const at = row.getBoundingClientRect();
    const size = panel.getBoundingClientRect();
    // Beside the row; under it where the sidebar is a strip across the top and leaves no room beside.
    const beside = at.right + 8 + size.width <= window.innerWidth - 8;
    const left = beside ? at.right + 8 : Math.max(8, Math.min(at.left, window.innerWidth - size.width - 8));
    const top = beside ? at.top - 6 : at.bottom + 4;
    panel.style.left = `${left}px`;
    panel.style.top = `${Math.max(8, Math.min(top, window.innerHeight - size.height - 8))}px`;
  }
  function close() {
    stay();
    if (isOpen()) panel.hidePopover();
  }
  const closeSoon = () => { stay(); closing = setTimeout(close, CLOSE_MS); };

  list.addEventListener('pointerover', (event) => { const row = rowOf(event.target); if (row && event.pointerType !== 'touch') open(row); });
  list.addEventListener('pointerout', (event) => { if (rowOf(event.target)) closeSoon(); });
  list.addEventListener('focusin', (event) => { const row = rowOf(event.target); if (row?.matches(':focus-visible')) open(row); });
  list.addEventListener('focusout', (event) => { if (rowOf(event.target)) closeSoon(); });
  panel.addEventListener('pointerenter', stay);
  panel.addEventListener('pointerleave', closeSoon);
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') close(); });

  /** What it shows may grow while it is open, so it is placed again. */
  function draw(status) {
    morphChildren(panel, panelBody(status));
    if (shown && isOpen()) place(shown);
  }
  return { draw };
}
