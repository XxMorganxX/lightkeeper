// Flow: where every agent stands in the graph of its run, and what waits in line. What is on the page is in
// lib/flow_page.js.
import { endSession } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { api, ApiError } from '../lib/api.js';
import { byId } from '../lib/dom.js';
import { createFlowPage } from '../lib/flow_page.js';
import { createSessionFeed } from '../lib/session_feed.js';
import { limitsFrom } from '../lib/session_state.js';

const open = () => state.screen === 'flow';
let feed = null;
let page = null;

function onError(err) {
  const over = err instanceof ApiError && err.sessionEnded;
  if (over) endSession();
  return { over, words: err instanceof ApiError ? err.plain : '' };
}

function setUp() {
  feed = createSessionFeed({ read: api.sessions, onError, onRead: () => draw(), pollMs: state.config.page.map_poll_ms });
  page = createFlowPage({ root: byId('flow-body'), about: byId('flow-about'), feed, limits: limitsFrom(state.config.page),
    read: () => ({ jobs: state.jobs, workers: state.workers, eventsByJob: state.eventsByJob, ready: state.boardLoaded, learnings: parts.learnings?.waiting() ?? 0 }) });
}

function draw() {
  feed?.setVisible(open());
  if (open()) page?.draw();
}

export default { name: 'flow', address: /^#flow$/, title: 'Flow', under: 'activity', setUp, draw };
