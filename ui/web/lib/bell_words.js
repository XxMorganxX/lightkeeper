// What the bell lists and where each row leads (SPEC, Trash, bell and what needs you). No DOM in here.
import { isGoingOut } from './job_states.js';
import { jobPhrase } from './job_words.js';

const AT_WORK = new Set(['claimed', 'running']);
const FIX_LIVE = new Set(['held', 'queued', 'claimed', 'running']);

/** A session at work is watched in its own Terminals tab; anything else is read on its page. */
function jobPlace(id, jobs) {
  return AT_WORK.has(jobs.find((job) => job.id === id)?.status) ? `#terminals=${id}` : `#job=${id}`;
}

/** Where an entry of the history leads, or null when there is nothing to open. */
export function entryPlace(item, jobs) {
  if (item.session) return jobPlace(item.session, jobs);
  if (item.job) return item.tone === 'work' ? jobPlace(item.job, jobs) : `#job=${item.job}`;
  if (item.kind === 'scout_failed') return '#scouts';
  if (item.kind === 'idea_failed') return '#lake';
  if (/^key_/.test(item.kind)) return '#keys';
  if (/^machine_/.test(item.kind) && /^[A-Za-z0-9._-]{1,64}$/.test(item.machine || '')) return `#machine=${item.machine}`;
  return null;
}

function fixWords(job) {
  const count = (job.targets || []).length;
  const merges = count === 1 ? 'a merge that failed' : `${count} merges that failed`;
  if (AT_WORK.has(job.status)) return `A session is fixing ${merges}.`;
  return job.status === 'held' ? `A session to fix ${merges} waits for your release.` : `A session will fix ${merges} once a machine is free.`;
}

/** What agents, or Lightkeeper itself, are putting right at this moment. */
export function atWork(jobs) {
  const rows = [];
  for (const job of jobs) {
    let what = '';
    if (job.kind === 'fix' && FIX_LIVE.has(job.status)) what = fixWords(job);
    else if (isGoingOut(job)) what = `${jobPhrase(job)}.`;
    else if (job.status === 'merging') what = 'Merging on GitHub. It is tried again if GitHub does not answer.';
    else if (job.recovery && (job.status === 'queued' || AT_WORK.has(job.status))) {
      const which = Number.isInteger(job.recovery.retry) && Number.isInteger(job.recovery.limit) ? ` ${job.recovery.retry} of ${job.recovery.limit}` : '';
      what = `Automatic retry${which} ${AT_WORK.has(job.status) ? 'is running' : 'starts when a machine is free'}.`;
    }
    if (what) rows.push({ key: `work:${job.id}`, at: job.started_at || job.updated_at, title: job.title, repo: job.repo, machine: job.machine, what, place: jobPlace(job.id, jobs) });
  }
  return rows.sort((a, b) => b.at - a.at);
}

/** The newest page laid over what is held: older pages already read stay, unless a gap opened between them. */
export function withNewest(held, page) {
  const oldest = page.items.at(-1)?.seq;
  const joined = page.next !== null && held.items.some((item) => item.seq >= oldest);
  return joined
    ? { items: [...page.items, ...held.items.filter((item) => item.seq < oldest)], next: held.items.at(-1).seq < oldest ? held.next : page.next }
    : { items: page.items, next: page.next };
}
