// What a new event in the trace sets in motion: which lists are read again, and who is told.
import { refreshSoon } from './board.js';
import { maybeNotify } from './notifications.js';
import { allPages } from './router.js';
import { parts, shell, storeEvents } from './state.js';
import { loadPlanFilm } from '../work/plan_reports.js';
import { loadTriage } from '../work/triage.js';
import { renderToday } from '../pages/today.js';

// What can change which tasks wait and which can start.
const MOVES_TASKS = /^(task_sources|trash|job)\.|^run\.(failed|reported|declined)$/;

export function eventArrived(event) {
  storeEvents([event]);
  if (event.kind === 'triage.mode_set') loadTriage();
  if (event.kind.startsWith('discussions.')) parts.discussions.eventArrived(event);
  if (event.kind.startsWith('film.') && event.detail?.subject_kind === 'research_plan') loadPlanFilm(event.detail.subject_id);
  for (const page of allPages()) page.eventArrived?.(event);
  // The pane's latest line appears at once; the job's new state follows with the refresh.
  renderToday();
  refreshSoon({ tasks: MOVES_TASKS.test(event.kind) });
  parts.lantern.eventArrived(event);
  if (!shell) maybeNotify(event);
}
