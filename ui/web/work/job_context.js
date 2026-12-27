// What a job's page shows beside its work order: its plan, the plan it came from, or its task.
import { state, taskOf } from '../core/state.js';
import { openFlow } from './plan_map.js';
import { loadCheck, loadReport, planFilm, planOf, planPlaceholder } from './plan_reports.js';
import { finishButton } from './task_acts.js';
import { changeQueue } from '../pages/today.js';
import { flowModel, planMap } from '../lib/consolidation.js';
import { readingSays, taskSays } from '../lib/context_blocks.js';
import { keyOf } from '../lib/dashboard.js';
import { el } from '../lib/dom.js';
import { fixSays, isFix } from '../lib/fix_view.js';
import { nowSeconds, statusLabel, statusTone } from '../lib/format.js';
import { blockOriginSays, planSays } from '../lib/plan_blocks.js';
import { checkSays, checkView, latestCheck } from '../lib/plan_check.js';
import { blockOrigin, isResearch, unfinishedTasks } from '../lib/research_view.js';
import { tags } from '../lib/tags.js';
import { plural } from '../lib/today_words.js';
import { changedWords, problemWords } from '../lib/waiting_tasks.js';

/** What a research job's page or pane shows in place of a pull request: its plan. */
export function researchContext(job, compact = false) {
  if (job.status !== 'reported' && job.status !== 'planned' && job.status !== 'declined') return [];
  loadReport(job.id);
  const view = planOf(job);
  if (!view) return [planPlaceholder(job)];
  const mapped = view.blockCount && !view.declined;
  const map = compact && mapped ? planMap(flowModel(view, job, state.jobs, state.tasks), key => openFlow(job.id, key)) : null;
  const nodes = planSays(view, { compact, approved: job.status === 'planned', map,
    choose: mapped ? version => openFlow(job.id, 'overview', version) : null });
  const film = planFilm(job.id);
  if (film) nodes.unshift(film);
  const research = state.reports.get(job.id)?.report;
  if (job.graph_version && research?.ticket_findings) {
    nodes.unshift(el('section', { class: 'says' }, el('h3', {}, 'Independent plan challenge'),
      el('p', {}, view.challenge?.evidence), el('p', {}, view.challenge?.independence),
      el('h3', {}, 'Ticket evidence'),
      research.ticket_findings.map(c => el('p', {}, c.ref, ' · ', c.verdict, ' · ', c.evidence)),
      research.shared_checks.map(text => el('p', {}, 'Shared check · ', text))));
  }
  if (!compact && job.status === 'reported') {
    nodes.unshift(el('a', { class: 'button primary', href: '#today', text: 'Review plan in Today',
      on: { click: () => changeQueue('needs', keyOf(job)) } }));
  }
  if (job.status === 'planned') {
    const blocks = state.jobs.filter((one) => one.parent_job === job.id && one.kind !== 'check').sort((a, b) => (Number(a.block) || 0) - (Number(b.block) || 0));
    // The plan's check: the newest one, under the runs it judged.
    const check = latestCheck(state.jobs, job.id);
    loadCheck(check);
    const checked = checkView(check, check ? state.checks.get(check.id) : null, view, state.jobs);
    if (checked) nodes.unshift(checkSays(checked));
    // Before anything is accepted each result is only on its machine, so results on two machines cannot be checked together.
    const skipped = (state.eventsByJob.get(job.id) || []).filter((event) => event.kind === 'plan.check_skipped').at(-1);
    if (skipped && !(check && Number(check.created_at) >= Number(skipped.ts))) {
      nodes.unshift(el('section', { class: 'says' }, el('h3', {}, 'Plan check', tags(['Not done yet'])),
        el('p', { text: `Its results are on ${(skipped.detail?.machines || []).join(' and ') || 'more than one machine'}, and no machine has them all. Accept them as pull requests and they can be checked together.` })));
    }
    const assessment = state.jobs.find(j => j.id === job.id)?.assessment;
    if (assessment) {
      nodes.unshift(el('section', { class: 'says' }, el('h3', {}, 'Consolidation · ' + assessment.state),
        el('ul', {}, Object.entries(assessment.tickets || {}).map(([ref, row]) =>
          el('li', {}, ref, ' · ', statusLabel({ status: row.status }), row.why ? ' · ' + row.why : '',
            row.job && el('a', { href: '#job=' + row.job, text: ' Open report' })))),
        (assessment.findings?.shared_results || []).map(c => el('p', {}, 'Shared check ' + c.criterion +
          ' · ' + c.result + ' · ' + c.evidence))));
    }
    nodes.unshift(el('section', { class: 'says' },
      el('h3', {}, 'Approved', tags([plural(blocks.length, 'block job', 'block jobs')])),
      blocks.length
        ? el('ol', { class: 'block-jobs' }, blocks.map((one) => el('li', {}, el('a', { href: `#job=${one.id}`, text: one.title }), ' ', el('span', { class: 'result', dataset: { tone: statusTone(one) || undefined }, text: statusLabel(one) }))))
        : el('p', { class: 'quiet', text: 'Its block jobs are not listed.' })));
  }
  return nodes;
}

/** Where a block's job came from, or nothing for any other job. */
export function blockContext(job) {
  const origin = blockOrigin(job, state.jobs, state.tasks);
  return origin ? [blockOriginSays(origin)] : [];
}

/**
 * The work landed, and nobody has said that these tasks are done. A checked job says it with its report, where
 * the tasks are ticked; any other says it here.
 */
function stillOpen(job) {
  const open = job.graph_version ? [] : unfinishedTasks(job, state.tasks);
  if (!open.length) return null;
  return el('section', { class: 'says still-open' },
    el('h3', {}, 'Still open'),
    el('p', { text: 'The work was accepted, and this is not marked done yet. Its source closes it once you say so.' }),
    el('ul', { class: 'tickets' }, open.map((task) => el('li', { class: 'ticket', dataset: { key: task.ref } },
      el('span', { class: 'ticket-title', text: task.title }), tags([task.source_name, { text: task.own_ref, kind: 'ref' }]), finishButton(task)))));
}

/** What a job's page shows beside its work order: a fix's pull requests, then what each source says. */
export function contextFor(job) {
  // What went wrong last with a result stands over its buttons on this page (lib/accepting.js), not here.
  return [isFix(job) || job.fix_job ? fixSays(job, state.jobs) : null, ...sourceContext(job)].filter(Boolean);
}

function sourceContext(job) {
  if (isResearch(job)) return researchContext(job);
  const fromPlan = blockContext(job);
  if (fromPlan.length) return [stillOpen(job), ...fromPlan];
  const task = taskOf(job);
  if (!task) return [];
  const notes = [changedWords(task), problemWords(task)].filter(Boolean).map((text) => el('p', { class: 'note', text }));
  return [stillOpen(job), ...notes, taskSays(task), task.reading.length ? readingSays(task, nowSeconds()) : null];
}

/** Whether a machine is on, or null for one this page does not know. */
export function machineOnline(name) {
  return state.workers.find((worker) => worker.machine === name)?.online ?? null;
}
