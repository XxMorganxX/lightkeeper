// Talking something through first (SPEC, Discussions): what can be discussed, and what starts the work after.
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state, taskByRef } from '../core/state.js';
import { release } from './job_acts.js';
import { openNewJob } from './new_job.js';
import { approvePlan } from './plan_acts.js';
import { planOf } from './plan_reports.js';
import { approveTask, jobBusy, taskBusy } from './task_acts.js';
import { api } from '../lib/api.js';
import { displayTitle, keyOf, quantity, YOU_READ_IT } from '../lib/dashboard.js';
import { discussControl } from '../lib/discuss_button.js';
import { createDiscussions } from '../lib/discussion_page.js';
import { proposalRef } from '../lib/discussion_words.js';
import { byId } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { isResearch } from '../lib/research_view.js';
import { canStart } from '../lib/task_links.js';

// The source description and work order remain available verbatim in their disclosures.
export function discussable(item) {
  if (item.status === 'reported') return Boolean(planOf(item)?.blockCount);
  return item.id ? item.status === 'held' && !isResearch(item) && (item.kind || 'code') === 'code' : item.state === 'open';
}

/** The task, plan or held job as a discussion knows it. */
export function discussed(item) {
  return item.id ? item : { taskRef: item.ref };
}

export function detailsPicked(item) {
  return discussable(item) ? parts.discussions.stateOf(discussed(item)).picked : 0;
}

/** Talk it through first: stands beside whatever approves, runs or dismisses this. */
export function discussButton(item, { compact = false } = {}) {
  if (!discussable(item)) return null;
  return discussControl({ title: displayTitle(item), key: 'discuss:' + keyOf(item), compact, small: compact, ongoing: parts.discussions.stateOf(discussed(item)).open,
    onClick: () => parts.discussions.openAbout(item.id ? { job: item.id } : { task: item.ref }) });
}

/** A plan's press is confirmed by a second one, so its row is put on screen with the first one made. */
function startPlan(job) {
  state.view = 'needs';
  state.listFilter = '';
  byId('find-task').value = '';
  state.selected = keyOf(job);
  location.hash = '#today';
  approvePlan(job.id);
}

/** What starts the work a discussion is about, as its own row on Today would. */
function startOfDiscussion(talk) {
  const review = YOU_READ_IT;
  if (talk.kind === 'project') return { label: 'Write the job', note: 'You give it a title and a work order.', run: () => openNewJob(talk) };
  if (String(talk.about_ref).startsWith(proposalRef(''))) return parts.scouts.startOf(talk.about_ref.slice(proposalRef('').length));
  if (talk.kind === 'plan') {
    const plan = state.jobs.find((one) => one.id === talk.about_ref && one.status === 'reported');
    const view = plan && planOf(plan);
    return !view?.blockCount || view.declined || jobBusy(state.planning, plan.id) ? null
      : { label: 'Approve ' + quantity(view.blockCount, 'run'), note: 'You confirm it on Today. Every run gets the same details.', run: () => startPlan(plan) };
  }
  const job = state.jobs.find((one) => one.status === 'held' && [one.id, one.task_ref].includes(talk.about_ref));
  if (job) return job.preflight?.held ? null : { label: 'Release run', note: review, run: () => release(job.id) };
  const task = taskByRef(talk.about_ref);
  return task && canStart(task, state.jobs) && !taskBusy(task.ref) ? { label: 'Approve and run', note: review, run: () => approveTask(task.ref) } : null;
}

/** Every press that starts work goes through `parts.starts`, which adds what is picked for it, so no button can leave it out. */
export function setUpTalks() {
  parts.discussions = createDiscussions({ api, onError: reportFailure, startOf: startOfDiscussion,
    onChange: () => { if (state.config?.page) renderAll(); },
    projects: () => ({ repos: [...new Set(state.workers.flatMap((worker) => (Array.isArray(worker.repos) ? worker.repos : [])))].sort() }) });
  parts.starts = parts.discussions.startsWithPicked(api, () => state.jobs);
  byId('discuss-open').prepend(icon('talk', 15));
  byId('discuss-open').addEventListener('click', parts.discussions.choose);
  byId('talk-close').addEventListener('click', () => byId('talk-dialog').close());
}
