// Today: every run request in one list, what is in progress and what triage approved, and beside the list the
// thing that is selected. Review & merge (pages/merges.js) is drawn here too, from the same list and pane.
import { keepFresh } from '../core/refresh.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { planOf } from '../work/plan_reports.js';
import { todayModel } from '../work/today_model.js';
import { loadTriage, renderTriageLine, setUpTriageChip } from '../work/triage.js';
import { setUpBatch } from './today/batch.js';
import { updateClaudeRead } from './today/claude_read.js';
import { inspector } from './today/inspector.js';
import { queueRow } from './today/queue_row.js';
import { restoreTrace } from '../lib/consolidation.js';
import { keyOf } from '../lib/dashboard.js';
import { byId, el } from '../lib/dom.js';
import { nowSeconds } from '../lib/format.js';
import { icon } from '../lib/icons.js';
import { ideasSection } from '../lib/ideas.js';
import { morphChildren } from '../lib/reconcile.js';
import { liveSources, sourceState } from '../lib/source_words.js';
import { todayRows } from '../lib/today.js';
import { visibleText } from '../lib/visible_text.js';

export const onBoard = () => state.screen === 'today' || state.screen === 'merges';

export function changeQueue(view, selected = null) {
  parts.batch.resetAnchor();
  state.view = view;
  state.listFilter = '';
  state.selected = selected;
  state.planArmed = state.armed = null;
  byId('find-task').value = '';
  renderToday(true);
}

/** Today and Review & merge each keep what was selected and searched while the other is open. */
export function useBoard(name) {
  if (state.boardPage === name) return;
  const search = byId('find-task');
  const leaving = { view: state.view, selected: state.selected, listFilter: state.listFilter, query: search.value };
  const back = state.otherBoard;
  state.otherBoard = leaving;
  state.boardPage = name;
  Object.assign(state, { view: back.view, selected: back.selected, listFilter: back.listFilter, todaySignature: '' });
  search.value = back.query;
  state.armed = state.planArmed = null;
}

const HINTS = {
  blocked: 'These cannot be started now. Select one to see why.',
  agent: 'What triage started without you. Confidence is how sure it was.',
  ideas: 'Open questions and ideas that cannot be started as they are.',
  work: 'Jobs that run or wait for a machine.',
};
const LABELS = { merges: 'Results', needs: 'Run requests', work: 'In progress', agent: 'Agent approvals', blocked: 'Can’t be started now', ideas: 'Ideas and questions' };
const EMPTY = {
  merges: 'No result to read, and nothing to merge.',
  needs: 'No requests waiting to run.',
  work: 'No jobs running or queued.',
  agent: 'Triage has started nothing.',
  blocked: 'Every open task can be started.',
  ideas: 'No ideas or questions.',
};

function drawTools(model, view, choices) {
  const merges = view === 'merges';
  byId('today').dataset.page = merges ? 'merges' : 'today';
  byId('board-title').textContent = merges ? 'Review & merge' : 'Today';
  byId('board-lede').hidden = !merges;
  for (const id of ['queue-tabs', 'today-tools', 'today-date']) byId(id).hidden = merges;
  byId('merge-tabs').hidden = !merges;
  const search = byId('find-task');
  search.placeholder = merges ? 'Find a result, a repo or a pull request number' : 'Find a task or repo';
  byId('pane').setAttribute('aria-label', merges ? 'The selected result' : 'The selected task or job');
  const hint = byId('queue-hint');
  const words = HINTS[view] || '';
  hint.hidden = !words;
  if (hint.textContent !== words) hint.textContent = words;
  if (merges) {
    byId('list-filter').hidden = true;
    for (const button of byId('merge-tabs').querySelectorAll('button')) {
      const name = button.dataset.filter;
      button.setAttribute('aria-pressed', String(name === state.listFilter));
      button.querySelector('span').textContent = String(name ? choices.find((one) => one.value === name).rows.length : model.totals.merges);
    }
    return;
  }
  for (const button of byId('queue-tabs').querySelectorAll('button')) {
    const name = button.dataset.view;
    button.setAttribute('aria-pressed', String(name === view));
    button.querySelector('span').textContent = String(model.totals[name]);
    let warning = button.querySelector('em');
    if (name === 'work' && model.stalled) {
      if (!warning) { warning = el('em'); button.append(warning); }
      warning.textContent = model.stalled + ' stalled';
    } else warning?.remove();
  }
  const more = byId('more-lists');
  for (const option of more.options) if (option.value) option.textContent = `${LABELS[option.value]} (${model.totals[option.value]})`;
  more.value = ['blocked', 'ideas'].includes(view) ? view : '';
  more.classList.toggle('current', Boolean(more.value));
  const filter = byId('list-filter');
  const options = (category) => choices.filter((one) => Boolean(one.category) === category)
    .map((one) => el('option', { value: one.value, text: `${one.label} (${one.rows.length})`, disabled: !one.rows.length }));
  const categories = options(true);
  morphChildren(filter, [el('option', { value: '' }, view === 'needs' ? 'All requests' : view === 'work' ? 'All runs' : 'All types of work'),
    ...options(false), ...(categories.length ? [el('optgroup', { label: 'Type of work' }, categories)] : [])]);
  filter.hidden = !choices.length;
  filter.value = state.listFilter;
  filter.classList.toggle('current', Boolean(filter.value));
}

export function renderToday(force = false) {
  if (!onBoard()) return;
  const now = nowSeconds();
  const merges = state.screen === 'merges';
  if (!merges && !state.view) state.view = 'needs';
  const view = merges ? 'merges' : state.view;
  const query = byId('find-task').value;
  const model = todayModel();
  const { sections, rows, choices, filter } = todayRows(model, view, state.listFilter, query, planOf);
  if (state.boardLoaded) state.listFilter = filter;
  const selected = rows.find((item) => keyOf(item) === state.selected) || rows[0];
  const key = selected ? keyOf(selected) : null;
  if (state.selected !== key && !state.flow) state.planArmed = state.armed = null;
  // What was asked for by a link is kept until the lists that hold it are read.
  if (state.boardLoaded && state.sourcesLoaded) state.selected = key;
  const signature = JSON.stringify([selected?.id && parts.attention?.forJob(selected.id)?.drawn, state.boardLoaded, state.sourcesLoaded, view, filter, query, state.jobs, state.tasks, state.sources, state.sourcesError, key,
    model.lists.needs.flatMap((section) => section.items).map(keyOf), Math.floor(now / state.config.page.clock_tick_seconds), state.doneArmed,
    [...state.releasing], [...state.sending], [...state.merging], state.armed, state.lastSeq, state.triage, state.triageArmed, state.settingTriage,
    state.triageDecisions.length, state.taskApprovals.length, state.researchEvents.length, [...state.reports.values()].map((r) => r.state), [...state.planning], [...state.dismissing],
    state.planArmed, parts.batch.held(), parts.discussions.mark()]);
  if (!force && signature === state.todaySignature) return;
  state.todaySignature = signature;
  drawTools(model, view, choices);
  updateClaudeRead();
  renderTriageLine(now);
  byId('today-date').textContent = new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' });
  const trouble = merges ? [] : [state.sourcesError && 'The tasks of your sources could not be read again. ' + state.sourcesError,
    ...liveSources(state.sources).filter((one) => sourceState(one).dot === 'bad').map((one) => one.name + ': ' + one.detail)].filter(Boolean);
  byId('ready-note').hidden = !trouble.length;
  byId('ready-note').textContent = visibleText(trouble.join(' '));
  const row = (item) => queueRow(item, now, model, view);
  const nodes = [];
  if (view === 'ideas') {
    const section = ideasSection(rows, row);
    if (section) nodes.push(section);
  } else {
    for (const { label, category, items } of sections) {
      const list = el('ol', { class: 'picks', dataset: { key: view }, 'aria-label': LABELS[view] + (label ? ', ' + label : '') }, items.map(row));
      nodes.push(category || label ? el('section', { class: 'bundle', dataset: { key: view + ':' + label } },
        el('h2', {}, label, el('span', { class: 'num', text: String(items.length) })), list) : list);
    }
  }
  if (!rows.length) {
    const loading = !state.boardLoaded || (!merges && !state.sourcesLoaded);
    nodes.push(el('p', { class: 'empty', dataset: { key: 'empty' }, text: loading ? 'Loading work…' : query.trim() || filter ? 'No matches in this list.' : EMPTY[view] }));
  }
  if (view === 'needs' && state.boardLoaded && !query.trim() && !filter && rows.filter((item) => !item.id).length > 1 && !model.lists.needs.some((s) => s.items.some((i) => i.status === 'reported'))) {
    nodes.unshift(el('a', { class: 'candidate-link', href: '#scouts' }, icon('plan', 17), el('span', {}, 'Consolidation candidates'), icon('next', 15)));
  }
  morphChildren(byId('queue'), nodes);
  parts.batch.update();
  const pane = byId('pane');
  pane.hidden = !selected;
  const content = byId('pane-content');
  if (selected?.kind === 'lake') parts.taskLake.renderQueuePane(content, selected);
  else {
    const node = !selected ? null : selected.proposal ? parts.scouts.proposalPane(selected.proposal.n) : inspector(selected, now, model);
    morphChildren(content, node ? [node] : []);
  }
  restoreTrace(pane);
}

function setUp() {
  setUpBatch();
  setUpTriageChip();
  byId('find-task').closest('.search').prepend(icon('find'));
  byId('more-lists').addEventListener('change', (event) => changeQueue(event.target.value));
  byId('list-filter').addEventListener('change', (event) => {
    state.listFilter = event.target.value;
    parts.batch.resetAnchor();
    renderToday(true);
  });
  for (const button of byId('queue-tabs').querySelectorAll('button')) {
    button.prepend(icon(button.dataset.view === 'needs' ? 'today' : button.dataset.view === 'agent' ? 'approve' : 'work', 18));
    button.addEventListener('click', () => changeQueue(button.dataset.view));
  }
  for (const button of byId('merge-tabs').querySelectorAll('button')) {
    button.addEventListener('click', () => {
      state.listFilter = button.dataset.filter;
      parts.batch.resetAnchor();
      renderToday(true);
    });
  }
  byId('back-to-list').addEventListener('click', () => {
    const selected = byId('queue').querySelector('.pick[aria-current=true]') || byId('find-task');
    selected.focus({ preventScroll: true });
    selected.scrollIntoView({ block: 'center' });
  });
  byId('find-task').addEventListener('input', () => { parts.batch.resetAnchor(); renderToday(true); });
  byId('queue').addEventListener('keydown', (event) => {
    if (!['ArrowUp', 'ArrowDown'].includes(event.key) || !event.target.closest('.pick')) return;
    const rows = parts.batch.visibleRows();
    const next = rows[rows.indexOf(event.target.closest('.pick')) + (event.key === 'ArrowUp' ? -1 : 1)];
    event.preventDefault();
    if (next) {
      next.focus();
      next.dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: event.shiftKey }));
    }
  });
}

// `#task=<source>:<ref>` opens Today on that task. The lists may not be read yet: the choice waits for them.
function openNamed(part) {
  let ref = null;
  try { ref = decodeURIComponent(part); } catch { return; }
  state.view = 'needs';
  state.listFilter = '';
  state.selected = 'task:' + ref;
  state.todaySignature = '';
  if (state.boardLoaded && state.sourcesLoaded && !state.tasks.some((task) => task.ref === ref)) toast('This task is no longer listed.');
}

export default {
  name: 'today',
  address: /^#(?:today|task=([^]{1,300}))$/,
  nav: { label: 'Today', count: true, group: 'move' },
  setUp,
  arrive(part) {
    useBoard('today');
    if (part) openNamed(part);
  },
  start: () => keepFresh(loadTriage, state.config.page.jobs_refresh_seconds),
  draw: renderToday,
};
