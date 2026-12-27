// Merge says what is not right (SPEC, Results and delivery). The service decides what a concern is and refuses a
// merge that gives no reason; this is what the page holds while the step is open. A concern's text can
// quote a check's name or the run, so it is shown as text.
import { el } from './dom.js';

export const REASON_MAX = 300;

/** True for a merge that only needs a reason: it did not fail, so nothing is to be repaired. */
export const needsReason = (err) => err?.code === 'merge_needs_reason';

/** The refusal in words, with where to answer it. */
export const reasonWords = (err) => `${err.plain || err.message} Open the job to do that.`;

/**
 * Whether the merge may be pressed. `concerns` is null while they are being read; when they could not be
 * read it is empty and the press goes to the service, which looks itself.
 */
export function mayMerge(concerns, reason) {
  return concerns !== null && (concerns.length === 0 || reason.trim() !== '');
}

/** What the merge call carries beside the commit: nothing when there is no concern. */
export function mergeAnyway(concerns, reason) {
  if (!concerns?.length) return {};
  return { merge_anyway: { reason: reason.replace(/\s+/g, ' ').trim(), seen: concerns.map((one) => one.key) } };
}

export function concernList(concerns) {
  return el('ul', { class: 'merge-concerns' }, concerns.map((one) => el('li', { dataset: { state: one.state || one.kind }, text: one.text })));
}
