// A reported plan is a single decision. The queue already excludes tasks held by a live job.
import { shortResearchTitle, isResearch } from './research_view.js';

export function queues(groups, waiting) {
  return {
    approve: [
      { label: 'Consolidations', items: groups.plan },
      { label: 'Individual tasks', items: waiting.filter(t => t.can_start) },
      { label: 'Can’t be started now', items: waiting.filter(t => !t.can_start), folded: true },
    ],
    begin: [
      { label: 'Jobs awaiting release', items: groups.begin.filter(job => !job.preflight?.held) },
      { label: 'Holds to review', items: groups.begin.filter(job => job.preflight?.held) },
    ],
    review: [{ label: 'Results to read', items: groups.read }, { label: 'Pull requests to merge', items: groups.merge }],
    work: [{ label: 'Active', items: groups.work }, { label: 'Accepted, on their way', items: groups.leaving }, { label: 'Queued', items: groups.queue }],
  };
}

/** The promise, as each press that starts work ends: SPEC, Results and delivery. */
export const YOU_READ_IT = 'You read the result before anything leaves the machine.';

export const count = sections => sections.reduce((n, section) => n + (section.folded ? 0 : section.items.length), 0);
export const keyOf = item => item.approval ? 'approval:' + item.approval.seq : item.proposal ? 'proposal:' + item.proposal.n
  : item.kind === 'lake' ? 'lake:' + item.id : item.id ? 'job:' + item.id : 'task:' + item.ref;
export const quantity = (n, noun) => n + ' ' + noun + (n === 1 ? '' : 's');

export function displayTitle(item) {
  if (!isResearch(item)) return item.title;
  const title = shortResearchTitle(item.title, item.repo);
  // Older research titles sometimes contain the entire prompt, cut off mid-word.
  const first = title.length > 100 && title.match(/^(.{20,96}?)\.\s+[A-Z]/);
  const heading = first ? first[1] : title;
  return heading.charAt(0).toUpperCase() + heading.slice(1);
}

export function matches(item, query) {
  return [item.title, item.repo, item.id, item.task_ref, item.ref, ...(item.ticket_refs || [])]
    .some(value => String(value || '').toLowerCase().includes(query.trim().toLowerCase()));
}

export function filtered(sections, query, reportFor) {
  if (!query.trim()) return sections;
  return sections.map(section => ({ ...section, items: section.items.filter(item =>
    section.category?.toLowerCase().includes(query.trim().toLowerCase()) || matches(item, query) || (isResearch(item) && reportFor(item)?.blocks.some(block =>
      matches(block, query) || block.tickets.some(ticket => matches(ticket, query))))) }));
}

/** What one press on a plan does: the service approves its tasks and queues its runs in the same act. */
export function planEffect(view, confirming = false) {
  const tasks = view.ticketCount === 1 ? 'its task' : 'its ' + quantity(view.ticketCount, 'task');
  if (view.blockCount === 1) return 'Approves ' + tasks + ' and queues one run. ' + YOU_READ_IT;
  return 'Approves ' + tasks + (confirming ? ' and queues ' + view.blockCount + ' runs in order. ' : '. ') + 'You read each result, and choose for each what becomes of it.';
}
