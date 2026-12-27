// Terminals: one tab for each run. What is in a tab is in lib/terminals.js.
import { endSession } from '../core/connection.js';
import { openJob } from '../core/router.js';
import { parts, state } from '../core/state.js';
import { byId } from '../lib/dom.js';
import { createTerminals } from '../lib/terminals.js';

function setUp() {
  parts.terminals = createTerminals({ strip: byId('term-tabs'), pane: byId('term-pane'), pageConfig: state.config, onSessionEnded: endSession });
}

function shown(run) {
  // Its tab may have closed since the link was drawn; the job's page has the transcript.
  if (run && state.boardLoaded && !parts.terminals.show(run)) openJob(run);
}

function draw() {
  if (!parts.terminals) return;
  parts.terminals.sync(state.jobs, state.workers, state.eventsByJob);
  byId('nav-terminals-count').textContent = parts.terminals.count() ? String(parts.terminals.count()) : '';
}

export default { name: 'terminals', address: /^#terminals(?:=(jb_[0-9a-f]{12}))?$/, nav: { label: 'Terminals', count: true, group: 'background' }, setUp, shown, draw };
