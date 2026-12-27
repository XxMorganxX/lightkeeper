// What Today and Review & merge list right now, from what the page holds (SPEC, The page).
import { parts, state } from '../core/state.js';
import { todayLists } from '../lib/today.js';

export function todayModel() {
  return todayLists({ tasks: state.tasks, jobs: state.jobs, decisions: state.triageDecisions, taskApprovals: state.taskApprovals,
    proposals: parts.scouts?.proposals() || [], lake: parts.taskLake?.queueItems() || [] });
}
