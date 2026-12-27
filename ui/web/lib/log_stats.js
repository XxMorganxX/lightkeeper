// The Log's figures, worked out in the page from jobs and their trace events (SPEC, The page). No call of its
// own: the page already holds both.

const FINISHED = new Set(['merged', 'delivered', 'rejected', 'failed', 'cancelled']);
export const RUN_STARTS = new Set(['run.started', 'run.resumed']);
const RUN_ENDS = new Set(['run.ready', 'run.failed']);
// What puts a job in line for a machine: the clock for "release to result" starts here.
const RELEASES = new Set(['job.released', 'job.requeued']);
const SECONDS_PER_DAY = 86400;

// Merged, or taken as a branch: either way the owner took the work.
const countedAs = (status) => (status === 'merged' || status === 'delivered' ? 'accepted' : status);

export function median(values) {
  const sorted = values.filter((v) => Number.isFinite(v)).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function inOrder(events) {
  return events.slice().sort((a, b) => Number(a.seq) - Number(b.seq));
}

/** Each finished round of work: from a start or resume to the report that ended it. */
export function runSpans(events) {
  const spans = [];
  let start = null;
  for (const event of inOrder(events)) {
    if (RUN_STARTS.has(event.kind)) start = event.ts;
    else if (RUN_ENDS.has(event.kind) && start !== null) {
      spans.push({ start, end: event.ts });
      start = null;
    }
  }
  return spans;
}

/** Seconds from each release (or requeue) to the first result after it. */
function releaseToResult(events) {
  const waits = [];
  let released = null;
  for (const event of inOrder(events)) {
    if (RELEASES.has(event.kind)) released = event.ts;
    else if (event.kind === 'run.ready' && released !== null) {
      waits.push(event.ts - released);
      released = null;
    }
  }
  return waits;
}

/** Local midnight at the start of the day `ts` falls in. */
export function dayStart(ts) {
  const date = new Date(ts * 1000);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime() / 1000;
}

/** Local midnight `count` calendar days before the day that starts at `start` (DST safe). */
export function daysBefore(start, count) {
  const date = new Date(start * 1000);
  return new Date(date.getFullYear(), date.getMonth(), date.getDate() - count).getTime() / 1000;
}

/**
 * @param {object} input
 * @param {object[]} input.jobs every job the page holds
 * @param {Map<string, object[]>} input.eventsByJob trace events per job id
 * @param {number} input.now Unix seconds
 * @param {number|null} input.days how many calendar days back, today included; null for all
 */
export function summariseLog({ jobs, eventsByJob, now, days }) {
  const today = dayStart(now);
  const since = days === null ? -Infinity : daysBefore(today, days - 1);
  const finished = jobs
    .filter((job) => FINISHED.has(job.status) && Number(job.updated_at) >= since)
    .sort((a, b) => Number(b.updated_at) - Number(a.updated_at));

  const figures = { accepted: 0, rejected: 0, failed: 0, medianToResult: null };
  const waits = [];
  const rows = finished.map((job) => {
    if (countedAs(job.status) in figures) figures[countedAs(job.status)] += 1;
    const events = eventsByJob.get(job.id) || [];
    const spans = runSpans(events);
    waits.push(...releaseToResult(events));
    return {
      id: job.id,
      title: job.title,
      repo: job.repo,
      machine: job.machine || null,
      rounds: spans.length || (Number(job.round) || 0) + 1,
      took: spans.length ? spans.reduce((sum, span) => sum + Math.max(0, span.end - span.start), 0) : null,
      result: job.status,
      finishedAt: Number(job.updated_at),
    };
  });
  figures.medianToResult = median(waits);

  let buckets = null;
  if (days !== null) {
    buckets = [];
    for (let back = days - 1; back >= 0; back -= 1) buckets.push({ start: daysBefore(today, back), accepted: 0, rejected: 0, failed: 0 });
    for (const row of rows) {
      const bucket = buckets.find((b, index) => row.finishedAt >= b.start && (index === buckets.length - 1 || row.finishedAt < buckets[index + 1].start));
      if (bucket && countedAs(row.result) in bucket) bucket[countedAs(row.result)] += 1;
    }
  }
  return { figures, days: buckets, rows };
}

export { SECONDS_PER_DAY };
