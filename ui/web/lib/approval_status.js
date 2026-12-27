// Who approved what a row is about (SPEC, The page), whatever its job is doing now. An agent approved it only
// when triage made the press; a recommendation, a release and a merge are each a different decision.

const status = (kind, label, detail) => ({ kind, label, detail });

/** `{kind, label, detail}`, or null where nothing is worth a badge. `info` is what lib/task_decisions.js found. */
export function approvalStatus(item, info) {
  const held = item.status === 'held' ? ' The run is still held.' : '';
  if (item.approval) return status('agent', 'Approved by agent', 'Triage approved this task. This entry covers the text it read then.');
  if (item.proposal || item.kind === 'lake' || item.status === 'reported' || (!item.id && item.can_start)) {
    const subject = item.proposal || item.kind === 'lake' ? 'proposal' : item.status === 'reported' ? 'plan' : 'task';
    return status('pending', 'Needs your approval', `This ${subject} waits for your decision.`);
  }
  if (info.name === 'triage') return status('agent', 'Approved by agent', 'Triage approved the task behind this run.' + held);
  if (info.name) return status('approved', 'Approved by ' + info.name, 'You approved the task behind this run.' + held);
  if (item.status === 'held') return status('held', 'No approval recorded', 'This job waits for your release.');
  return null;
}
