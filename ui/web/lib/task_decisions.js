// Task approval, triage and releasing a job are independent. The score belongs
// to the classifier's recommendation, even when a rule prevented execution.
const percent = new Intl.NumberFormat('en', { style: 'percent', maximumFractionDigits: 2 });

export function assessment(event) {
  const d = event?.detail;
  if (!d || !['run', 'would_run', 'capped', 'ask'].includes(d.decision)) return null;
  // Older failures used a placeholder zero. An actual scored zero is valid.
  if (d.recommendation === 'unavailable' || (!d.recommendation && d.confidence === 0 &&
      d.decision === 'ask' && /classifier failed/i.test(d.reason))) {
    return { verdict: 'Assessment failed', score: null, event };
  }
  const score = Number.isFinite(d.confidence) && d.confidence >= 0 && d.confidence <= 1
    ? percent.format(d.confidence) : null;
  const held = d.decision === 'ask';
  const verdict = d.recommendation === 'ask' ? 'Ask for review'
    : d.recommendation === 'run' && held ? 'Run suggested, held for review'
    : d.decision === 'capped' ? 'Run suggested, limit reached'
    : !held ? 'Run suggested'
    : d.note ? 'Review required' : 'Ask for review';
  return { verdict, score, event };
}

const APPROVED_BY = { approver: 'you', triager: 'triage' };

/**
 * Looks up, for a task, a job or a row of the approval history, who approved it and what triage made of it.
 * Index once per dashboard draw. Never borrow a decision from another job with the same task ref, or one that
 * was made on an earlier text of the task.
 * @param {object} data
 * @param {object[]} data.triageDecisions The triage.decided events, oldest first.
 * @param {object[]} data.taskApprovals The task_sources.approved events, oldest first. Each names the job it made.
 */
export function taskDecisions({ tasks, triageDecisions, taskApprovals }) {
  const byRef = new Map(tasks.map(task => [task.ref, task]));
  const byJob = new Map();
  const byTask = new Map();
  for (const event of triageDecisions) {
    if (event.job_id) byJob.set(event.job_id, event);
    else if (event.detail.task_ref) byTask.set(event.detail.task_ref, event);
  }
  const approvals = new Map(taskApprovals.map(event => [event.job_id + ' ' + event.detail.task_ref, event]));

  return function lookup(item) {
    const jobId = item.id || item.approval?.job_id;
    const ref = item.task_ref || (item.id ? null : item.ref);
    const task = byRef.get(ref);
    const approval = item.approval || approvals.get(jobId + ' ' + ref);
    // What triage said of the task before the job was made counts while the text is still the one it read.
    const earlier = byTask.get(ref);
    const same = earlier && task && earlier.ts >= task.changed_at && (!item.id || earlier.ts <= item.created_at);
    const name = APPROVED_BY[approval?.actor_role] || null;
    const status = name ? 'Approved by ' + name : !jobId ? 'Pending approval' : ref ? 'Approver unknown' : 'No linked task';
    return { name, status, triage: assessment(byJob.get(jobId) || (same ? earlier : null)), task };
  };
}
