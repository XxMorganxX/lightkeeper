// The sidebar: what waits, the sources and the machines.
import { parts, state, waiting } from './state.js';
import { todayModel } from '../work/today_model.js';
import { byId, el } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { quantity } from '../lib/dashboard.js';
import { machineState } from '../lib/job_words.js';
import { morphChildren } from '../lib/reconcile.js';
import { scoutsRow } from '../lib/scouts_light.js';
import { fitSide } from '../lib/side_room.js';
import { liveSources, sourceState, startable } from '../lib/source_words.js';

function sourceLink(source, startableCount) {
  const { dot, words } = sourceState(source);
  const href = `#source=${source.id}`;
  return el('li', { dataset: { key: href, keep: dot === 'on' ? '' : 'trouble' } },
    el('a', { href, 'aria-current': state.screen === 'source' && state.sourcePage === source.id ? 'page' : null, title: dot === 'on' ? startable(startableCount) : source.detail },
      el('span', { class: 'dot', dataset: { state: dot } }),
      el('span', { class: 'words' }, el('span', { text: source.name }), dot === 'on' ? null : el('span', { class: 'offline', text: words }))));
}

export function renderSidebar() {
  const tasks = waiting();
  // Today's number is its run requests alone; results to read or merge have their own.
  const { totals, mergeDecisions } = todayModel();
  byId('nav-today-count').title = quantity(totals.needs, 'run request');
  byId('nav-today-count').textContent = totals.needs ? String(totals.needs) : '';
  byId('nav-merges-count').title = quantity(mergeDecisions, 'result') + ' waiting for you';
  byId('nav-merges-count').textContent = mergeDecisions ? String(mergeDecisions) : '';

  parts.scenery?.waiting(totals.needs);
  // What newly asks for the owner besides a run, each list only once it has been read.
  if (state.sourcesLoaded && !state.sourcesError) parts.scenery?.asks('task', state.tasks.filter((task) => task.state === 'open').map((task) => task.id));
  if (parts.scouts?.wasRead()) parts.scenery?.asks('proposal', parts.scouts.proposals().map((one) => one.ref?.url || one.ref || one.n || one.title));
  if (parts.taskLake?.wasRead()) parts.scenery?.asks('idea', parts.taskLake.queueItems().map((item) => item.id ?? item.title));

  const items = liveSources(state.sources).map((source) => sourceLink(source, tasks.filter((task) => task.source === source.id && task.can_start).length));
  if (parts.scouts) {
    const scouts = parts.scouts.light();
    items.push(scoutsRow({ ...scouts, current: state.screen === 'scouts' }));
    parts.scoutsPanel.draw(scouts.status);
  }
  morphChildren(byId('side-sources'), items.length ? items : [el('li', { class: 'item', dataset: { keep: 'pin' } }, el('span', { class: 'state', text: 'None set up' }))]);

  morphChildren(byId('side-machines'), state.workers.length
    ? state.workers.map((worker) => {
      const doing = machineState(worker, state.jobs);
      const repos = Array.isArray(worker.repos) ? worker.repos : [];
      return el('li', { dataset: { key: `machine:${worker.machine}`, keep: ['on', 'lamp'].includes(doing.dot) ? '' : 'trouble' }, title: repos.length ? `Holds ${repos.join(', ')}` : 'Holds no repos' },
        el('a', { href: `#machine=${worker.machine}`, 'aria-current': state.screen === 'machines' && state.machinePage === worker.machine ? 'page' : null },
          icon('machine'),
          el('span', { class: 'words', text: worker.machine }),
          el('span', { class: 'state' }, el('span', { class: 'dot', dataset: { state: doing.dot } }), doing.words)));
    })
    : [el('li', { class: 'item', dataset: { keep: 'pin' } }, el('span', { class: 'state', text: 'None has checked in' }))]);

  const allRepos = new Set(state.workers.flatMap((w) => (Array.isArray(w.repos) ? w.repos : [])));
  morphChildren(byId('known-repos'), [...allRepos].sort().map((repo) => el('option', { value: repo })));
  morphChildren(byId('known-machines'), state.workers.map((worker) => el('option', { value: worker.machine })));
  fitSide(byId('side-sources').closest('.sidebar'));
}
