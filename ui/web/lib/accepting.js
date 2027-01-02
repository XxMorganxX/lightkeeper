// What may become of a result, and what a press on it sends (SPEC, Results and delivery). No DOM in here.
//
// The service is the judge. This decides which ways to offer, says why the others are not there, and
// makes sure that a press names the exact commit, and for checked work the exact packet, that was read.
import { inTheWay, mergesByItself, waitsFor } from './merge_stops.js';
import { shellWord } from './commands.js';
import { pullRequestNumber, shortSha } from './format.js';

export const WAYS = ['pull_request', 'merge', 'branch'];
const LANDED = new Set(['merged', 'delivered']);

export const hasLanded = (job) => LANDED.has(job?.status);

const FIXING = 'A session is putting its refused merge right. What it makes comes back here for you to read.';

/** The number of the pull request a job has, "#7", or "" when it has none that can be named. */
function numberOf(job) {
  const number = pullRequestNumber(job.pr_url);
  return number.startsWith('#') ? number : '';
}

export function wayLabel(how, job) {
  if (how === 'branch') return 'Make a branch';
  if (how === 'merge') return job.pr_url ? 'Update it and merge' : 'Accept and merge';
  return job.pr_url ? 'Update the pull request' : 'Open a pull request';
}

const WAY_NOUNS = { branch: 'a branch', pull_request: 'a pull request', merge: 'a merge' };

function together(hows) {
  const words = hows.map((how) => WAY_NOUNS[how] || how);
  return words.length < 2 ? words.join('') : `${words.slice(0, -1).join(', ')} or ${words.at(-1)}`;
}

/** Blockers that no answer lifts. The others go once the owner says they have read the task as it is now. */
function firmBlockers(packet, how) {
  const all = (how === 'merge' ? packet?.merge_blockers : packet?.accept_blockers) || [];
  return all.filter((text) => !(packet.lifted_by_reading || []).includes(text));
}

/**
 * The ways this result can go, best first, and the reasons for the ones that are missing.
 * @param {object} job As the service has it, with `packet` when its work was checked.
 * @param {object|null} stored `GET /v1/jobs/{id}/result`. Without the result there is nothing that was read, so no way.
 * @returns {{ways: string[], missing: Array<{what: string, reason: string}>}}
 */
export function offersFor(job, stored) {
  if (job.status !== 'in_review' || job.fix_job || !stored?.current || stored.result?.head_sha !== job.head_sha) return { ways: [], missing: [] };
  const given = new Map((stored.ways || []).map((way) => [way.how, way]));
  const order = [stored.default_how, ...WAYS].filter((how, at, all) => given.has(how) && all.indexOf(how) === at);
  const reasons = new Map();
  const ways = order.filter((how) => {
    const way = given.get(how);
    const reason = !way.ok ? way.reason : job.graph_version
      ? job.packet ? firmBlockers(job.packet, how)[0] : 'What the checks found could not be read.' : null;
    if (!reason && way.ok) return true;
    // Accepting updates the pull request that is there, so a branch beside it is no loss worth a line.
    if (!(how === 'branch' && job.pr_url)) reasons.set(reason, [...(reasons.get(reason) || []), how]);
    return false;
  });
  return { ways, missing: [...reasons].map(([reason, hows]) => ({ what: together(hows), reason: reason || 'It is not possible now.' })) };
}

/** The tasks this work may finish: what the check cleared, or for unchecked work the ones it was made for. */
export function finishable(job) {
  if (job.graph_version) return job.packet?.eligible_refs_after_merge || [];
  const refs = job.task_ref ? [job.task_ref] : job.ticket_refs || [];
  return refs.filter((ref) => /^[a-z0-9][a-z0-9_-]*:./.test(ref));
}

/**
 * Which of them start ticked. Merged work is done, so all of them, or what was ticked for a merge that did not
 * happen yet. A tick finishes its task as soon as the work is out, and a pull request is still to be merged: none.
 * A branch in your repo may be the middle of something, so none, unless a branch is all this repo can have.
 * A task that says something else now than the work was made for is never ticked for you, and neither is one the job
 * was not made for, which the last check says this work resolves too: that tick is yours.
 */
export function tickedAtFirst(job, how, ways = WAYS) {
  const refs = finishable(job).filter((ref) => !(ref in (job.changed_tasks || {})));
  if (Array.isArray(job.finishes)) return refs.filter((ref) => job.finishes.includes(ref));
  const own = refs.filter((ref) => !isRelated(job, ref));
  return how === 'merge' || (how === 'branch' && ways.length === 1) ? own : [];
}

/** What the last check said about a task the job was not made for, or null for one it was. */
export function relatedTask(job, ref) {
  return job.packet?.related?.find((task) => task.ref === ref) || null;
}

function isRelated(job, ref) {
  return Boolean(relatedTask(job, ref));
}

/** Tasks of landed work that nobody has said are done, so they are still open where they came from. */
export function leftOpen(job) {
  if (!hasLanded(job) || !job.packet) return [];
  return job.packet.eligible_refs_after_merge.filter((ref) => !job.packet.authorized_refs.includes(ref) && !isRelated(job, ref));
}

const NOT_READ = 'This changed while you were reading. Look at it again first.';

/** The body of an accept or a merge. It throws when what it is about is not what the job has now. */
export function decisionBody(job, { how = 'merge', headSha = job.head_sha, packet = job.packet, refs, seen = {} } = {}) {
  if (!headSha || headSha !== job.head_sha) throw new Error(NOT_READ);
  const body = { head_sha: headSha };
  if (refs) body.refs = refs;
  if (!job.graph_version) {
    const named = (refs || []).filter((ref) => ref in seen);
    if (named.length) body.changed_tasks_seen = Object.fromEntries(named.map((ref) => [ref, seen[ref]]));
    return body;
  }
  if (!packet?.packet_digest || packet.job_id !== job.id || packet.head_sha !== job.head_sha || packet.attempt !== job.attempt
    || packet.round !== job.round || packet.packet_digest !== job.packet?.packet_digest) throw new Error(NOT_READ);
  if (firmBlockers(packet, how).length || (refs || []).some((ref) => !packet.eligible_refs_after_merge.includes(ref))) throw new Error(NOT_READ);
  body.packet_digest = packet.packet_digest;
  if (Object.keys(seen).length) body.changed_tasks_seen = seen;
  return body;
}

/** Why an open pull request cannot be merged from a list, or null when it can. */
export function mergeNeedsLook(job) {
  if (job.status !== 'pr_open' || job.fix_job) return 'It has no open pull request.';
  if (mergesByItself(job)) return `It merges by itself ${waitsFor(job)}.`;
  if (!job.head_sha) return 'No commit to merge.';
  const stops = inTheWay(job);
  if (stops.length) return stops.map((one) => one.text).join(' ');
  if (!job.graph_version) return null;
  if (!job.packet) return 'What the checks found could not be read. Open it.';
  return job.packet.merge_blockers[0] || null;
}

/** What a merge from a list sends: the commit it showed, and the tasks ticked when the work was accepted. */
export function mergeBody(job) {
  const refs = finishable(job).length ? tickedAtFirst(job, 'merge') : undefined;
  return decisionBody(job, { refs });
}

/** Why a result cannot be accepted and merged from a list, or null when it can. What a list cannot show is opened. */
export function acceptNeedsLook(job) {
  if (job.status !== 'in_review' || job.fix_job) return 'It is not waiting to be accepted.';
  if (job.openActions) return 'It has a part for you to do. Open it.';
  if (!job.head_sha) return 'No commit to accept.';
  if (!(job.can_deliver || []).includes('merge')) return 'It cannot be merged from here. Open it to see its other ways.';
  const facts = changeFacts(job.change);
  if (!facts) return 'How much it changes is not known. Open it.';
  if (facts.truncated) return 'The change was too long to keep whole. Open it.';
  if (facts.sensitive) return runsItself(facts.sensitive) + '. Open it and read ' + (facts.sensitive === 1 ? 'it' : 'them') + ' first.';
  if (Object.keys(job.changed_tasks || {}).length) return 'Its task changed since this work was approved. Open it.';
  if (!job.graph_version) return null;
  if (!job.packet) return 'What the checks found could not be read. Open it.';
  return job.packet.accept_blockers[0] || job.packet.merge_blockers[0] || job.packet.open_first || null;
}

/** What accepting from a list sends: the merge of the commit it showed, and the tasks a merge starts ticked with. */
export const acceptBody = (job) => ({ how: 'merge', ...mergeBody(job) });

/** `{files: '3 files', lines: '+40 −12', sensitive: 1}` of a job's change, or null when it has none. */
export function changeFacts(change) {
  if (!change) return null;
  return { files: `${change.files} ${change.files === 1 ? 'file' : 'files'}`, lines: `+${change.added} −${change.removed}`, sensitive: change.sensitive || 0, truncated: Boolean(change.truncated) };
}

/** "1 file can run by itself", or "" when none can. */
export function runsItself(count) {
  return count ? `${count} ${count === 1 ? 'file' : 'files'} can run by ${count === 1 ? 'itself' : 'themselves'}` : '';
}

/** Whether an accepted result that did not arrive may have left its machine in part: 'branch', 'unknown' or null. */
export function leftInPart(job, events) {
  const mine = [...events].filter((event) => event.attempt === undefined || event.attempt === job.attempt);
  if (mine.some((event) => event.kind === 'worker.pushed')) return 'branch';
  return mine.some((event) => event.kind === 'job.delivery_failed' && ['internal_error', 'pull_request_failed'].includes(event.detail?.problem)) ? 'unknown' : null;
}

/**
 * Where a result is, in one or two sentences: what of it is published, and what it waits for.
 * @param {object} seen
 * @param {boolean|null} [seen.online] Whether the machine that has the work is on, or null when that is not known.
 * @param {string|null} [seen.left] What leftInPart says.
 */
export function standingWords(job, { online = null, now = 0, left = null } = {}) {
  const machine = job.machine || 'its machine';
  const number = numberOf(job);
  const pull = number ? `pull request ${number}` : 'the pull request';
  const doing = { branch: 'making the branch', pull_request: job.pr_url ? `updating ${pull}` : 'opening the pull request', merge: 'putting it on GitHub, to be merged' }[job.how] || 'getting it out';
  switch (job.status) {
    case 'in_review':
      if (job.fix_job) return FIXING;
      if (job.pr_url) return `This is newer than ${pull}, which still shows ${job.delivered_sha ? `commit ${shortSha(job.delivered_sha)}` : 'the commit before it'}. Accepting it brings that up to date.`;
      if (left === 'branch') return 'Its branch is on GitHub already, without a pull request. Accept it again to open one.';
      if (left) return `It is not known whether a part of it has left ${machine}. Look on GitHub for the branch ${job.branch}, then accept it again.`;
      return `Nothing is published yet: the commit is only on ${machine}. Read the change, then choose what becomes of it.`;
    case 'delivering':
      if (job.lease_until !== null && job.lease_until !== undefined) {
        return job.lease_until > now ? `Accepted. ${machine} is ${doing} now.`
          : `Accepted. ${machine} began with it and stopped answering. It goes on by itself when ${machine} is back.`;
      }
      if (online === false) return `Accepted. It waits for ${machine}, which is off and is the only machine that has the work. It goes out by itself once ${machine} is back.`;
      return `Accepted. ${machine} takes it in a moment.`;
    case 'pr_open':
      if (job.fix_job) return FIXING;
      if (mergesByItself(job)) return `${number ? `Pull request ${number}` : 'The pull request'} is open. It merges by itself ${waitsFor(job)}.`;
      return `${number ? `Pull request ${number}` : 'The pull request'} is open and not merged.`;
    case 'merging':
      return 'GitHub is merging it.';
    case 'merged':
      return `Merged${job.base_branch ? ` into ${job.base_branch}` : ''}.`;
    case 'delivered':
      return `The branch is in ${job.repo} on ${machine}, and nowhere else.`;
    default:
      if (!job.refresh) return '';
      return job.refresh.asked ? 'The branch it goes into moved. The change is put on it as it is now and checked again. If it stays the same it merges by itself, or else you read it once more.'
        : 'The branch it goes into moved. The change is put on it as it is now and checked again before you read it.';
  }
}

/**
 * How to look at a delivered branch and take it, as commands for the machine that has it.
 * @param {string|null} folder Where the repo is there, as the machine said when it made the branch.
 */
export function branchCommands({ branch, base, folder }) {
  const [name, into] = [shellWord(branch), base ? shellWord(base) : null];
  return [
    folder ? { about: 'Go to the repo', command: `cd ${shellWord(folder)}` } : null,
    { about: 'Look at it', command: into ? `git diff ${shellWord(`${base}...${branch}`)}` : `git show ${name}` },
    { about: 'Take it', command: into ? `git switch ${into} && git merge ${name}` : `git merge ${name}` },
  ].filter(Boolean);
}

// What can have happened to a result since it was made. Only the newest of them still counts.
const TOLD = new Set(['run.ready', 'run.failed', 'job.accepted', 'job.approved', 'job.round_stopped', 'job.delivery_failed', 'job.delivery_withdrawn',
  'job.delivered', 'job.merge_failed', 'job.merge_called_off', 'job.head_moved', 'job.fix_ended', 'job.sent_back', 'job.accepted_unchanged']);

/** `{text, tone}`: what went wrong last with a result that waits for you, or null when nothing did. */
export function lastTrouble(job, events) {
  if (!['in_review', 'pr_open'].includes(job.status) || job.fix_job) return null;
  const newest = [...events].filter((event) => TOLD.has(event.kind)).reduce((best, event) => (!best || Number(event.seq) > Number(best.seq) ? event : best), null);
  const detail = newest?.detail || {};
  const machine = job.machine || 'Its machine';
  const because = (reason) => (reason ? `: ${reason}` : '.');
  switch (newest?.kind) {
    case 'job.delivery_failed':
      return { tone: 'bad', text: `${machine} could not deliver it${because(detail.reason)}` };
    case 'job.merge_failed':
      if (mergesByItself(job)) return null; // where it is says so already
      return detail.problem === 'checks_running' ? { tone: 'wait', text: 'GitHub is still running its checks. Merge it once they pass.' }
        : { tone: 'bad', text: `The merge did not happen${because(detail.reason)}` };
    case 'run.failed':
      if (events.some((event) => event.kind === 'job.refresh_started' && event.attempt === newest.attempt && event.round === newest.round)) {
        return { tone: 'bad', text: `The branch it goes into moved, and it could not be put on top of it${because(detail.note || job.note)}` };
      }
      return { tone: 'bad', text: `The changes you asked for were not made, so this is the result from before${because(detail.note || job.note)}` };
    case 'job.fix_ended':
      return detail.result === 'updated' ? null : { tone: 'bad', text: `A session looked at the refused merge and changed nothing${because(detail.note)}` };
    default:
      return job.note ? { tone: 'wait', text: job.note } : null;
  }
}

/** Where a delivered branch was made, as the machine said, or null while that is not known. */
export function deliveredTo(job, events) {
  const made = [...events].filter((event) => event.kind === 'job.delivered' && event.detail?.how === 'branch' && event.detail.head_sha === job.head_sha).at(-1);
  return made ? made.detail.where : null;
}
