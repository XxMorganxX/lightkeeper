// How a task and a job point at each other, and what follows from that (SPEC, Sources and connectors).
//
// A task goes by its full ref everywhere on the page, `<source id>:<the source's own ref>`, because two
// sources may both have a demo-1. A job made from one carries that ref: `home-tasks:demo-1`.
//
// The service says whether a task may be started and which job has it. The page reads its lists one after
// another, though, so a job it has just seen may hold a task that was read a moment before. The UI's server,
// triage and the research proposer use this file too, so the rule is written once.

// The shape of a ref, as queue_service/links.py has it. A job's id is no such ref.
const LINK = /^([a-z][a-z0-9-]{1,40}):([A-Za-z0-9][A-Za-z0-9._-]{0,80})$/;
// Such a job no longer has its task in hand: it was given up, or its work is over. Whether the task may be
// started once more after that is for the service to say (`can_start`).
const LET_GO = new Set(['failed', 'rejected', 'cancelled', 'merged', 'delivered', 'archived']);

/** A task as the service lists it, under its full ref. `own_ref` is what the source calls it: the one to show. */
export function byFullRef(task) {
  return { ...task, ref: task.task_ref, own_ref: task.ref, blocked_by: task.blocked_by.map((ref) => `${task.source}:${ref}`) };
}

/** ITEM-9 before ITEM-10. */
export function byRef(a, b) {
  return a.ref.localeCompare(b.ref, 'en', { numeric: true });
}

/** `{sourceId, ref}` when the job came from a source's task, else null. */
export function taskLinkOf(job) {
  const match = LINK.exec(typeof job.task_ref === 'string' ? job.task_ref : '');
  return match ? { sourceId: match[1], ref: match[2] } : null;
}

/** The part of a full ref that a person knows the task by. */
export const ownRef = (ref) => taskLinkOf({ task_ref: ref })?.ref || String(ref);

// A research job's plan, once approved, is carried by its blocks' jobs, so from then
// on the research job itself holds nothing. A declined job is a finished answer and holds
// nothing either: its tasks go back to their own read.
const RESEARCH_DONE_HOLDING = new Set(['planned', 'declined']);

/**
 * Whether the job has the task in hand: it came from it (`task_ref`), or it carries it in
 * `ticket_refs`: a block's job until abandoned, a research job while its plan is
 * still live (waiting, at work or reported). A research job's context tasks are not held.
 */
function holds(job, wanted) {
  if (LET_GO.has(job.status)) return false;
  if (job.task_ref === wanted) return true;
  if (!Array.isArray(job.ticket_refs) || !job.ticket_refs.includes(wanted)) return false;
  return !(job.kind === 'research' && RESEARCH_DONE_HOLDING.has(job.status));
}

/** The newest job that has the task with this full ref in hand, or null. `jobs` is newest first, as the service lists them. */
export function jobHolding(jobs, taskRef) {
  return jobs.find((job) => holds(job, taskRef)) || null;
}

/** True when one press would start the task now. */
export function canStart(task, jobs) {
  return task.can_start && !jobHolding(jobs, task.ref);
}

/** True while a job has the task in hand, by either list. */
export function inHand(task, jobs) {
  return task.working || Boolean(jobHolding(jobs, task.ref));
}

/** The task a job came from, while the service still lists it. */
export function taskForJob(job, tasks) {
  return tasks.find((task) => task.ref === job.task_ref) || null;
}

/**
 * Where a job came from, in words for a person.
 * @param {object} job
 * @param {Record<string, string>} sourceNames Source id to display name.
 */
export function originOf(job, sourceNames) {
  const link = taskLinkOf(job);
  // A scout's task (SPEC, Scouts) and an idea from a brain dump (SPEC, Task Lake) come from no outside source.
  if (link && link.sourceId === 'scouts') return { sourceId: null, ref: link.ref, label: `Scout, ${link.ref}` };
  if (link && link.sourceId === 'task-lake') return { sourceId: null, ref: link.ref, label: `${job.origin?.channel === 'typed' ? 'Typed' : 'Voice'} brain dump, ${link.ref}` };
  if (link && sourceNames[link.sourceId]) return { sourceId: link.sourceId, ref: link.ref, label: sourceNames[link.sourceId] };
  return { sourceId: null, ref: null, label: 'Added by hand' };
}
