// Presses on a source's task: approve, decline, mark done (SPEC, Sources and connectors). Each is for the text that is on
// the page. If the task has changed since, the service refuses, the page reads it again and says so.
import { loadBoard, loadSources } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state, taskByRef } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { keyOf } from '../lib/dashboard.js';
import { el } from '../lib/dom.js';
import { canStart, inHand } from '../lib/task_links.js';

// A row in a confirmed batch belongs to the batch until it has settled: its own
// buttons wait, so one act is never sent twice.
export function taskBusy(ref) {
  return state.sending.has(ref) || parts.batch.holds('task:' + ref);
}

export function jobBusy(set, jobId) {
  return set.has(jobId) || parts.batch.holds('job:' + jobId);
}

/** Sends one press and shows what came of it. The buttons wait until the lists say where the task went. */
async function press(task, call) {
  const { ref } = task;
  if (taskBusy(ref)) return;
  state.sending.add(ref);
  renderAll();
  try {
    toast(await call());
    parts.batch.forget(keyOf(task));
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  await Promise.all([loadBoard(), loadSources()]);
  state.sending.delete(ref);
  renderAll();
}

// Reads the task by ref at click time: a row's nodes outlive the render that drew them.
export async function approveTask(ref) {
  const task = taskByRef(ref);
  if (!task || !canStart(task, state.jobs)) return;
  await press(task, async () => {
    const { job } = await parts.starts.approveTask(task);
    return job.status === 'held' ? state.config.messages.approved_not_released : state.config.messages.approved_released;
  });
}

const DONE_ARMED_SECONDS = 6;

/** "Close as already done" takes two presses, as Merge does, and is only for a task shown to be done. */
export async function closeDone(ref) {
  const task = taskByRef(ref);
  if (!task || task.state !== 'open' || taskBusy(ref)) return;
  if (state.doneArmed !== ref) {
    state.doneArmed = ref;
    window.setTimeout(() => {
      if (state.doneArmed === ref) {
        state.doneArmed = null;
        renderAll();
      }
    }, DONE_ARMED_SECONDS * 1000);
    renderAll();
    return;
  }
  state.doneArmed = null;
  await press(task, async () => {
    await api.closeDone(task);
    return `${task.own_ref} is closed as already done.`;
  });
}

const DECLINE = {
  verb: 'Decline',
  about: (task) => `It goes to the Trash, and ${task.source_name} is told. It stays declined, whatever ${task.source_name} sends, until you restore it.`,
  reason: true,
  act: async (task, reason) => {
    await api.declineTask(task, reason);
    return `Declined ${task.own_ref}. It is in the Trash.`;
  },
};
const FINISH = {
  verb: 'Mark done',
  about: (task) => `This says that the work is finished, whether or not Lightkeeper did it. ${task.source_name} is told and may close it there.`,
  act: async (task) => {
    await api.finishTask(task);
    return `${task.own_ref} is marked done.`;
  },
};

function button(task, what, danger) {
  return el('button', { type: 'button', class: danger ? 'button small danger' : 'button small', text: what.verb, dataset: { key: `${what.verb}:${task.ref}` },
    'aria-label': `${what.verb}: ${task.title}`, disabled: taskBusy(task.ref), on: { click: () => confirm(task.ref, what) } });
}

const waits = (task) => task.state === 'open' && !inHand(task, state.jobs);

/** Decline, for a task that waits; null for any other. */
export const declineButton = (task) => (waits(task) ? button(task, DECLINE, true) : null);

/** The owner's word that a task is done: work that went to a branch, or was done elsewhere. */
export const finishButton = (task) => (waits(task) ? button(task, FINISH, false) : null);

function confirm(ref, what) {
  // Reconciled buttons can outlive the read that created them.
  const task = taskByRef(ref);
  if (!task || !waits(task) || taskBusy(ref)) return;
  const reason = what.reason ? el('input', { type: 'text', maxlength: '500', autocomplete: 'off' }) : null;
  const dialog = el('dialog', { class: 'add-job', id: 'task-dialog', 'aria-labelledby': 'task-dialog-title' },
    el('form', { method: 'dialog', on: { submit: (event) => {
      event.preventDefault();
      dialog.close();
      void press(task, () => what.act(task, reason?.value.trim()));
    } } },
      el('header', {}, el('h2', { id: 'task-dialog-title', text: `${what.verb}: ${task.own_ref}` }), el('p', { text: task.title })),
      el('p', { text: what.about(task) }),
      reason ? el('label', { class: 'field' }, el('span', { text: 'Why (optional)' }), reason) : null,
      el('footer', {},
        el('button', { type: 'button', class: 'button', on: { click: () => dialog.close() } }, 'Cancel'),
        el('button', { type: 'submit', class: what.reason ? 'button danger solid' : 'button primary', text: what.verb }))));
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  document.body.append(dialog);
  dialog.showModal();
}
