// Task Lake.
import { call } from '../call.js';

export default {
  /** Task Lake (SPEC, Task Lake): `{dumps, ideas, runs, reasons, repos}`, and the record of decisions. */
  taskLake: () => call('/api/v1/task_lake'),
  /** One typed here, as it came. It is sorted into ideas; nothing starts. */
  saveDump: ({ title, text }) => call('/api/v1/task_lake', { method: 'POST', body: { title, text, channel: 'typed' } }),
  taskLakeDecisions: () => call('/api/v1/task_lake/decisions'),
  decideIdea: (n, verb, body = {}) => call(`/api/v1/task_lake/ideas/${Number(n)}/${verb}`, { method: 'POST', body }),
  retryDump: (n) => call(`/api/v1/task_lake/${Number(n)}/retry`, { method: 'POST', body: {} }),
  deleteDump: (n) => call(`/api/v1/task_lake/${Number(n)}/delete`, { method: 'POST', body: {} }),
  restoreDump: (n) => call(`/api/v1/task_lake/${Number(n)}/restore`, { method: 'POST', body: {} }),
};
