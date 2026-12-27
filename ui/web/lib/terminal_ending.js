// Why a run failed, for its terminal tab.
//
// The worker decides a failure after the session's last line: no new commit, a push refused, a
// turn killed. So the transcript a tab draws never holds the reason. The trace does: the
// `run.failed` event of the tab's own attempt and round, which the page already holds.
//
// Pure functions over plain data. Every string answered is untrusted text.

// The outcome's status as the word a tab carries.
const WORDS = { failed: 'Failed', blocked: 'Blocked', paused: 'Paused' };

const text = (value) => (typeof value === 'string' ? value : '');
const time = (value) => (Number.isFinite(value) ? value : null);

/**
 * How the tab's round failed, or null when it did not fail or nothing says why yet.
 * @param job The tab's job as it is listed now, or null.
 * @param events The events the page holds for that job.
 * @param tab `{attempt, round}`: the round the tab is about.
 * @returns {{word: string, status: string, mode: string, note: string, at: number|null, keptInReview: boolean}|null}
 */
export function runFailure(job, events, tab) {
  if (!tab) return null;
  let report = null;
  for (const event of Array.isArray(events) ? events : []) {
    if (!event || event.kind !== 'run.failed') continue;
    if (Number(event.attempt) !== tab.attempt || Number(event.round) !== tab.round) continue;
    if (!report || Number(event.seq) > Number(report.seq)) report = event;
  }
  if (report) {
    const detail = report.detail && typeof report.detail === 'object' ? report.detail : {};
    const status = Object.hasOwn(WORDS, detail.run_status) ? detail.run_status : 'failed';
    return {
      word: WORDS[status], status, mode: text(detail.failure_mode), note: text(detail.note),
      at: time(report.ts), keptInReview: detail.kept_in_review === true,
    };
  }
  // The event has not reached the page yet. A job's note is its last reason, so it is this
  // round's only while the job is failed at the tab's own attempt and round.
  const sameRound = job && (Number(job.attempt) || 0) === tab.attempt && (Number(job.round) || 0) === tab.round;
  if (sameRound && job.status === 'failed' && text(job.note)) {
    return { word: WORDS.failed, status: 'failed', mode: '', note: job.note, at: time(job.updated_at), keptInReview: false };
  }
  return null;
}
