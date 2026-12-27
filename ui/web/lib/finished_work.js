// What is known of a task before you press (SPEC, The page): what a check against the code found, and whether
// the same order was sent before for nothing. The service works both out; reasons can quote an agent and are
// shown as text.
import { el } from './dom.js';
import { ago } from './format.js';

const FOUND = {
  sound: ['quiet', 'still worth doing.'],
  uncertain: ['wait', 'not certain.'],
  already_done: ['bad', 'it looks already done.'],
  disproved: ['bad', 'the problem is not there.'],
  blocked: ['bad', 'a run could not finish it.'],
};
const CAME_TO = { failed: 'the run failed', rejected: 'you rejected it', cancelled: 'it was cancelled' };

/** `{tone, text}`, or null when there is no check of the order as it is now. */
export function checkWords(check, now) {
  if (!check?.current || !Object.hasOwn(FOUND, check.decision)) return null;
  const [tone, found] = FOUND[check.decision];
  const reason = check.decision === 'sound' ? '' : ` ${check.reason}`;
  return { tone, text: `Checked against the code ${ago(check.checked_at, now)} at ${String(check.checked_sha).slice(0, 7)}: ${found}${reason}` };
}

export function sentWords(sent, now) {
  if (!sent) return null;
  const said = sent.said ? ` ${sent.said.replace(/\s+/g, ' ').trim().replace(/([^.!?…])$/, '$1.')}` : '';
  return { tone: sent.unchanged ? 'bad' : 'wait',
    text: `Sent before, ${ago(sent.at, now)}: ${CAME_TO[sent.status] || 'it came to nothing'}.${said} ${sent.unchanged ? 'Nothing in the task has changed since.' : 'The task has changed since.'}` };
}

/** Whether it can be closed as already done: its held job's check says so, or its own does. */
export function shownDone(task, job) {
  if (job) return job.status === 'held' && job.preflight?.decision === 'already_done';
  return Boolean(task?.check?.current && task.check.decision === 'already_done');
}

/** The lines, and the button that closes it, which takes two presses as Merge does. */
export function finishedWork({ task, job, now, armed, busy, onClose }) {
  const lines = job ? [] : [checkWords(task.check, now), sentWords(task.sent_before, now)].filter(Boolean);
  const done = task.state === 'open' && shownDone(task, job);
  if (!lines.length && !done) return null;
  return el('section', { class: 'known-work', dataset: { key: `known:${task.ref}` } },
    lines.map((line) => el('p', { class: 'known-line', dataset: { tone: line.tone }, text: line.text })),
    done ? el('button', { type: 'button', class: 'button small', disabled: busy, dataset: { key: `close-done:${task.ref}`, armed: armed || undefined },
      text: armed ? 'Press again to close it' : 'Close as already done', on: { click: onClose } }) : null,
    done && armed ? el('p', { class: 'armed-note', role: 'status', text: `Marks ${task.own_ref || task.ref} done, tells ${task.source_name} what was found${job ? ', and cancels its held job' : ''}. Nothing runs.` }) : null);
}
