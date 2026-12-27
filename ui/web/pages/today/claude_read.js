// Claude's read of each waiting task.
import { state } from '../../core/state.js';
import { readReports } from '../../work/plan_reports.js';
import { claudeRead, READ_GROUPS } from '../../lib/claude_read.js';
import { el } from '../../lib/dom.js';

/**
 * Claude's read: which group each waiting task is in. A row on Today says
 * the group's one word and the pane says the rest (readSays).
 */
export function updateClaudeRead() {
  state.readByRef = new Map();
  const read = claudeRead({ tasks: state.tasks, jobs: state.jobs, reports: readReports(), decisions: state.triageDecisions, events: state.researchEvents });
  for (const group of read.groups) {
    // Only add research context. The version-checked recommendation is shown separately.
    if (!['plan', 'researching', 'separate'].includes(group.key)) continue;
    for (const item of group.items) state.readByRef.set(item.ref, { key: group.key, note: item.note, jobId: item.jobId });
  }
}

export function readGroupOf(task) {
  const known = state.readByRef.get(task.ref);
  return known ? READ_GROUPS.find((group) => group.key === known.key) : null;
}

/** The pane's Claude's read: the group, how its work would start, and the note or its plan. */
export function readSays(task) {
  const known = state.readByRef.get(task.ref);
  const group = readGroupOf(task);
  if (!known || !group) return null;
  return el('section', { class: 'says' },
    el('h3', {}, "Claude's read"),
    el('p', {}, el('b', { text: group.label }), ` ${group.start}`),
    known.note ? (known.jobId
      ? el('p', {}, el('a', { href: `#job=${known.jobId}`, text: known.note }))
      : el('p', { class: 'quiet', text: known.note })) : null);
}
