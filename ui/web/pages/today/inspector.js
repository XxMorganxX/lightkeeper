// The pane beside the lists on Today: what is selected, what is known of it, and its presses.
import { excerpt, more } from '../../core/bits.js';
import { openJob } from '../../core/router.js';
import { parts, sourceNames, state, taskOf } from '../../core/state.js';
import { merge, MERGE_ARMED_SECONDS, release } from '../../work/job_acts.js';
import { blockContext, researchContext } from '../../work/job_context.js';
import { planButtons } from '../../work/plan_acts.js';
import { openFlow } from '../../work/plan_map.js';
import { planOf } from '../../work/plan_reports.js';
import { detailsPicked, discussable, discussButton } from '../../work/talks.js';
import { approveTask, closeDone, declineButton, finishButton, jobBusy, taskBusy } from '../../work/task_acts.js';
import { readSays } from './claude_read.js';
import { changeFacts, mergeNeedsLook, runsItself, tickedAtFirst } from '../../lib/accepting.js';
import { categoryOf } from '../../lib/approvals.js';
import { readingSays, taskSays } from '../../lib/context_blocks.js';
import { displayTitle, keyOf, YOU_READ_IT } from '../../lib/dashboard.js';
import { pickedWords } from '../../lib/discussion_words.js';
import { el } from '../../lib/dom.js';
import { fixSays } from '../../lib/fix_view.js';
import { ago, shortCommit } from '../../lib/format.js';
import { icon } from '../../lib/icons.js';
import { isIdea } from '../../lib/ideas.js';
import { waitsFor } from '../../lib/job_states.js';
import { jobPhrase, noMachineHas, recoveryWords } from '../../lib/job_words.js';
import { inTheWay, stopsOf } from '../../lib/merge_stops.js';
import { finishedWork } from '../../lib/finished_work.js';
import { blockers } from '../../lib/today.js';
import { markdownView } from '../../lib/markdown_view.js';
import { isResearch } from '../../lib/research_view.js';
import { tags } from '../../lib/tags.js';
import { originOf } from '../../lib/task_links.js';
import { describeEvent, storyEvents } from '../../lib/trace_words.js';
import { verdictOf } from '../../lib/triage_decisions.js';
import { changedWords, problemWords, stageWord, whoseWord } from '../../lib/waiting_tasks.js';

function decisionSummary({ name, status, triage }) {
  const field = (label, value) => el('div', {}, el('dt', {}, label), el('dd', {}, value));
  return el('dl', { class: 'decision-summary' },
    field(name ? 'Approved by' : 'Task approval', name || status),
    field('Lightkeeper recommendation', triage?.verdict || 'No assessment recorded'),
    field('Confidence', triage?.score || 'Unavailable'));
}

function taskBreakdown(item, lookup) {
  const refs = item.status === 'reported' ? planOf(item)?.blocks.flatMap(b => b.tickets.map(t => t.ref)) : item.ticket_refs;
  if (!refs?.length) return null;
  const rows = [...new Set(refs)].map(task_ref => {
    const entry = lookup({ task_ref });
    return el('li', {}, el('b', { text: [entry.task?.title, task_ref].filter(Boolean).join(' · ') }),
      decisionSummary(entry));
  });
  return more('Task approvals and confidence', el('ul', { class: 'task-breakdown' }, rows));
}

function triageSays(triage) {
  if (!triage) return null;
  const { event } = triage;
  const verdict = verdictOf(event);
  return el('section', { class: 'says' },
    el('h3', {}, 'Lightkeeper assessment'),
    el('div', { class: 'triage-verdict', dataset: { faith: verdict.faith } },
      el('span', { class: 'triage-why', text: verdict.reason })),
    event.detail.note ? el('p', { class: 'quiet', text: event.detail.note }) : null,
    el('p', { class: 'quiet', text: [event.actor && 'Assessed by ' + event.actor, event.detail.model].filter(Boolean).join(' · ') }));
}

/** Where a job came from, as tags: the source, and the task's handle when it names one. */
function originTags(job) {
  const origin = originOf(job, sourceNames());
  // A job added by hand is the usual case, so it reads as quiet words rather than a chip.
  if (!origin.sourceId) return [{ text: origin.label, kind: 'quiet' }];
  return [origin.label, origin.ref ? { text: origin.ref, kind: 'ref' } : null];
}

function latestEvents(job, now) {
  const events = (state.eventsByJob.get(job.id) || []).slice().sort((a, b) => (Number(b.ts) - Number(a.ts)) || (Number(b.seq) - Number(a.seq)));
  const shown = storyEvents(events).slice(0, state.config.page.pane_event_count || 3);
  if (!shown.length) return null;
  return el('section', { class: 'says' },
    el('h3', {}, 'Latest'),
    el('ul', { class: 'latest' }, shown.map((event) => {
      const words = describeEvent(event);
      const rest = words.code || words.quote || words.detail;
      return el('li', { dataset: { tone: words.tone || undefined, key: `ev:${event.seq}` } },
        el('span', { class: 'ev-what' }, el('b', { text: words.label }), rest ? ` ${rest}` : ''),
        el('time', { text: ago(event.ts, now) }));
    })));
}

/** The pane's row of buttons. `item` is the task or job, when it can be talked through first. */
function action(label, run, disabled, note, { armed = false, item = null } = {}) {
  const words = [item && pickedWords(detailsPicked(item)), note].filter(Boolean).join(' ');
  return el('div', { class: 'pane-foot', dataset: { key: 'action:' + label } },
    words ? el('span', { class: armed ? 'armed-note' : 'label', role: armed ? 'status' : null, text: words }) : null,
    el('div', { class: 'action-buttons' }, item && discussButton(item),
      label ? el('button', { type: 'button', class: 'button primary', disabled, dataset: { armed: armed || undefined },
        text: label, on: { click: run } }) : null));
}

function finishing(job) {
  const refs = tickedAtFirst(job, 'merge');
  return refs.length ? ' Merging it finishes ' + refs.join(', ') + '.' : '';
}

/** What a result comes to, before it is opened: how much changed, and what the checks found. */
function resultSays(job) {
  const change = changeFacts(job.change);
  if (!['in_review', 'pr_open'].includes(job.status) || !change) return null;
  const stops = job.packet?.accept_blockers || [];
  return el('section', { class: 'says', dataset: { key: 'result' } },
    el('h3', {}, 'Result', tags([change.files, change.lines])),
    job.graph_version && job.packet ? el('p', { class: 'result', dataset: { tone: stops.length ? 'bad' : 'good' }, text: stops[0] || 'A second agent found every point met.' })
      : el('p', { class: 'quiet', text: 'No second agent checked this work.' }),
    job.packet?.summary ? el('p', { text: excerpt(job.packet.summary, 260) }) : null,
    change.sensitive ? el('p', { class: 'result-warning', text: runsItself(change.sensitive) + '. Read ' + (change.sensitive === 1 ? 'it' : 'them') + ' first.' }) : null);
}

function jobAction(job) {
  const waits = waitsFor(job);
  if (waits === 'plan') return planButtons(job, planOf(job));
  if (waits === 'begin' && job.preflight?.held) return action('Review hold', () => openJob(job.id), false, '', { item: job });
  if (waits === 'begin') return action(isResearch(job) ? 'Release research' : 'Release run', () => release(job.id), jobBusy(state.releasing, job.id),
    isResearch(job) ? 'Starts read-only research.' : 'Queues one coding run. ' + YOU_READ_IT, { item: job });
  if (waits === 'read') {
    const [label, note] = job.openActions ? ['Your part', ''] : job.status === 'in_review'
      ? ['Read the change', 'You choose there what becomes of it.'] : ['Open the report', ''];
    return action(label, () => openJob(job.id), false, note);
  }
  if (waits !== 'merge') return null;
  if (inTheWay(job).length) return stoppedAction(job);
  const look = mergeNeedsLook(job);
  if (look) return action('Open it', () => openJob(job.id), false, look);
  const armed = state.armed?.id === job.id && state.armed.headSha === job.head_sha;
  return action(armed ? 'Confirm merge' : 'Merge', () => merge(job.id), jobBusy(state.merging, job.id),
    armed ? 'Press again within ' + MERGE_ARMED_SECONDS + ' s to merge at ' + shortCommit(job.head_sha) + '. This cannot be undone.'
      : 'You accepted commit ' + shortCommit(job.head_sha) + '.' + finishing(job), { armed });
}

/** In place of Merge, what deals with the thing that stops it: the same presses as on Needs attention. */
function stoppedAction(job) {
  const known = parts.attention?.forJob(job.id);
  if (!known) return action('Open it', () => openJob(job.id), false, 'It can merge once this is dealt with.');
  return el('div', { class: 'pane-foot', dataset: { key: 'stopped:' + job.id } },
    el('span', { class: known.waiting ? 'armed-note' : 'label', role: known.waiting ? 'status' : null, text: known.waiting || known.next }),
    known.refused ? el('p', { class: 'form-error', role: 'alert', text: known.refused }) : null, known.reason,
    el('div', { class: 'action-buttons' }, el('a', { class: 'button', href: '#job=' + job.id, text: 'Open job' }), known.buttons));
}

/** When GitHub was last read, and what is only to be waited for. */
function lookSays(job, now) {
  const stops = stopsOf(job);
  if (!stops.length) return null;
  const waited = stops.filter((one) => !inTheWay(job).includes(one));
  return el('section', { class: 'says', dataset: { key: 'look' } }, waited.map((one) => el('p', { class: 'pane-note', text: one.text })),
    el('p', { class: 'quiet', text: `Read from GitHub ${ago(job.merge_look.looked_at, now)}.` }));
}

function approvalInspector(item, now, info) {
  const { approval, job } = item;
  const category = categoryOf(item);
  const stamp = new Date(approval.ts * 1000).toLocaleString();
  return el('div', { class: 'pane-inner', dataset: { key: keyOf(item) } },
    el('div', { class: 'inspector' },
      el('header', { class: 'pane-head' },
        el('div', { class: 'eyebrow' },
          el('span', { class: 'type', dataset: { approved: 'true' } }, icon('check'), 'Started by triage'),
          job ? el('a', { href: '#job=' + job.id }, 'Open job', icon('open', 15)) : null),
        el('h2', { text: item.title }),
        el('div', { class: 'pick-meta' },
          el('span', { text: category.label, title: category.reason }), el('span', { text: item.task_ref }),
          item.repo ? el('span', { text: item.repo }) : null)),
      decisionSummary(info),
      el('section', { class: 'says' }, el('h3', {}, 'Approval recorded'),
        el('p', { text: [approval.actor && 'Recorded by ' + approval.actor, stamp].filter(Boolean).join(' · ') })),
      triageSays(info.triage),
      job ? el('section', { class: 'says' }, el('h3', {}, 'Current job'), el('p', { text: jobPhrase(job) })) : null,
      job ? more('Recent activity', latestEvents(job, now)) : null));
}

function inspectorStatus(item) {
  if (item.status === 'reported') return ['plan', 'Plan pending approval'];
  if (item.status === 'held' && item.preflight?.held) return ['lock', 'Held by its check'];
  if (item.id) return ['task', recoveryWords(item) || jobPhrase(item)];
  return item.can_start ? ['approve', 'Pending your approval'] : ['lock', 'Can’t be started now'];
}

export function inspector(item, now, model) {
  const { lookup } = model;
  const info = lookup(item);
  if (item.approval) return approvalInspector(item, now, info);
  const job = Boolean(item.id);
  const plan = item.status === 'reported';
  const task = job ? taskOf(item) : item;
  const idea = isIdea(item);
  const category = !job || plan ? model.typeOf(item) : null;
  const prior = !job && model.prior.get(item.ref);
  const [badge, label] = idea ? ['idea', 'Idea'] : inspectorStatus(item);
  const title = el('header', { class: 'pane-head' },
    el('div', { class: 'eyebrow' },
      el('span', { class: 'type', dataset: { kind: badge } }, icon(badge, 15), label),
      job ? el('span', { class: 'report-links' },
        el('a', { href: '#job=' + item.id }, plan ? 'Full report' : 'Open job', icon('open', 15)),
        plan && planOf(item)?.blockCount ? el('button', { type: 'button', class: 'flow-icon',
          title: 'Expand consolidation', 'aria-label': 'Expand consolidation', on: { click: () => openFlow(item.id) } }, icon('expand', 16)) : null) : el('span', { class: 'report-links' }, finishButton(task), declineButton(task))),
    el('h2', { title: item.title, text: state.reports.get(item.id)?.brief?.title || displayTitle(item) }),
    el('div', { class: 'pick-meta' }, item.repo ? el('span', {}, icon('repo', 15), item.repo) : null,
      category ? el('span', { text: category.label, title: category.reason }) : null,
      !job ? el('span', { text: task.source_name + ' · ' + task.own_ref }) : null,
      item.updated_at ? el('span', { text: ago(item.updated_at, now) }) : null));
  const body = [title];
  if (prior) body.push(el('p', { class: 'pane-note' }, prior.note || 'The last run failed.', ' ', el('a', { href: '#job=' + prior.id }, 'Open the failed run')));
  if (job) {
    const stops = blockers(item);
    if (stops.length) body.push(el('section', { class: 'says', dataset: { key: 'blockers' } }, el('h3', {}, 'In the way'),
      stops.map((text) => el('p', { class: 'pane-note', text }))));
    body.push(lookSays(item, now));
    const guidance = item.status === 'failed' ? item.note : item.recovery?.guidance;
    if (guidance) body.push(el('section', { class: 'says', dataset: { key: 'recovery' } }, el('h3', {}, 'What happened'), el('p', { text: guidance })));
  }
  const known = task && finishedWork({ task, job: job ? item : null, now, armed: state.doneArmed === task.ref, busy: taskBusy(task.ref), onClose: () => closeDone(task.ref) });
  if (known) body.push(known);
  const breakdown = job && taskBreakdown(item, lookup);
  if (breakdown) body.push(breakdown);
  if (!isResearch(item) && (!breakdown || info.triage)) body.push(decisionSummary(info));
  if (category?.label === 'Unsure') body.push(el('p', { class: 'pane-note', text: category.reason }));
  let foot = null;
  if (isResearch(item)) {
    body.push(researchContext(item, true));
    if (!plan) body.push(more('Research order', markdownView(item.prompt || '', { exact: true })));
  } else {
    if (task) {
      if (task.outcome && task.outcome.trim() !== item.title) body.push(el('p', { class: 'outcome', text: excerpt(task.outcome) }));
      for (const words of [!job && task.why_not, changedWords(task), problemWords(task)]) if (words) body.push(el('p', { class: 'pane-note', text: words }));
      if (task.why) body.push(el('p', { class: 'why-now' }, el('b', {}, 'Why it matters'), excerpt(task.why, 150)));
      body.push(more('Task details', tags([stageWord(task), whoseWord(task), task.kind]), taskSays(task)));
      if (task.reading.length) body.push(more('Related notes', readingSays(task, now)));
    }
    if (job) {
      const missing = noMachineHas(item, state.workers);
      if (missing) body.push(el('p', { class: 'pane-note', dataset: { tone: 'bad' }, text: missing }));
      body.push(resultSays(item));
      body.push(fixSays(item, state.jobs));
      const fromPlan = blockContext(item);
      if (fromPlan.length) body.push(more('Parent plan', fromPlan));
      if (!task && item.prompt) {
        const lead = item.prompt.split('\n').map(line => line.trim()).find(line => line && !line.startsWith('#') && line !== item.title);
        if (lead) body.push(markdownView(lead.length > 220 ? lead.slice(0, 217) + '…' : lead));
      }
      body.push(more('Work order', tags(originTags(item)), markdownView(item.prompt || '', { exact: true })));
    } else if (task.can_start) {
      foot = action('Approve and run', () => approveTask(task.ref), taskBusy(task.ref),
        (idea ? 'Starts the work: queues' : 'Queues') + ' one run. ' + YOU_READ_IT, { item: task });
    } else if (discussable(item)) {
      foot = action('', null, false, '', { item });
    }
    const verdict = triageSays(info.triage);
    if (verdict && verdictOf(info.triage.event).faith === 'low') body.push(verdict);
    const read = !job && readSays(item);
    body.push(more('Decision details', read, verdict && verdictOf(info.triage.event).faith !== 'low' ? verdict : null));
  }
  if (job) {
    const recent = latestEvents(item, now);
    body.push(state.view === 'work' || item.status === 'failed' ? recent : more('Recent activity', recent));
    foot = jobAction(item);
  }
  return el('div', { class: 'pane-inner', dataset: { key: keyOf(item) } }, el('div', { class: 'inspector' }, body), foot);
}
