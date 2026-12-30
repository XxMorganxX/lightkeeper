// The second step of a press on a job: what will happen, said before it does. A press that lets work out names the
// commit, where it goes and which tasks it finishes; none of it can be guessed from the button alone (SPEC,
// Results and delivery).
import { concernList, REASON_MAX } from '../merge_concerns.js';
import { changeFacts, finishable, relatedTask, runsItself } from '../accepting.js';
import { el } from '../dom.js';
import { pullRequestNumber, shortSha } from '../format.js';
import { hasEarlierResult } from '../job_states.js';

const code = (text) => el('code', { text });
const into = (base) => (base ? code(base) : 'the default branch');

function pullRequestName(job) {
  const number = pullRequestNumber(job.pr_url);
  return number.startsWith('#') ? `pull request ${number}` : 'its pull request';
}

/** What leaves the machine, where it goes and what happens there. */
function leaves(how, { job, pending, branch, base }) {
  const commit = ['Commit ', code(shortSha(pending.headSha))];
  if (how === 'branch') return el('p', {}, commit, ' becomes the branch ', code(branch), ' in ', el('strong', { text: job.repo }), ` on ${job.machine}. Nothing is sent anywhere else.`);
  if (job.pr_url) {
    return el('p', {}, commit, ' goes to GitHub, into ', el('strong', { text: pullRequestName(job) }), ' of ', el('strong', { text: job.repo }),
      ...(how === 'merge' ? [', which is then merged into ', into(base), ' at once. A merge cannot be taken back.'] : ['. Nothing is merged.']));
  }
  return el('p', {}, commit, ' goes to GitHub as the branch ', code(branch), ' of ', el('strong', { text: job.repo }), ', and a pull request into ', into(base), ' is opened',
    how === 'merge' ? ' and merged at once. A merge cannot be taken back.' : '. Nothing is merged.');
}

function warnings(how, { job, result, online }) {
  const facts = changeFacts(result ? { files: 0, added: 0, removed: 0, sensitive: result.sensitive_paths.length, truncated: result.diff_truncated } : job.change);
  return [
    facts?.truncated ? 'The change was too long to keep whole. You have not seen all of it here.' : '',
    facts?.sensitive ? `${runsItself(facts.sensitive)}: ${result ? result.sensitive_paths.slice(0, 5).join(', ') + (result.sensitive_paths.length > 5 ? ', …' : '') : 'see the change'}.` : '',
    job.graph_version ? '' : 'No second agent checked this work.',
    how === 'merge' && !job.pr_url ? 'If GitHub still runs its checks, the pull request stays open and you merge it later.' : '',
    online === false ? `${job.machine} is off. It waits until ${job.machine} is back, and you can take it back until then.` : '',
  ].filter(Boolean).map((text) => el('p', { class: 'step-warning', text }));
}

const STAYS_OPEN = {
  branch: 'Tick a task if taking the branch is all it needed. One without a tick stays open.',
  pull_request: 'Tick a task if it is done once the pull request is open. One without a tick is finished when it is merged, here or on GitHub.',
  merge: 'A task without a tick stays open where it came from.',
};

/** The tasks a landing finishes, each with a box. `pending.refs` is what is ticked now. */
function finishes(how, { job, pending, taskNow }) {
  const refs = finishable(job).filter((ref) => how !== 'merge' || taskNow(ref)?.state !== 'finished');   // finished with the pull request
  if (!refs.length) return null;
  const box = (ref) => {
    const input = el('input', { type: 'checkbox', name: 'closure', value: ref, checked: pending.refs.has(ref) || null, on: { change: () => {
      if (input.checked) pending.refs.add(ref); else pending.refs.delete(ref);
    } } });
    const also = relatedTask(job, ref);
    const title = taskNow(ref)?.title || also?.title;
    return el('label', {}, input, el('span', {}, title ? [title, ' ', el('small', { text: ref })] : ref,
      also ? el('span', { class: 'step-evidence', text: `Not what this job was for. The last check says it is resolved too: ${also.evidence}` }) : null));
  };
  return el('fieldset', { class: 'step-tasks' },
    el('legend', { text: 'This finishes' }),
    refs.map(box),
    el('p', { class: 'quiet', text: STAYS_OPEN[how] }));
}

/** Tasks whose text changed after they were approved, with what they say now: the press is the answer that they were read. */
function changedTasks(how, { job, pending, taskNow }) {
  const refs = Object.keys(pending.changed || {});
  if (!refs.length) return null;
  const one = refs.length === 1;
  return el('div', { class: 'step-changed' },
    el('p', {}, el('strong', { text: `${one ? 'Its task' : 'Some of its tasks'} changed, or ${one ? 'was' : 'were'} taken back, after you approved ${one ? 'it' : 'them'}.` }),
      ` The work was made for the text before that, so it finishes ${one ? 'no task' : 'none of them'}${job.graph_version ? '' : ', unless you tick it below'}.`),
    refs.map((ref) => {
      const task = taskNow(ref);
      // Only the very text the service means may be shown as what the owner has read.
      const known = task && task.revision === pending.changed[ref];
      return el('details', { open: known ? true : null }, el('summary', { text: task?.title || ref }),
        el('p', { class: 'quiet', text: ref }),
        known ? [task.outcome ? el('p', { text: task.outcome }) : null, task.done_when?.length ? el('ul', {}, task.done_when.map((text) => el('li', { text }))) : null]
          : el('p', { text: 'What it says now is not on this page. Look at it in its source first.' }));
    }),
    how === 'merge' ? el('p', { text: 'Merging goes on with the work as it is.' }) : null);
}

/** For a press that merges: what is not right about it, and the reason to merge anyway. */
function concerns({ pending, onReason }) {
  if (pending.concerns === null) return el('p', { class: 'quiet', role: 'status', text: 'Reading its checks…' });
  if (!pending.concerns?.length) return null;
  const input = el('input', { type: 'text', maxlength: REASON_MAX, 'data-focus-key': 'reason', on: { input: (event) => onReason(event.target.value) } });
  input.value = pending.reason;
  return el('div', { class: 'merge-reason' }, concernList(pending.concerns),
    el('label', { class: 'field' }, el('span', { text: 'Why merge it anyway? This is recorded.' }), input));
}

/**
 * @param {object} given
 * @param {object} given.pending The open step: its action, the commit and packet it was opened for, its note, its ticked tasks.
 * @param {(label: string, look: string) => Node} given.submit Makes the button that goes on.
 * @param {Node} given.back The button that does not.
 * @param {(options: object) => Node[]} given.noteBox Makes the box for a note.
 */
export function confirmStep(given) {
  const { pending, job, submit, back, noteBox } = given;
  const step = (tone, label, look, ...children) => el('div', { class: 'action-confirm', dataset: { tone } }, children, el('div', { class: 'action-buttons' }, submit(label, look), back));
  const reason = () => noteBox({ required: false, label: 'Reason (optional)', placeholder: 'Recorded in the trace.' });
  const accept = (how, label) => step('wait', label, 'primary', leaves(how, given), warnings(how, given), how === 'merge' ? concerns(given) : null, changedTasks(how, given), finishes(how, given));
  const machine = job.machine || 'its machine';
  switch (pending.action) {
    case 'release':
      return step('wait', 'Acknowledge and release', 'primary',
        el('p', { text: pending.review.reason }),
        el('p', { text: 'Release this order for another check? Worker restrictions still apply.' }));
    case 'accept_branch':
      return accept('branch', 'Make the branch');
    case 'accept_pull_request':
      return accept('pull_request', job.pr_url ? 'Update the pull request' : 'Open the pull request');
    case 'accept_merge':
      return accept('merge', 'Send it and merge');
    case 'merge':
      // Nothing to press while GitHub would refuse it: what deals with it is on Review & merge and Needs attention.
      if (pending.stops?.length) {
        return el('div', { class: 'action-confirm', dataset: { tone: 'wait' } },
          el('ul', { class: 'merge-concerns' }, pending.stops.map((one) => el('li', { dataset: { state: 'stop' }, text: one.text }))),
          el('p', { class: 'note', text: 'It cannot merge until this is dealt with. Review & merge says how.' }),
          el('div', { class: 'action-buttons' }, back));
      }
      return step('wait', pending.concerns?.length ? 'Merge anyway' : 'Merge it', 'primary',
        el('p', {}, 'Merge ', el('strong', { text: pullRequestName(job) }), ' at commit ', code(shortSha(pending.headSha)), ' into ', into(given.base), '? This cannot be taken back.'),
        concerns(given), changedTasks('merge', given), finishes('merge', given));
    case 'send_back':
      return step('wait', 'Send back', 'primary',
        noteBox({ required: true, label: 'What should change?', placeholder: 'The agent gets this note as its next work order.' }),
        el('p', { class: 'quiet', text: `The agent goes on from this result on ${machine}, and you get a new one to read.${job.pr_url ? ` ${pullRequestName(job)[0].toUpperCase()}${pullRequestName(job).slice(1)} stays as it is until you accept that.` : ''}` }));
    case 'reject':
      if (job.kind === 'research') {
        return step('bad', 'Dismiss the plan', 'danger solid',
          el('p', { text: 'Dismiss this plan? Nothing runs, and its tasks stay as they are in their source.' }), reason());
      }
      return step('bad', job.pr_url ? 'Reject it and close the pull request' : 'Reject it', 'danger solid',
        el('p', { text: `Reject this result? ${job.pr_url ? `${pullRequestName(job)[0].toUpperCase()}${pullRequestName(job).slice(1)} is closed, nothing is merged, and the` : 'Nothing goes out, and the'} work on ${machine} is thrown away. What was read here stays in the record.` }), reason());
    case 'cancel':
      if (hasEarlierResult(job)) {
        return step('bad', 'Stop this round', 'danger solid',
          el('p', { text: 'Stop this round? The result from before it stays, and waits for you again.' }), reason());
      }
      return step('bad', 'Cancel the job', 'danger solid',
        el('p', { text: ['claimed', 'running'].includes(job.status) ? 'Cancel this job? Its machine stops the run at its next check-in.' : 'Cancel this job?' }), reason());
    case 'requeue':
      if (Object.keys(pending.changed || {}).length) {
        const one = Object.keys(pending.changed).length === 1;
        return step('bad', 'Start over with the old text', 'danger solid',
          el('p', {}, el('strong', { text: `${one ? 'Its task' : 'Some of its tasks'} changed, or ${one ? 'was' : 'were'} taken back, since this job was made.` }),
            ' A new attempt still works from the text you approved. To have what the task says now, approve the task again instead.'));
      }
      return step('bad', 'Give it up and start over', 'danger solid',
        el('p', { text: job.status === 'delivering' ? `Start this job over? The result you accepted is given up, and what ${machine} already sent out may be there.`
          : 'Start this stalled job over? Its run is given up and a new attempt begins.' }));
    default:
      return null;
  }
}
