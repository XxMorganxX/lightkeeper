// What a press on Approve plan does, and where a waiting plan sits on the board.
// Kept out of app.js so the two-press rule and the counting are tested.
import { placeFor, waitsFor } from './job_states.js';

/**
 * A plan of more than one task or run takes two presses on the same report: the first arms it for the report on
 * screen (by its sha256), the second approves. Anything else is ignored.
 * @returns {{action: 'ignore'} | {action: 'arm', armed: {id, sha256}} | {action: 'approve'}}
 */
export function planPress({ job, known, armed, busy }) {
  if (!job || job.status !== 'reported' || busy || !known || known.state !== 'ok') return { action: 'ignore' };
  if (!known.sha256) return { action: 'ignore' };
  // A checked plan goes only with the challenge of this attempt that found it sound.
  if (job.graph_version && (known.attempt !== job.attempt || known.challenge?.verdict !== 'sound')) return { action: 'ignore' };
  const blocks = known.report?.blocks;
  // One run of one task says all of itself on the button: it needs no second press.
  if (blocks?.length === 1 && blocks[0].tickets?.length === 1) return { action: 'approve' };
  if (armed && armed.id === job.id && armed.sha256 === known.sha256) return { action: 'approve' };
  return { action: 'arm', armed: { id: job.id, sha256: known.sha256 } };
}

const LEAVING = new Set(['delivering', 'merging']);

/** Jobs by place, with one list per decision that waits on a person. */
export function groupJobs(jobs) {
  const groups = { needs: [], work: [], queue: [], finished: [] };
  for (const job of jobs) groups[placeFor(job)].push(job);
  // The service lists newest first; waiting work reads oldest first, like a queue.
  for (const key of ['needs', 'work', 'queue']) groups[key].reverse();
  for (const key of ['begin', 'read', 'merge', 'plan']) groups[key] = groups.needs.filter((job) => waitsFor(job) === key);
  groups.needs = [...groups.begin, ...groups.read, ...groups.merge, ...groups.plan];
  // Accepted work that a machine or GitHub is still busy with: no agent runs for it.
  groups.leaving = groups.work.filter((job) => LEAVING.has(job.status));
  groups.work = groups.work.filter((job) => !LEAVING.has(job.status));
  return groups;
}
