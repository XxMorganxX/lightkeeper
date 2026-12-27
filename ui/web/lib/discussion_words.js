// The words and small rules of a discussion (SPEC, Discussions). Pure, so the tests need no page.

const LIVE = ['waiting', 'running'];

export const liveTurn = (turns) => turns.find((turn) => LIVE.includes(turn.state)) || null;

/** The open discussion about any of these refs, or null. A project's is about no ref. */
export function discussionAbout(discussions, refs) {
  const named = refs.filter(Boolean);
  return discussions.find((one) => one.state === 'open' && named.includes(one.about_ref)) || null;
}

/** What a press that starts this work also sends: `{details}`, their numbers, or null when nothing is picked. */
export function pickedFor(discussions, refs) {
  const talk = discussionAbout(discussions, refs);
  return talk && talk.kept.length ? { details: talk.kept } : null;
}

/** A scout's proposal as a discussion knows it: the ref its job would carry. */
export const proposalRef = (ref) => `scouts:${ref}`;

export const detailCount = (n) => `${n} ${n === 1 ? 'detail' : 'details'}`;

/** Said beside a press that will send what was picked. Empty when nothing was. */
export const pickedWords = (n, where = '') => (n ? `With ${detailCount(n)} from your discussion${where}.` : '');

/** One line for a turn that has no answer yet, or never got one. */
export function turnWords(turn, { listening = true } = {}) {
  if (turn.state === 'waiting') return listening ? 'Starting…' : 'No machine is listening for questions. It is answered when one is back.';
  if (turn.state === 'running') return `${turn.doing || 'Reading'}…`;
  if (turn.state === 'stopped') return 'Stopped.';
  return turn.state === 'failed' ? `Not answered. ${turn.note || ''}`.trim() : '';
}

/** What is said under the title: what it is about, and whether Claude can see the code. */
export function talkFacts(talk) {
  return [talk.kind === 'project' ? null : String(talk.about_ref).split(':').pop(), talk.repo,
    talk.read_sha ? `reading commit ${talk.read_sha.slice(0, 7)}` : !talk.reads_code ? 'no machine holds its code' : null].filter(Boolean);
}
