// Scouts, the projects they look at, and what they proposed.
import { call } from '../call.js';

export default {
  /** Scouts (SPEC, Scouts): the registry `{agents, limits}`, their runs and what they proposed. */
  scouts: () => call('/api/v1/scouts'),
  addScout: (definition) => call('/api/v1/scouts', { method: 'POST', body: definition }),
  scoutAct: (id, verb, body = {}) => call(`/api/v1/scouts/${Number(id)}/${verb}`, { method: 'POST', body }),
  projects: () => call('/api/v1/projects'),
  changeProjects: (changes) => call('/api/v1/projects/change', { method: 'POST', body: { changes } }),
  // All runs, those of one page of Scouts (a level, 'folder' or 'unplaced'), or those of one project's repo.
  scoutRuns: (of) => call('/api/v1/scout_runs' + (typeof of === 'string' ? `?place=${encodeURIComponent(of)}`
    : of?.project ? `?project=${encodeURIComponent(of.project)}` : '')).then((r) => r.runs || []),
  cancelScoutRun: (id) => call(`/api/v1/scout_runs/${encodeURIComponent(id)}/cancel`, { method: 'POST', body: {} }),
  scoutTranscript: (id, session) => call(`/api/v1/scout_runs/${encodeURIComponent(id)}/transcript?session=${Number(session)}`, { as: 'text' }),
  scoutTasks: () => call('/api/v1/scout_tasks').then((r) => r.tasks || []),
  decideScoutTask: (n, verb, body = {}) => call(`/api/v1/scout_tasks/${Number(n)}/${verb}`, { method: 'POST', body }),
};
