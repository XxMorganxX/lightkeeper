// What a research job was given, as one hash.
//
// The candidate key is sha256 over the full refs of the tasks and the revision of each, which is
// the service's digest of what the task says: a task that only moved is the same task, and one whose words
// were rewritten is a new one. The proposer adds research for a set only when no research
// job carries that key.
import crypto from 'node:crypto';

export function sha256Hex(text) {
  return crypto.createHash('sha256').update(text).digest('hex');
}

/**
 * The key of a set of tasks, the same in any order. Prerequisites are part of the set,
 * so they are part of the key. Tasks are as server/source_tasks.js reads them.
 */
export function candidateKey(tasks, prerequisites = []) {
  const said = (list) => list
    .map((task) => [task.ref, task.revision])
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  const keyed = { tasks: said(tasks) };
  if (prerequisites.length) keyed.prerequisites = said(prerequisites);
  return sha256Hex(JSON.stringify(keyed));
}
