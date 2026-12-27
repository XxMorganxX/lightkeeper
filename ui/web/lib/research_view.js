// The research view data (SPEC, The page; Research, plans and checks): which repos research can be asked
// for, the research jobs with their state in words, and where a block's job came from.
//
// The UI server decides what is plannable when it builds the order and the service
// checks it again; this only decides which repos the form offers, by the same rule.
import { canStart } from './task_links.js';
import { ticketLabel } from './plan_view.js';
import { SKIP_WORDS } from './trace_words.js';

// The service's research topic limit (queue_service/config.json research.limits.topic_max).
export const TOPIC_MAX = 200;

export function isResearch(job) {
  return Boolean(job) && job.kind === 'research';
}

function refsOf(job) {
  return Array.isArray(job.ticket_refs) ? job.ticket_refs : [];
}

/** The repos with tasks that research may plan, by name, each with those tasks of every source: `[{repo, tasks}]`. */
export function researchPools(tasks, jobs) {
  const pools = new Map();
  for (const task of tasks) {
    if (!task.repo || !canStart(task, jobs)) continue;
    const key = task.repo.toLowerCase(); // GitHub does not tell Octo/Demo from octo/demo
    if (!pools.has(key)) pools.set(key, { repo: task.repo, tasks: [] });
    pools.get(key).tasks.push(task);
  }
  return [...pools.values()].sort((a, b) => a.repo.localeCompare(b.repo));
}

// A research job's state as the page says it, and its tone (the page's one colour rule).
const STATE_WORDS = {
  held: ['Held', 'wait'],
  queued: ['Queued', null],
  claimed: ['Running', 'live'],
  running: ['Running', 'live'],
  reported: ['Waiting on you', 'wait'],
  planned: ['Planned', 'good'],
  declined: ['Kept separate', null],
  rejected: ['Dismissed', null],
  failed: ['Failed', 'bad'],
  cancelled: ['Cancelled', null],
};

// What waits on the owner first, then the rest newest first.
const waitsFirst = (row) => (row.status === 'reported' ? 0 : 1);

/** Research jobs for the page, each with its words, tone and (once planned) its block jobs. */
export function researchRows(jobs) {
  const all = Array.isArray(jobs) ? jobs : [];
  return all.filter(isResearch)
    .map((job) => {
      const [words, tone] = STATE_WORDS[job.status] || [String(job.status), null];
      const blocks = all.filter((one) => one.parent_job === job.id && one.kind !== 'check').sort((a, b) => (Number(a.block) || 0) - (Number(b.block) || 0));
      return { id: job.id, title: job.title, repo: job.repo, status: job.status, words, tone, createdAt: Number(job.created_at) || 0, blocks, job };
    })
    .sort((a, b) => (waitsFirst(a) - waitsFirst(b)) || (b.createdAt - a.createdAt));
}

/**
 * A research job's title without the "Research <repo>: " its repo chip already says. The
 * full title stays the row's hover and the job page's heading.
 */
export function shortResearchTitle(title, repo) {
  const text = String(title || '');
  const prefix = `Research ${repo}: `;
  return repo && text.startsWith(prefix) && text.length > prefix.length ? text.slice(prefix.length) : text;
}

/**
 * Where a block's coding job came from: `{parentId, parentTitle, block, tickets}`, or null
 * for a job that is not a block. `parentTitle` is null when the plan's job is not listed.
 */
export function blockOrigin(job, jobs, tasks) {
  if (!job || typeof job.parent_job !== 'string' || !job.parent_job) return null;
  const parent = (Array.isArray(jobs) ? jobs : []).find((one) => one.id === job.parent_job) || null;
  return {
    parentId: job.parent_job,
    parentTitle: parent ? parent.title : null,
    block: Number.isInteger(job.block) ? job.block : null,
    tickets: refsOf(job).map((ref) => ticketLabel(ref, tasks)),
  };
}

/**
 * The tasks a job was for that nobody has called done yet, though its work landed: it went to a branch, or
 * it was accepted without saying which tasks it finishes. The owner can still say so.
 */
export function unfinishedTasks(job, tasks) {
  if (!['merged', 'delivered'].includes(job.status)) return [];
  const refs = job.task_ref ? [job.task_ref] : refsOf(job);
  return tasks.filter((task) => refs.includes(task.ref) && task.state === 'open' && !task.can_start && !task.working);
}

/** Why a topic cannot be sent, in plain words, or null when it can. */
export function checkTopic(topic, { optional = false } = {}) {
  const value = typeof topic === 'string' ? topic.trim() : '';
  // A watch's topic is optional steering; Research now still needs one.
  if (!value) return optional ? null : 'Say what to look into: a topic is needed.';
  if (/[\r\n]/.test(value)) return 'Keep the topic to one line.';
  if (value.length > TOPIC_MAX) return `Keep the topic under ${TOPIC_MAX} characters.`;
  return null;
}

/**
 * Why research kept a set separate: the `run.declined` event's reason, else the stored
 * report's. Empty when neither is known yet.
 */
export function declinedReason(jobId, events, report) {
  const found = (Array.isArray(events) ? events : []).filter((event) => event && event.kind === 'run.declined' && event.job_id === jobId && event.detail);
  const fromTrace = found.length && typeof found[found.length - 1].detail.reason === 'string' ? found[found.length - 1].detail.reason : '';
  if (fromTrace) return fromTrace;
  return report && typeof report.reason === 'string' ? report.reason : '';
}

/**
 * The proposer's recent candidates, newest first, from the `research.proposed` events the
 * page already holds: `{seq, at, repo, tickets, reason, outcome, words, jobId, key}`.
 */
export function proposalRows(events, tasks, { limit = 20 } = {}) {
  return (Array.isArray(events) ? events : [])
    .filter((event) => event && event.kind === 'research.proposed' && event.detail && typeof event.detail === 'object')
    .sort((a, b) => (Number(b.seq) || 0) - (Number(a.seq) || 0))
    .slice(0, limit)
    .map((event) => {
      const d = event.detail;
      const added = d.outcome === 'added';
      return {
        seq: Number(event.seq) || 0,
        at: Number(event.ts) || 0,
        repo: typeof d.repo === 'string' ? d.repo : '',
        tickets: (Array.isArray(d.ticket_refs) ? d.ticket_refs : []).map((ref) => ticketLabel(ref, tasks)),
        reason: typeof d.reason === 'string' ? d.reason : '',
        outcome: added ? 'added' : 'skipped',
        skipReason: added ? null : d.skip_reason,
        words: added ? 'Research started' : `Not researched: ${SKIP_WORDS[d.skip_reason] || 'skipped'}`,
        jobId: added && typeof d.job_id === 'string' ? d.job_id : null,
        key: typeof d.key === 'string' ? d.key : '',
      };
    });
}

const SKIP_STATUS = {
  already_evaluated: 'Already reviewed', task_held: 'Task in use',
  cap_reached: 'Daily limit reached', over_limit: 'Too many tasks',
};

/** A proposal is a suggestion. Its research job, when present, has the current verdict.
 * Group repeat skips by candidate key and keep completed plans in the map section only. */
export function candidateRows(research, proposals, tasks) {
  const result = [];
  const active = new Set(['queued', 'held', 'running', 'claimed']);
  const seen = new Set(research.map(row => row.job.input_key).filter(Boolean));
  const jobs = new Set(research.map(row => row.id));
  for (const row of research) {
    const refs = refsOf(row.job);
    if (refs.length < 2 || !(active.has(row.status) || row.status === 'declined')) continue;
    result.push({
      id: row.id, repo: row.repo, at: row.createdAt, jobId: row.id,
      title: shortResearchTitle(row.title, row.repo), status: row.status,
      words: row.status === 'running' || row.status === 'claimed' ? 'Researching' : row.words,
      tickets: refs.map(ref => ticketLabel(ref, tasks)),
    });
  }
  for (const proposal of proposals) {
    if (proposal.jobId && jobs.has(proposal.jobId) && proposal.key) seen.add(proposal.key);
  }
  for (const p of proposals) {
    if (p.tickets.length < 2 || jobs.has(p.jobId) || (p.key && seen.has(p.key))) continue;
    // A later Research now pass may cover both sides of an overlapping suggestion.
    // Keep the original skip in Proposal history, not beside the newer review.
    if (p.outcome === 'skipped' && research.some(row =>
      row.createdAt >= p.at && row.repo?.toLowerCase() === p.repo.toLowerCase()
      && (active.has(row.status) || ['reported', 'planned', 'declined'].includes(row.status))
      && p.tickets.every(ticket => refsOf(row.job).includes(ticket.ref)))) continue;
    if (p.key) seen.add(p.key);
    result.push({ ...p, id: 'proposal-' + p.seq, title: p.reason || 'Proposed group',
      status: p.outcome, words: p.outcome === 'added' ? 'Research requested' : (SKIP_STATUS[p.skipReason] || 'Skipped') });
  }
  return result.sort((a, b) => Number(active.has(b.status)) - Number(active.has(a.status)) || b.at - a.at);
}
