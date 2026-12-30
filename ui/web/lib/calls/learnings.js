// Learnings.
import { call } from '../call.js';

export default {
  /** What agents proposed to remember (SPEC, Learnings): `{learnings, counts}`. */
  learnings: () => call('/api/v1/learnings'),
  /** `verb`: keep, dismiss or reopen. With keep, `body` may say where it holds: `{scope, kind, step}`. */
  decideLearning: (n, verb, body = {}) => call(`/api/v1/learnings/${Number(n)}/${verb}`, { method: 'POST', body }),
  /** `verb`: confirm or decline, of a suggestion that some go together. */
  judgeLearningGroup: (n, verb) => call(`/api/v1/learnings/groups/${Number(n)}/${verb}`, { method: 'POST', body: {} }),
  /** The order a job made from it would have: `{repo, title, prompt}`. Makes nothing. */
  learningTask: (n) => call(`/api/v1/learnings/${Number(n)}/task`),
  /** A held job with the text the owner left. It starts when they start it. */
  makeLearningTask: (n, prompt) => call(`/api/v1/learnings/${Number(n)}/task`, { method: 'POST', body: { prompt } }),
};
