// The expanded diagram of a plan. It shares the board and the immutable report: no extra requests or
// new approval path. Switching surfaces or drilling down cancels a pending confirmation.
import { state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { planButtons } from './plan_acts.js';
import { loadVisual, planFilm, planOf } from './plan_reports.js';
import { renderToday } from '../pages/today.js';
import { expandedPlan, restoreTrace } from '../lib/consolidation.js';
import { byId } from '../lib/dom.js';
import { pauseUnseenFilms } from '../lib/one_film.js';
import { morphChildren } from '../lib/reconcile.js';
import { dismissTransit, refreshTransit } from '../lib/transit.js';
import { visibleText } from '../lib/visible_text.js';

// The expanded diagram shares the board and immutable report. No extra requests or
// new approval path. Switching surfaces or drilling down cancels a pending confirmation.
export function flowFailure(jobId, message) {
  if (state.flow?.id !== jobId) return toast(message);
  const error = byId('flow-message');
  error.textContent = visibleText(message);
  error.hidden = false;
}

export function closeFlow() {
  if (!state.flow) return;
  state.flow = null;
  state.planArmed = null;
  byId('flow-dialog').close();
  byId('flow-content').replaceChildren();
  if (!state.sessionEnded) renderToday(true);
}

export function openFlow(id, key = 'overview', version = state.flow?.version || 'impact') {
  const dialog = byId('flow-dialog');
  state.planArmed = null;
  state.flow = { id, key, version };
  loadVisual(id, state.reports.get(id));
  byId('flow-message').hidden = true;
  renderToday(true);
  renderFlow();
  if (state.flow && !dialog.open) {
    dialog.showModal();
    pauseUnseenFilms();
    byId('flow-title').focus({ preventScroll: true });
    if (window.matchMedia('(max-width: 820px)').matches) {
      dialog.querySelector('.flow-detail').scrollIntoView({ block: 'start' });
    }
  }
  // A task may be inside a group. Keep that route in view on short windows.
  const left = dialog.querySelector('.flow-left');
  if (left && left.scrollHeight > left.clientHeight) {
    const active = left.querySelector('[aria-pressed="true"]') || left.querySelector('.flow-node[data-related]');
    active?.scrollIntoView({ block: 'nearest' });
  }
}

export function renderFlow() {
  if (!state.flow) return;
  const { id, key } = state.flow;
  const job = state.jobs.find(j => j.id === id);
  const view = job && planOf(job);
  if (!view?.blockCount || !['reported', 'planned'].includes(job.status)) return closeFlow();
  const select = next => {
    const from = document.activeElement;
    openFlow(id, next);
    const panel = byId('flow-content').querySelector('.flow-detail');
    if (!panel) return;
    if (!from?.isConnected || window.matchMedia('(max-width: 820px)').matches) panel.focus();
    if (window.matchMedia('(max-width: 820px)').matches) {
      if (panel.classList.contains('decision')) byId('flow-dialog').scrollTop = 0;
      else panel.scrollIntoView({ block: 'start' });
    }
  };
  morphChildren(byId('flow-content'), expandedPlan({
    job, jobs: state.jobs, view, key, select, close: closeFlow, tasks: state.tasks,
    scenes: state.reports.get(id)?.scenes, brief: state.reports.get(id)?.brief,
    version: state.flow.version,
    switchVersion: version => {
      if (version === state.flow?.version) return;
      openFlow(id, state.flow.key, version);
      byId('flow-content').querySelector('.flow-detail').scrollTop = 0;
    },
    film: planFilm(id),
    actions: job.status === 'reported' ? planButtons(job, view) : null,
  }));
  refreshTransit(byId('flow-content'));
  restoreTrace(byId('flow-content'));
  pauseUnseenFilms();
}

/** Escape closes an open detail first, and then the diagram. */
export function setUpPlanMap() {
  byId('flow-dialog').addEventListener('cancel', event => {
    event.preventDefault();
    if (!dismissTransit(event.currentTarget)) closeFlow();
  });
}
