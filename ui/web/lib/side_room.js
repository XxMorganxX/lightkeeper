// Fits the sidebar to the window, in the page: measures, and applies what side_fit.js decides.
import { restOf, rowsKept, sideLevels } from './side_fit.js';

/** How far what stands above the shore reaches into the room the shore keeps for itself; 0 or less when it fits. */
function over(sidebar) {
  const foot = sidebar.querySelector('.side-foot');
  const room = parseFloat(getComputedStyle(sidebar.querySelector('.coast')).minHeight) || 0;
  const below = (parseFloat(getComputedStyle(sidebar).rowGap) || 0) + (parseFloat(getComputedStyle(foot).marginBottom) || 0);
  return foot.getBoundingClientRect().bottom + below - (sidebar.getBoundingClientRect().bottom - room);
}

/** A list's rows stay or go; the link beside its heading says how many went. */
function show({ rows, keep, link }, kept) {
  rows.forEach((row, at) => (row.hidden = !kept[at]));
  const rest = restOf(keep, kept);
  link.hidden = !rest;
  if (!rest) return;
  link.textContent = rest.words;
  link.title = rest.label;
  link.setAttribute('aria-label', rest.label);
  link.toggleAttribute('data-trouble', rest.trouble);
}

export function fitSide(sidebar) {
  const lists = [...sidebar.querySelectorAll('.side-group')].map((group) => {
    const rows = [...group.querySelector('.side-list').children];
    // The row of the page that is open, and the one the keyboard is on, stay like a pinned one.
    const keep = rows.map((row) => (row.querySelector('[aria-current]') || row.contains(document.activeElement) ? 'pin' : row.dataset.keep || ''));
    return { rows, keep, link: group.querySelector('.side-rest') };
  });
  const whole = () => lists.forEach((list) => show(list, list.rows.map(() => true)));
  delete sidebar.dataset.fit;
  whole();
  // On a narrow screen the sidebar is a strip over the page, with no shore and no height to keep to.
  if (getComputedStyle(sidebar.querySelector('.coast')).display === 'none') return;

  const all = lists.reduce((sum, list) => sum + list.rows.length, 0);
  for (const { fit, floor } of sideLevels()) {
    if (fit) sidebar.dataset.fit = fit;
    whole();
    if (over(sidebar) <= 0) return;
    if (floor === null) continue;
    for (let drop = 1; drop <= all; drop += 1) {
      rowsKept(lists.map((list) => list.keep), drop, floor).forEach((kept, i) => show(lists[i], kept));
      if (over(sidebar) <= 0) return;
    }
  }
  // Lower than any window of the app, as under a large zoom: scrolling is better than a line nobody can reach.
  sidebar.dataset.fit = 'scroll';
}

/** Fits it now, and again whenever its height or that of a part that grows by itself changes. */
export function keepSideFitted(sidebar) {
  const again = new ResizeObserver(() => fitSide(sidebar));
  for (const part of [sidebar, sidebar.querySelector('.nav'), sidebar.querySelector('.side-foot')]) again.observe(part);
}
