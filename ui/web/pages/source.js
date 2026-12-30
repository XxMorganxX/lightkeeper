// A task source's page (SPEC, Sources and connectors). What is on it is in lib/source_page.js.
import { loadSources } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { discussButton } from '../work/talks.js';
import { approveTask, declineButton, finishButton, taskBusy } from '../work/task_acts.js';
import { api } from '../lib/api.js';
import { byId, el } from '../lib/dom.js';
import { nowSeconds } from '../lib/format.js';
import { morphChildren } from '../lib/reconcile.js';
import { sourcePage } from '../lib/source_page.js';

let changing = false;

async function change(id, changes) {
  if (changing) return;
  changing = true;
  renderSource();
  try {
    await api.changeSource(id, changes);
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  await loadSources();
  changing = false;
  renderSource();
}

export function renderSource() {
  if (state.screen !== 'source') return;
  const id = state.sourcePage;
  const source = state.sources.find((one) => one.id === id);
  const nodes = source
    ? sourcePage({ source, tasks: state.tasks.filter((task) => task.source === id), jobs: state.jobs, busy: taskBusy, changing,
      onApprove: approveTask, onChange: (changes) => change(id, changes), declineButton, finishButton, discussButton: (item) => discussButton(item, { compact: true }), checkbox: parts.batch.checkbox, now: nowSeconds() })
    : [el('header', { class: 'page-head' }, el('h1', { text: state.sourcesLoaded ? 'No such source' : 'Loading…' }),
      state.sourcesLoaded ? el('p', { class: 'lede', text: state.sourcesError || 'No source by that name is connected.' }) : null)];
  // Keyed by page, so one source's nodes (and their handlers) are never reused for another.
  // The heading is apart, so that the bar for choosing several tasks stands between it and the tasks.
  const [heading, ...rest] = nodes;
  morphChildren(byId('source-head'), [el('div', { dataset: { key: `source:${id}` } }, heading)]);
  morphChildren(byId('source-list'), [el('div', { class: 'source', dataset: { key: `source:${id}` } }, rest)]);
  parts.batch.update();
}

export default {
  name: 'source',
  address: /^#source=([a-z][a-z0-9-]{1,40})$/,
  arrive: (id) => { state.sourcePage = id; },
  draw: renderSource,
};
