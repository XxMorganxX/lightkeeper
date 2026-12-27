// The set of terminal tabs, and the rule by which it looks after itself (SPEC, The page).
//
// A tab is one round of one run. It opens when the run is claimed or running, is marked when
// the run ends, and closes itself a while later unless it is pinned or being watched. The newest
// run is shown until a tab is picked. A tab closed by hand stays closed for that round.
//
// Pure functions over plain data: every call answers a new state and changes nothing.
import { repoName } from './format.js';

const AT_WORK = new Set(['claimed', 'running']);

export const tabKey = (job) => `${job.id}:${Number(job.attempt) || 0}:${Number(job.round) || 0}` + (job.execution ? ':' + job.execution.seq : '');

export function emptyTabs() {
  return { tabs: [], selected: null, picked: false, dismissed: [] };
}

export const liveCount = (state) => state.tabs.filter((tab) => tab.endedAt === null).length;

const startOf = (tab, job) => (job && Number.isFinite(job.started_at) && tabKey(job) === tab.key ? job.started_at : tab.openedAt);

function ordered(tabs, byId) {
  // Runs of one plan sit together, in block order, where the plan's earliest run would sit.
  const groupOf = (tab) => {
    const job = byId.get(tab.jobId);
    return job && typeof job.parent_job === 'string' && job.parent_job ? job.parent_job : tab.key;
  };
  const groupStart = new Map();
  for (const tab of tabs) {
    const group = groupOf(tab);
    const start = startOf(tab, byId.get(tab.jobId));
    if (!groupStart.has(group) || start < groupStart.get(group)) groupStart.set(group, start);
  }
  const blockOf = (tab) => Number((byId.get(tab.jobId) || {}).block) || 0;
  return tabs.slice().sort((a, b) => groupStart.get(groupOf(a)) - groupStart.get(groupOf(b))
    || (groupOf(a) < groupOf(b) ? -1 : groupOf(a) > groupOf(b) ? 1 : 0)
    || blockOf(a) - blockOf(b)
    || a.round - b.round
    || a.openedAt - b.openedAt);
}

/**
 * Bring the tabs in line with the jobs as they are now.
 * @param {{closeAfterSeconds: number, maxTabs: number, watching: boolean}} options `watching`
 *   says whether the Terminals page is the one on screen: only then is the open tab kept.
 */
export function syncTabs(state, jobs, now, { closeAfterSeconds, maxTabs, watching }) {
  const list = Array.isArray(jobs) ? jobs : [];
  const byId = new Map(list.map((job) => [job.id, job]));
  const atWork = new Map(list.filter((job) => AT_WORK.has(job.status)).map((job) => [tabKey(job), job]));
  const dismissed = state.dismissed.filter((key) => atWork.has(key));

  let tabs = state.tabs.map((tab) => ({ ...tab, endedAt: atWork.has(tab.key) ? null : tab.endedAt ?? now }));
  const open = new Set(tabs.map((tab) => tab.key));
  for (const [key, job] of atWork) {
    if (open.has(key) || dismissed.includes(key)) continue;
    tabs.push({ key, ...(job.execution ? { execution: job.execution } : {}), jobId: job.id, attempt: Number(job.attempt) || 0, round: Number(job.round) || 0, openedAt: now, endedAt: null, pinned: false });
  }

  // Which tab is shown is settled first, so a tab the view has just moved away from is not
  // kept open as "being watched".
  const choose = (current, wasPicked) => {
    let selected = current;
    let picked = wasPicked;
    if (!tabs.some((tab) => tab.key === selected)) { selected = null; picked = false; }
    if (!picked) {
      // A run that is running has something to show; one still starting is followed only
      // when nothing is running yet.
      const running = (tab) => ((byId.get(tab.jobId) || {}).status === 'running' ? 1 : 0);
      const newest = tabs.filter((tab) => tab.endedAt === null)
        .sort((a, b) => running(b) - running(a) || startOf(b, byId.get(b.jobId)) - startOf(a, byId.get(a.jobId)))[0];
      if (newest) selected = newest.key;
      else if (selected === null && tabs.length) selected = tabs[tabs.length - 1].key;
    }
    return { selected, picked };
  };
  let { selected, picked } = choose(state.selected, state.picked);

  const kept = (tab) => tab.pinned || (watching && tab.key === selected);
  tabs = tabs.filter((tab) => tab.endedAt === null || kept(tab) || now - tab.endedAt < closeAfterSeconds);
  while (tabs.length > maxTabs) {
    const oldest = tabs.filter((tab) => tab.endedAt !== null && !kept(tab)).sort((a, b) => a.endedAt - b.endedAt || a.openedAt - b.openedAt)[0];
    if (!oldest) break;
    tabs = tabs.filter((tab) => tab !== oldest);
  }
  tabs = ordered(tabs, byId);
  ({ selected, picked } = choose(selected, picked));
  return { tabs, selected, picked, dismissed };
}

/** The newest tab of each run that is over. A checked run has had a tab for every step; it is one run all the same. */
export function endedRuns(state, jobs) {
  const over = new Map(jobs.filter((job) => !AT_WORK.has(job.status)).map((job) => [job.id, null]));
  const later = (a, b) => a.attempt - b.attempt || a.round - b.round || (a.execution?.seq || 0) - (b.execution?.seq || 0);
  for (const tab of state.tabs) {
    if (tab.endedAt === null || !over.has(tab.jobId)) continue;
    const held = over.get(tab.jobId);
    if (!held || later(tab, held) > 0) over.set(tab.jobId, tab);
  }
  return [...over.values()].filter(Boolean);
}

/** The owner chose a tab: it stays open until they choose another or follow the newest again. */
export function pickTab(state, key) {
  return state.tabs.some((tab) => tab.key === key) ? { ...state, selected: key, picked: true } : state;
}

/** A run was asked for by name: its newest tab, brought back if it had been closed by hand. */
export function openRun(state, jobId, jobs, now, options) {
  const next = syncTabs({ ...state, dismissed: state.dismissed.filter((key) => !key.startsWith(`${jobId}:`)) }, jobs, now, options);
  const tab = next.tabs.filter((one) => one.jobId === jobId).sort((a, b) => b.attempt - a.attempt || b.round - a.round || b.openedAt - a.openedAt)[0];
  return tab ? pickTab(next, tab.key) : null;
}

/** The tab `by` places along (1 or -1), round the ends: Command-Shift-Right and -Left. */
export function stepTab(state, by) {
  const at = state.tabs.findIndex((tab) => tab.key === state.selected);
  if (!state.tabs.length || at < 0) return state;
  const next = state.tabs[(at + by + state.tabs.length) % state.tabs.length];
  return pickTab(state, next.key);
}

// Reserved shortcuts work anywhere on the Terminals page except text controls.
// Bare arrows are local to the tab strip.
export function tabDirection(event, inStrip) {
  if (event.defaultPrevented || event.altKey || event.isComposing) return 0;
  if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return 0;
  const target = event.target;
  if (target && (/^(INPUT|TEXTAREA|SELECT)$/.test(target.nodeName) || target.isContentEditable)) return 0;
  const shortcut = event.shiftKey && (event.metaKey || event.ctrlKey);
  const plain = !event.shiftKey && !event.metaKey && !event.ctrlKey;
  if (!shortcut && !(inStrip && plain)) return 0;
  return event.key === 'ArrowRight' ? 1 : -1;
}

/** The prompt a run's commands are shown after, as a terminal would: `buildbox:web agent$ `. */
export function promptOf(job) {
  const place = job ? [typeof job.machine === 'string' ? job.machine : '', repoName(job.repo)].filter(Boolean).join(':') : '';
  return `${place ? `${place} ` : ''}agent$ `;
}

export function followNewest(state) {
  return { ...state, picked: false };
}

export function pinTab(state, key) {
  return { ...state, tabs: state.tabs.map((tab) => (tab.key === key ? { ...tab, pinned: !tab.pinned } : tab)) };
}

export function closeTab(state, key) {
  const tab = state.tabs.find((one) => one.key === key);
  if (!tab) return state;
  return {
    tabs: state.tabs.filter((one) => one !== tab),
    selected: state.selected === key ? null : state.selected,
    picked: state.selected === key ? false : state.picked,
    // Only a run still at work could open again by itself.
    dismissed: tab.endedAt === null ? [...state.dismissed, key] : state.dismissed,
  };
}

const ENDED_WORDS = {
  in_review: ['done', 'Result ready'],
  delivering: ['done', 'Accepted'],
  delivered: ['done', 'Branch made'],
  pr_open: ['done', 'Pull request open'],
  merging: ['done', 'Merging'],
  merged: ['done', 'Merged'],
  reported: ['done', 'Plan reported'],
  planned: ['done', 'Plan approved'],
  declined: ['done', 'Declined'],
  checked: ['done', 'Checked'],
  handled: ['done', 'Handled'],
  changes_requested: ['done', 'Sent back'],
  failed: ['bad', 'Failed'],
  rejected: ['done', 'Rejected'],
  cancelled: ['done', 'Cancelled'],
  queued: ['done', 'Back in the queue'],
  held: ['done', 'Back in the queue'],
};

/**
 * The few words a tab carries. `ended` is the tab's own state: an earlier round of a job that
 * is at work again has ended, whatever the job says now. `failure` is that round's own failed
 * report (lib/terminal_ending.js), when it has one.
 */
export function tabWords(job, ended, tab = null, failure = null) {
  if (!job) return { title: 'A run that is no longer listed', sub: '', state: 'done', word: 'Ended' };
  const round = tab ? tab.round : Number(job.round) || 0;
  const sub = [
    job.parent_job && Number(job.block) ? `Block ${Number(job.block)}` : '',
    repoName(job.repo),
    typeof job.machine === 'string' ? job.machine : '',
    round > 0 ? `round ${round + 1}` : '',
    tab?.execution ? `${tab.execution.seq} · ${tab.execution.node}` : '',
  ].filter(Boolean).join(' · ');
  const title = typeof job.title === 'string' ? job.title : '';
  if (!ended) {
    if (job.stalled) return { title, sub, state: 'bad', word: 'Stalled' };
    return job.status === 'claimed' ? { title, sub, state: 'wait', word: 'Starting' } : { title, sub, state: 'live', word: 'Running' };
  }
  // A failed feedback round leaves the job in review: the tab is a failure all the same.
  if (failure) return { title, sub, state: 'bad', word: failure.word };
  const [state, word] = ENDED_WORDS[job.status] || ['done', 'Ended'];
  return { title, sub, state, word: job.status === 'in_review' && round > 0 ? 'New result ready' : word };
}
