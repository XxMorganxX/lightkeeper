// Reading what the page shows: the jobs, the machines and the sources with their tasks.
import { reportFailure } from './connection.js';
import { renderAll } from './draw.js';
import { parts, state } from './state.js';
import { loadReports, loadVisual } from '../work/plan_reports.js';
import { api } from '../lib/api.js';
import { boardJob } from '../lib/board_job.js';
import { serializeRefresh } from '../lib/refresh.js';
import { pointsFrom } from '../lib/shore/stamina.js';

let refreshTimer = null;
let tasksToo = false;

export async function loadSources() {
  try {
    const [sources, tasks] = await Promise.all([api.sources(), api.tasks()]);
    Object.assign(state, { sources, tasks, sourcesError: '' });
  } catch (err) {
    // What was read before stays on the page: a press on it is checked by the service again.
    reportFailure(err);
    state.sourcesError = err.plain || String(err);
  }
  state.sourcesLoaded = true;
  renderAll();
  if (parts.lantern) parts.lantern.refresh();
}

async function readBoard() {
  try {
    const [listed, machines] = await Promise.all([api.jobs(), api.machines()]);
    const jobs = listed.map(boardJob);
    state.boardLoaded = true;
    state.jobs = jobs;
    parts.shore?.earned(pointsFrom(jobs));
    state.workers = machines.workers;
    state.preferred = machines.preferred;
    loadReports();
    for (const job of state.jobs) {
      if (job.status === 'reported' || job.id === state.flow?.id) loadVisual(job.id, state.reports.get(job.id));
    }
    renderAll();
    parts.scenery?.news(jobs);
    if (parts.lantern.jobId) {
      const shown = jobs.find((j) => j.id === parts.lantern.jobId);
      if (shown) parts.lantern.jobUpdated(shown);
    }
    return true;
  } catch (err) {
    reportFailure(err);
    return false;
  }
}

/** Reads the jobs and machines, one read at a time. */
export const loadBoard = serializeRefresh(readBoard);

export async function loadWorkers() {
  try {
    const machines = await api.machines();
    state.workers = machines.workers;
    state.preferred = machines.preferred;
    renderAll();
  } catch (err) {
    reportFailure(err);
  }
}

/** Reads the board again once the events stop coming for a moment. `tasks`: the sources' tasks too. */
export function refreshSoon({ tasks = false } = {}) {
  tasksToo ||= tasks;
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    loadBoard();
    parts.bell.load();
    if (tasksToo) loadSources();
    tasksToo = false;
  }, state.config.page.event_refresh_debounce_ms);
}
