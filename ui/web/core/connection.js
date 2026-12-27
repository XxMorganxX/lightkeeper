// The connection to the UI server and, through it, to the service: the event stream, what the sidebar says
// about it, and the end of a session. A stream that breaks is tried again with a growing wait.
import { loadBoard, loadSources } from './board.js';
import { renderAll } from './draw.js';
import { eventArrived } from './events.js';
import { state, storeEvents } from './state.js';
import { closeFlow } from '../work/plan_map.js';
import { allEvents, api, ApiError } from '../lib/api.js';
import { byId } from '../lib/dom.js';
import { fill } from '../lib/format.js';
import { visibleText } from '../lib/visible_text.js';

let countdownTimer = null;

function setConnection(connection) {
  const changed = state.connection !== connection;
  state.connection = connection;
  byId('masthead').dataset.connection = connection;
  renderConnection();
  if (changed) renderAll();
}

function renderConnection() {
  const messages = state.config.messages;
  const node = byId('connection');
  // Waiting out the countdown is never the only way: a person can ask again at once.
  byId('retry-now').hidden = state.connection !== 'unreachable' || state.sessionEnded;
  if (state.connection === 'live') node.textContent = messages.live;
  else if (state.connection === 'unreachable') {
    const seconds = Math.max(0, Math.ceil((state.retryAt - Date.now()) / 1000));
    node.textContent = fill(messages.unreachable, { seconds });
  } else node.textContent = messages.connecting;
}

/** The key the UI acts as, or the reason it cannot be read. Shown under the connection. */
export async function showWhoami() {
  try {
    const acting = await api.whoami();
    byId('whoami').textContent = visibleText(`Acting as ${acting.name}`);
  } catch (err) {
    reportFailure(err);
    if (err instanceof ApiError && !err.sessionEnded) byId('whoami').textContent = visibleText(err.plain);
  }
}

export function endSession() {
  if (state.sessionEnded) return;
  state.sessionEnded = true;
  byId('selection-dialog').close();
  document.getElementById('task-dialog')?.close();
  closeFlow();
  if (state.stream) state.stream.close();
  byId('harbour').hidden = true;
  byId('session-ended').hidden = false;
  byId('session-ended-text').textContent = (state.config && state.config.messages.session_ended) || 'Reopen the UI from its one-time link.';
  setConnection('unreachable');
  byId('connection').textContent = 'Session ended';
}

export function reportFailure(err) {
  if (err instanceof ApiError && err.sessionEnded) endSession();
  else if (err instanceof ApiError && err.serviceUnreachable) scheduleStreamRetry();
}

function closeStream() {
  if (state.stream) {
    state.stream.close();
    state.stream = null;
  }
}

/** Tries the service now instead of when the countdown ends. */
export function retryNow() {
  if (state.sessionEnded || state.connecting) return;
  clearTimeout(state.retryTimer);
  state.retryTimer = null;
  clearInterval(countdownTimer);
  setConnection('connecting');
  loadSources();
  connectStream();
}

function scheduleStreamRetry() {
  if (state.sessionEnded) return;
  closeStream();
  // A connect already in flight or already scheduled will open the stream; a second one would
  // leave an EventSource nobody closes.
  if (state.connecting || state.retryTimer) return;
  const page = state.config.page;
  state.retryDelay = state.retryDelay ? Math.min(state.retryDelay * 2, page.stream_retry_max_ms) : page.stream_retry_initial_ms;
  state.retryAt = Date.now() + state.retryDelay;
  setConnection('unreachable');
  clearInterval(countdownTimer);
  countdownTimer = setInterval(renderConnection, 1000);
  state.retryTimer = setTimeout(() => {
    state.retryTimer = null;
    connectStream();
  }, state.retryDelay);
}

export async function connectStream() {
  if (state.sessionEnded || state.connecting) return;
  state.connecting = true;
  clearInterval(countdownTimer);
  let ticket;
  // Check first, so a lost session shows as such instead of as an unreachable service.
  try {
    await api.whoami();
    // Live updates start after the newest event that exists now: old events are history, not
    // news. They are kept all the same: the pane and the Log are worked out from them.
    if (state.lastSeq === null) {
      const history = await allEvents({ after: 0, limit: state.config.page.events_page_limit });
      storeEvents(history.events);
      state.lastSeq = history.lastSeq;
      renderAll(true);
    }
    ticket = await api.streamTicket();
  } catch (err) {
    state.connecting = false;
    if (err instanceof ApiError && err.sessionEnded) endSession();
    else scheduleStreamRetry();
    return;
  }
  state.connecting = false;
  if (state.sessionEnded) return;
  closeStream();
  const stream = new EventSource(`/api/v1/events/stream?after=${state.lastSeq}&ticket=${encodeURIComponent(ticket)}`);
  state.stream = stream;
  stream.addEventListener('open', () => {
    state.retryDelay = 0;
    setConnection('live');
    loadBoard();
    // The line under the lamp may still hold the reason it was unreachable.
    showWhoami();
  });
  stream.addEventListener('message', (message) => {
    let event;
    try {
      event = JSON.parse(message.data);
    } catch {
      return;
    }
    const seq = Number(event.seq != null ? event.seq : message.lastEventId);
    if (!Number.isFinite(seq) || seq <= state.lastSeq) return;
    state.lastSeq = seq;
    eventArrived(event);
  });
  // Any error closes this stream and starts over with a fresh ticket: the browser's own
  // reconnect would reuse the spent ticket, and a stream that is no longer current must not linger.
  stream.addEventListener('error', () => {
    if (state.stream === stream) scheduleStreamRetry();
    else stream.close();
  });
}
