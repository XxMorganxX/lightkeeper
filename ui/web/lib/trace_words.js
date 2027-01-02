// The trace in short words (SPEC, The page).
//
// Every event keeps its full record; this only decides how one line of it reads, and whether it
// is part of the story of the run or bookkeeping around it. Bookkeeping is folded, never
// dropped: "All events" shows it, and any row opens to the whole record. An event kind this
// file does not know is shown under its own name and counted as story, so a new kind can never
// be folded away by accident.
import { checkFound } from './premise_words.js';
import { shortCommit, homePath, firstLine, pullRequestNumber } from './format.js';

const CODE_MAX_CHARS = 80;
const DETAIL_MAX_CHARS = 140;

function text(value) {
  return typeof value === 'string' ? value : '';
}

function by(event) {
  return event.actor ? `by ${event.actor}` : '';
}

function refusedCode(detail) {
  const tool = text(detail.tool_name);
  const input = homePath(text(detail.input)).replace(/\s+/g, ' ').trim();
  const code = tool === 'Bash' || !tool ? input : `${tool} ${input}`.trim();
  return code.length > CODE_MAX_CHARS ? `${code.slice(0, CODE_MAX_CHARS)}…` : code;
}

// What happened to a proposed set, in words.
export const SKIP_WORDS = {
  already_evaluated: 'already looked at',
  task_held: 'a task is already in research or a plan',
  cap_reached: 'the daily limit is reached',
  over_limit: 'too many tasks for one run',
};

function proposalWords(detail) {
  const size = Array.isArray(detail.ticket_refs) ? `${detail.ticket_refs.length} tasks` : '';
  const what = detail.outcome === 'added' ? 'researching'
    : detail.outcome === 'skipped' ? `not researched: ${SKIP_WORDS[detail.skip_reason] || text(detail.skip_reason) || 'skipped'}` : '';
  return [[text(detail.repo), size].filter(Boolean).join(', '), what].filter(Boolean).join(' · ');
}

/** "3 blocks"; with `then`, "3 blocks, 7 tasks". Empty when the number is missing. */
function count(value, one, many, then = '') {
  const first = Number.isInteger(value) ? `${value} ${value === 1 ? one : many}` : '';
  return [first, then].filter(Boolean).join(', ');
}

function watchWords(detail) {
  return [text(detail.repo), text(detail.topic)].filter(Boolean).join(': ');
}

/** Which settings are set. The trace never has a value. */
function keyNames(...lists) {
  const names = [...new Set(lists.filter(Array.isArray).flat().filter((name) => typeof name === 'string'))].join(', ');
  return names.length > DETAIL_MAX_CHARS ? `${names.slice(0, DETAIL_MAX_CHARS)}…` : names || 'none is set';
}

const HOW_WORDS = { branch: 'a branch', pull_request: 'a pull request', merge: 'a merge' };
const atCommit = (d) => (d.head_sha ? `at ${shortCommit(d.head_sha)}` : '');

function changeWords(change) {
  return change && Number.isInteger(change.files) ? `${count(change.files, 'file', 'files')}, +${change.added} −${change.removed}` : '';
}

const TRIAGE_LABELS = { run: 'Triage: run it', would_run: 'Triage: would run it', capped: 'Triage: at its limit', ask: 'Triage: left for you' };

// kind -> (event, detail) => words. `story: false` marks bookkeeping.
const WORDS = {
  // A block's job is added by the plan's approval: it says which block of which plan.
  'job.enqueued': (e, d) => ({ label: 'Added', detail: Number.isInteger(d.block) && d.parent_job ? `as block ${d.block} of the plan of ${text(d.parent_job)}` : by(e) }),
  'job.released': (e) => ({ label: 'Released', detail: by(e) }),
  'job.claimed': (e) => ({ label: 'Claimed', detail: e.machine ? `by ${e.machine}` : '' }),
  'job.lease_expired': () => ({ label: 'Lease ran out', tone: 'bad' }),
  'job.sent_back': (e, d) => ({ label: 'Sent back', quote: text(d.note), tone: 'wait' }),
  // A result, and what became of it (SPEC, Results and delivery).
  'run.ready': (e, d) => ({ label: 'Result ready', detail: changeWords(d.change) || atCommit(d), tone: 'wait' }),
  'run.result_stored': () => ({ label: 'Result stored', story: false }),
  'worker.result_made': () => ({ label: 'Result made', story: false }),
  'job.accepted': (e, d) => ({ label: `Accepted as ${HOW_WORDS[d.how] || text(d.how)}`, detail: [by(e), atCommit(d), d.machine_online === false ? `waits for ${text(d.machine)}, which is off` : ''].filter(Boolean).join(' '), tone: 'good' }),
  'job.delivery_withdrawn': (e) => ({ label: 'Taken back', detail: by(e) }),
  'job.delivery_started': (e, d) => ({ label: d.again ? 'Going out, once more' : 'Going out', detail: e.machine ? `from ${e.machine}` : '', story: false }),
  'job.delivered': (e, d) => ({ label: d.how === 'branch' ? 'Branch made' : 'On GitHub', detail: d.how === 'branch' ? text(d.branch) : [d.pr_url ? pullRequestNumber(d.pr_url) : '', atCommit(d)].filter(Boolean).join(' '), tone: 'good' }),
  'job.delivery_failed': (e, d) => ({ label: 'Not delivered', detail: firstLine(text(d.reason) || e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'job.round_stopped': (e, d) => ({ label: 'Round stopped', quote: text(d.note), detail: text(d.note) ? '' : 'The result before it stays' }),
  'job.head_moved': (e, d) => ({ label: 'Commits were added on GitHub', detail: atCommit(d), tone: 'wait' }),
  'job.approved': (e, d) => ({ label: 'Merge pressed', detail: [by(e), atCommit(d)].filter(Boolean).join(' ') }),
  'graph.advanced': (e, d) => ({ label: `Done: ${text(d.node).replaceAll('_', ' ')}`, detail: text(d.next) ? `next: ${text(d.next).replaceAll('_', ' ')}` : '' }),
  'graph.settled': (e, d) => ({ label: ({ partial: 'Partial work', parked: 'Run blocked', no_change: 'Finding ready for review' })[d.outcome] || 'The run stopped',
    detail: firstLine(text(d.note) || e.summary, DETAIL_MAX_CHARS), tone: 'wait' }),
  'task.check_offered': (e) => ({ label: 'Given out to be checked', detail: firstLine(e.summary, DETAIL_MAX_CHARS) }),
  'task.checked': (e) => ({ label: 'Checked against the code', detail: firstLine(e.summary, DETAIL_MAX_CHARS) }),
  'task.check_failed': (e) => ({ label: 'Check against the code failed', detail: firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'wait' }),
  'task.closed_already_done': (e, d) => ({ label: 'Closed as already done', detail: text(d.task_ref), quote: text(d.note), tone: 'good' }),
  'worker.round_stamped': () => ({ label: 'Limits recorded', story: false }),
  // Task sources (SPEC, Sources and connectors). What a source sent or changed is said with the task it is about.
  'task_sources.approved': (e, d) => ({ label: 'Task approved', detail: [text(d.task_ref), by(e)].filter(Boolean).join(' ') }),
  'task_sources.declined': (e, d) => ({ label: 'Task declined', detail: text(d.task_ref), quote: text(d.reason) }),
  'task_sources.finished': (e, d) => ({ label: 'Task done', detail: text(d.task_ref), tone: 'good' }),
  'task_sources.lapsed': (e, d) => ({ label: 'Approval lapsed', detail: text(d.reason) || text(d.task_ref), tone: 'wait' }),
  'task_sources.offered': (e, d) => ({ label: 'Task offered', detail: [text(d.task_ref), text(d.title)].filter(Boolean).join(': '), story: false }),
  'task_sources.changed': (e, d) => ({ label: 'Task changed', detail: [text(d.task_ref), text(d.title)].filter(Boolean).join(': ') }),
  'task_sources.withdrawn': (e, d) => ({ label: 'Task taken back', detail: text(d.task_ref) }),
  'task_sources.closed': (e, d) => ({ label: 'Task closed in its source', detail: text(d.task_ref) }),
  'task_sources.added': (e, d) => ({ label: 'Source added', detail: text(d.source) }),
  'task_sources.settings_changed': (e, d) => ({ label: 'Source settings changed', detail: [text(d.source), by(e)].filter(Boolean).join(' ') }),
  'task_sources.removed': (e, d) => ({ label: 'Source removed', detail: text(d.source) }),
  'task_sources.trouble': (e, d) => ({ label: 'Source has a problem', detail: text(d.problem), tone: 'bad' }),
  'task_sources.task_trouble': (e, d) => ({ label: 'Its source reports a problem', detail: text(d.problem), tone: 'bad' }),
  'task_sources.task_recovered': (e, d) => ({ label: 'The problem at its source is over', detail: text(d.task_ref), tone: 'good' }),
  'task_sources.named': (e, d) => ({ label: 'Source named itself', detail: text(d.name) }),
  'task_sources.recovered': (e, d) => ({ label: 'Source works again', detail: text(d.source), tone: 'good' }),
  // Triage's verdict on a job (SPEC, Triage), with the classifier's reason. Story, never folded.
  'triage.decided': (e, d) => ({
    label: TRIAGE_LABELS[d.decision] || 'Triage',
    quote: text(d.reason),
    detail: text(d.note) || [text(d.size), Number.isFinite(d.confidence) ? `${d.confidence} sure` : ''].filter(Boolean).join(', '),
    tone: d.decision === 'run' ? null : 'wait',
  }),
  'trash.restored': (e, d) => ({ label: 'Restored from the Trash', detail: text(d.title) || text(d.ref) }),
  'trash.emptied': (e, d) => ({ label: 'Emptied from the Trash', detail: text(d.title) || text(d.ref) }),
  'job.merged': (e, d) => ({ label: 'Merged', detail: d.head_sha ? `at ${shortCommit(d.head_sha)}` : '', tone: 'good' }),
  'job.merge_called_off': (e) => ({ label: 'Merge called off', detail: by(e) }),
  'job.checks_passed': () => ({ label: 'Checks passed', detail: 'Lightkeeper merges it, as you asked', tone: 'good' }),
  'job.merge_failed': (e, d) => (d.waits ? { label: 'Merge waits for checks', detail: text(d.reason), tone: 'wait' } : { label: 'Merge failed', detail: text(d.reason) || firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'job.fix_started': (e, d) => ({ label: d.automatic ? 'Handed to a session by Lightkeeper' : 'Handed to a session', detail: text(d.fix_job), tone: 'wait' }),
  'job.fix_ended': (e, d) => ({ label: d.result === 'updated' ? 'Session made a new result' : 'Session changed nothing', quote: text(d.note), detail: text(d.note) ? '' : text(d.fix_job) }),
  'run.fixed': (e, d) => ({ label: 'Session done', detail: `${Number(d.updated) || 0} new ${Number(d.updated) === 1 ? 'result' : 'results'} for ${count(Number(d.count) || 0, 'pull request', 'pull requests')}` }),
  'job.rejected': (e, d) => ({ label: 'Rejected', quote: text(d.note), detail: text(d.note) ? '' : by(e), tone: 'bad' }),
  'job.requeued': (e, d) => ({ label: d.cause ? 'Started over to get it merged' : d.automatic ? 'Automatic retry' : 'Requeued', detail: Number.isFinite(e.attempt) ? `as attempt ${e.attempt}` : '' }),
  'job.cancelled': (e, d) => ({ label: 'Cancelled', quote: text(d.note), detail: text(d.note) ? '' : by(e), tone: 'bad' }),
  'job.pr_closed': (e, d) => ({ label: d.found === 'merged' ? 'Pull request was merged already' : 'Pull request closed', detail: d.branch_deleted ? 'branch deleted' : '', story: false }),
  'job.pr_close_failed': (e) => ({ label: 'Pull request not closed', detail: firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'run.started': () => ({ label: 'Run started', story: false }),
  'run.resumed': () => ({ label: 'Resumed', detail: 'same session' }),
  'run.failed': (e, d) => ({ label: d.retry_scheduled ? 'Attempt failed · Retry scheduled' : 'Run failed',
    detail: firstLine(text(d.note) || e.summary, DETAIL_MAX_CHARS), tone: d.retry_scheduled ? 'wait' : 'bad' }),
  'session.SessionStart': (e, d) => ({ label: 'Session started', story: d.source !== 'resume' }),
  'session.Stop': (e) => ({ label: 'Turn ended', detail: firstLine(e.summary, DETAIL_MAX_CHARS) }),
  'session.StopFailure': (e) => ({ label: 'Turn failed', detail: firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'session.SessionEnd': () => ({ label: 'Session ended', story: false }),
  'session.Notification': (e) => ({ label: 'Notice', detail: firstLine(e.summary, DETAIL_MAX_CHARS), story: false }),
  'tool.denied': (e, d) => ({ label: 'Refused', code: refusedCode(d), detail: d.source === 'hook' ? 'by the hook' : 'by a permission rule', tone: 'bad' }),
  'transcript.stored': () => ({ label: 'Transcript stored', story: false }),
  'worker.worktree_created': (e, d) => ({ label: 'Worktree ready', detail: [text(d.base_branch), d.base_sha ? `at ${shortCommit(d.base_sha)}` : ''].filter(Boolean).join(' ') }),
  'worker.setup_ran': () => ({ label: 'Setup ran', story: false }),
  'worker.committed_leftovers': () => ({ label: 'Leftovers committed', detail: 'by the worker' }),
  'worker.pushed': (e, d) => ({ label: 'Pushed', detail: shortCommit(d.head_sha), story: false }),
  'worker.branch_made': () => ({ label: 'Branch made', story: false }),
  'worker.pr_base_changed': (e, d) => ({ label: 'Pull request moved', detail: d.base_branch ? `into ${text(d.base_branch)}` : '' }),
  'worker.pr_created': () => ({ label: 'Pull request created', story: false }),
  'worker.pr_commented': () => ({ label: 'Pull request commented', story: false }),
  'worker.transcript_uploaded': () => ({ label: 'Transcript uploaded', story: false }),
  'worker.run_killed': (e, d) => ({ label: 'Run stopped', detail: text(d.reason) || firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'worker.cleaned_up': () => ({ label: 'Worktree removed', story: false }),
  'worker.error': (e, d) => ({ label: 'Worker error', detail: text(d.reason) || firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  // Research (SPEC, Research, plans and checks).
  'research.report_stored': (e, d) => ({ label: 'Report stored', detail: count(d.blocks, 'block', 'blocks', count(d.tickets, 'task', 'tasks')) }),
  'run.reported': () => ({ label: 'Plan reported', tone: 'wait' }),
  'run.declined': (e, d) => ({ label: 'Kept separate', detail: firstLine(text(d.reason) || e.summary, DETAIL_MAX_CHARS) }),
  'research.proposed': (e, d) => ({ label: 'Set proposed', detail: proposalWords(d) }),
  'job.plan_approved': (e, d) => ({ label: 'Plan approved', detail: [Array.isArray(d.jobs) ? `${count(d.jobs.length, 'block', 'blocks')} queued` : '', by(e)].filter(Boolean).join(' '), tone: 'good' }),
  'machine.preferred': (e, d) => ({ label: 'Preferred machine', detail: `${text(d.repo)}: ${text(d.machine) || 'no preference'}` }),
  'worker.waiting': (e, d) => ({ label: 'No room for work', detail: text(d.reason), tone: 'wait' }),
  'worker.has_room': () => ({ label: 'Takes on work again' }),
  'settings.loaded': (e, d) => ({ label: 'Started with other settings', detail: keyNames(d.keys) }),
  'settings.refused': () => ({ label: 'The settings file is not right', detail: 'The settings from before stay in use', tone: 'bad' }),
  'settings.right_again': () => ({ label: 'The settings file is right again', tone: 'good' }),
  'worker.settings_applied': (e, d) => ({ label: 'Runs under other settings', detail: keyNames(d.keys, d.own_keys) }),
  'worker.isolation_passed': (e, d) => ({ label: 'Isolation check passed', detail: d.claude_version ? `Claude Code ${text(d.claude_version)}` : '', tone: 'good' }),
  'worker.isolation_failed': (e, d) => ({ label: 'Isolation check did not pass', detail: text(d.reason), tone: 'bad' }),
  'machine.state_changed': (e, d) => ({ label: d.to === 'blocked' ? 'No agent may run here' : 'Agents may run here again', detail: text(d.reason), tone: d.to === 'blocked' ? 'bad' : 'good' }),
  'key.created': (e, d) => ({ label: 'API key made', detail: text(d.key) }),
  'key.rotated': (e, d) => ({ label: 'API key replaced', detail: text(d.key) }),
  'key.revoked': (e, d) => ({ label: 'API key taken away', detail: text(d.key) }),
  'key.refused': (e, d) => ({ label: 'An old API key was used', detail: text(d.key), tone: 'bad' }),
  'worker.notes_read': (e, d) => ({ label: 'Looked in your notes', detail: count(d.notes, 'note', 'notes') }),
  'worker.notes_unavailable': (e, d) => ({ label: 'Went on without the notes server', detail: text(d.reason), tone: 'wait' }),
  'job.refresh_started': (e, d) => ({ label: 'Its branch moved', detail: d.asked ? 'The change is put on it as it is now, and merges if it stays the same' : 'The change is put on it as it is now', tone: 'wait' }),
  'job.accepted_unchanged': (e, d) => ({ label: 'Same change, goes on to the merge', detail: atCommit(d), tone: 'good' }),
  'worker.base_merged': (e, d) => ({ label: d.conflict_count ? 'Conflicts with its branch' : 'Put on its branch as it is now', detail: d.conflict_count ? `in ${d.conflict_count === 1 ? '1 file' : `${d.conflict_count} files`}` : '' }),
  'worker.base_conflicts': () => ({ label: 'Base moved', detail: 'The change conflicts with it now, which is put right first', tone: 'wait' }),
  'worker.base_moved': () => ({ label: 'Base moved', detail: 'The change still merges cleanly' }),
  'worker.looked_back': (e, d) => ({ label: 'Looked back over the run', detail: text(d.skipped) || `${Number(d.proposed) || 0} ${Number(d.proposed) === 1 ? 'learning' : 'learnings'} proposed` }),
  'preflight.recorded': (e, d) => ({ label: 'Checked before the run', detail: checkFound(d.decision).text, tone: d.held ? 'wait' : null }),
  'job.order_extended': (e) => ({ label: 'Details added to its order', detail: by(e) }),
  'graph.decision': (e, d) => ({ label: { closure_intents: 'Tasks marked finished', actions: 'A step was settled', disposition: 'The finding was settled' }[d.decision] || 'Settled', detail: [text(d.state).replaceAll('_', ' '), by(e)].filter(Boolean).join(' ') }),
  'check.report_stored': () => ({ label: 'Check report stored', story: false }),
  'worker.check_report_uploaded': () => ({ label: 'Check report uploaded', story: false }),
  'worker.leak_blocked': (e, d) => ({ label: 'Refused: it holds words from your notes', detail: text(d.places), tone: 'bad' }),
  'run.checked': (e) => ({ label: 'The plan was checked', detail: firstLine(e.summary, DETAIL_MAX_CHARS) }),
  'worker.plan_merged': () => ({ label: 'The runs were put together to be checked', story: false }),
  'plan.check_queued': () => ({ label: 'The plan is checked', detail: 'by an independent run' }),
  'plan.check_skipped': (e) => ({ label: 'The plan is not checked yet', detail: firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'wait' }),
  'plan.check_sent_back': (e) => ({ label: 'The plan check sent runs back', detail: firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'wait' }),
  'research.watch_added': (e, d) => ({ label: 'Watch added', detail: watchWords(d) }),
  'research.watch_removed': (e, d) => ({ label: 'Watch stopped', detail: watchWords(d) }),
  'worker.reading_prepared': (e, d) => ({ label: 'Reading ready', detail: [count(d.repos, 'repo', 'repos'), count(d.notes, 'note', 'notes')].filter(Boolean).join(', ') || firstLine(e.summary, DETAIL_MAX_CHARS) }),
  'worker.note_refused': (e, d) => ({ label: 'Note refused', detail: [text(d.path), text(d.reason)].filter(Boolean).join(': ') || firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
  'worker.report_uploaded': () => ({ label: 'Report uploaded', story: false }),
  'access.refused': (e, d) => ({ label: 'Access refused', detail: text(d.reason) || firstLine(e.summary, DETAIL_MAX_CHARS), tone: 'bad' }),
};

/**
 * One line of the trace.
 * @returns {{label: string, detail: string, code: string, quote: string, tone: 'bad'|'good'|'wait'|null, story: boolean}}
 */
export function describeEvent(event) {
  const safe = event && typeof event === 'object' ? event : {};
  const kind = text(safe.kind);
  const detail = safe.detail && typeof safe.detail === 'object' ? safe.detail : {};
  const summary = text(safe.summary);
  const words = WORDS[kind] ? WORDS[kind]({ ...safe, summary }, detail) : { label: kind || 'Event', detail: firstLine(summary, DETAIL_MAX_CHARS) };
  return {
    label: words.label,
    detail: words.detail || '',
    code: words.code || '',
    quote: words.quote || '',
    tone: words.tone || null,
    story: words.story !== false,
  };
}

/** The events that tell the story of the run, in the order given. */
export function storyEvents(events) {
  return events.filter((event) => describeEvent(event).story);
}

const FOLD_MIN_RUN = 3;

function sameLine(a, b) {
  return a.label === b.label && a.detail === b.detail && a.code === b.code && a.quote === b.quote && a.tone === b.tone;
}

/**
 * Folds runs of bookkeeping that read the same, one after another (a worker's "Still working"
 * every twenty seconds), into one entry. Story events are never folded: twenty refusals are
 * twenty rows. Nothing is dropped; a run holds every one of its events, in the order given.
 * @returns {Array<{event: object} | {run: object[]}>}
 */
export function foldRepeats(events) {
  const out = [];
  let run = [];
  let runWords = null;
  const flush = () => {
    if (run.length >= FOLD_MIN_RUN) out.push({ run });
    else for (const event of run) out.push({ event });
    run = [];
    runWords = null;
  };
  for (const event of events) {
    const words = describeEvent(event);
    if (words.story) {
      flush();
      out.push({ event });
      continue;
    }
    if (runWords && (event.kind !== run[0].kind || !sameLine(words, runWords))) flush();
    if (!runWords) runWords = words;
    run.push(event);
  }
  flush();
  return out;
}
