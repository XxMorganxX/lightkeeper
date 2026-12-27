// Plain-word labels and times for the page. All API times are Unix seconds (SPEC, A job and its states).

const STATUS_LABELS = {
  parked: 'Blocked',
  partial: 'Partial result',
  disposition_pending: 'Finding to review',
  archived: 'Archived',
  held: 'Held',
  queued: 'Queued',
  claimed: 'Claimed',
  running: 'Running',
  changes_requested: 'Sent back',
  in_review: 'Result to read',
  delivering: 'Going out',
  delivered: 'Branch made',
  pr_open: 'Pull request open',
  merging: 'Merging',
  merged: 'Merged',
  rejected: 'Rejected',
  failed: 'Failed',
  cancelled: 'Cancelled',
  reported: 'Plan waiting',
  planned: 'Plan approved',
  declined: 'Kept separate',
  // A plan check that gave its answer. Pass or fail is in its report, not its status.
  checked: 'Checked',
  // A session that answered for each merge it was given (SPEC, Results and delivery).
  handled: 'Handled',
};

// What a status means at a glance: 'wait' (on a person), 'live' (a machine has it), 'good',
// 'bad', or nothing.
const STATUS_TONES = {
  parked: 'wait',
  partial: 'wait',
  disposition_pending: 'wait',
  held: 'wait',
  in_review: 'wait',
  pr_open: 'wait',
  claimed: 'live',
  running: 'live',
  delivering: 'live',
  merging: 'live',
  merged: 'good',
  delivered: 'good',
  failed: 'bad',
  rejected: 'bad',
  reported: 'wait',
};

// A research job that was rejected is a plan the owner dismissed: nothing failed.
function isDismissedPlan(job) {
  return job.kind === 'research' && job.status === 'rejected';
}

export function statusLabel(job) {
  if (isDismissedPlan(job)) return 'Dismissed';
  if (job.stalled && (job.status === 'claimed' || job.status === 'running')) return 'Stalled';
  // Accepted, and no machine has come for it yet.
  if (job.status === 'delivering' && job.lease_until === null) return 'Accepted';
  return STATUS_LABELS[job.status] || String(job.status);
}

export function statusTone(job) {
  if (isDismissedPlan(job)) return null;
  if (job.stalled && (job.status === 'claimed' || job.status === 'running')) return 'bad';
  return STATUS_TONES[job.status] || null;
}

export function nowSeconds() {
  return Date.now() / 1000;
}

/** "4 min", "2 h 5 min", "3 d" */
export function duration(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const minutes = Math.floor(s / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return `${Math.floor(hours / 24)} d`;
}

export function ago(unixSeconds, now = nowSeconds()) {
  if (!Number.isFinite(unixSeconds)) return '';
  const diff = now - unixSeconds;
  if (diff < 0) return `in ${duration(-diff)}`;
  if (diff < 10) return 'just now';
  // Past a day, the minutes of "how long ago" are noise ("26 h 14 min ago").
  if (diff >= 86400 && diff < 2 * 86400) return `${Math.floor(diff / 3600)} h ago`;
  return `${duration(diff)} ago`;
}

export function clockTime(unixSeconds) {
  if (!Number.isFinite(unixSeconds)) return '';
  return new Date(unixSeconds * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
}

export function fullTime(unixSeconds) {
  if (!Number.isFinite(unixSeconds)) return '';
  return new Date(unixSeconds * 1000).toLocaleString();
}

/** "0m 48s", "4m 12s", "1h 05m", "3d": a length of time that stays the same width as it ticks. */
export function shortDuration(seconds) {
  if (typeof seconds !== 'number' || !Number.isFinite(seconds)) return '';
  const s = Math.max(0, Math.round(seconds));
  const two = (n) => String(n).padStart(2, '0');
  if (s < 3600) return `${Math.floor(s / 60)}m ${two(s % 60)}s`;
  if (s < 48 * 3600) return `${Math.floor(s / 3600)}h ${two(Math.floor((s % 3600) / 60))}m`;
  return `${Math.floor(s / 86400)}d`;
}

export function clockMinutes(unixSeconds) {
  if (!Number.isFinite(unixSeconds)) return '';
  return new Date(unixSeconds * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
}

/** When something happened, as short as it can be said: a time today, a weekday this week, else a date. */
export function whenLabel(unixSeconds, now = nowSeconds()) {
  if (!Number.isFinite(unixSeconds)) return '';
  const then = new Date(unixSeconds * 1000);
  const today = new Date(now * 1000);
  const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const daysAgo = Math.round((midnight(today) - midnight(then)) / 86400000);
  if (daysAgo <= 0) return clockMinutes(unixSeconds);
  if (daysAgo < 7) return then.toLocaleDateString([], { weekday: 'short' });
  return then.toLocaleDateString([], { day: 'numeric', month: 'short' });
}

/** When something will happen: "today 14:30", "tomorrow 09:05", "Tue 14:30" this week, else "23 Jan 14:30". */
export function whenNext(unixSeconds, now = nowSeconds()) {
  if (!Number.isFinite(unixSeconds)) return '';
  const then = new Date(unixSeconds * 1000);
  const today = new Date(now * 1000);
  const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((midnight(then) - midnight(today)) / 86400000);
  const day = days <= 0 ? 'today' : days === 1 ? 'tomorrow'
    : then.toLocaleDateString([], days < 7 ? { weekday: 'short' } : { day: 'numeric', month: 'short' });
  return `${day} ${clockMinutes(unixSeconds)}`;
}

/** The repo's name without its owner. */
export function repoName(slug) {
  const text = typeof slug === 'string' ? slug : '';
  return text.includes('/') ? text.slice(text.indexOf('/') + 1) : text;
}

export function shortCommit(sha) {
  return typeof sha === 'string' ? sha.slice(0, 7) : '';
}

/** Paths under someone's home folder, shortened to ~. */
export function homePath(text) {
  return String(text || '').replace(/\/(?:Users|home)\/[^/\s]+\//g, '~/');
}

export function firstLine(text, limit) {
  const line = String(text == null ? '' : text).split('\n').find((l) => l.trim() !== '') || '';
  const trimmed = line.trim();
  return trimmed.length > limit ? `${trimmed.slice(0, limit)}…` : trimmed;
}

export function shortSha(sha) {
  return typeof sha === 'string' ? sha.slice(0, 10) : '';
}

export function pullRequestNumber(url) {
  const match = /\/pull\/([0-9]+)$/.exec(String(url || ''));
  return match ? `#${match[1]}` : 'pull request';
}

export function fill(template, values = {}) {
  return String(template || '').replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}
