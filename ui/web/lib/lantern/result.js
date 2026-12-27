// The Change tab: the result of the job's present commit, read once and kept while it stands (SPEC, Results and delivery).
import { api } from '../api.js';
import { el } from '../dom.js';
import { placeChildren } from '../reconcile.js';
import { resultView } from '../result_view.js';

/** @param {object} room The job page (lib/lantern.js). */
export function createResult(room) {
  // What can be done with a result changes with the job and its machine, though the result does not.
  const keyOf = (job) => JSON.stringify([job.head_sha, job.status, job.fix_job, job.can_deliver]);

  async function load() {
    const current = room.view;
    const { job } = current;
    if (!job.head_sha) {
      current.result = null;
      return;
    }
    const key = keyOf(job);
    if (current.result?.key === key) return;
    // The change stays on screen while it is asked again. Nothing can be accepted from the old answer:
    // it names another commit, or the service refuses a way that is gone.
    const old = current.result?.stored;
    current.result = { key, stored: old?.result.head_sha === job.head_sha ? old : null };
    try {
      const stored = await api.result(job.id, job.head_sha);
      if (room.view !== current || current.result?.key !== key) return;
      current.result = { key, stored };
    } catch (err) {
      if (room.view !== current || current.result?.key !== key) return;
      const missing = err.code === 'no_result' || err.status === 404;
      current.result = { key: missing ? key : null, stored: null, error: !missing ? room.handleError(err)
        : job.pr_url ? 'Commits were added on GitHub after this was accepted, so there is nothing here to read. Read them there.' : 'No result is stored for this commit.' };
    }
    room.resultArrived();
  }

  function render() {
    const { panel, kept = (room.view.parts.kept = {}) } = room.view.parts;
    const { result } = room.view;
    if (!result?.stored) {
      placeChildren(panel, [el('p', { class: 'notice', dataset: { tone: result?.error ? 'bad' : null }, text: result?.error || 'Reading the result…' })]);
      return;
    }
    const { stored } = result;
    // Drawn once for each result, so opened files, a selection and the reader's place survive every refresh.
    if (kept.result?.key !== stored.result.sha256 + stored.current) kept.result = { key: stored.result.sha256 + stored.current, node: resultView(stored, room.diffLimits) };
    placeChildren(panel, [kept.result.node]);
  }

  return { load, render };
}
