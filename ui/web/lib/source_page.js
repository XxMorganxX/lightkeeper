// A task source's page (SPEC, Sources and connectors): whether it still calls, what the owner lets it do, its tasks by where
// they stand, and what was refused. It is given what it shows and calls nothing. What a source sent is text.
import { el } from './dom.js';
import { ago, repoName } from './format.js';
import { jobDot, jobPhrase } from './job_words.js';
import { sourceState, TRIAGE_CHOICES } from './source_words.js';
import { tags } from './tags.js';
import { jobHolding } from './task_links.js';
import { stageWord } from './waiting_tasks.js';

/** Items grouped by a key, groups in the order their first item appears. */
function groupBy(items, keyOf) {
  const groups = new Map();
  for (const item of items) {
    const key = keyOf(item);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}

function section(title, count, ...body) {
  return el('section', { class: 'section', dataset: { key: title } },
    el('div', { class: 'section-head' }, el('h2', { text: title }), el('span', { class: 'num', text: String(count) })), body);
}

function fold(title, count, ...body) {
  return el('details', { class: 'fold', dataset: { key: title } }, el('summary', {}, title, el('span', { class: 'num', text: String(count) })), body);
}

function taskLine(task, before, ...after) {
  const line = el('div', { class: 'line', dataset: { key: `task:${task.ref}:${task.state}` } }, before,
    el('span', { class: 'ref', text: task.own_ref }),
    el('span', { class: 'title', text: task.title }),
    tags([stageWord(task) || task.kind, task.repo && { text: repoName(task.repo), kind: 'code' }], 'meta tags') || el('span', { class: 'meta' }),
    task.ref.startsWith('followups:') && task.links?.[0] ? el('a', { class: 'where', href: `#job=${encodeURIComponent(task.links[0])}`, text: 'Open the job it came from' }) : null, after);
  return task.problem ? [line, el('p', { class: 'task-problem', dataset: { key: `problem:${task.ref}` }, text: `Reported problem: ${task.problem}` })] : line;
}

function jobLink(job) {
  return el('a', { class: 'where', href: `#job=${job.id}` }, el('span', { class: 'dot big', dataset: { state: jobDot(job) } }), jobPhrase(job));
}

// Work that is over and no longer in the list of open tasks, by how it ended.
const OVER = { finished: 'Finished', declined: 'Declined by you. It is in the Trash until you empty it.', closed: 'Finished in the source', withdrawn: 'Taken back by the source' };

function settings(source, { busy, onChange }) {
  if (source.state === 'removed') return null;
  const { paused, triage, repos } = source.settings;
  const chosen = TRIAGE_CHOICES.find((choice) => choice.value === triage);
  return el('section', { class: 'section', dataset: { key: 'settings' } },
    el('div', { class: 'section-head' }, el('h2', { text: 'What it may do' })),
    el('p', { class: 'fine', text: 'It can send, change and take back its own tasks. It can never start work, approve or accept anything.' }),
    el('div', { class: 'line', dataset: { key: 'pause' } }, el('span', { class: 'title', text: paused ? 'It is paused: its tasks cannot be started and it can send none.' : 'It can send tasks.' }),
      el('button', { type: 'button', class: 'button small', dataset: { key: `pause:${paused}` }, text: paused ? 'Resume' : 'Pause', disabled: busy, on: { click: () => onChange({ paused: !paused }) } })),
    el('div', { class: 'line', dataset: { key: 'triage' } }, el('span', { class: 'title', text: 'Triage and its tasks' }),
      el('div', { class: 'switches', role: 'group', 'aria-label': 'What triage may do with its tasks' }, TRIAGE_CHOICES.map((choice) => el('button', {
        type: 'button', 'aria-pressed': String(choice.value === triage), dataset: { key: `triage:${choice.value}` }, text: choice.label, disabled: busy, on: { click: () => onChange({ triage: choice.value }) } })))),
    chosen ? el('p', { class: 'fine', dataset: { key: 'triage-about' }, text: chosen.about }) : null,
    repos.includes('*') ? null : el('p', { class: 'fine', dataset: { key: 'repos' }, text: repos.length ? `Work may be done for it only in ${repos.join(', ')}.` : 'Work may be done for it in no repo.' }));
}

function refusals(source, now) {
  if (!source.refused.length) return null;
  return fold('Not taken from its last list', source.refused.length,
    el('p', { class: 'fine', text: 'Each of these has to be put right in the program that sends them.' }),
    source.refused.map((item, index) => el('div', { class: 'line', dataset: { key: `refused:${index}` } },
      el('span', { class: 'ref', text: item.ref || 'no ref' }), el('span', { class: 'title', text: `${item.field} ${item.reason}` }), el('span', { class: 'meta', text: ago(item.at, now) }))));
}

/**
 * @param {object} view
 * @param {object} view.source As `GET /v1/sources` lists it.
 * @param {object[]} view.tasks This source's tasks, those that are over among them.
 * @param {object[]} view.jobs
 * @param {(ref: string) => boolean} view.busy Whether a press on this task is under way.
 * @param {boolean} view.changing Whether a change of its settings is under way.
 * @param {(ref: string) => void} view.onApprove
 * @param {(changes: object) => void} view.onChange
 * @param {(task: object) => Node|null} view.declineButton
 * @param {(task: object) => Node|null} view.finishButton
 * @param {(item: object) => Node|null} view.discussButton For a task, or the job that holds one.
 * @param {(key: string, title: string) => Node} view.checkbox
 * @param {number} view.now
 */
export function sourcePage({ source, tasks, jobs, busy, changing, onApprove, onChange, declineButton, finishButton, discussButton, checkbox, now }) {
  const { dot, words } = sourceState(source);
  const heard = source.last_seen_at ? `Last heard from ${ago(source.last_seen_at, now)}.` : '';
  const nodes = [el('header', { class: 'page-head' },
    el('span', { class: 'crumb', text: 'Sources' }),
    el('h1', { text: source.name }),
    el('p', { class: 'status-line' }, el('span', { class: 'dot big', dataset: { state: dot } }), `${words}. ${heard}`.trim()))];
  if (dot !== 'on') nodes.push(el('section', { class: 'callout', dataset: { key: 'detail' } },
    el('p', { text: source.detail }),
    el('p', { text: 'Work that has started does not depend on it.' })));

  const open = tasks.filter((task) => task.state === 'open');
  const jobOf = (task) => jobHolding(jobs, task.ref) || (task.job && jobs.find((job) => job.id === task.job.id)) || null;
  const pairs = open.map((task) => ({ task, job: jobOf(task) }));
  const free = pairs.filter(({ job }) => !job).map(({ task }) => task);
  const select = (task) => (busy(task.ref) ? null : checkbox(`task:${task.ref}`, `${task.own_ref} ${task.title}`));

  const ready = free.filter((task) => task.can_start);
  if (ready.length) nodes.push(section('Waiting for your approval', ready.length, ready.map((task) => taskLine(task, select(task), declineButton(task), discussButton(task),
    el('button', { type: 'button', class: 'button small primary', text: 'Approve and run', dataset: { key: `approve:${task.ref}` }, 'aria-label': `Approve and run ${task.title}`, disabled: busy(task.ref), on: { click: () => onApprove(task.ref) } })))));

  const held = pairs.filter(({ job }) => job);
  if (held.length) nodes.push(section('In Lightkeeper', held.length, held.map(({ task, job }) => taskLine(task, null, jobLink(job), finishButton(task), discussButton(job)))));
  if (!open.length) nodes.push(el('p', { class: 'empty', dataset: { key: 'none' }, text: source.last_sync_at ? 'It has no open task.' : 'It has sent no task yet.' }));

  const blocked = free.filter((task) => !task.can_start);
  if (blocked.length) nodes.push(fold('Can’t be started now', blocked.length,
    // One reason said once, with its tasks under it: the same sentence on every row reads as noise.
    [...groupBy(blocked, (task) => task.why_not)].flatMap(([reason, group]) => [
      // A count only says something when more than one task shares the reason.
      el('p', { class: 'reason', dataset: { key: `why:${reason}` } }, reason, group.length > 1 ? el('span', { class: 'count', text: `${group.length} tasks` }) : null),
      ...group.map((task) => taskLine(task, select(task), finishButton(task), declineButton(task), discussButton(task))),
    ])));

  const over = tasks.filter((task) => Object.hasOwn(OVER, task.state));
  if (over.length) nodes.push(fold('Over', over.length, [...groupBy(over, (task) => task.state)].flatMap(([state, group]) => [
    el('p', { class: 'reason', dataset: { key: `over:${state}` } }, OVER[state], group.length > 1 ? el('span', { class: 'count', text: `${group.length} tasks` }) : null),
    ...group.map((task) => taskLine(task, null, task.last_job ? el('a', { class: 'where', href: `#job=${task.last_job.id}`, text: 'Open job' }) : null)),
  ])));

  nodes.push(refusals(source, now), settings(source, { busy: changing, onChange }));
  return nodes.filter(Boolean);
}
