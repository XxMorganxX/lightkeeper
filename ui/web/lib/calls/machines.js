// Machines.
import { call } from '../call.js';

export default {
  /** `{workers, preferred}`: the machines, and the machine the owner prefers for each repo. */
  machines: () => call('/api/v1/workers').then((r) => ({ workers: r.workers || [], preferred: r.preferred || {} })),
  preferMachine: (repo, machine) => call('/api/v1/workers/preferred', { method: 'POST', body: { repo, machine } }).then((r) => r.preferred || {}),
};
