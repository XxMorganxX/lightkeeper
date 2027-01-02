// What the page may offer for a job, straight from the state diagram (SPEC, A job and its states).
// The service is still the judge (it answers 409 for a wrong state); this only decides which
// buttons to show.

import { mergesByItself } from './merge_stops.js';

const CANCELLABLE = new Set(['parked', 'partial', 'disposition_pending', 'held', 'queued', 'claimed', 'running', 'failed', 'changes_requested']);
const REQUEUEABLE = new Set(['parked', 'partial', 'disposition_pending', 'failed', 'rejected', 'cancelled']);

export function isStalled(job) {
  return Boolean(job.stalled) && (job.status === 'claimed' || job.status === 'running');
}

/** True when this review packet, whole or in short, was made for the work the job holds now. */
export function packetMatches(job, packet = job.packet) {
  return Boolean(typeof packet?.packet_digest === 'string' && packet.packet_digest
    && typeof packet.report_digest === 'string' && packet.report_digest && packet.job_id === job.id && job.head_sha
    && packet.head_sha === job.head_sha && packet.attempt === job.attempt && packet.round === job.round
    && Array.isArray(packet.merge_blockers));
}

/** True while a later round waits or runs: stopping it keeps the result from before it. */
export function hasEarlierResult(job) {
  return ['changes_requested', 'claimed', 'running'].includes(job.status) && Number(job.round) > 0 && Boolean(job.head_sha);
}

const leaseHolds = (job, now) => Number(job.lease_until) > now;
const wasTaken = (job) => job.lease_until !== null && job.lease_until !== undefined;

/** True while a machine is getting an accepted result out, or was until it went quiet. */
export function isGoingOut(job, now = Date.now() / 1000) {
  return job.status === 'delivering' && wasTaken(job) && leaseHolds(job, now);
}

/**
 * Which of the owner's decisions a job waits on: `begin` (release it), `read` (read its result and say
 * what becomes of it), `merge` (merge its open pull request) or `plan` (approve or dismiss a research job's
 * plan). Null when it waits on no one.
 */
export function waitsFor(job) {
  if (['parked', 'partial', 'disposition_pending'].includes(job.status) || job.openActions) return 'read';
  if (job.status === 'held') return 'begin';
  // A research job's plan waits on the owner's one press.
  if (job.status === 'reported') return 'plan';
  // While a session is fixing its failed merge, it waits on that session.
  if (job.fix_job) return null;
  if (job.status === 'in_review') return 'read';
  if (mergesByItself(job)) return null;
  return job.status === 'pr_open' ? 'merge' : null;
}

/**
 * Actions in the order the job's page shows them.
 * @param {string[]} [ways] How its result can go out now (lib/accepting.js, offersFor).
 */
export function actionsFor(job, ways = [], now = Date.now() / 1000) {
  const actions = [];
  if (job.status === 'held') actions.push('release');
  // Approve plan goes through the UI server, so the job page offers only Dismiss, which is the service's reject.
  if (job.status === 'reported') actions.push('reject');
  if (job.status === 'in_review' && !job.fix_job) actions.push(...ways.map((how) => `accept_${how}`), 'send_back', 'reject');
  if (job.status === 'pr_open' && !job.fix_job) actions.push('merge', ...(job.merges_when_green || job.lands_in_turn ? ['call_off'] : []), 'send_back', 'reject');
  // Once a machine began, nobody can say what has already left: there is nothing to take back then.
  if (job.status === 'delivering' && !wasTaken(job)) actions.push('withdraw');
  if (job.status === 'delivering' && wasTaken(job) && !leaseHolds(job, now)) actions.push('requeue');
  // A fix is not requeued: its pull requests were freed, and a new failed merge starts another.
  if (job.kind !== 'fix' && (REQUEUEABLE.has(job.status) || isStalled(job))) actions.push('requeue');
  if (CANCELLABLE.has(job.status)) actions.push('cancel');
  return actions;
}

// Where a job sits on the Watch screen, by what it waits on (SPEC, The page).
const PLACES = {
  parked: 'needs', partial: 'needs', disposition_pending: 'needs', archived: 'finished',
  held: 'needs',
  in_review: 'needs',
  pr_open: 'needs',
  reported: 'needs',
  claimed: 'work',
  running: 'work',
  delivering: 'work',
  merging: 'work',
  queued: 'queue',
  changes_requested: 'queue',
  merged: 'finished',
  delivered: 'finished',
  planned: 'finished',
  declined: 'finished',
  checked: 'finished',
  handled: 'finished',
  rejected: 'finished',
  failed: 'finished',
  cancelled: 'finished',
};

/** 'needs' (waits on a person), 'work' (a machine has it), 'queue' (waits on a machine) or 'finished'. */
export function placeFor(job) {
  if (job.openActions) return 'needs';
  if (job.fix_job && ['in_review', 'pr_open'].includes(job.status) || mergesByItself(job)) return 'work';
  return PLACES[job.status] || 'finished';
}

const PULL_REQUEST_URL = /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/pull\/[0-9]+$/;

/** The pull request URL if it is safe to make into a link, else null. */
export function safePullRequestUrl(value) {
  return typeof value === 'string' && PULL_REQUEST_URL.test(value) ? value : null;
}
