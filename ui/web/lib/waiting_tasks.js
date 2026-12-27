// The tasks that wait for the owner (SPEC, Sources and connectors): every open one that no job has in hand, whichever
// source sent it, and the words around them.
//
// Whether one may be started, and why not, is the service's to say (`can_start`, `why_not`). It is asked
// again at the press, so nothing here decides what runs.
import { inHand } from './task_links.js';

// Nearest to something Lightkeeper could run first.
function distance(task) {
  if (task.can_start) return 0;
  return task.actor === 'agent' ? 1 : 2;
}

/** The open tasks no job has in hand: those a press would start, then the other agent tasks, then the rest. */
export function waitingTasks(tasks, jobs) {
  return tasks
    .filter((task) => task.state === 'open' && !inHand(task, jobs))
    .sort((a, b) => distance(a) - distance(b));
}

/** "candidate" → "Candidate", "in_review" → "In review". Empty when the stage is not known. */
export function stageWord(task) {
  const stage = typeof task.stage === 'string' ? task.stage.replace(/_/g, ' ') : '';
  return stage.charAt(0).toUpperCase() + stage.slice(1);
}

const WHOSE = { agent: 'for an agent', owner: 'yours to do', owner_decides: 'your call', someone_else: 'someone else\'s' };

/** Who the task is for, as the owner would be told. */
export function whoseWord(task) {
  return Object.hasOwn(WHOSE, task.actor) ? WHOSE[task.actor] : '';
}

/** What its source says is wrong with this one task over there; empty when nothing is. */
export function problemWords(task) {
  return task.problem ? `${task.source_name} reports a problem with this task: ${task.problem}` : '';
}

/** What a changed text means for a task the owner approved before; empty when nothing changed. */
export function changedWords(task) {
  if (task.changed_after_approval) return `${task.source_name} changed this task after it was approved. The work goes on with the text it was given.`;
  return task.lapsed ? `This was approved before, and then ${task.source_name} changed it or took it back before work began. Read it again.` : '';
}
