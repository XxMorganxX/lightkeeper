// Which events notify: a job waiting for release, a result waiting to be read, one that could
// not go where it was accepted to, and a research job's plan waiting for approval (run.reported). Shared by the
// Electron main process (native notifications) and the page in a plain
// browser (web notifications), so both notify for exactly the same events.
//
// A job comes to wait for release when it is added held (job.enqueued) and when a job cancelled
// while held is requeued, which sends it back to held (job.requeued with to_status held).
// A job waits for the owner again when a delivery or a merge fails. Each is checked against the job as
// the service has it now, so an event that is already stale does not notify.
import { visibleText } from './visible_text.js';

// Words for a plan when the config has none yet for it; the config's own win.
const PLAN_DEFAULTS = {
  plan_title: 'A plan waits for your approval',
  plan_body: '{title} ({repo})',
  waiting_summary_plans: '{plans} waiting as plans',
};

function planText(texts, key) {
  return texts && texts[key] ? texts[key] : PLAN_DEFAULTS[key];
}

// Event kind: its title in the config, and the states in which the job still waits because of it.
const RESULT_KINDS = {
  'run.ready': { title: 'result_ready_title', waits: ['in_review'] },
  'job.delivery_failed': { title: 'delivery_failed_title', waits: ['in_review', 'pr_open'] },
  'job.merge_failed': { title: 'merge_failed_title', waits: ['pr_open'] },
};

export function formatTemplate(template, values) {
  // One pass, so a value that itself looks like {field} is not expanded again.
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function isReleaseEvent(event) {
  if (event.kind === 'job.enqueued') return true;
  return event.kind === 'job.requeued' && Boolean(event.detail && event.detail.to_status === 'held');
}

// A graph run that stopped with work left for you to decide on. A result and a failure are announced by
// their own events.
const STOPPED = new Set(['partial', 'parked', 'disposition_pending']);

/** True when deciding needs the event's job (to know if it still waits, and its title). */
export function needsJobLookup(event) {
  if (!event || !event.job_id) return false;
  return isReleaseEvent(event) || event.kind === 'graph.settled' || event.kind === 'run.reported' || Object.prototype.hasOwnProperty.call(RESULT_KINDS, event.kind);
}

function describe(template, event, job) {
  if (job) return visibleText(formatTemplate(template, { title: job.title, repo: job.repo, machine: job.machine }));
  return visibleText(event.summary || '');
}

/**
 * @param {object} event A trace event from the stream.
 * @param {object|null} job The event's job as the service has it now, or null if unknown.
 * @param {object} texts The `notifications` block of ui/config.json.
 * @returns {{jobId, kind: 'release'|'result'|'plan'|'attention', title, body} | null}
 */
export function notificationFor(event, job, texts) {
  if (!needsJobLookup(event)) return null;
  // An event of an earlier attempt or round is stale.
  if (job && ['attempt', 'round'].some((key) => event[key] != null && job[key] != null && job[key] !== event[key])) return null;
  if (event.kind === 'graph.settled') {
    if (!job?.graph_version || !STOPPED.has(job.status)) return null;
    return { jobId: event.job_id, kind: 'attention', title: texts.attention_title || 'A run needs your attention', body: describe(texts.result_body, event, job) };
  }
  if (event.kind === 'run.reported') {
    // A plan that was approved or dismissed before we looked waits on no one.
    if (job && job.status !== 'reported') return null;
    return { jobId: event.job_id, kind: 'plan', title: planText(texts, 'plan_title'), body: describe(planText(texts, 'plan_body'), event, job) };
  }
  if (isReleaseEvent(event)) {
    // A job that was released (or was exempt from the hold) before we looked is not waiting.
    const detail = event.detail || {};
    const heldThen = event.kind === 'job.enqueued' ? detail.status === 'held' : detail.to_status === 'held';
    const held = job ? job.status === 'held' : heldThen;
    if (!held) return null;
    return { jobId: event.job_id, kind: 'release', title: texts.release_title, body: describe(texts.release_body, event, job) };
  }
  const { title, waits } = RESULT_KINDS[event.kind];
  // One that a session already has is not waiting for the owner either.
  if (job && (!waits.includes(job.status) || job.fix_job)) return null;
  // GitHub still running its checks is no failure.
  if (event.kind === 'job.merge_failed' && event.detail?.problem === 'checks_running') return null;
  return { jobId: event.job_id, kind: 'result', title: texts[title], body: describe(texts.result_body, event, job) };
}

/**
 * One notification for what already waits when the Electron app starts: the event follower
 * starts after the newest event, so nothing else would announce work that arrived while it
 * was closed.
 * @param {Array<object>} jobs Jobs as the service lists them.
 * @returns {{jobId: string|null, kind: 'summary', title, body} | null}
 */
export function waitingSummary(jobs, texts) {
  const list = Array.isArray(jobs) ? jobs : [];
  const waiting = list.filter((job) => job && (job.status === 'held' || (['in_review', 'pr_open'].includes(job.status) && !job.fix_job) || job.status === 'reported'));
  if (!waiting.length) return null;
  const held = waiting.filter((job) => job.status === 'held').length;
  const plans = waiting.filter((job) => job.status === 'reported').length;
  const open = waiting.filter((job) => job.status === 'pr_open').length;
  const values = { held, results: waiting.length - held - plans - open, open, plans };
  const parts = [];
  if (held || values.results) parts.push(formatTemplate(texts.waiting_summary_body, values));
  if (open) parts.push(formatTemplate(texts.waiting_summary_open, values));
  if (plans) parts.push(formatTemplate(planText(texts, 'waiting_summary_plans'), values));
  return {
    jobId: waiting.length === 1 ? waiting[0].id : null,
    kind: 'summary',
    title: texts.waiting_summary_title,
    body: visibleText(parts.join(', ')),
  };
}
