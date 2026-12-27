// The words of the Task Lake page (SPEC, Task Lake), and which list an idea belongs in. No DOM in here.
import { repoName, statusLabel } from './format.js';

export const KIND_WORDS = { change: 'Change', proposal: 'Proposal', note: 'Note' };
const LIST_OF = { ready: 'yours', needs_repo: 'yours', failed: 'yours', waiting: 'working', looking: 'working', set_aside: 'aside', kept: 'notes', approved: 'decided', rejected: 'decided' };

/** `{yours, working, aside, notes, decided}`: every idea in one list, newest first as the service sends them. */
export function splitDumpIdeas(ideas) {
  const lists = { yours: [], working: [], aside: [], notes: [], decided: [] };
  for (const idea of ideas) lists[LIST_OF[idea.state] || 'aside'].push(idea);
  return lists;
}

/** Where an idea stands, in one phrase. */
export function ideaStateWords(idea) {
  if (idea.state === 'waiting') return idea.repo && !idea.machines.length ? `Waiting: no machine holds ${repoName(idea.repo)}` : idea.kind === 'proposal' ? 'Waiting to be surveyed' : 'Waiting to be researched';
  if (idea.state === 'looking') return idea.kind === 'proposal' ? 'An agent is surveying it' : 'An agent is researching it';
  if (idea.state === 'ready') return idea.kind === 'proposal' ? 'Proposal ready' : 'Researched';
  if (idea.state === 'needs_repo') return 'Which project is this for?';
  if (idea.state === 'failed') return 'It could not be looked at';
  if (idea.state === 'set_aside') return 'Research set it aside';
  if (idea.state === 'kept') return 'Kept as a note';
  if (idea.state === 'rejected') return 'Rejected';
  if (idea.kind === 'proposal') return 'Approved, first steps are being researched';
  if (idea.job_status === 'merged') return 'Approved and merged';
  if (idea.job_status === 'delivered') return 'Approved, and its branch is in your repo';
  if (idea.job_status === 'in_review') return 'Approved, and its result is ready to read';
  return `Approved. Its job: ${idea.job_status ? statusLabel({ status: idea.job_status }).toLowerCase() : 'gone'}`;
}

export const DUMP_STATE_WORDS = { saved: 'Waiting to be read', sorting: 'Being read', sorted: '', failed: 'It could not be read' };
export const ADVICE_WORDS = { pursue: 'Recommends going ahead', later: 'Recommends waiting', drop: 'Recommends dropping it' };

/** An idea that one press on Today would start, as a row there; null for any other. */
export function lakeQueueItem(idea) {
  if (idea?.state !== 'ready' || !idea.result || idea.job_id) return null;
  const change = idea.kind === 'change';
  if (change ? (!idea.repo || idea.result.verdict !== 'ready') : (idea.kind !== 'proposal' || !idea.result.steps?.length)) return null;
  return {
    kind: 'lake', work: change ? 'code' : 'research', id: idea.n, title: idea.title, repo: idea.repo, ref: idea.ref,
    detail: change ? 'Task Lake, a change' : `Task Lake, ${idea.result.steps.length === 1 ? 'one research step' : `${idea.result.steps.length} research steps`}`,
    actionLabel: change ? 'Approve and run' : 'Start research',
    version: JSON.stringify([idea.kind, idea.repo, idea.result_run]),
  };
}

/** What pressing Approve does, said before the press. */
export function approveMeans(idea) {
  if (idea.kind === 'change') return 'Approving starts one coding agent. You read what it made before anything leaves the machine.';
  const steps = idea.result.steps.length;
  return steps ? `Approving starts research on ${steps === 1 ? 'its first step' : `its first ${steps} steps`}. No code is written until you approve ${steps === 1 ? 'it' : 'each one'}.` : 'It names no first step, so there is nothing to start.';
}

/** The record so far, or '' before the first decision. */
export function scoreWords(counts) {
  if (!counts || !(counts.approved + counts.rejected)) return '';
  const parts = [`${counts.approved} approved`, `${counts.rejected} rejected`];
  if (counts.merged) parts.push(`${counts.merged} merged`);
  if (counts.delivered) parts.push(`${counts.delivered} taken as a branch`);
  if (counts.moved) parts.push(`${counts.moved} moved by you`);
  return parts.join(' · ');
}

/** The mark a job from a brain dump carries wherever it is shown, or null. */
export function voiceMark(job) {
  if (!job?.origin) return null;
  const voice = job.origin.channel === 'voice';
  return { text: voice ? 'Voice' : 'Brain dump', title: `From a ${voice ? 'voice' : 'typed'} brain dump: ${job.origin.dump}, ${job.origin.idea}` };
}
