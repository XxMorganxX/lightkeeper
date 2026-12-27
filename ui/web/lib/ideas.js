// Ideas on Today: waiting tasks that exist to surface something. Starting an idea is
// the owner's decision, so it sits apart from the work that waits on approval. All of it is
// untrusted text and reaches the page through el(), as text.
import { el } from './dom.js';
import { matches } from './dashboard.js';
import { stageWord, whoseWord } from './waiting_tasks.js';

const SURFACED = new Set(['idea', 'surface']);

/** True for a task whose source says it is an idea, a question or a next step. */
export function isIdea(item) {
  return !item.id && SURFACED.has(item.purpose);
}

export function splitIdeas(tasks) {
  // The few significant ideas come before the questions and next steps.
  const big = (task) => (task.purpose === 'idea' ? 0 : 1);
  return { ideas: tasks.filter(isIdea).sort((a, b) => big(a) - big(b)), waiting: tasks.filter((task) => !isIdea(task)) };
}

/** The one fact on an idea's row: what approving it does, or whose it is. */
export function ideaWord(task) {
  if (task.purpose === 'idea') return 'An idea for you to decide';
  return task.can_start ? 'Approving it starts the work' : whoseWord(task) || stageWord(task);
}

/** The ideas the page's filter leaves. */
export function ideasFor(ideas, query) {
  return query.trim() ? ideas.filter((task) => matches(task, query)) : ideas;
}

/** The whole section, or null when there is nothing in it. `row` draws a task as Today does. */
export function ideasSection(ideas, row) {
  if (!ideas.length) return null;
  return el('section', { class: 'bundle ideas', dataset: { key: 'ideas' } },
    el('h2', {}, 'Ideas', el('span', { class: 'num', text: String(ideas.length) })),
    el('ol', { class: 'picks' }, ideas.map(row)));
}
