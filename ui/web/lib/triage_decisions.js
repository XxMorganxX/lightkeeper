// What the page makes of triage's decisions (SPEC, Triage). Every `triage.decided` event
// is kept, with or without a job, because a decision on a task waiting on approval has no job.
// A job made from a task carries the task's decision until the job has its own.

// How much faith triage has that the work could just go ahead, from the decision's own fields:
// high when it would run it (it cleared every bar), medium when it asks but the work stays in the
// repo (a worktree could try it at no risk), low when it would reach outside the repo. A failed
// classification is recorded with outside effects, so it is low.
const WORDS = {
  run: 'Triage ran it',
  would_run: 'Triage would run',
  // The daily cap or the pause: the note says which.
  capped: 'Triage: at its limit',
  ask_medium: 'Triage: safe to try',
  ask_low: 'Triage: ask you',
};

/** 'high', 'medium' or 'low'; null for a decision the page does not know. */
function faithOf(event) {
  const { decision, outside_effects: outsideEffects } = event.detail;
  if (decision === 'run' || decision === 'would_run' || decision === 'capped') return 'high';
  if (decision === 'ask') return outsideEffects === false ? 'medium' : 'low';
  return null;
}

export const isTriageDecision = (event) => Boolean(event && event.kind === 'triage.decided' && event.detail && typeof event.detail === 'object');

/** The newest decision on a job, or on the task it came from. `decisions` oldest first. */
export function latestDecisionFor(decisions, { jobId = null, taskRef = null }) {
  for (let i = decisions.length - 1; i >= 0; i -= 1) {
    const event = decisions[i];
    if ((jobId && event.job_id === jobId) || (taskRef && event.detail.task_ref === taskRef)) return event;
  }
  return null;
}

/** A tag for a row on Today, with the classifier's reason on hover; null with no decision. */
export function triageTag(event) {
  if (!event) return null;
  const faith = faithOf(event);
  if (!faith) return null;
  const text = event.detail.decision === 'ask' ? WORDS[`ask_${faith}`] : WORDS[event.detail.decision];
  return { text, kind: `triage-${faith}`, title: typeof event.detail.reason === 'string' ? event.detail.reason : '' };
}

/** The verdict line for a task waiting on approval: the tag, the reason, and any note on hover. */
export function verdictOf(event) {
  const tag = triageTag(event);
  if (!tag) return null;
  const note = typeof event.detail.note === 'string' && event.detail.decision !== 'would_run' ? event.detail.note : '';
  return { tag: { text: tag.text, kind: tag.kind }, faith: faithOf(event), reason: tag.title, hover: note };
}
