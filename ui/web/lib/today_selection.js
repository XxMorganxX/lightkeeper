// A selection records the action the user saw. A refresh must never move a merge or an approval to a
// different commit or report. A result is accepted from a list only to be merged, and only when nothing about it
// has to be opened first (acceptNeedsLook).
import { mergeSaid } from './merge_stops.js';
import { displayTitle, keyOf, quantity } from './dashboard.js';
import { acceptBody, acceptNeedsLook, changeFacts, mergeBody, mergeNeedsLook } from './accepting.js';
import { waitsFor } from './job_states.js';
import { needsReason, reasonWords } from './merge_concerns.js';
import { isIdea } from './ideas.js';
import { prLabel } from './job_words.js';
import { isResearch } from './research_view.js';

export function selectionRange(visible, anchor, target) {
  const start = visible.indexOf(anchor);
  const end = visible.indexOf(target);
  if (end < 0) return [];
  if (start < 0) return [target];
  return visible.slice(Math.min(start, end), Math.max(start, end) + 1);
}

// The selection can span queues. Only promise a specific action when it applies to every actionable row.
export function selectionLabel(rows) {
  if (!rows.length) return 'View selection';
  const actions = new Set(rows.map(row => row.action));
  if (actions.has('accept') && [...actions].every(merges)) return 'Accept and merge';
  if (actions.size > 1) return 'Review actions';
  return {
    task: 'Approve and run', plan: 'Approve plans', release: 'Release selected', merge: 'Merge selected',
  }[rows[0].action];
}

/** Whether an action ends in a merge, of an open pull request or of a result that is accepted by it. */
export const merges = action => action === 'merge' || action === 'accept';

// Checked work can only be merged while its branch is the very commit it was checked on (SPEC, Results and
// delivery), so within a batch it matters which branch a merge moves, and whether the change was checked.
const landsOn = item => ({ planId: item.parent_job || undefined, checked: Boolean(item.graph_version), base: item.repo + ' ' + (item.base_branch || '') });

/** Whether some of these merges can keep others of the same batch from going through. */
export function holdOneAnother(rows) {
  const ending = rows.filter(row => merges(row.action));
  return ending.some((row, at) => ending.some((other, place) => place !== at
    && ((row.planId && row.planId === other.planId) || (row.checked && row.base === other.base))));
}

const finishing = refs => (refs?.length ? ' · Finishes ' + refs.join(', ') : '');

export function decision(item, { plan, sha256, title } = {}) {
  const { id, ref, repo, head_sha: head } = item;
  const row = {
    key: keyOf(item), id, ref, title: title || displayTitle(item),
    detail: [repo, item.own_ref || prLabel(item) || id].filter(Boolean).join(' · '),
    version: JSON.stringify([item.title, repo, item.updated_at, item.attempt, item.round, item.stage, item.work, item.status]),
  };
  if (!id) {
    // The press is for the text that was on screen: the service refuses it for any other (SPEC, Sources and connectors).
    Object.assign(row, { source: item.source, own_ref: item.own_ref, revision: item.revision, idea: isIdea(item) || undefined });
    return item.can_start ? { ...row, action: 'task', label: 'Approve and run' } : { ...row, skip: item.why_not };
  }
  switch (waitsFor(item)) {
    case 'begin':
      if (item.preflight?.held) return { ...row, skip: 'The check before the run holds it. Look at it by itself.' };
      return { ...row, action: 'release', label: isResearch(item) ? 'Release research' : 'Release run' };
    case 'plan': {
      if (!sha256 || !plan?.blockCount || plan.declined) return { ...row, skip: 'No plan ready for approval.' };
      if (item.graph_version) {
        if (!plan.challenge?.evidence) return { ...row, skip: 'Read the independent challenge first.' };
        row.detail += ' · Independent challenge · ' + plan.challenge.evidence;
      }
      return { ...row, action: 'plan', sha256,
        label: 'Approve plan and ' + quantity(plan.ticketCount, 'task') + ' · Queue ' + quantity(plan.blockCount, 'run') };
    }
    case 'read': {
      const facts = changeFacts(item.change);
      if (facts) row.detail += ' · ' + facts.files + ', ' + facts.lines;
      if (item.graph_version) row.detail += item.packet && !item.packet.accept_blockers.length ? ' · A second agent found every point met' : '';
      else row.detail += ' · No second agent checked it';
      const skip = acceptNeedsLook(item);
      if (skip) return { ...row, skip };
      const body = acceptBody(item);
      return { ...row, head, packet: body.packet_digest, body, ...landsOn(item), action: 'accept',
        label: 'Accept and merge · ' + head.slice(0, 7), detail: row.detail + finishing(body.refs) };
    }
    case 'merge': {
      const skip = mergeNeedsLook(item);
      if (skip) return { ...row, skip };
      const body = mergeBody(item);
      return { ...row, head, packet: body.packet_digest, body, ...landsOn(item), action: 'merge', label: 'Merge · ' + head.slice(0, 7),
        detail: row.detail + finishing(body.refs) };
    }
    default:
      return { ...row, skip: 'Already in progress or queued.' };
  }
}

// Declining has its own eligibility: a task that cannot be started may be declined all the same.
// Never carry a job's original action into it.
export function declineDecision(row) {
  if (!row) return null;
  if (!row.revision) return { ...row, skip: 'Only a task that waits can be declined.' };
  return { ...row, action: 'decline', label: 'Decline task', skip: null };
}

export function checkDecision(row, current) {
  if (row.skip) return row;
  if (current?.skip) return { ...row, skip: current.skip };
  if (!current || ['key', 'version', 'packet', 'action', 'revision', 'head', 'sha256'].some(k => row[k] !== current[k])) {
    return { ...row, skip: 'Changed or no longer available. Select again to include it.' };
  }
  return row;
}

export async function applyDecision(row, api) {
  if (row.skip) throw new Error('Unavailable selection');
  const { id } = row;
  switch (row.action) {
    case 'decline':
      await api.declineTask(row);
      return 'Moved to the Trash.';
    case 'task': {
      const { job } = await api.approveTask(row);
      return job.status === 'held' ? 'Approved, but held. Look at the job on Today.' : 'Approved and queued.';
    }
    case 'release':
      await api.act(id, 'release', {});
      return 'Released.';
    case 'plan': {
      const result = await api.approvePlan(id, row.sha256);
      return 'Approved. Queued ' + quantity(result.jobs.length, 'run') + '.';
    }
    case 'accept':
      await api.act(id, 'accept', row.body);
      return 'Accepted. It is merged once its machine has sent it to GitHub.';
    case 'merge':
      return mergeSaid(await api.act(id, 'merge', row.body));
    default:
      throw new Error('Unavailable selection');
  }
}

// Each operation is independent. A failed call must not replay earlier writes
// or prevent another valid selection from going through.
export async function runBatch(rows, { current, api, reportFailure, progress }) {
  let done = 0;
  let failed = 0;
  const changedPlans = new Set();
  const moved = new Set(); // branches something was merged into, or is on its way into
  const awaited = new Set(); // branches a checked change is on its way into: nothing may get there before it
  for (const row of rows) {
    if (row.skip) continue;
    const checked = checkDecision(row, current(row.key));
    if (checked.skip) {
      progress(row, 'skip', checked.skip);
      continue;
    }
    if (changedPlans.has(row.planId)) {
      progress(row, 'skip', 'Another change of the same plan was merged. It waits for a new combined check.');
      continue;
    }
    if (row.checked && moved.has(row.base)) {
      progress(row, 'skip', 'Another change goes into the same branch, and this one was checked without it. Send it back to be checked again.');
      continue;
    }
    if (merges(row.action) && awaited.has(row.base)) {
      progress(row, 'skip', 'A checked change is on its way into the same branch. Merge this one after it.');
      continue;
    }
    progress(row, 'pending', 'Working…');
    let message;
    try {
      message = await applyDecision(row, api);
      if (merges(row.action)) {
        if (row.planId) changedPlans.add(row.planId);
        moved.add(row.base);
        if (row.checked && row.action === 'accept') awaited.add(row.base);
      }
    } catch (error) {
      // Nothing failed: a merge that only wants a reason is not reported as a failure or handed on.
      if (needsReason(error)) {
        progress(row, 'skip', reasonWords(error));
        continue;
      }
      reportFailure(error);
      progress(row, 'error', error.plain || String(error));
      failed++;
      if (error.sessionEnded) break;
      continue;
    }
    progress(row, 'done', message);
    done++;
  }
  return { done, failed, skipped: rows.length - done - failed };
}
