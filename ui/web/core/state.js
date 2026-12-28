// What the page holds, in one place: the jobs, tasks, machines and events it has read, and which screen
// is open. Pages read it and draw; what they press goes through the modules in work/.
import { taskForJob } from '../lib/task_links.js';
import { isTriageDecision } from '../lib/triage_decisions.js';
import { waitingTasks } from '../lib/waiting_tasks.js';

// In Electron the preload script sets this; the main process shows native notifications then.
export const shell = window.lightkeeperShell && window.lightkeeperShell.isElectron === true ? window.lightkeeperShell : null;

export const state = {
  config: null,
  jobs: [],
  workers: [],
  preferred: {},
  // The task sources (SPEC, Sources and connectors) and the tasks of all of them, each task under its full ref.
  sources: [],
  tasks: [],
  // Why they could not be read last time; empty when they were.
  sourcesError: '',
  // Trace events per job, as read at start and as they arrive. The pane's latest lines and the
  // Log are worked out from these.
  eventsByJob: new Map(),
  seenSeqs: new Set(),
  // null until the newest existing event is known; the stream must not start before that.
  lastSeq: null,
  connection: 'connecting',
  stream: null,
  // At most one connect attempt at a time: either one is in flight or one is scheduled.
  connecting: false,
  retryTimer: null,
  retryDelay: 0,
  retryAt: 0,
  // The `name` of the page that is open (pages/index.js).
  screen: 'today',
  // Which source's page is open, when screen is 'source'.
  sourcePage: null,
  // Which machine was pressed in the sidebar, when screen is 'machines'.
  machinePage: null,
  // Today keeps a stable item key as the queue refreshes.
  view: null,
  listFilter: '',
  // Which of Today and Review & merge the fields above belong to, and what the other one held.
  boardPage: 'today',
  otherBoard: { view: 'merges', selected: null, listFilter: '', query: '' },
  // The task whose close as already done was pressed once and waits for the second press.
  doneArmed: null,
  sourcesLoaded: false,
  boardLoaded: false,
  selected: null,
  // 7, 30, or null for all.
  logDays: 7,
  todaySignature: '',
  sessionEnded: false,
  // Jobs whose release, and tasks (by full ref) whose press, went out and have not come back yet.
  releasing: new Set(),
  merging: new Set(),
  // The job whose Merge was pressed once and waits for the second press, with the commit it was shown at.
  armed: null,
  sending: new Set(),
  // Triage's mode as the service answers it: off, shadow or act; null when it cannot be read.
  triage: null,
  // Every triage.decided event, oldest first, with or without a job: in shadow mode a
  // task's decision has no job, and the page shows events by job otherwise.
  triageDecisions: [],
  // Every task_sources.approved event, oldest first: who let which task start, and as which job.
  taskApprovals: [],
  // research.proposed and run.declined events, oldest first: Claude's read and
  // research proposals are drawn from them.
  researchEvents: [],
  // Claude's read of each waiting task by ref ({key, note, jobId}), worked out once per draw of Today.
  readByRef: new Map(),
  // Let triage run work was pressed once and waits for the second press.
  triageArmed: false,
  settingTriage: false,
  // Research (SPEC, Research, plans and checks). Reports by job id: {state: 'loading'|'ok'|'error', report,
  // sha256, message}.
  // A stored report never changes, so one read per job is enough.
  reports: new Map(),
  // Stored plan check reports by check job id: null while being read.
  checks: new Map(),
  // The watch list as the service answers it ({watches, auto_daily_max}), or {error} when it cannot be read.
  watches: null,
  // Plans whose approval went out and has not come back yet, and the one armed for its second press.
  flow: null,
  planning: new Set(),
  planArmed: null,
  dismissing: new Set(),
  researching: false,
  watchBusy: new Set(),
};

/**
 * The living pieces, each made once while the page is set up and used by many modules: the pages that
 * keep their own state, the bell, the shore. Null until then.
 */
export const parts = {
  // The birds and the lighthouse in the sidebar; there once the page's settings are read.
  shore: null,
  lantern: null,
  terminals: null,
  scouts: null,
  scoutsPanel: null,
  taskLake: null,
  learnings: null,
  trash: null,
  attention: null,
  bell: null,
  planFilms: null,
  // Talking a ticket through (SPEC, Discussions), and the presses that start work with what was picked in it.
  discussions: null,
  starts: null,
  // The commands, addresses and the key dialog of the pages about setting up (work/setup.js), and two of those pages.
  setup: null,
  keys: null,
  connections: null,
  // What is selected on Today and on a source's page, and the presses on all of it.
  batch: null,
};

export function storeEvents(events) {
  for (const event of events) {
    const seq = Number(event.seq);
    if (!Number.isFinite(seq) || state.seenSeqs.has(seq)) continue;
    state.seenSeqs.add(seq);
    if (event.kind === 'task_sources.approved' && event.detail?.task_ref) state.taskApprovals.push(event);
    if (isTriageDecision(event)) state.triageDecisions.push(event);
    if (event.kind === 'research.proposed' || event.kind === 'run.declined') state.researchEvents.push(event);
    if (!event.job_id) continue;
    if (!state.eventsByJob.has(event.job_id)) state.eventsByJob.set(event.job_id, []);
    state.eventsByJob.get(event.job_id).push(event);
  }
}

export function sourceNames() {
  return Object.fromEntries(state.sources.map((source) => [source.id, source.name]));
}

/** The tasks that wait for the owner, from every source. */
export function waiting() {
  return waitingTasks(state.tasks, state.jobs);
}

export function taskOf(job) {
  return taskForJob(job, state.tasks);
}

/** The task with this full ref, as it was last read: what the page shows, and so what a press is for. */
export function taskByRef(ref) {
  return state.tasks.find((task) => task.ref === ref) || null;
}
