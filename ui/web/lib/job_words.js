// A job's state said as a person would say it, and the small lamp that goes with it.
// The lamp follows the page's one colour rule (SPEC, The page): the lamp colour waits on you
// or is live, red is stalled or failed, green is merged or taken as a branch.
import { followsBranch, mergesByItself, stopWord } from './merge_stops.js';
import { isGoingOut, isStalled, placeFor } from './job_states.js';
import { pullRequestNumber, statusLabel } from './format.js';

/** A round as the page shows it: the service's 0 is "1". */
export function roundNumber(round) {
  return Number.isInteger(round) && round >= 0 ? String(round + 1) : '?';
}

/**
 * "Round 1", or "Round 2, attempt 2". The service counts rounds from 0 (SPEC, A job and its states); the
 * page counts them from 1 everywhere, as the Log's Rounds column and people do.
 */
export function roundWords(round, attempt, { withAttempt = false } = {}) {
  const words = `Round ${roundNumber(round)}`;
  if (!withAttempt) return words;
  return `${words}, attempt ${Number.isInteger(attempt) && attempt >= 1 ? attempt : '?'}`;
}

const GOING_OUT = { branch: 'making its branch', pull_request: 'putting it on GitHub', merge: 'putting it on GitHub to merge it' };

/** "Result ready to read", "Pull request #48 is open", "At work on buildbox", "Queued, waits for a machine". */
export function jobPhrase(job) {
  const machine = job.machine || 'its machine';
  switch (job.status) {
    case 'held':
      return 'Waiting for release';
    case 'in_review':
      if (job.fix_job) return 'It could not merge, a session is fixing it';
      return prLabel(job) ? `A newer result than pull request ${prLabel(job)}, ready to read` : 'Result ready to read';
    case 'pr_open':
      if (job.fix_job) return 'It could not merge, a session is fixing it';
      if (mergesByItself(job)) return `${prLabel(job) ? `Pull request ${prLabel(job)}` : 'It'} merges ${job.lands_in_turn ? 'once it is its turn' : 'once its checks pass'}`;
      if (stopWord(job)) return prLabel(job) ? `Pull request ${prLabel(job)}: ${stopWord(job)}` : stopWord(job);
      return prLabel(job) ? `Pull request ${prLabel(job)} is open, not merged` : 'Pull request open, not merged';
    case 'delivering':
      return isGoingOut(job) ? `Accepted, ${machine} is ${GOING_OUT[job.how] || 'getting it out'}` : `Accepted, waits for ${machine}`;
    case 'delivered':
      return `Accepted, its branch is on ${machine}`;
    case 'reported':
      return 'Plan ready for your approval';
    case 'planned':
      return 'Plan approved, its blocks are queued';
    case 'declined':
      // Research may say no: a finished answer, not a failure.
      return 'Kept separate: research found no plan worth making';
    case 'claimed':
    case 'running':
      if (followsBranch(job) && !isStalled(job)) return `${followsBranch(job)}, on ${machine}`;
      if (job.kind === 'research' && !isStalled(job)) return `Researching on ${machine}`;
      return isStalled(job) ? `Stalled on ${machine}` : `At work on ${machine}`;
    case 'merging':
      return 'Merging';
    case 'queued':
      return job.pin_machine ? `Queued, waits for ${job.pin_machine}` : 'Queued, waits for a machine';
    case 'changes_requested':
      return followsBranch(job) ? `${followsBranch(job)}. Waits for ${machine}` : `Sent back, waits for ${machine}`;
    default:
      return statusLabel(job);
  }
}

/** A GitHub pull request's number, "#48", or "" (lib/job_states.js trusts the same). */
export function prLabel(job) {
  const number = pullRequestNumber(job.pr_url);
  return /^#[0-9]+$/.test(number) ? number : '';
}

/**
 * The short end of a Running row on Today: the machine, and a clock or one word.
 * jobPhrase stays the full sentence for the pane, the job page and notifications.
 * @returns {{machine: string|null, word: string|null, clock: boolean}}
 */
export function jobMeta(job) {
  const machine = job.machine || null;
  switch (job.status) {
    case 'claimed':
    case 'running':
      if (isStalled(job)) return { machine, word: 'stalled', clock: false };
      return Number.isFinite(job.started_at) ? { machine, word: null, clock: true } : { machine, word: 'starting', clock: false };
    case 'in_review':
      return { machine, word: job.fix_job ? 'being fixed' : 'result to read', clock: false };
    case 'pr_open':
      return { machine, word: job.fix_job ? 'being fixed' : 'pull request open', clock: false };
    case 'delivering':
      return { machine, word: isGoingOut(job) ? 'going out' : 'accepted, waits for it', clock: false };
    case 'merging':
      return { machine: null, word: 'merging', clock: false };
    case 'queued':
      return { machine: job.pin_machine || null, word: 'queued', clock: false };
    case 'changes_requested':
      return { machine, word: followsBranch(job) ? 'to be updated' : 'sent back', clock: false };
    default:
      return { machine, word: statusLabel(job).toLowerCase(), clock: false };
  }
}

/** The state of the dot beside a job: `lamp`, `lit`, `work`, `wait`, `bad`, `on` or `off`. */
export function jobDot(job) {
  // A dismissed plan is the owner's choice, not a failure.
  if (job.kind === 'research' && (job.status === 'rejected' || job.status === 'declined')) return 'off';
  if (isStalled(job) || job.status === 'failed' || job.status === 'rejected') return 'bad';
  const place = placeFor(job);
  if (place === 'needs') return 'lamp';
  if (place === 'work') return 'work';
  if (place === 'queue') return 'wait';
  return ['merged', 'delivered'].includes(job.status) ? 'on' : 'off';
}

/**
 * Why a job that waits would never begin, or '': no machine of yours has its repo, or the one it is for has not.
 * @param {object[]} workers As `GET /v1/workers` lists them.
 */
export function noMachineHas(job, workers) {
  if (!job.repo || !['held', 'queued'].includes(job.status)) return '';
  const has = (worker) => (worker.repos || []).some((repo) => repo.toLowerCase() === job.repo.toLowerCase());
  if (job.pin_machine) {
    return workers.some((worker) => worker.machine === job.pin_machine && has(worker)) ? ''
      : `It is for ${job.pin_machine}, which does not have ${job.repo}. It begins once that machine has it.`;
  }
  return workers.some(has) ? '' : `No machine of yours has ${job.repo}. It begins once one of them has it in its code folder.`;
}

/** What a machine is doing, from the runs it has (getting accepted work out takes no agent and no room): `at
 * work`, `2 at work`, `idle`, `no room`, `blocked` or `off`. */
export function machineState(worker, jobs) {
  const busy = jobs.filter((job) => job.machine === worker.machine && ['claimed', 'running'].includes(job.status) && !isStalled(job)).length;
  if (busy) return { words: busy > 1 ? `${busy} at work` : 'at work', dot: 'lamp' };
  // It has not proved that it holds an agent in, so no agent runs there.
  if (worker.online && worker.state === 'blocked') return { words: 'blocked', dot: 'wait' };
  if (worker.online && worker.has_room === false) return { words: 'no room for work', dot: 'wait' };
  return worker.online ? { words: 'idle', dot: 'on' } : { words: 'off', dot: 'off' };
}

/** What the service is doing by itself about a job that did not go through; '' when nothing. */
export function recoveryWords(job) {
  if (isStalled(job)) return 'Stalled';
  if (job.preflight?.retry_pending && ['queued', 'changes_requested'].includes(job.status)) return 'Retrying the check';
  const recovery = job.recovery;
  if (!recovery) return '';
  if (job.status === 'failed' && recovery.retry >= recovery.limit) return 'Automatic retries used up';
  if (['queued', 'running', 'claimed'].includes(job.status)) return `Automatic retry ${recovery.retry} of ${recovery.limit}`;
  return '';
}
