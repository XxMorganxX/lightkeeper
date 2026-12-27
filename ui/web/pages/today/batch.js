// What one press would do to each selected row on Today, as it stands now.
import { loadBoard, loadSources } from '../../core/board.js';
import { reportFailure } from '../../core/connection.js';
import { renderAll } from '../../core/draw.js';
import { parts, state, taskByRef } from '../../core/state.js';
import { planOf } from '../../work/plan_reports.js';
import { detailsPicked, discussed } from '../../work/talks.js';
import { renderSource } from '../source.js';
import { onBoard, renderToday } from '../today.js';
import { keyOf } from '../../lib/dashboard.js';
import { detailCount } from '../../lib/discussion_words.js';
import { inHand } from '../../lib/task_links.js';
import { createTodayBatch } from '../../lib/today_batch.js';
import { decision } from '../../lib/today_selection.js';

/** A batch's row says which picked details go along, and counts as changed when they do. */
function withPicked(row, item) {
  const picked = ['task', 'release', 'plan'].includes(row.action) ? detailsPicked(item) : 0;
  return picked ? { ...row, label: row.label + ' · with ' + detailCount(picked), version: row.version + JSON.stringify(parts.discussions.pickedNumbers(discussed(item))) } : row;
}

function currentDecision(key) {
  if (state.sessionEnded) return null;
  if (key.startsWith('approval:')) return null;
  if (key.startsWith('task:')) {
    const ref = key.slice(5);
    const task = taskByRef(ref);
    if (!task || task.state !== 'open' || inHand(task, state.jobs)) return null;
    const row = withPicked(decision(task), task);
    return state.sending.has(ref) ? { ...row, revision: null, skip: 'An action is already underway.' } : row;
  }
  const job = state.jobs.find(j => keyOf(j) === key);
  if (!job) return null;
  const report = state.reports.get(job.id);
  const row = withPicked(decision(job, { plan: planOf(job), sha256: report?.sha256, title: report?.brief?.title }), job);
  if ([state.releasing, state.planning, state.dismissing, state.merging].some(set => set.has(job.id))) {
    return { ...row, skip: 'An action is already underway.' };
  }
  return row;
}

export function setUpBatch() {
  parts.batch = createTodayBatch({
    api: parts.starts, current: currentDecision, reportFailure,
    redraw() {
      state.planArmed = state.armed = null;
      if (state.screen === 'source') renderSource();
      else renderToday(true);
    },
    // The queue changes what can be pressed while the user is elsewhere on the page, so an armed
    // press is left alone.
    repaint() {
      renderAll();
      if (onBoard()) renderToday(true);
    },
    async refresh() {
      const [loaded] = await Promise.all([loadBoard(), loadSources()]);
      return loaded && !state.sessionEnded;
    },
  });
  parts.batch.setup();
}
