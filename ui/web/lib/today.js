// The lists of Today and of Review & merge (SPEC, The page). A row belongs to exactly one primary list, and
// its action label, its filter and its pane are worked out from the same snapshot.
import { approvalStatus } from './approval_status.js';
import { approvalViews, categorySuggester, grouped, rowCategory } from './approvals.js';
import { count, filtered } from './dashboard.js';
import { splitIdeas } from './ideas.js';
import { isStalled, waitsFor } from './job_states.js';
import { jobPhrase, recoveryWords } from './job_words.js';
import { inTheWay, mergesByItself, stopWord } from './merge_stops.js';
import { groupJobs } from './plan_press.js';
import { cannotApproveWhy } from './scout_words.js';
import { taskDecisions } from './task_decisions.js';
import { taskForJob } from './task_links.js';
import { waitingTasks } from './waiting_tasks.js';

const STOPPED = ['parked', 'partial', 'disposition_pending'];
const PRESSED_STATES = ['in_review', 'pr_open'];

export function nextStep(item) {
  if (item.kind === 'lake') return item.actionLabel;
  if (item.proposal) return cannotApproveWhy(item.proposal) ? 'Read the proposal' : 'Approve and run';
  if (!item.id) return item.can_start ? 'Approve and run' : 'Can’t start';
  if (item.preflight?.held && item.status === 'held') return 'Review hold';
  if (item.openActions) return 'Your part';
  if (item.status === 'failed') return 'Review failure';
  if (item.status === 'parked') return 'Review blocker';
  if (item.status === 'partial') return 'Review partial work';
  if (item.status === 'disposition_pending') return 'Review finding';
  if (inTheWay(item).length) return stopWord(item);
  if (blockers(item).length) return 'Review blocker';
  switch (waitsFor(item)) {
    case 'plan': return 'Approve plan';
    case 'begin': return item.kind === 'research' ? 'Release research' : 'Release run';
    case 'read': return 'Read and choose';
    case 'merge': return 'Ready to merge';
    default: return recoveryWords(item) || jobPhrase(item);
  }
}

/** What stands in the way of the press this result waits for, as the checks or GitHub said it. */
export function blockers(job) {
  const packet = job.packet;
  if (job.status === 'pr_open') return [...(packet?.merge_blockers || []), ...(job.graph_version && !packet ? ['What the checks found could not be read.'] : []),
    ...(job.note ? [job.note] : []), ...inTheWay(job).map(one => one.text)];
  if (job.status === 'in_review') {
    const lifted = packet?.lifted_by_reading || [];
    return (packet?.accept_blockers || []).filter(text => !lifted.includes(text));
  }
  return [];
}

const needsLook = item => Boolean(item.preflight?.held || item.openActions || item.status === 'failed' || STOPPED.includes(item.status));

// A failed run can leave its task waiting again. Show that task once, with a link to the failure, and never
// bring back an old failure once a later run was made.
function failures(jobs, available) {
  const open = new Set(available.map(task => task.ref));
  const prior = new Map();
  const unresolved = [];
  const seen = new Set();
  for (const job of jobs) {
    const refs = job.task_ref ? [job.task_ref] : job.ticket_refs || [];
    if (job.status === 'failed' && job.kind !== 'fix' && job.kind !== 'check' && !refs.some(ref => seen.has(ref))) {
      const linked = refs.filter(ref => open.has(ref));
      for (const ref of linked) prior.set(ref, job);
      if (!linked.length && (job.graph_version || job.recovery)) unresolved.push(job);
    }
    for (const ref of refs) seen.add(ref);
  }
  return { prior, unresolved };
}

/** True for a result that waits to be read or merged, or that left something for you to do. */
const isResult = job => PRESSED_STATES.includes(job.status) || Boolean(job.openActions);

export function todayLists({ tasks, jobs, decisions = [], proposals = [], lake = [], taskApprovals = [] }) {
  const waiting = waitingTasks(tasks, jobs);
  const { ideas, waiting: regular } = splitIdeas(waiting);
  const groups = groupJobs(jobs);
  const runnable = [...regular.filter(task => task.can_start), ...ideas.filter(task => task.can_start)];
  const { prior, unresolved } = failures(jobs, runnable);
  const proposed = proposals.map(proposal => ({ proposal, title: proposal.title, repo: proposal.repo || proposal.project, ref: proposal.ref }));
  const stopped = groups.read.filter(job => !isResult(job));
  const results = jobs.filter(job => isResult(job) && job.status !== 'merging' && job.status !== 'delivering').slice().reverse();
  const goesOn = job => job.fix_job || mergesByItself(job) && !job.openActions;
  const open = results.filter(job => !goesOn(job));
  const blocked = open.filter(job => job.openActions || blockers(job).length);
  const review = open.filter(job => job.status === 'in_review' && !blocked.includes(job));
  const merge = open.filter(job => job.status === 'pr_open' && !blocked.includes(job));
  const onTheWay = [...groups.leaving, ...results.filter(goesOn)];
  const held = groups.begin;
  const needs = [...stopped, ...held.filter(needsLook), ...unresolved, ...held.filter(job => !needsLook(job)),
    ...groups.plan, ...proposed, ...lake, ...runnable];
  const work = [...groups.work.filter(job => !job.fix_job && !isResult(job)), ...groups.queue];
  const lookup = taskDecisions({ tasks, triageDecisions: decisions, taskApprovals });
  const views = approvalViews({ plans: [], waiting: [], jobs, tasks, decisions, approvals: taskApprovals });
  const status = new Map([...needs, ...work, ...results].map(item => [item, approvalStatus(item, lookup(item))]));
  const byAgent = items => items.filter(item => status.get(item)?.kind === 'agent');
  // One type of work per row, for its heading, its filter and its pane alike.
  const suggest = categorySuggester(decisions);
  const types = new Map();
  const typeOf = item => {
    if (!types.has(item)) {
      const task = item.id && item.kind !== 'lake' ? taskForJob(item, tasks) : null;
      const plain = !item.id && !item.proposal && !item.approval && item.kind !== 'lake';
      types.set(item, rowCategory(plain ? suggest(item) : item, task && suggest(task)));
    }
    return types.get(item);
  };
  const options = {
    needs: [
      ['run', 'Ready to run', held.filter(job => !needsLook(job))],
      ['approve', 'Needs approval', [...groups.plan, ...proposed.filter(one => !cannotApproveWhy(one.proposal)), ...lake, ...runnable]],
      ['agent', 'Approved by agent', byAgent(needs)],
      ['attention', 'Needs attention', needs.filter(item => (item.id && item.kind !== 'lake' ? needsLook(item)
        : item.proposal ? cannotApproveWhy(item.proposal) : prior.has(item.ref)))],
    ],
    work: [['agent', 'Approved by agent', byAgent(work)], ['stalled', 'Stalled', work.filter(isStalled)]],
    merges: [['review', 'Needs review', review], ['merge', 'Ready to merge', merge], ['attention', 'Needs attention', blocked]],
  };
  const lists = {
    needs: grouped(needs, typeOf),
    work: grouped(work, typeOf),
    merges: [{ items: [...merge, ...review, ...blocked, ...onTheWay] }],
    blocked: grouped(regular.filter(task => !task.can_start), typeOf),
    agent: views.agent,
    ideas: [],
  };
  const questions = ideas.filter(task => !task.can_start);
  const totals = Object.fromEntries(Object.entries(lists).map(([name, sections]) => [name, count(sections)]));
  totals.ideas = questions.length;
  return { lists, totals, options, ideas: questions, prior, lookup, status, typeOf,
    stalled: work.filter(isStalled).length, mergeDecisions: review.length + merge.length + blocked.length };
}

/** The rows of one list, after its filter and the search. */
export function todayRows(model, view, filter, query, reportFor) {
  if (view === 'ideas') return { sections: [], rows: model.ideas.filter(task => !query.trim() || matchesText(task, query)), choices: [], filter: '' };
  const sections = model.lists[view];
  const choices = (model.options[view] || []).map(([value, label, rows]) => ({ value, label, rows }));
  for (const { category, items } of sections) {
    if (category) choices.push({ value: 'category:' + category, label: category, rows: items, category: true });
  }
  const choice = choices.find(option => option.value === filter);
  const set = choice ? new Set(choice.rows) : null;
  // Results are searched by their pull request's number too.
  const number = /^#?(\d+)$/.exec(query.trim());
  const found = view === 'merges' && number
    ? sections.map(section => ({ ...section, items: section.items.filter(job => String(job.pr_url || '').endsWith('/pull/' + number[1])) }))
    : filtered(sections, query, reportFor);
  const shown = found.map(s => ({ ...s, items: s.items.filter(item => !set || set.has(item)) })).filter(s => s.items.length);
  return { sections: shown, rows: shown.flatMap(s => s.items), choices, filter: choice?.value || '' };
}

const matchesText = (task, query) => [task.title, task.repo, task.ref].some(value => String(value || '').toLowerCase().includes(query.trim().toLowerCase()));

