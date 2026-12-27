// The trace of a job, newest first under the lamp (SPEC, The page). Events are append-only (SPEC, The trace), so each
// one's row is drawn once and kept: an opened row stays open while the run goes on.
import { el } from '../dom.js';
import { clockMinutes, clockTime, fullTime, nowSeconds, statusLabel, statusTone, ago } from '../format.js';
import { isStalled } from '../job_states.js';
import { roundNumber } from '../job_words.js';
import { morphChildren, placeChildren } from '../reconcile.js';
import { describeEvent, foldRepeats, storyEvents } from '../trace_words.js';

// What the lamp row says under a job's status when nothing is happening to it.
const WAITS_ON = {
  held: 'waits for release',
  queued: 'waits for a machine',
  in_review: 'waits for you to read it',
  pr_open: 'waits for you to merge it',
  reported: 'its plan waits for your approval',
};

// A run is called quiet once its last event is this old.
const QUIET_AFTER_SECONDS = 60;

export function prettyJson(value) {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** @param {{view: object}} room The job page. `view` is the job that is shown now (lib/lantern.js). */
export function createTrace(room) {
  function traceItem(event) {
    const words = describeEvent(event);
    const detail = event.detail && typeof event.detail === 'object' && Object.keys(event.detail).length ? event.detail : null;
    const who = event.actor ? `${event.actor}${event.actor_role ? ` (${event.actor_role})` : ''}` : 'unknown';
    // One short line; opening it shows the whole record, so nothing in the trace is out of reach.
    return el('li', { class: 'ev', dataset: { tone: words.tone || undefined, seq: String(event.seq) } },
      el('time', { title: fullTime(event.ts), text: clockTime(event.ts) }),
      el('i', { class: 'seg', 'aria-hidden': 'true' }),
      el('details', { class: 'what' },
        el('summary', {},
          el('b', { text: words.label }),
          words.code ? el('code', { text: words.code }) : null,
          words.quote ? el('q', { text: words.quote }) : null,
          words.detail ? el('span', { text: words.detail }) : null),
        el('dl', { class: 'audit' },
          el('dt', { text: 'Event' }), el('dd', {}, el('code', { text: `${event.kind} #${event.seq}` })),
          el('dt', { text: 'By' }), el('dd', { text: event.machine ? `${who} on ${event.machine}` : who }),
          el('dt', { text: 'Round' }), el('dd', { text: `${roundNumber(event.round)}, attempt ${event.attempt ?? '?'}` }),
          el('dt', { text: 'When' }), el('dd', { text: fullTime(event.ts) }),
          event.summary ? [el('dt', { text: 'Summary' }), el('dd', { text: event.summary })] : null,
          detail ? [el('dt', { text: 'Detail' }), el('dd', {}, el('pre', { text: prettyJson(detail) }))] : null)));
  }

  /**
   * One row for a run of identical bookkeeping, newest first. It is kept by its oldest event, so
   * it stays the same node (and stays open) while the run grows.
   */
  function runRow(run, itemFor) {
    const newest = run[0];
    const oldest = run[run.length - 1];
    const words = describeEvent(newest);
    if (!room.view.parts.runRows) room.view.parts.runRows = new Map();
    const key = Number(oldest.seq);
    let parts = room.view.parts.runRows.get(key);
    if (!parts) {
      const summary = el('summary', {});
      const list = el('ol', { class: 'run-items' });
      const time = el('time', {});
      parts = { summary, list, time, row: el('li', { class: 'ev run' }, time, el('i', { class: 'seg', 'aria-hidden': 'true' }), el('details', { class: 'what' }, summary, list)) };
      room.view.parts.runRows.set(key, parts);
    }
    parts.time.textContent = clockTime(newest.ts);
    parts.time.title = `${fullTime(oldest.ts)} to ${fullTime(newest.ts)}`;
    morphChildren(parts.summary, [
      el('b', { text: words.label }),
      words.detail ? el('span', { text: words.detail }) : null,
      el('span', { class: 'repeat', text: `${run.length} times since ${clockMinutes(oldest.ts)}` }),
    ].filter(Boolean));
    placeChildren(parts.list, run.map(itemFor));
    return parts.row;
  }

  /** The lamp row at the head of the trace: the job's state now. Lit while a machine has it. */
  function headRow(job, newest) {
    const now = nowSeconds();
    const stalled = isStalled(job);
    const live = !stalled && (job.status === 'claimed' || job.status === 'running' || job.status === 'merging');
    let detail = '';
    if (stalled) detail = `lease ran out ${ago(job.lease_until, now)}`;
    else if (live) detail = newest && now - newest.ts > QUIET_AFTER_SECONDS ? `quiet since ${clockMinutes(newest.ts)}` : '';
    else if (job.status === 'changes_requested') detail = `waits for ${job.machine || 'its machine'}`;
    else detail = WAITS_ON[job.status] || ago(job.updated_at, now);
    if (!room.view.parts.traceHead) room.view.parts.traceHead = el('li', { class: 'ev head' });
    const row = room.view.parts.traceHead;
    // Lit while a machine has the job; a steady lamp while it waits on a person.
    row.dataset.lit = live ? 'true' : statusTone(job) === 'wait' ? 'wait' : 'false';
    if (statusTone(job) === 'bad') row.dataset.tone = 'bad';
    else delete row.dataset.tone;
    morphChildren(row, [
      el('time', { text: live ? 'now' : '' }),
      el('i', { class: 'seg', 'aria-hidden': 'true' }, el('span', { class: 'lantern' })),
      el('div', { class: 'what' }, el('b', { text: statusLabel(job) }), detail ? el('span', { text: detail }) : null),
    ]);
    return row;
  }

  function render() {
    const { panel } = room.view.parts;
    const nodes = [];
    if (room.view.traceError) nodes.push(el('p', { class: 'notice', dataset: { tone: 'bad' }, text: room.view.traceError }));
    if (!room.view.traceLoaded) {
      if (!room.view.traceError) nodes.push(el('p', { class: 'notice', text: 'Reading the trace…' }));
      placeChildren(panel, nodes);
      return;
    }
    // Newest first by when it happened; arrival order (seq) only breaks ties. A worker's events
    // can reach the service a moment after the service's own.
    const all = [...room.view.events.values()].sort((a, b) => (Number(b.ts) - Number(a.ts)) || (Number(b.seq) - Number(a.seq)));
    const shown = room.view.showAll ? all : storyEvents(all);
    if (room.view.parts.allToggle) room.view.parts.allToggle.textContent = all.length > shown.length || room.view.showAll ? `All events (${all.length})` : 'All events';
    if (!room.view.parts.traceList) {
      room.view.parts.traceList = el('ol', { class: 'trace' });
      room.view.parts.traceItems = new Map();
      room.view.parts.traceFoot = el('li', { class: 'ev foot', 'aria-hidden': 'true' }, el('i', {}));
    }
    const items = room.view.parts.traceItems;
    const itemFor = (event) => {
      const seq = Number(event.seq);
      if (!items.has(seq)) items.set(seq, traceItem(event));
      return items.get(seq);
    };
    // Under All events, a run of identical bookkeeping is one row that opens to every event in
    // it. Story events are never folded, so the default room.view is unchanged.
    const rows = (room.view.showAll ? foldRepeats(shown) : shown.map((event) => ({ event })))
      .map((entry) => (entry.run ? runRow(entry.run, itemFor) : itemFor(entry.event)));
    placeChildren(room.view.parts.traceList, [room.view.job ? headRow(room.view.job, all[0]) : null, ...rows, room.view.parts.traceFoot].filter(Boolean));
    nodes.push(room.view.parts.traceList);
    if (!all.length) nodes.push(el('p', { class: 'notice', text: 'No events yet.' }));
    placeChildren(panel, nodes);
  }

  return { render };
}
