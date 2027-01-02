// Drawing again from what the page holds: the sidebar, every page that has something to draw, and what
// stands over them.
import { allPages } from './router.js';
import { renderSidebar } from './sidebar.js';
import { parts, state } from './state.js';
import { drawFirstRun, drawNewPage } from '../work/first_run.js';
import { renderFlow } from '../work/plan_map.js';
import { nowSeconds, shortDuration } from '../lib/format.js';

/** Clocks marked data-since tick every second without redrawing anything else. */
export function tickClocks() {
  const now = nowSeconds();
  for (const node of document.querySelectorAll('[data-since]')) {
    const text = shortDuration(now - Number(node.dataset.since));
    if (node.textContent !== text) node.textContent = text;
  }
}

/** `force` draws Today even when nothing it shows has changed. */
export function renderAll(force = false) {
  if (!state.config || !state.config.page) return;
  renderSidebar();
  // Each page knows whether it is open: some keep a count or a note on another page.
  for (const page of allPages()) page.draw?.(force);
  drawFirstRun();
  drawNewPage();
  renderFlow();
  parts.bell?.draw();
  parts.scenery?.redrawn();
}
