// Task sources, and the owner's decisions on their tasks (SPEC, Sources and connectors).
import { call } from '../call.js';
import { byFullRef } from '../task_links.js';

const ROOT = '/api/v1/sources';
const at = (source) => `${ROOT}/${encodeURIComponent(source)}`;
const press = (path, body = {}) => call(path, { method: 'POST', body });
// A press is for the text that was read: `revision` names it, and the service refuses one for another text.
const decide = ({ source, own_ref }, verb, body) => press(`${at(source)}/tasks/${encodeURIComponent(own_ref)}/${verb}`, body).then((r) => ({ ...r, task: byFullRef(r.task) }));

export default {
  /** Every source there was, with its state in words, its settings and what it could not send. */
  sources: () => call(ROOT).then((r) => r.sources),
  /** The tasks of every source, those that are over after the open ones, each under its full ref. */
  tasks: () => call(`${ROOT}/tasks?closed=1`).then((r) => r.tasks.map(byFullRef)),
  /** One task with every text it has had, newest first: `versions` holds `{revision, seen_at, task}`. */
  task: ({ source, own_ref }) => call(`${at(source)}/tasks/${encodeURIComponent(own_ref)}`).then((r) => byFullRef(r.task)),
  /** `changes`: any of `{name, paused, triage, repos}`. */
  changeSource: (id, changes) => press(`${at(id)}/settings`, changes).then((r) => r.source),
  removeSource: (id) => press(`${at(id)}/remove`).then((r) => r.source),
  /** One press: approves the task and queues its job. `{job, task}`. */
  approveTask: (task, picked = null) => decide(task, 'approve', { revision: task.revision, ...picked }),
  /** To the Trash. It stays declined whatever its source sends. */
  declineTask: (task, reason) => decide(task, 'decline', { revision: task.revision, ...(reason ? { reason } : {}) }),
  /** Closes a task that a check, or its held job, showed to be done already. */
  closeDone: (task) => decide(task, 'close_done', { revision: task.revision }),
  /** The owner's word that it is done, which is what its source closes it on. */
  finishTask: (task) => decide(task, 'finish', {}),
};
