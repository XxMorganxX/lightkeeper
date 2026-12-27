// Triage's mode.
import { call } from '../call.js';

export default {
  /** Triage's mode and daily cap. */
  triageMode: () => call('/api/v1/triage/mode'),
  /** `off`, `shadow` (suggest only) or `act` (may start work). */
  setTriageMode: (mode) => call('/api/v1/triage/mode', { method: 'POST', body: { mode } }),
};
