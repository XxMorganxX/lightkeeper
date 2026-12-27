// Approving and dismissing a plan.
import { loadBoard, loadSources } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { closeFlow, flowFailure } from './plan_map.js';
import { detailsPicked, discussButton } from './talks.js';
import { jobBusy } from './task_acts.js';
import { api } from '../lib/api.js';
import { planEffect, quantity } from '../lib/dashboard.js';
import { pickedWords } from '../lib/discussion_words.js';
import { el } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { planPress } from '../lib/plan_press.js';
import { approvedWords } from '../lib/plan_view.js';

const PLAN_ARMED_SECONDS = 8;

/**
 * Approve plan takes two presses, like Merge: the first arms it for a few seconds, the second
 * approves the tasks it cites and queues one job per block, in one act of the service.
 * The press is armed for the report that was on screen.
 */
export async function approvePlan(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  const known = state.reports.get(jobId);
  const press = planPress({ job, known, armed: state.planArmed, busy: jobBusy(state.planning, jobId) });
  if (press.action === 'ignore') return;
  if (press.action === 'arm') {
    const mine = press.armed;
    state.planArmed = mine;
    window.setTimeout(() => {
      if (state.planArmed === mine) {
        state.planArmed = null;
        renderAll();
      }
    }, PLAN_ARMED_SECONDS * 1000);
    renderAll();
    return;
  }
  state.planArmed = null;
  state.planning.add(jobId);
  renderAll();
  try {
    const answer = await parts.starts.approvePlan(jobId, known.sha256);
    if (state.flow?.id === jobId) closeFlow();
    toast(approvedWords(answer.jobs.length));
  } catch (err) {
    reportFailure(err);
    flowFailure(jobId, err.plain || String(err));
  }
  await Promise.all([loadBoard(), loadSources()]);
  state.planning.delete(jobId);
  renderAll();
}

/** Dismiss is the service's reject: nothing runs. */
async function dismissPlan(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  if (!job || job.status !== 'reported' || jobBusy(state.dismissing, jobId)) return;
  state.dismissing.add(jobId);
  renderAll();
  try {
    await api.act(jobId, 'reject', {});
    if (state.flow?.id === jobId) closeFlow();
    toast(`Dismissed: ${job.title}. Nothing runs.`);
  } catch (err) {
    reportFailure(err);
    flowFailure(jobId, err.plain || String(err));
  }
  await loadBoard();
  state.dismissing.delete(jobId);
  renderAll();
}

/** Approve plan and Dismiss, with what one press does said under them. */
// The pane and the expanded map use the same action and report-bound confirmation.
export function planButtons(job, view) {
  const armed = state.planArmed?.id === job.id && state.planArmed.sha256 === state.reports.get(job.id)?.sha256;
  const busy = jobBusy(state.planning, job.id) || state.dismissing.has(job.id);
  const caption = armed ? 'Confirm plan' : view ? 'Approve ' + quantity(view.blockCount, 'run') : 'Approve plan';
  const approve = el('button', {
    type: 'button',
    class: 'button primary',
    dataset: { armed: armed ? 'true' : undefined },
    text: caption,
    'aria-label': caption + ' · ' + job.title,
    disabled: busy || !view || view.declined || !view.blockCount,
    on: { click: () => approvePlan(job.id) },
  });
  const dismiss = el('button', { type: 'button', class: 'button', text: 'Dismiss', 'aria-label': `Dismiss the plan of ${job.title}`, disabled: busy, on: { click: () => dismissPlan(job.id) } });
  approve.prepend(icon('check'));
  const effect = (detailsPicked(job) ? pickedWords(detailsPicked(job), view?.blockCount > 1 ? ', in every run' : '') + ' ' : '') + (view?.challenge ? 'Independent challenge · ' + view.challenge.evidence + ' ' : '') +
    (view?.blockCount > 1 && state.flow?.id === job.id && state.reports.get(job.id)?.brief
    ? (view.blockCount === 2 ? 'One approval covers both runs. ' : 'One approval covers all ' + view.blockCount + ' runs. ') : '') +
    (view ? planEffect(view, armed) : 'Waiting for the report.');
  return el('div', { class: 'pane-foot' },
    el('span', { class: armed ? 'armed-note' : 'label', role: armed ? 'status' : null,
      text: armed ? 'Confirm within ' + PLAN_ARMED_SECONDS + ' s. ' + effect : effect }),
    el('div', { class: 'action-buttons' }, dismiss, discussButton(job), approve));
}
