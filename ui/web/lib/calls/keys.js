// API keys. These calls are the UI server's own (server/routes/keys.js): a new key goes to a file, never here.
import { call } from '../call.js';

const keyPath = (name, verb) => `/keys/${encodeURIComponent(name)}/${verb}`;

export default {
  /** `{keys, roles, expiring_days, used_here, this_machine, folder}`. */
  keys: () => call('/keys'),
  /** What making or replacing a key would mean, in sentences, and the confirmation that the press needs: `{confirmation, says}`. */
  askForKey: (wanted) => call('/keys/confirmations', { method: 'POST', body: wanted }),
  /** `{key, file}`: the file that holds the new key. */
  makeKey: (key, confirmation) => call('/keys', { method: 'POST', body: { key, confirmation } }),
  replaceKey: (name, overlapSeconds, confirmation) => call(keyPath(name, 'rotate'), { method: 'POST', body: { overlap_seconds: overlapSeconds, confirmation } }),
  takeKeyAway: (name) => call(keyPath(name, 'revoke'), { method: 'POST', body: {} }),
};
