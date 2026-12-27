// A job as the board's one read gives it (`view=today`): checked work carries the review packet in short,
// so no job is asked for on its own.
import { hasLanded } from './accepting.js';
import { packetMatches } from './job_states.js';

const CHECKED = new Set(['in_review', 'pr_open', 'delivering', 'merging', 'merged', 'delivered']);
const UNSETTLED = new Set(['open', 'acknowledged']);

export function boardJob(job) {
  if (!job.graph_version || !CHECKED.has(job.status)) return job;
  const packet = packetMatches(job, job.review_summary) ? job.review_summary : null;
  return { ...job, packet, openActions: hasLanded(job) && Boolean(packet?.actions?.some((action) => UNSETTLED.has(action.state))) };
}

/** What of a job says whether its open page must be read again: the board's read and the page's differ in form. */
export function jobFacts({ packet, review_summary: summary, openActions, assessment, preflight_detail: detail, ...rest }) {
  return JSON.stringify([rest, (packet || summary)?.packet_digest ?? null]);
}
