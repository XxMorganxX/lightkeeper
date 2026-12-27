// Claude's read: one place that says what Claude decided for every task that waits
// on the owner's approval, and how the work would start. Each waiting task lands in exactly one
// group, first match wins:
//
//   plan        a research plan waiting for the owner cites it (which plan, which block)
//   researching a live research job holds it
//   alone       triage would run it on its own
//   separate    research declined a set with it, with the reason
//   ask         triage asks the owner
//   unread      nothing has looked at it yet
//
// Each group's `word` is what its row on Today says; the label and `start` are in the pane.
//
// It is a view over what the page already holds (jobs, reports, triage decisions, the trace). It
// adds no press: the groups only say which of the existing presses would start the work.
import { jobHolding } from './task_links.js';
import { latestDecisionFor } from './triage_decisions.js';
import { declinedReason } from './research_view.js';

export const READ_GROUPS = [
  { key: 'plan', word: 'in plan', label: 'In a plan waiting for you', start: 'One press on the plan queues a run per block.' },
  { key: 'researching', word: 'researching', label: 'Being researched', start: 'Nothing to do yet: Claude is still reading.' },
  { key: 'alone', word: 'would run', label: 'Would run alone', start: 'One press starts one run.' },
  { key: 'separate', word: 'separate', label: 'Kept separate', start: 'Research chose not to combine them. Each waits on its own.' },
  { key: 'ask', word: 'ask', label: 'Ask you', start: 'Needs your decision before anything runs.' },
  { key: 'unread', word: '', label: 'Not looked at yet', start: 'Nothing has read these yet. One press starts one run.' },
];

const LIVE_RESEARCH = new Set(['held', 'queued', 'claimed', 'running']);
const WOULD_RUN = new Set(['run', 'would_run', 'capped']);

const list = (value) => (Array.isArray(value) ? value : []);

function reportOf(reports, jobId) {
  if (!reports) return null;
  const known = reports instanceof Map ? reports.get(jobId) : reports[jobId];
  return known && typeof known === 'object' ? known : null;
}

/** Where a waiting plan cites the task: `{block, title}`; block null when the report is unread. */
function planPlace(job, report, wanted) {
  if (!report) return list(job.ticket_refs).includes(wanted) ? { block: null } : null;
  const blocks = list(report.blocks).filter((block) => block && typeof block === 'object');
  // A report with no readable blocks says nothing more than the job does.
  if (!blocks.length) return list(job.ticket_refs).includes(wanted) ? { block: null } : null;
  const index = blocks.findIndex((block) => list(block.tickets).includes(wanted));
  return index >= 0 ? { block: index + 1, title: typeof blocks[index].title === 'string' ? blocks[index].title : '' } : null;
}

/** Of several declined sets holding a task, the one the trace declined last (its run.declined
 * seq); a set with no event in the page's window counts as oldest. */
function newestDecline(declined, events) {
  const seqOf = (job) => events.reduce((top, event) => (event && event.kind === 'run.declined' && event.job_id === job.id ? Math.max(top, Number(event.seq) || 0) : top), -1);
  let best = null;
  for (const job of declined) if (!best || seqOf(job) > seqOf(best)) best = job;
  return best;
}

/** The task's group key and a note in plain words. */
function readOne(task, { research, reports, decisions, events }) {
  const wanted = task.ref;
  for (const job of research) {
    if (job.status !== 'reported') continue;
    const place = planPlace(job, reportOf(reports, job.id), wanted);
    if (place) {
      const where = place.block ? `Block ${place.block}${place.title ? ` (${place.title})` : ''} of` : 'In';
      return { key: 'plan', note: `${where} \u201c${job.title || job.id}\u201d`, jobId: job.id };
    }
  }
  const live = research.find((job) => LIVE_RESEARCH.has(job.status) && list(job.ticket_refs).includes(wanted));
  if (live) return { key: 'researching', note: live.title || live.id, jobId: live.id };
  const decision = latestDecisionFor(decisions, { taskRef: wanted });
  const reason = decision && typeof decision.detail.reason === 'string' ? decision.detail.reason : '';
  if (decision && WOULD_RUN.has(decision.detail.decision)) return { key: 'alone', note: reason, jobId: null };
  const declined = newestDecline(research.filter((job) => job.status === 'declined' && list(job.ticket_refs).includes(wanted)), events);
  if (declined) return { key: 'separate', note: declinedReason(declined.id, events, reportOf(reports, declined.id)), jobId: declined.id };
  if (decision && decision.detail.decision === 'ask') return { key: 'ask', note: reason, jobId: null };
  return { key: 'unread', note: '', jobId: null };
}

/**
 * @param {{tasks: object[], jobs: object[], reports: Map|object, decisions: object[], events: object[]}} input
 *   `reports` maps a job id to its stored report; `decisions` are triage.decided events, oldest
 *   first; `events` are any events the page holds (run.declined is read from them).
 * @returns {{total: number, groups: Array<{key, label, start, items: Array<{ref, title, note, jobId}>}>}}
 */
export function claudeRead({ tasks, jobs, reports, decisions, events }) {
  const allJobs = list(jobs);
  // A coding job that holds a task has taken it past approval; research jobs are read below.
  const codingJobs = allJobs.filter((job) => job && job.kind !== 'research');
  const research = allJobs.filter((job) => job && job.kind === 'research');
  const waiting = list(tasks).filter((task) => task.state === 'open' && !(task.working && task.job.kind !== 'research') && !jobHolding(codingJobs, task.ref));
  const context = { research, reports, decisions: list(decisions).filter((event) => event && event.detail), events: list(events) };
  const groups = READ_GROUPS.map((group) => ({ ...group, items: [] }));
  const byKey = new Map(groups.map((group) => [group.key, group]));
  for (const task of waiting) {
    const { key, note, jobId } = readOne(task, context);
    // Why one press here could not start it, so a group's sentence never over-promises.
    byKey.get(key).items.push({ ref: task.ref, title: typeof task.title === 'string' && task.title ? task.title : task.ref, note, jobId, cannotRun: jobHolding(research, task.ref) ? null : task.why_not });
  }
  return { total: waiting.length, groups };
}
