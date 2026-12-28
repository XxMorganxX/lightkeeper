// Learnings.
import { call } from '../call.js';

export default {
  /** What agents proposed to remember (SPEC, Learnings): `{learnings, counts}`. */
  learnings: () => call('/api/v1/learnings'),
  /** `verb`: keep, dismiss or reopen. */
  decideLearning: (n, verb) => call(`/api/v1/learnings/${Number(n)}/${verb}`, { method: 'POST', body: {} }),
};
