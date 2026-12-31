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
export const inTheWay = (job) => stopsOf(job).filter((one) => !NO_PRESS.has(one.kind));

/** True while the merge you asked for only waits for GitHub's checks: it happens by itself, and waits on no press. */
export const mergesByItself = (job) => Boolean(job?.status === 'pr_open' && !job.fix_job && job.merges_when_green) && !inTheWay(job).length;

/** The first stop in a word or two, or '' when nothing stops it. A newer service may name one not known here. */
export function stopWord(job) {
  const [first] = stopsOf(job);
  return first ? SHORT[first.kind] || 'Cannot merge yet' : '';
}
