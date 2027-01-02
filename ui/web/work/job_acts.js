// Presses on a job from Today: release, and the merge of an open pull request. A result is accepted on the job's
// own page, where its change is read, or with others in a batch (lib/today_batch.js).
import { mergeSaid } from '../lib/merge_stops.js';
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { jobBusy } from './task_acts.js';
import { mergeBody } from '../lib/accepting.js';
import { api } from '../lib/api.js';
import { needsReason, reasonWords } from '../lib/merge_concerns.js';

// Reads the job by id at click time: a row's nodes outlive the render that drew them.
export async function release(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  if (!job || jobBusy(state.releasing, jobId)) return;
  state.releasing.add(jobId);
  renderAll();
  try {
    await parts.starts.act(jobId, 'release', {});
    toast(`Released: ${job.title}`);
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  // The button stays disabled until the screen shows the job's new state.
  await loadBoard();
  state.releasing.delete(jobId);
  renderAll();
}

export const MERGE_ARMED_SECONDS = 6;

/**
 * Merge from Today takes two presses: the first arms the button for a few seconds, the second
 * merges at the commit the row showed. A merge cannot be taken back, and a row is easy to hit.
 */
export async function merge(jobId) {
  const job = state.jobs.find((j) => j.id === jobId);
  if (!job || jobBusy(state.merging, jobId)) return;
  const armed = state.armed;
  if (!armed || armed.id !== jobId || armed.headSha !== job.head_sha) {
    const mine = { id: jobId, headSha: job.head_sha };
    state.armed = mine;
    window.setTimeout(() => {
      if (state.armed === mine) {
        state.armed = null;
        renderAll();
      }
    }, MERGE_ARMED_SECONDS * 1000);
    renderAll();
    return;
  }
  state.armed = null;
  state.merging.add(jobId);
  renderAll();
  try {
    const body = mergeBody(job);
    const said = mergeSaid(await api.act(jobId, 'merge', body));
    toast(said !== 'Merged.' ? `${job.title}: ${said}` : `Merged: ${job.title}.${body.refs?.length ? ` It finished ${body.refs.join(', ')}.` : ''}`);
  } catch (err) {
    reportFailure(err);
    if (needsReason(err)) {
      toast(reasonWords(err), jobId);
      await loadBoard();
      state.merging.delete(jobId);
      return renderAll();
    }
    const more = err.code === 'merge_failed' ? await parts.attention.afterRefusedMerge(jobId) : '';
    toast([err.plain || String(err), more].filter(Boolean).join(' '));
  }
  await loadBoard();
  state.merging.delete(jobId);
  renderAll();
}
