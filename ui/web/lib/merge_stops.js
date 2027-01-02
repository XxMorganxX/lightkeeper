// What stands in the way of a merge, as the service last saw it on GitHub (SPEC, Results and delivery). The
// service decides what a stop is and refuses the merge; this is how a row, the pane and a batch say it. A
// stop's text can name a reviewer or a check, so it is shown as text.
const SHORT = {
  closed: 'Closed on GitHub',
  new_commits: 'New commits',
  conflicts: 'Has a conflict',
  other_base: 'Goes into another branch',
  behind: 'Behind its base',
  base_moved: 'Base has changed',
  changes_requested: 'Changes requested',
  checks_failed: 'Required check failed',
  checks_missing: 'Checks have not run',
  checks_pending: 'Checks running',
  review_required: 'Needs another review',
  draft: 'Still a draft',
  refused: 'GitHub blocks it',
};
// Running checks only have to be waited for: they do not take the place of the row's own step.
const NO_PRESS = new Set(['checks_pending']);

/** The stops of an open pull request. An older service sends none; a job a session is fixing waits on that. */
export function stopsOf(job) {
  return job?.status === 'pr_open' && !job.fix_job && Array.isArray(job.merge_look?.stops) ? job.merge_look.stops : [];
}

/** The stops something has to be done about before it can merge. */
export const inTheWay = (job) => stopsOf(job).filter((one) => !NO_PRESS.has(one.kind) && !one.by_itself);

/** True while the merge you asked for waits for GitHub's checks or for its turn: it happens by itself, and waits on no press. */
export const mergesByItself = (job) => Boolean(job?.status === 'pr_open' && !job.fix_job && (job.merges_when_green || job.lands_in_turn)) && !inTheWay(job).length;

/** What a merge that happens by itself waits for. */
export const waitsFor = (job) => (job.lands_in_turn ? 'once it is its turn' : 'once GitHub’s checks pass');

/** What is being done with finished work whose branch moved, or '' for any other job (SPEC, Finished work follows its branch). */
export function followsBranch(job) {
  if (!job?.refresh) return '';
  return job.refresh.asked ? 'Updating to the latest code, then it merges' : 'Updating to the latest code';
}

/** What to say once a press on Merge was answered with this job: a merge can go on by itself from there. */
export function mergeSaid(job) {
  if (job?.refresh) return 'Its branch moved. The change is put on it as it is now, and merges by itself if it stays the same.';
  return mergesByItself(job) ? `It merges by itself ${waitsFor(job)}.` : 'Merged.';
}

/** The first stop in a word or two, or '' when nothing stops it. A newer service may name one not known here. */
export function stopWord(job) {
  // What a merge gets past by itself is no news for a row.
  const [first] = stopsOf(job).filter((one) => !one.by_itself);
  return first ? SHORT[first.kind] || 'Cannot merge yet' : '';
}
