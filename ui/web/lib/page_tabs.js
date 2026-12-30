// The row of tabs that a page shares with the pages under it (`under` in pages/index.js): Activity, Flow and Terminals.
// One element, which the router puts at the top of whichever of them is open.
import { el } from './dom.js';

export function createPageTabs(pages) {
  const rows = new Map();
  let byKeyboard = false;
  for (const parent of pages.filter((page) => pages.some((other) => other.under === page.name))) {
    const members = [parent, ...pages.filter((page) => page.under === parent.name)];
    const links = members.map((page) => el('a', { class: 'tab', href: `#${page.name}`, on: { click: (event) => { byKeyboard = event.detail === 0; } } }, page.nav?.label || page.title,
      page.tabCount ? el('span', { class: 'count', id: `nav-${page.name}-count` }) : null));
    const row = el('nav', { class: 'tabs page-tabs', 'aria-label': `${parent.nav.label} views` }, links);
    for (const page of members) rows.set(page.name, { row, links, at: members.indexOf(page) });
  }
  return {
    /** The row of the page's tabs with that page marked, or null for a page that has none. */
    show(name) {
      const found = rows.get(name);
      if (!found) return null;
      found.links.forEach((link, at) => {
        if (at === found.at) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
      });
      return found.row;
    },
    /** The tab to focus once that page is shown, if a tab was pressed by keyboard: a new address takes the focus away. */
    focusFor(name) {
      const found = byKeyboard ? rows.get(name) : null;
      byKeyboard = false;
      return found ? found.links[found.at] : null;
    },
  };
}
