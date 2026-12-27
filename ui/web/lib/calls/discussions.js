// Discussions.
import { call } from '../call.js';

export default {
  /** Discussions (SPEC, Discussions). Every call about one answers it whole: `{discussion, turns, details}`. */
  discussions: () => call('/api/v1/discussions').then((r) => r.discussions || []),
  discussion: (n) => call(`/api/v1/discussions/${Number(n)}`),
  /** `about`: `{task}` (a full ref), `{job}`, `{proposal}` (a scout's, by number) or `{repo}`. */
  openDiscussion: (about) => call('/discussions', { method: 'POST', body: about }),
  actOnDiscussion: (n, verb, body = {}) => call(`/api/v1/discussions/${Number(n)}/${verb}`, { method: 'POST', body }),
  pickDetail: (n, keep) => call(`/api/v1/discussions/details/${Number(n)}/${keep ? 'keep' : 'drop'}`, { method: 'POST', body: {} }),
};
