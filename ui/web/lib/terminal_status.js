import { el } from './dom.js';
import { icon } from './icons.js';
import { shortDuration } from './format.js';

const QUIET_SECONDS = 60;

// The job lease tells us whether the run is alive. Silence alone cannot tell
// us that a tool stopped, especially while waiting for a long command.
export function activity(words, screen, now, worker) {
  if (words.state !== 'live') return words;
  if (screen.error) return { state: 'bad', word: 'Feed unavailable' };
  if (screen.source === 'transcript') return { state: 'done', word: 'Finishing' };
  if (worker?.online === false) return { state: 'bad', word: 'Worker offline' };
  if (!screen.next || screen.next < screen.size) return { state: 'wait', word: screen.next ? 'Loading' : 'Waiting' };
  const last = screen.feed.lastActivity;
  if (last === null) return words;
  if (now - last >= QUIET_SECONDS) return { state: 'wait', word: 'Quiet · ' + shortDuration(now - last) };
  return { state: 'live', word: 'Working' };
}

const compact = new Intl.NumberFormat('en', { notation: 'compact', maximumFractionDigits: 1 });
function contextMeter(feed) {
  const { used, limit, estimated } = feed.context;
  const percent = used !== null && limit ? Math.round(100 * used / limit) : null;
  const label = limit ? (estimated ? '≈' : '') + compact.format(limit) : '?';
  const usage = used !== null ? compact.format(used) + ' / ' + label : limit ? label + ' limit' : 'Unknown';
  const title = [feed.model, used !== null ? used.toLocaleString() + ' input tokens including cache' : 'Usage not reported',
    limit ? (estimated ? 'Estimated model limit' : 'Reported limit') + ' ' + limit.toLocaleString() : 'Limit unknown'].filter(Boolean).join(' · ');
  return el('div', { class: 'term-metric term-context', title },
    'Context', percent !== null ? el('progress', { value: used, max: limit, 'aria-label': 'Context used', dataset: { high: percent >= 85 } }) : null,
    el('strong', { text: usage }), percent !== null ? el('span', { text: percent + '%' }) : null);
}

function metric(name, label, title, items) {
  const content = [icon(name, 16), label];
  if (!items.length) return el('div', { class: 'term-metric', title }, content);
  return el('details', { class: 'term-more', name: 'session-info' },
    el('summary', { class: 'term-metric', title }, content),
    el('ul', {}, items.map(item => el('li', { text: item }))));
}

export function sessionMetrics(screen, worker, state, beside, ended) {
  const { feed } = screen;
  const machine = screen.machine || 'Unassigned';
  const online = worker ? (worker.online ? 'online' : 'offline') : 'unknown';
  const source = screen.error ? 'Feed unavailable' : screen.source === 'transcript' ? 'Stored' :
    ended ? 'Ended' : screen.source !== 'live' ? 'Waiting' :
    worker?.online === false || state.state === 'bad' ? 'Last output' : 'Live feed';
  const servers = [...feed.servers];
  const agents = [...feed.agents.values()];
  const spawned = agents.filter(a => a.state === 'Returned' || a.state === 'Launched').length;
  const pending = agents.filter(a => a.state === 'Requested').length;
  const count = screen.next && screen.next >= screen.size ? String(spawned) : '—';
  return [
    el('div', { class: 'term-metric term-activity', title: state.title, dataset: { state: state.state } },
      icon('work', 17), el('strong', { text: state.word }), beside),
    metric('connection', [el('strong', { text: machine + ' ' + online }), '· ' + source + (servers.length ? ' · ' + servers.length + ' MCP' : '')],
      'Worker connection and transcript feed', servers.map(s => 'MCP used · ' + s)),
    contextMeter(feed),
    metric('people', ['Subagents', el('strong', { text: count }), pending ? pending + (ended ? ' unconfirmed' : ' pending') : ''],
      'Confirmed launches and returned calls', agents.map(a => a.state + ' · ' + a.name)),
  ];
}
