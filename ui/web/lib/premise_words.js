// What a job rests on, and what the last pre-flight found there (SPEC, Checks before and during a run). It says where
// the code changed, never whether the problem is real: that is the check's to judge.
const STATE_WORDS = {
  unchanged: 'No change to these files since the task was written.',
  present: 'These files changed since, but the lines are still there.',
  changed: 'Some of these lines are gone since the task was written. It may already be done.',
  unsupported: 'None of these lines were found in the repo, so the check started from nothing.',
};

/** One sentence for the state the last check recorded, or null when no check has compared it. */
export function premiseState(job) {
  return Object.hasOwn(STATE_WORDS, job?.preflight?.premise ?? '') ? STATE_WORDS[job.preflight.premise] : null;
}

/** "loop.py:12" and what it shows, for each place. Untrusted text: show it as text. */
export function premisePlaces(job) {
  const seen = Array.isArray(job?.premise?.seen) ? job.premise.seen : [];
  return seen.map((place) => ({ where: `${place.path}:${place.line}`, shows: String(place.shows ?? '') }));
}

const CHECK_WORDS = {
  sound: ['The problem is there and an agent can fix it', false],
  uncertain: ['The check could not tell', true],
  already_done: ['It looks done already', true],
  disproved: ['The problem is not there', true],
  blocked: ['An agent could not finish this, or could not show that it had', true],
  text: ['Its text asks for something agents may not do', true],
  acknowledged: ['You read what the check found, and released it', false],
};

/** `{text, bad}`: what the check before the run found. A decision this page does not know is shown as it is. */
export function checkFound(decision) {
  const [text, bad] = Object.hasOwn(CHECK_WORDS, decision ?? '') ? CHECK_WORDS[decision] : [String(decision).replaceAll('_', ' '), false];
  return { text, bad };
}
