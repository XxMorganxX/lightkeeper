import { byId, el } from './dom.js';
import { visibleText } from './visible_text.js';
import { icon } from './icons.js';
import { quantity } from './dashboard.js';
import { selectionRange, selectionLabel, merges as endsInMerge, holdOneAnother, declineDecision, checkDecision } from './today_selection.js';
import { createBatchQueue, queueWords } from './batch_queue.js';
import { handOver } from './batch_failures.js';

// Keep the inspector independent of the checked rows. Read keys from the
// rendered list so a range never sweeps in filtered or collapsed items.
export function createTodayBatch({ current, redraw, repaint, refresh, api, reportFailure }) {
  const chosen = new Map();
  let anchor = null;
  // A late failure may only restore the selection that confirmed its own batch.
  let selection = 0;
  let page = 'today';
  // The one window shows either the confirmation being read or the queue of confirmed batches.
  let view = 'preview';
  const dialog = byId('selection-dialog');
  const cancel = byId('selection-cancel');
  const confirm = byId('selection-confirm');
  const summary = byId('selection-summary');
  const warning = byId('selection-warning');
  const list = byId('selection-actions');
  const chip = byId('batch-chip');
  const all = byId('select-visible');
  const approve = byId('selection-approve');
  const remove = byId('selection-delete');
  const bar = byId('selection-bar');
  const queue = byId('queue');
  const source = byId('source-list');

  const batches = createBatchQueue({ refresh, api, reportFailure, onChange: drawQueue, onSettled: settled });

  function setPage(name) {
    if (page === name && name !== 'source') return;
    clear();
    page = name;
    bar.hidden = true;
    (page === 'source' ? source : queue).before(bar);
  }

  // What may be chosen on the page that is open. Today starts, approves and declines. Review & merge
  // merges what you accepted before, and accepts and merges a result that nothing has to be read on first.
  function allowed(row) {
    if (!row) return false;
    if (page === 'merges') return !row.skip && endsInMerge(row.action);
    if (row.revision && row.key.startsWith('task:')) return page === 'today' || page === 'source';
    return page === 'today' && !row.skip && ['task', 'release', 'plan'].includes(row.action);
  }

  function visibleRows() {
    // Chromium can lay out content inside closed details without painting it.
    return [...queue.querySelectorAll('.pick')].filter(row => !row.closest('details:not([open]), [hidden]'));
  }

  function visible() {
    const root = page === 'source' ? source : queue;
    return [...root.querySelectorAll('.pick-check')]
      .filter(box => !box.disabled && !box.closest('details:not([open]), [hidden]') && !batches.holds(box.dataset.key))
      .map(box => box.dataset.key);
  }

  // Select all never picks up ideas: starting one is a decision of its own.
  function sweep() {
    return visible().filter(key => !chosenIsIdea(key));
  }

  const chosenIsIdea = key => key.startsWith('task:') && current(key)?.idea;

  function select(keys, bulk = false) {
    for (const key of keys) {
      if (chosen.has(key) || batches.holds(key)) continue;
      const row = current(key);
      if (allowed(row) && !(bulk && row.idea)) chosen.set(key, row);
    }
  }

  function pick(key, event, toggle = false) {
    if (event.shiftKey) {
      selection++;
      const keys = sweep();
      if (!keys.includes(anchor)) anchor = key;
      select(selectionRange(keys, anchor, key), true);
    } else {
      anchor = key;
      if (!toggle && !event.metaKey && !event.ctrlKey) return false;
      selection++;
      if (!chosen.delete(key)) select([key]);
    }
    redraw();
    return true;
  }

  function checkbox(key, title) {
    return el('button', { type: 'button', class: 'pick-check', dataset: { key }, role: 'checkbox',
      'aria-checked': String(chosen.has(key)), 'aria-label': 'Select ' + title, disabled: batches.holds(key),
      on: { click: event => pick(key, event, true) } }, icon('check', 14));
  }

  function update() {
    const keys = sweep();
    const count = keys.filter(key => chosen.has(key)).length;
    all.disabled = !keys.length;
    all.checked = keys.length > 0 && count === keys.length;
    all.indeterminate = count > 0 && count < keys.length;
    all.hidden = !keys.length;
    bar.hidden = !chosen.size && !keys.length;
    const label = byId('selection-count');
    label.textContent = chosen.size ? chosen.size + ' selected' : 'Select all eligible';
    const shown = visible().filter(key => chosen.has(key)).length;
    if (chosen.size > shown) label.textContent += ' · ' + (chosen.size - shown) + ' outside this view';
    byId('selection-hint').hidden = Boolean(chosen.size);
    byId('selection-clear').hidden = !chosen.size;
    const selected = [...chosen.values()];
    remove.hidden = !selected.some(row => row.revision);
    const rows = selected.filter(row => !row.skip);
    approve.hidden = page === 'source' || !chosen.size || (!rows.length && !remove.hidden);
    approve.textContent = selectionLabel(rows);
  }

  function clear() {
    chosen.clear();
    anchor = null;
    selection++;
    if (view === 'preview' && dialog.open) dialog.close();
  }

  function line(row, outcome, message) {
    return el('li', { dataset: { outcome } },
      el('strong', { text: row.title }), el('span', { text: row.detail }),
      row.skip ? null : el('b', { text: row.label, title: row.head }), el('span', { class: 'batch-result', text: message }));
  }

  function preview(declining) {
    if (!chosen.size || dialog.open || (page === 'source' && !declining) || (page === 'merges' && declining)) return;
    const snapshot = selection;
    view = 'preview';
    const read = declining ? key => declineDecision(current(key)) : current;
    const rows = [...chosen.values()].map(row => checkDecision(declining ? { ...declineDecision(row), original: row } : row, read(row.key)));
    const ready = rows.filter(row => !row.skip);
    const merging = ready.filter(row => endsInMerge(row.action));
    const merges = merging.length;
    const accepts = merging.filter(row => row.action === 'accept').length;
    const finishes = merging.flatMap(row => row.body.refs || []);
    const related = holdOneAnother(merging);
    byId('selection-title').textContent = !ready.length ? 'No actions available'
      : declining ? 'Decline ' + quantity(ready.length, 'task') + '?' : 'Confirm selected actions';
    const outside = rows.length - visible().filter(key => chosen.has(key)).length;
    summary.textContent = rows.length + ' selected' + (outside ? ' (' + outside + ' outside this view)' : '')
      + ' · ' + ready.length + ' ready · ' + (rows.length - ready.length) + ' skipped';
    warning.hidden = !merges && !(declining && ready.length);
    warning.textContent = [
      declining ? 'They go to the Trash, and their source is told. You can restore them until you empty the Trash.' : '',
      accepts ? 'This accepts ' + quantity(accepts, 'result') + ' without showing the change here. Open any you have not read.' : '',
      merges > accepts ? 'You accepted ' + (accepts ? 'the other ' + (merges - accepts) : merges === 1 ? 'this one' : 'these') + ' before.' : '',
      merges ? 'Merging ' + quantity(merges, accepts ? 'change' : 'pull request') + ' cannot be undone.' : '',
      merges ? (finishes.length ? 'It finishes ' + finishes.join(', ') + '.' : 'No task is marked done by it.') : '',
      related ? 'Checked work can only be merged into the branch it was checked on, and a merge moves that branch. So some of these may be left as they are, each with its reason.' : '',
    ].filter(Boolean).join(' ');
    if (batches.running && ready.length) summary.textContent += ' · Starts after the actions already in progress';
    list.replaceChildren(...rows.map(row => line(row, row.skip ? 'skip' : 'waiting', row.skip ? 'Skipped · ' + row.skip : '')));
    cancel.textContent = ready.length ? 'Cancel' : 'Done';
    confirm.hidden = !ready.length;
    confirm.className = declining ? 'button danger solid' : 'button primary';
    confirm.textContent = declining ? 'Decline ' + quantity(ready.length, 'task')
      : merges ? (accepts ? 'Accept and merge ' : 'Merge ') + (related ? 'up to ' : '') + quantity(merges, accepts ? 'change' : 'pull request') + (ready.length > merges ? ' + ' + quantity(ready.length - merges, 'action') : '')
      : 'Confirm ' + quantity(ready.length, 'action');
    confirm.onclick = () => { if (snapshot === selection && ready.length) submit(rows, read); };
    dialog.showModal();
    list.scrollTop = 0;
  }

  // Confirmed rows leave the selection for the queue, which goes on whether this window is open or not.
  function submit(rows, read) {
    if (!dialog.open || view !== 'preview') return;
    for (const row of rows) if (!row.skip) chosen.delete(row.key);
    anchor = null;
    selection++;
    view = 'queue';
    void batches.add(rows.map(row => ({ ...row, selection })), read);
    repaint();
    list.scrollTop = 0;
    cancel.focus();
  }

  // What did not go through is selected again, unless the user has begun another selection since.
  function settled(entries) {
    for (const { row, counted, outcome } of entries) {
      if (!counted || outcome === 'done' || selection !== row.selection) continue;
      const latest = current(row.key);
      if (allowed(latest)) chosen.set(row.key, row.original || row);
    }
    repaint();
    void handOverFailures(entries);
  }

  // The merges that failed go to one session by themselves. The window may be closed.
  async function handOverFailures(entries) {
    if (!await handOver(entries, { api, reportFailure })) return;
    for (const { row, handed } of entries) if (handed) chosen.delete(row.key);
    drawQueue();
    await refresh().catch(() => false);
    repaint();
  }

  function drawQueue() {
    const words = queueWords(batches);
    chip.hidden = !batches.entries.length;
    chip.dataset.tone = words.tone;
    byId('batch-chip-words').textContent = words.short;
    byId('batch-chip-now').textContent = visibleText(words.title);
    const progress = byId('batch-chip-progress');
    progress.hidden = !batches.running;
    progress.max = words.total || 1;
    progress.value = words.over;
    if (view !== 'queue' || !dialog.open) return;
    byId('selection-title').textContent = batches.running ? 'Selected actions' : 'Selection results';
    if (summary.textContent !== words.line) summary.textContent = words.line;
    warning.hidden = true;
    confirm.hidden = true;
    cancel.textContent = batches.running ? 'Close' : 'Done';
    // Redrawn at every step, so the reader's place in a long list is kept.
    const place = list.scrollTop;
    list.replaceChildren(...batches.entries.map(({ row, outcome, message }) => line(row, outcome, message)));
    list.scrollTop = place;
  }

  function openQueue() {
    if (!batches.entries.length || dialog.open) return;
    view = 'queue';
    dialog.showModal();
    drawQueue();
    list.scrollTop = 0;
    list.querySelector('[data-outcome=pending]')?.scrollIntoView({ block: 'nearest' });
  }

  function setup() {
    all.addEventListener('change', () => {
      anchor = null;
      selection++;
      if (all.checked) select(sweep(), true);
      else for (const key of sweep()) chosen.delete(key);
      redraw();
    });
    queue.addEventListener('toggle', update, true);
    byId('selection-clear').addEventListener('click', () => { clear(); redraw(); });
    source.addEventListener('toggle', update, true);
    approve.addEventListener('click', () => preview(false));
    remove.addEventListener('click', () => preview(true));
    cancel.addEventListener('click', () => dialog.close());
    // Closing the results is having read them. Closing a queue still at work only puts the window away.
    dialog.addEventListener('close', () => { if (view === 'queue') batches.clear(); });
    chip.addEventListener('click', openQueue);
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && chosen.size && !document.querySelector('dialog[open]')
        && !byId('triage-chip').open && !event.target.closest('input, textarea')) {
        clear();
        redraw();
      }
    });
  }

  /** Whether a row can be chosen on the open page at all: a row that cannot shows no box. */
  const selectable = key => allowed(current(key));

  return { selectable, setup, holds: batches.holds, held: batches.held, setPage, update, checkbox, pick, clear,
    forget(key) { if (chosen.delete(key)) selection++; }, visibleRows, resetAnchor() { anchor = null; } };
}
