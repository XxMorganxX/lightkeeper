// One row of a list on Today or on Review & merge.
import { parts, state } from '../../core/state.js';
import { planOf } from '../../work/plan_reports.js';
import { detailsPicked } from '../../work/talks.js';
import { renderToday } from '../today.js';
import { readGroupOf } from './claude_read.js';
import { changeFacts, runsItself } from '../../lib/accepting.js';
import { displayTitle, keyOf, quantity } from '../../lib/dashboard.js';
import { detailCount } from '../../lib/discussion_words.js';
import { byId, el } from '../../lib/dom.js';
import { ago, repoName, shortDuration, statusLabel } from '../../lib/format.js';
import { icon } from '../../lib/icons.js';
import { ideaWord, isIdea } from '../../lib/ideas.js';
import { isStalled } from '../../lib/job_states.js';
import { jobMeta, noMachineHas, prLabel, recoveryWords } from '../../lib/job_words.js';
import { isResearch } from '../../lib/research_view.js';
import { liveSources } from '../../lib/source_words.js';
import { voiceTag } from '../../lib/task_lake_page.js';
import { nextStep } from '../../lib/today.js';
import { verdictOf } from '../../lib/triage_decisions.js';
import { whoseWord, stageWord } from '../../lib/waiting_tasks.js';

function select(key) {
  if (state.selected !== key && !state.flow) state.planArmed = state.armed = null;
  state.selected = key;
  renderToday(true);
  if (window.matchMedia('(max-width: 860px)').matches) byId('pane').scrollIntoView({ block: 'start' });
}

function kindOf(item, view) {
  if (item.kind === 'lake') return 'lake';
  if (item.proposal) return 'approve';
  if (isIdea(item)) return 'idea';
  if (item.approval) return item.confirmed ? 'check' : 'log';
  if (item.status === 'reported') return 'plan';
  if (['in_review', 'pr_open'].includes(item.status)) return 'review';
  if (item.status === 'held' && item.preflight?.held) return 'lock';
  if (isResearch(item)) return 'research';
  if (item.status === 'failed') return 'failed';
  if (view === 'work') return 'work';
  if (item.status === 'held') return 'begin';
  return item.can_start ? 'approve' : 'task';
}

function badge(status) {
  return status ? el('span', { class: 'approval-badge', title: status.detail, dataset: { approval: status.kind }, text: status.label }) : null;
}

function factsOf(item, now, model, view) {
  if (item.kind === 'lake') return [item.detail];
  if (item.proposal) return [item.repo ? el('span', { title: item.repo }, icon('repo', 14), repoName(item.repo)) : item.proposal.ref, ...(parts.scouts?.rankFacts(item.proposal) || [])];
  const facts = [voiceTag(item), item.repo ? el('span', { title: item.repo }, icon('repo', 14), repoName(item.repo)) : null];
  if (item.approval) {
    facts.push(item.job ? statusLabel(item.job) : item.own_ref, ago(item.approval.ts, now));
  } else if (item.status === 'reported') {
    const report = planOf(item);
    if (report) facts.push(el('span', {}, quantity(report.ticketCount, 'task'), icon('arrow', 14), quantity(report.blockCount, 'run')));
    else facts.push(state.reports.get(item.id)?.state === 'error' ? 'Report unavailable' : 'Loading report…');
  } else if (isIdea(item)) {
    facts.push(item.can_start ? 'Idea' : ideaWord(item));
  } else if (view === 'work') {
    const meta = jobMeta(item);
    if (recoveryWords(item) && !isStalled(item)) facts.push(recoveryWords(item));
    if (item.execution) facts.push(item.execution.node.replaceAll('_', ' ') + ' · $' + item.execution.cost_usd.toFixed(2) +
      (item.execution.repairs ? ' · Repairs ' + item.execution.repairs : ''));
    facts.push(meta.machine, meta.clock ? el('span', { dataset: { since: String(item.started_at) }, text: shortDuration(now - item.started_at) }) : meta.word);
  } else if (view === 'merges') {
    const change = changeFacts(item.change);
    facts.push(statusLabel(item), prLabel(item), change && change.files + ', ' + change.lines, change?.sensitive ? runsItself(change.sensitive) : null, item.machine);
  } else {
    const group = !item.id && readGroupOf(item);
    if (view === 'blocked') facts.push(whoseWord(item) || stageWord(item));
    else if (group?.word && !model.lookup(item).triage) facts.push(group.key === 'separate' ? 'Run separately' : group.word);
    else if (item.updated_at) facts.push(ago(item.updated_at, now));
  }
  if (!item.id && !item.approval && liveSources(state.sources).length > 1) facts.push(item.source_name);
  return facts;
}

export function queueRow(item, now, model, view) {
  const key = keyOf(item);
  const plain = item.proposal || item.kind === 'lake';
  const { triage } = plain ? {} : model.lookup(item);
  const facts = factsOf(item, now, model, view);
  if (view === 'needs' || view === 'merges') facts.unshift(el('span', { class: 'next-step', text: nextStep(item) }));
  if (!item.id && model.prior.has(item.ref)) facts.push('Last run failed');
  if (!plain && noMachineHas(item, state.workers)) facts.push(el('span', { class: 'fact-bad', text: 'No machine has this repo' }));
  if (item.problem) facts.push(el('span', { class: 'fact-bad', text: 'Its source reports a problem' }));
  const picked = item.approval || plain ? 0 : detailsPicked(item);
  if (picked) facts.push(detailCount(picked) + ' picked');
  const status = item.approval ? null : model.status.get(item);
  const recommendation = view !== 'merges' && triage && [triage.verdict, triage.score && triage.score + ' confident'].filter(Boolean).join(' · ');
  const title = state.reports.get(item.id)?.brief?.title || displayTitle(item);
  // Ideas and questions start one at a time; proposals, plans of the lake and history have no selection.
  const selectable = !plain && !item.approval && !['work', 'agent', 'ideas'].includes(view) && (parts.batch.selectable(key) || parts.batch.holds(key));
  return el('li', { dataset: { key } },
    selectable ? parts.batch.checkbox(key, title) : null,
    el('button', { class: 'pick', type: 'button', 'aria-current': String(state.selected === key),
      dataset: { kind: kindOf(item, view), stalled: isStalled(item) || undefined },
      on: { click: (event) => { if (selectable && parts.batch.pick(key, event)) return; select(key); } } },
      el('span', { class: 'tile' }, icon(item.proposal ? 'agents' : kindOf(item, view), 19)),
      el('span', { class: 'pick-label' },
        el('span', { class: 'pick-title', title: item.title, text: title }),
        el('span', { class: 'pick-meta' }, facts.filter(Boolean).map((f) => el('span', {}, f))),
        status || recommendation ? el('span', { class: 'approval-line' }, badge(status),
          recommendation ? el('span', { class: 'pick-decision', title: triage.event.detail.reason,
            dataset: { faith: verdictOf(triage.event).faith }, text: recommendation }) : null) : null),
      icon('next', 16)));
}
