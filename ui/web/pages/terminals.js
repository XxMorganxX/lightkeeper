// Terminals: a map of every session at work, and one tab for each run. What is on them is in lib/terminals.js and
// lib/session_map.js.
import { endSession } from '../core/connection.js';
import { openJob } from '../core/router.js';
import { parts, state } from '../core/state.js';
import { byId } from '../lib/dom.js';
import { createTerminals } from '../lib/terminals.js';

function setUp() {
  parts.terminals = createTerminals({ strip: byId('term-tabs'), pane: byId('term-pane'), pageConfig: state.config, onSessionEnded: endSession });
}

// The run an address named before the jobs were read: a link opened in a new window, or a reload.
let waitingFor = null;

function shown(run) {
  waitingFor = null;
  if (!run) parts.terminals.showMap();
  else if (!state.boardLoaded) waitingFor = run;
  // Its tab may have closed since the link was drawn; the job's page has the transcript.
  else if (!parts.terminals.show(run)) openJob(run);
}

function draw() {
  if (!parts.terminals) return;
  parts.terminals.sync(state.jobs, state.workers, state.eventsByJob);
  if (waitingFor && state.screen !== 'terminals') waitingFor = null;
  if (waitingFor && state.boardLoaded) shown(waitingFor);
  byId('nav-terminals-count').textContent = parts.terminals.count() ? String(parts.terminals.count()) : '';
}

export default { name: 'terminals', address: /^#terminals(?:=(jb_[0-9a-f]{12}))?$/, nav: { label: 'Terminals', count: true, group: 'background' }, setUp, shown, draw };
