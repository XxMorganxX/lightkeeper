// How a session at work is going, by its silence (SPEC, The page). Plain functions over what
// `GET /v1/sessions` answers; `now` is the service's clock, as every time in it is.

/** When silence counts for something, from `page` of ui/config.json. */
export const limitsFrom = (page) => ({ quietSeconds: Number(page.map_quiet_seconds) || 180, stallingSeconds: Number(page.map_stalling_seconds) || 600,
  stallingInStepSeconds: Number(page.map_stalling_in_step_seconds) || 1500 });

/**
 * @param limits `{quietSeconds, stallingSeconds, stallingInStepSeconds}`, from ui/config.json.
 * @returns {{state: string, word: string, since: number|null, why: string}} `since` is what the
 *   card's clock counts from: the start of the work, or of the silence.
 */
export function verdict(session, now, limits) {
  if (session.state === 'stalled') return { state: 'stalled', word: 'Stalled', since: session.lease_until, why: `${session.machine} stopped reporting` };
  if (session.state === 'starting') return { state: 'starting', word: 'Starting', since: session.claimed_at, why: '' };
  const working = { state: 'live', word: 'Working', since: session.started_at ?? session.claimed_at, why: '' };
  // A scout sends nothing until it ends. Its lease still says whether its machine is there.
  if (session.kind === 'scout') return { ...working, why: 'Its output comes when it ends' };
  // Counted from this round's claim until it writes something: a job sent back started long ago.
  const heard = Math.max(session.last_output_at ?? 0, session.claimed_at ?? session.started_at ?? now);
  const silent = now - heard;
  if (silent < limits.quietSeconds) return working;
  const why = session.step ? `Waiting on ${session.step.text}` : 'No output';
  const patience = session.step ? limits.stallingInStepSeconds : limits.stallingSeconds;
  return silent < patience ? { state: 'quiet', word: 'Quiet', since: heard, why } : { state: 'stalling', word: 'May be stalled', since: heard, why };
}

/** Which of the counts over the map a card's state is under. */
export const BUCKETS = { live: 'live', starting: 'live', quiet: 'quiet', stalling: 'stalled', stalled: 'stalled', bad: 'bad' };

export function tally(states) {
  const counts = { all: states.length, live: 0, quiet: 0, stalled: 0, bad: 0 };
  for (const state of states) if (BUCKETS[state]) counts[BUCKETS[state]] += 1;
  return counts;
}
