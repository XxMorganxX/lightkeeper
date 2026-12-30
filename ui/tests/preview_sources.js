// The preview's pretend task sources (SPEC, Sources and connectors): the calls on sources and tasks, as the
// service answers them.
import crypto from 'node:crypto';
import { serviceTask, trackerTasks } from './service_tasks.js';

const now = () => Math.floor(Date.now() / 1000);
const HOUR = 3600;
const settings = (fields = {}) => ({ paused: false, triage: 'judge', repos: ['*'], ...fields });

// More tasks that wait, so Claude's read has every group filled, and some that point at the same things.
const MORE = [
  { ref: 'ITEM-74', title: 'Retry the stock sync after a timeout', repo: 'acme/stock', project: 'stock' },
  { ref: 'ITEM-75', title: 'Write each sync to a log file', repo: 'acme/stock', project: 'stock' },
  { ref: 'ITEM-76', title: 'Debounce the admin page refresh', repo: 'acme/stock', project: 'stock', links: ['ACME-40'] },
  { ref: 'ITEM-77', title: 'Show the admin version in the footer', repo: 'acme/stock', project: 'stock', links: ['ACME-40'] },
  { ref: 'ITEM-78', title: 'Make the admin page follow the system accent', problem: 'The tracker shows this task to nobody else: its project was archived there.' },
  { ref: 'ITEM-79', title: 'Handle payment provider timeouts', outcome: 'Turn off the provider light if the payment provider stops responding.', why: 'A frozen green light suggests stale data is current.', links: ['ACME-12'] },
  { ref: 'ITEM-80', title: 'Add integration tests for the sync timeout', kind: 'verify', repo: 'acme/stock' },
  { ref: 'ITEM-82', title: 'Standardize lint rules across projects' },
  { ref: 'ITEM-90', title: 'Send a weekly digest of what the sync changed', purpose: 'surface', repo: 'acme/stock', outcome: 'One email a week lists the products the sync changed.', why: 'Two complaints this month say the sync is hard to trust.' },
  { ref: 'ITEM-91', title: 'Decide whether <b>shared</b> projects need their own page', purpose: 'surface', kind: 'decide', actor: 'owner_decides', why_not: 'Task Tracker says you have to decide something first.' },
  { ref: 'ITEM-52', title: 'Alert when checkout gets slower', repo: 'acme/stock' },
].map((task) => serviceTask(task));

// The second source has a ref the first one has too, so nothing may tell tasks apart by their own ref alone.
const ISSUES = [
  { ref: 'ITEM-55', title: 'The light mode button is hard to see', repo: 'acme/web', url: 'https://github.com/acme/web/issues/55', outcome: 'The button has enough contrast.' },
  { ref: 'acme.web-61', title: 'Links in the footer open twice', repo: 'acme/web', url: 'https://github.com/acme/web/issues/61', changed_after_approval: true },
].map((task) => serviceTask(task, 'github', 'GitHub issues'));

/** `how` is none, one, two or silent. */
export function previewSources({ how, jobs, job, addEvent, throwAway }) {
  const source = (id, name, fields = {}) => ({ id, name, state: 'connected', detail: 'Working.', settings: settings(), keys: [`${id}-connector`], refused: [],
    last_sync_at: now() - 60, last_seen_at: now() - 60, added_at: now() - 90 * HOUR, ...fields });
  let sources = how === 'none' ? [] : [source('task-tracker', 'Task Tracker', {
    refused: [{ ref: 'ITEM-97', field: 'repo', reason: 'is a repository that this key may not send tasks for', at: now() - 900 }],
    ...(how === 'silent' ? { state: 'silent', detail: 'Nothing was heard from it for a day. Check that its program still runs.', last_seen_at: now() - 26 * HOUR } : {}),
  })];
  if (how === 'two') sources.push(source('github', 'GitHub issues', { settings: settings({ triage: 'never', repos: ['acme/web'] }) }));
  // A long list, to see the sidebar run out of room: the last one has stopped.
  const many = Number(process.env.LIGHTKEEPER_UI_PREVIEW_MANY) || 0;
  for (let i = 1; i <= many; i += 1) sources.push(source(`feed-${i}`, `Feed ${i}`, i === many ? { state: 'silent', detail: 'Nothing was heard from it.' } : {}));
  sources.push(source('followups', 'Follow-ups', { settings: settings({ triage: 'never' }) }));
  let tasks = [...(sources.length ? [...trackerTasks(), ...MORE] : []), ...(how === 'two' ? ISSUES : []),
    serviceTask({ ref: 'F-1', title: 'Fix the CI checks that already fail: tests', repo: 'acme/web', outcome: 'The named checks pass on the base branch.', why: 'They fail on the base branch itself, so no change can show that it passes them.', links: ['jb_f2f2f2f2f2f2'] }, 'followups', 'Follow-ups')]
    .map((task, i) => ({ ...task, changed_at: now() - i * HOUR, updated_at: now() - i * HOUR, first_seen_at: now() - 48 * HOUR }));
  // What is known before a press: the first task a press would start was found done already, the next was sent before.
  const done = tasks.find((task) => task.ref === 'ITEM-82');
  const again = tasks.find((task) => task.can_start && task.ref !== 'ITEM-82');
  if (done) done.check = { current: true, decision: 'already_done', reason: 'The option is in the settings screen already.', checked_at: now() - HOUR, checked_sha: 'a1b2c3d4e5', machine: 'buildbox' };
  if (again) again.sent_before = { at: now() - 24 * HOUR, status: 'failed', said: 'The tests could not run', unchanged: true, job_id: 'jb_90909090903c' };

  const shown = (task) => {
    const holder = jobs.find((one) => (one.task_ref === task.task_ref || (one.ticket_refs || []).includes(task.task_ref) && one.kind !== 'research')
      && !['failed', 'rejected', 'cancelled'].includes(one.status));
    if (!holder || task.state !== 'open') return task;
    return { ...task, can_start: false, why_not: `A job already has it (${holder.id}).`, job: { id: holder.id, status: holder.status, kind: holder.kind }, working: true };
  };
  const counted = (one) => {
    const own = tasks.filter((task) => task.source === one.id).map(shown);
    const open = own.filter((task) => task.state === 'open');
    return { ...one, counts: { waiting: open.filter((task) => !task.working).length, working: open.filter((task) => task.working).length, done: own.filter((task) => ['finished', 'closed'].includes(task.state)).length } };
  };
  const change = (task, fields, kind, detail = {}, jobId = null) => {
    const next = { ...task, ...fields };
    tasks = tasks.map((one) => (one === task ? next : one));
    addEvent({ job_id: jobId, kind, actor: 'ui-approver', actor_role: 'approver', attempt: null, round: null, summary: `${kind} ${task.task_ref}`, detail: { task_ref: task.task_ref, ...detail } });
    return next;
  };
  const refuse = (code, message, status = 409) => [status, { error: { code, message } }];

  const act = (task, verb, body) => {
    if (verb !== 'finish' && body.revision !== task.revision) return refuse('task_changed', `The task ${task.ref} changed since you read it. Read it again, then decide.`);
    if (verb === 'finish' || verb === 'close_done') return [200, { task: change(task, { state: 'finished', can_start: false, why_not: 'It is done.', finished_at: now() }, 'task_sources.finished') }];
    if (verb === 'decline') {
      const next = change(task, { state: 'declined', can_start: false, why_not: 'You declined it.', declined_at: now(), reason: body.reason || null }, 'task_sources.declined');
      throwAway({ kind: 'task', ref: task.task_ref, title: task.title, repo: task.repo, was: task.stage, put_at: now(), note: null, reason: body.reason || null, text: [task.outcome, task.why].filter(Boolean).join('\n\n') });
      return [200, { task: next }];
    }
    if (!shown(task).can_start) return refuse('task_cannot_start', shown(task).why_not);
    const made = job(`jb_${crypto.randomBytes(6).toString('hex')}`, { title: task.title, repo: task.repo, prompt: `${task.title}\n\n${task.outcome}`, task_ref: task.task_ref, status: 'queued',
      source: 'ui-approver', created_at: now(), updated_at: now(), released_at: now() });
    jobs.unshift(made);
    return [201, { job: made, task: shown(change(task, { approved_by: 'you', approved_at: now(), approved_revision: task.revision }, 'task_sources.approved', { revision: task.revision }, made.id)) }];
  };

  return {
    /** `[status, answer]`, or null when the call is not about sources. */
    answer(method, url, body) {
      const path = url.pathname;
      if (!path.startsWith('/v1/sources')) return null;
      if (path === '/v1/sources/tasks') return [200, { tasks: tasks.filter((task) => url.searchParams.get('closed') === '1' || task.state === 'open').map(shown) }];
      if (path === '/v1/sources' && method === 'GET') return [200, { sources: sources.map(counted) }];
      const [, id, rest] = /^\/v1\/sources\/([^/]+)\/(.+)$/.exec(path) || [];
      const one = sources.find((each) => each.id === id);
      if (!one) return refuse('source_not_found', 'There is no such source.', 404);
      if (rest === 'settings' || rest === 'remove') {
        const { name = one.name, ...changes } = body;
        const next = rest === 'remove' ? { ...one, state: 'removed', detail: 'You removed it.' }
          : { ...one, name, settings: { ...one.settings, ...changes }, ...('paused' in changes ? { state: changes.paused ? 'paused' : 'connected', detail: changes.paused ? 'You paused it. Its tasks stay, and none can be started.' : 'Working.' } : {}) };
        sources = sources.map((each) => (each === one ? next : each));
        if (rest === 'remove') tasks = tasks.filter((task) => task.source !== id);
        return [200, { source: next }];
      }
      const [, ref, verb] = /^tasks\/([^/]+)(?:\/(approve|decline|finish|close_done))?$/.exec(rest) || [];
      const task = tasks.find((each) => each.source === id && each.ref === ref);
      if (!task) return refuse('task_not_found', 'There is no such task.', 404);
      return verb ? act(task, verb, body) : [200, { task: { ...shown(task), versions: [{ revision: task.revision, at: task.changed_at }] } }];
    },
    all: () => tasks,
    restore(ref) {
      const task = tasks.find((one) => one.task_ref === ref);
      if (task) change(task, { state: 'open', can_start: true, why_not: null, declined_at: null, reason: null }, 'trash.restored');
    },
  };
}
