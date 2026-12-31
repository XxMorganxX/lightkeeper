// What the owner can do about a job, where its result is, and the second step of each press that needs one.
//
// A step is about the commit, and for checked work the packet, that were on screen when it was opened. When either
// moves on, the step closes and says so: nothing is ever accepted that was not the thing being read.
import { decisionBody, offersFor, branchCommands, deliveredTo, hasLanded, lastTrouble, leftInPart, standingWords, tickedAtFirst, wayLabel } from '../accepting.js';
import { commandLine } from '../copy_command.js';
import { el } from '../dom.js';
import { mayMerge, mergeAnyway, needsReason } from '../merge_concerns.js';
import { nowSeconds, pullRequestNumber } from '../format.js';
import { actionsFor, hasEarlierResult, isStalled, safePullRequestUrl } from '../job_states.js';
import { mergesByItself } from '../merge_stops.js';
import { placeChildren } from '../reconcile.js';
import { confirmStep } from './steps.js';

const LABELS = {
  release: 'Release',
  merge: 'Merge',
  withdraw: 'Take it back',
  call_off: 'Do not merge it by itself',
  send_back: 'Send back',
  reject: 'Reject',
  requeue: 'Start over',
  cancel: 'Cancel',
};

// What a press that went through is told with. An accept and a merge need none: the line about where the result is
// says it, and goes on saying it.
const DONE = {
  release: 'Released.',
  send_back: 'Sent back. The agent goes on from this result.',
  reject: 'Rejected. Nothing was taken from it.',
  requeue: 'Started over as a new attempt.',
  cancel: 'Cancelled.',
  call_off: 'It stays open, and merges only when you press Merge.',
};

const NEEDS_STEP = new Set(['accept_branch', 'accept_pull_request', 'accept_merge', 'merge', 'send_back', 'reject', 'cancel']);
// These are about the very commit that is shown.
const ABOUT_COMMIT = new Set(['accept_branch', 'accept_pull_request', 'accept_merge', 'merge', 'send_back']);
const MERGES = new Set(['merge', 'accept_merge']);
const LETS_OUT = new Set(['accept_branch', 'accept_pull_request', 'accept_merge', 'merge']);
const howOf = (action) => (action.startsWith('accept_') ? action.slice('accept_'.length) : action);

/** @param {object} room The job page (lib/lantern.js). */
export function createActions(room) {
  // Each opened step gets its own number, so a new step never reuses an old one's nodes.
  let pendingCount = 0;

  const offers = () => offersFor(room.view.job, room.view.result?.stored);
  const available = (job) => actionsFor(job, offers().ways);
  const online = (job) => (job.machine ? room.machineOnline(job.machine) : null);

  /** Called with each new copy of the job, before it is drawn. */
  function dropStaleStep(job) {
    const { view } = room;
    const { pending } = view;
    if (!pending) return;
    let why = '';
    if (pending.review && pending.review.digest !== job.preflight?.digest) why = 'It was checked again. Read what the check says now first.';
    else if (ABOUT_COMMIT.has(pending.action) && pending.headSha !== job.head_sha) why = 'There is a newer commit than the one you were deciding about. Read it first.';
    else if (pending.packet && pending.packet.packet_digest !== job.packet?.packet_digest) why = 'What the checks say about this work changed while you were deciding. Look at it again.';
    if (why) view.message = { tone: 'bad', text: why };
    // A result that is being read again offers no way for a moment. That alone closes nothing.
    if (why || (!pending.action.startsWith('accept_') && !actionsFor(job).includes(pending.action)) || (pending.action.startsWith('accept_') && job.status !== 'in_review')) view.pending = null;
  }

  function label(action, job) {
    if (action.startsWith('accept_')) return wayLabel(howOf(action), job);
    // A research job's reject is Dismiss: there is no work to throw away.
    if (action === 'reject' && job.kind === 'research') return 'Dismiss';
    if (action === 'cancel' && hasEarlierResult(job)) return 'Stop this round';
    return LABELS[action];
  }

  function actionButton(action, primary) {
    const danger = action === 'reject' || action === 'cancel';
    return el('button', {
      type: 'button',
      class: `button ${primary ? 'primary' : danger ? 'danger' : ''}`.trim(),
      'data-focus-key': action,
      text: label(action, room.view.job),
      // The job as shown now, not as it was when this button was first drawn.
      on: { click: () => { if (room.view && room.view.job) start(action, room.view.job); } },
    });
  }

  /** The node of one part, kept across renders while it says the same. */
  function keptNode(slot, key, build) {
    const cache = room.view.parts.kept || (room.view.parts.kept = {});
    if (cache[slot] && cache[slot].key === key) return cache[slot].node;
    const node = build();
    cache[slot] = { key, node };
    return node;
  }

  // Buttons are enabled or disabled in place, so a re-render never moves focus off them.
  function syncDisabled(node) {
    const { view } = room;
    for (const button of node.querySelectorAll('button')) {
      if (button.closest('.command')) continue; // copying is always possible
      const noteMissing = button.hasAttribute('data-submit') && view.pending && view.pending.action === 'send_back' && view.pending.note.trim() === '';
      const { pending } = view;
      const reasonMissing = button.hasAttribute('data-submit') && pending && MERGES.has(pending.action) && !mayMerge(pending.concerns, pending.reason);
      button.disabled = view.busy || room.isBusy?.(view.jobId) || Boolean(noteMissing) || Boolean(reasonMissing);
    }
  }

  /** Where the result is: what of it is published and what it waits for, with what went wrong last. */
  function standing(job) {
    const events = [...room.view.events.values()];
    const words = standingWords(job, { online: online(job), now: nowSeconds(), left: leftInPart(job, events) });
    const trouble = lastTrouble(job, events);
    const pr = safePullRequestUrl(job.pr_url);
    const finished = hasLanded(job) && job.finishes?.length ? job.finishes : [];
    const folder = job.status === 'delivered' ? deliveredTo(job, events) : null;
    const base = job.status === 'delivered' ? job.base_branch || room.view.result?.stored?.result.base_branch || null : null;
    if (!words && !trouble) return null;
    return keptNode('standing', JSON.stringify([words, trouble, pr, finished, folder, base]), () => el('div', { class: 'standing', dataset: { tone: hasLanded(job) ? 'good' : null } },
      words ? el('p', {}, words, pr && job.status !== 'in_review' ? [' ', el('a', { href: pr, target: '_blank', rel: 'noopener noreferrer', text: `Open ${pullRequestNumber(pr)} on GitHub` })] : null) : null,
      trouble ? el('p', { class: 'action-message', dataset: { tone: trouble.tone }, text: trouble.text }) : null,
      finished.length ? el('p', { class: 'quiet', text: `It finished ${finished.map((ref) => room.taskNow(ref)?.title || ref).join(', ')}.` }) : null,
      job.status === 'delivered' ? el('div', { class: 'commands' }, el('p', { class: 'quiet', text: `Run these on ${job.machine}.` }),
        branchCommands({ branch: job.branch, base, folder }).map((one) => commandLine(one.about, one.command))) : null));
  }

  function missingWays(missing) {
    if (!missing.length) return null;
    return keptNode('missing', JSON.stringify(missing), () => el('ul', { class: 'missing-ways' },
      missing.map(({ what, reason }) => el('li', {}, `Not possible: ${what}. `, el('span', { text: reason })))));
  }

  function render() {
    const { view } = room;
    const { actions } = view.parts;
    const { job } = view;
    // Fallback for a focused control that does get replaced (its text changed): focus its
    // successor, and for the note, keep the caret where it was.
    const focused = document.activeElement && actions.contains(document.activeElement) ? document.activeElement : null;
    const focusKey = focused && focused.dataset ? focused.dataset.focusKey : null;
    const selection = focused && focused.tagName === 'TEXTAREA' ? [focused.selectionStart, focused.selectionEnd] : null;
    if (!job) {
      actions.dataset.empty = 'true';
      placeChildren(actions, []);
      return;
    }
    const nodes = [standing(job)];
    if (view.pending) {
      const { pending } = view;
      // What the step says: rebuilt only when that changes, or for a new step.
      const textKey = JSON.stringify([pending.id, pending.headSha, job.pr_url, job.base_branch, job.status, online(job), pending.concerns?.map((one) => one.key), pending.stops?.map((one) => one.text)]);
      nodes.push(keptNode('main', `confirm:${textKey}`, () => stepNode(pending, job)));
    } else {
      const { ways, missing } = offers();
      const names = available(job);
      const first = names.find((action) => ['release', 'merge'].includes(action) || action.startsWith('accept_'));
      const talk = room.discussButton?.(job) || null;
      if (names.length) {
        nodes.push(keptNode('main', `buttons:${mergesByItself(job)}:${names.map((action) => label(action, job)).join(',')}:${talk?.textContent || ''}`, () => {
          const buttons = names.map((action) => actionButton(action, action === first && !mergesByItself(job)));
          // Beside the press that starts the work, and before all of them when none does.
          if (talk) buttons.splice(buttons.findIndex((_, at) => names[at] === first) + 1, 0, talk);
          return el('div', { class: 'action-buttons' }, buttons);
        }));
      }
      if (job.status === 'in_review' && !job.fix_job) {
        nodes.push(missingWays(missing));
        if (!ways.length && !missing.length && !view.result?.error) nodes.push(keptNode('reading', 'reading', () => el('p', { class: 'action-message', text: 'Reading the result…' })));
      }
    }
    if (view.message) {
      const { message } = view;
      if (!view.parts.messageNode || view.parts.messageFor !== message) {
        view.parts.messageFor = message;
        view.parts.messageNode = el('p', { class: 'action-message', dataset: { tone: message.tone }, role: message.tone === 'bad' ? 'alert' : 'status', text: message.text });
      }
      nodes.push(view.parts.messageNode);
    }
    if (room.isBusy?.(job.id)) nodes.push(el('p', { class: 'action-message', role: 'status', text: 'An action on this job is already underway.' }));
    const shown = nodes.filter(Boolean);
    actions.dataset.empty = String(!shown.length);
    for (const node of shown) syncDisabled(node);
    placeChildren(actions, shown);
    if (focusKey && !(document.activeElement && actions.contains(document.activeElement))) {
      const again = actions.querySelector(`[data-focus-key="${focusKey}"]`);
      if (again && !again.disabled) {
        again.focus();
        if (selection && again.tagName === 'TEXTAREA') again.setSelectionRange(selection[0], selection[1]);
      }
    }
  }

  function noteBox(pending, { required, label: words, placeholder }) {
    const { view } = room;
    const id = `note-${pending.action}`;
    const box = el('textarea', { id, rows: 4, placeholder, 'data-note-for': pending.action, 'data-focus-key': 'note', required, maxlength: 20000 });
    box.value = pending.note;
    box.addEventListener('input', () => {
      pending.note = box.value;
      view.drafts[pending.action] = box.value;
      const submit = view.parts.actions.querySelector('[data-submit]');
      if (submit && required) submit.disabled = view.busy || box.value.trim() === '';
    });
    return [el('label', { for: id, class: 'field' }, el('span', { text: words })), box];
  }

  function stepNode(pending, job) {
    const { view } = room;
    const result = view.result?.stored?.result;
    return confirmStep({
      pending, job, online: online(job), result: result?.head_sha === pending.headSha ? result : null, taskNow: room.taskNow,
      branch: view.result?.stored?.branch || job.branch, base: job.base_branch || result?.base_branch || null,
      noteBox: (options) => noteBox(pending, options),
      onReason: (text) => { pending.reason = text; syncDisabled(view.parts.actions); },
      back: el('button', { type: 'button', class: 'button', 'data-focus-key': 'back', text: 'Go back', on: { click: () => goBack(pending) } }),
      submit: (words, look) => el('button', {
        type: 'button',
        class: `button ${look}`,
        'data-submit': '',
        'data-focus-key': 'submit',
        text: words,
        // Only the step that is still open may act; a stale node from a closed step does nothing.
        on: { click: () => { if (room.view.pending === pending && !room.view.busy) run(pending); } },
      }),
    });
  }

  // Closing the step returns focus to the button that opened it, not to <body>.
  function goBack(pending) {
    if (room.view.pending !== pending) return;
    room.view.pending = null;
    render();
    room.view.parts.actions.querySelector(`[data-focus-key="${pending.action}"]`)?.focus();
  }

  /** What is not right about this merge. When it cannot be read the press goes ahead, and the service looks. */
  async function readConcerns(pending) {
    const current = room.view;
    pending.concerns = null;
    const read = await room.concerns?.(current.jobId)?.catch(() => null);
    pending.concerns = read?.concerns || [];
    // Checks that are only running are the merge's own to say.
    pending.stops = (read?.stops || []).filter((one) => one.kind !== 'checks_pending');
    if (room.view === current && current.pending === pending) render();
  }

  function start(action, job) {
    const { view } = room;
    if (view.busy || room.isBusy?.(job.id)) return;
    view.message = null;
    const review = action === 'release' && job.preflight?.held ? job.preflight : null;
    pendingCount += 1;
    const pending = { id: pendingCount, action, review, note: view.drafts[action] || '', headSha: job.head_sha, concerns: [], reason: '' };
    if (LETS_OUT.has(action)) {
      if (job.graph_version) {
        // What was checked is part of what is accepted, so it has to be the thing on screen.
        if (!job.packet || view.parts.reports.dataset.shown !== job.packet.report_digest) {
          view.message = { tone: 'bad', text: 'Open the report of this round first: choose it above.' };
          render();
          return;
        }
        pending.packet = job.packet;
      }
      pending.changed = (job.graph_version ? job.packet.changed_tasks : job.changed_tasks) || {};
      pending.refs = new Set(tickedAtFirst(job, howOf(action), offers().ways));
    }
    if (action === 'requeue') pending.changed = job.changed_tasks || {};
    const startsOverWithAWord = action === 'requeue' && (isStalled(job) || job.status === 'delivering' || Object.keys(pending.changed).length > 0);
    if (!review && !NEEDS_STEP.has(action) && !startsOverWithAWord) {
      run(pending);
      return;
    }
    view.pending = pending;
    if (MERGES.has(action)) void readConcerns(pending);
    render();
    view.parts.actions.querySelector('textarea, [data-submit]')?.focus();
  }

  function bodyOf(pending) {
    const { view } = room;
    const note = pending.note.trim();
    if (LETS_OUT.has(pending.action)) {
      if (pending.packet && view.parts.reports.dataset.shown !== pending.packet.report_digest) throw new Error('Open the report of this round first: choose it above.');
      const how = howOf(pending.action);
      const seen = pending.packet && how !== 'merge' ? {} : pending.changed;
      const body = decisionBody(view.job, { how, headSha: pending.headSha, packet: pending.packet, refs: [...pending.refs], seen });
      if (how === 'merge') Object.assign(body, mergeAnyway(pending.concerns, pending.reason));
      return pending.action === 'merge' ? body : { ...body, how };
    }
    if (pending.review) return { preflight_digest: pending.review.digest };
    return note && ['send_back', 'reject', 'cancel'].includes(pending.action) ? { note } : {};
  }

  async function run(pending) {
    const current = room.view;
    const { action } = pending;
    if (current.busy || room.isBusy?.(current.jobId)) return;
    // A merge that something is wrong with does not go without the reason, whatever the button shows.
    if (MERGES.has(action) && !mayMerge(pending.concerns, pending.reason)) return;
    current.busy = true;
    render();
    try {
      const stopsRound = action === 'cancel' && hasEarlierResult(current.job);
      const job = await room.act(current.jobId, action.startsWith('accept_') ? 'accept' : action === 'call_off' ? 'withdraw' : action, bodyOf(pending));
      if (room.view !== current) return;
      if (job) {
        job.packet = current.job.packet;
        current.job = job;
      }
      current.pending = null;
      delete current.drafts[action];
      const words = stopsRound ? 'Stopped. The result from before it is here again.' : action === 'reject' && job?.kind === 'research' ? 'Dismissed. Nothing runs.' : DONE[action];
      current.message = words ? { tone: 'done', text: words } : null;
    } catch (err) {
      if (room.view !== current) return;
      // Nothing failed: the step stays open, now with what is not right.
      if (needsReason(err)) {
        current.message = { tone: 'bad', text: err.plain || err.message };
        current.busy = false;
        void readConcerns(pending);
        render();
        return;
      }
      current.message = { tone: 'bad', text: err.status === undefined && !err.sessionEnded ? err.message : room.handleError(err) };
      if (err.code === 'merge_failed') {
        const more = await room.afterRefusedMerge(current.jobId);
        if (room.view !== current) return;
        // The refusal itself is in the trace, and said from there.
        current.message = more ? { tone: 'done', text: more } : null;
      }
      // A refusal may mean the job moved on; the step stays open only for a note the owner typed.
      if (action !== 'send_back') current.pending = null;
    } finally {
      current.busy = false;
    }
    room.changed();
  }

  return { render, dropStaleStep };
}
