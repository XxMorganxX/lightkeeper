// Which page the address names, and showing it. The pages themselves are listed in pages/index.js.
import { renderAll } from './draw.js';
import { parts, state } from './state.js';
import { closeFlow } from '../work/plan_map.js';
import { byId, el } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { createPageTabs } from '../lib/page_tabs.js';

const JOB_ID_PATTERN = /^jb_[0-9a-f]{12}$/;

let pages = [];
let tabs = null;
// Where the page before a job's page was, for its way back.
let cameFrom = { hash: '#today', label: 'Today' };

/** The groups of the sidebar, in the order they stand. A page says its group in `nav.group`. */
export const GROUPS = Object.freeze({ move: 'Your move', background: 'Background' });

/** Every page there is, as given to setUpPages. */
export const allPages = () => pages;

const screenOf = (page) => page.screen || page.name;

/** Takes the list of pages, and gives each its place in the sidebar and on the page. */
export function setUpPages(list) {
  pages = list;
  const line = ({ name, nav }) => el('a', { href: `#${name}`, id: `nav-${name}` },
    icon(name, 18), el('span', { text: nav.label }), nav.count ? el('span', { class: 'count', id: `nav-${name}-count` }) : null);
  byId('nav').replaceChildren(...Object.entries(GROUPS).flatMap(([group, title]) => [el('h2', { class: 'nav-title', text: title }),
    ...pages.filter((page) => page.nav?.group === group).map(line)]));
  tabs = createPageTabs(pages);
  byId('nav-toggle').addEventListener('click', () => {
    const toggle = byId('nav-toggle');
    toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'));
  });
  // A page that is not in index.html draws its own screen from nothing.
  for (const page of pages) if (!byId(screenOf(page))) byId('harbour').append(el('div', { class: `screen ${page.name}`, id: screenOf(page), hidden: true }));
}

function showScreen(name) {
  closeFlow();
  parts.batch.setPage(name);
  if (name !== 'today' && name !== 'merges') {
    state.planArmed = state.armed = null;
    byId('triage-chip').open = false;
  }
  state.screen = name;
  byId('nav-toggle').setAttribute('aria-expanded', 'false');
  // Two pages may share one screen: Today and Review & merge are one list and pane.
  const shown = pages.find((page) => page.name === name);
  for (const page of pages) {
    byId(screenOf(page)).hidden = screenOf(page) !== screenOf(shown);
    if (!page.nav) continue;
    // A page under another has no line of its own: that one's line is marked.
    if (page.name === name || page.name === shown.under) byId(`nav-${page.name}`).setAttribute('aria-current', 'page');
    else byId(`nav-${page.name}`).removeAttribute('aria-current');
  }
  const row = tabs.show(name);
  if (row) byId(screenOf(shown)).prepend(row);
  tabs.focusFor(name)?.focus({ preventScroll: true });
  // Live output is read only while Terminals is the page on screen.
  if (parts.terminals) parts.terminals.setWatching(name === 'terminals');
  parts.scenery?.page(name);
  renderAll(true);
  window.scrollTo(0, 0);
}

/** Open a job's own page (a notification, a link, the pane's "Open the job"). */
export function openJob(jobId) {
  if (!JOB_ID_PATTERN.test(jobId)) return;
  if (location.hash !== `#job=${jobId}`) location.hash = `#job=${jobId}`;
  else route();
}

/** Shows the page the address names, Today for none, and a page that says so for one that is no page's. */
export function route() {
  for (const page of pages) {
    const named = page.address.exec(location.hash);
    if (!named) continue;
    page.arrive?.(named[1] || null);
    showScreen(page.name);
    page.shown?.(named[1] || null);
    if (page.name === 'job') {
      byId('job-back').setAttribute('href', cameFrom.hash);
      byId('job-back').textContent = cameFrom.label;
    } else cameFrom = { hash: location.hash || '#today', label: page.nav?.label || page.title || 'Today' };
    return;
  }
  showScreen(location.hash.length > 1 ? 'nowhere' : 'today');
}
