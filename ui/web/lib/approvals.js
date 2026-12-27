// Work categories describe the task, never who may approve or execute it.
import { ownRef } from './task_links.js';
import { coreCategories, workCategory } from './work_category.js';

// A title can say who decides without saying what they need to decide.
// A shorthand is a capital letter and digits. One counts only where the title asks you to act on it, so that
// names like S3 or H1 stay alone, and so does a label in brackets. Ranges stay together.
const referenceList = new Intl.ListFormat('en');

function unclearReferences(title) {
  const refs = new Set();
  const references = /\b([A-Z])(\d+)\b(?:\s*(?:to|through|[-–—])\s*\1?(\d+)\b)?/g;
  for (const match of title.matchAll(references)) {
    const [ref, prefix, first, last] = match;
    const before = title.slice(0, match.index);
    const after = title.slice(match.index + ref.length);
    if (before.endsWith('(') || /^\s*[:(]\s*[a-z]+\b/i.test(after)) continue;
    const quarters = prefix === 'Q' && /^[1-4]$/.test(first) && (!last || /^[1-4]$/.test(last));
    if (quarters && !/\b(?:rule on|answer|questions?)\s+$/i.test(before)) continue;
    const subject = /\b(?:rule on|decide on|resolve|answer|review|approve|address)\s+(?:the\s+)?$/i.test(before);
    const pullRequest = /^\s+(?:draft\s+)?(?:PR|pull request)\b/i.test(after);
    const inList = refs.size && /(?:\band|[,/])\s*$/i.test(before);
    if (subject || pullRequest || inList) refs.add(ref);
  }
  return [...refs];
}

export function categoryOf(item) {
  const { kind, title = '', repo, work } = item;
  if (kind === 'research' && item.status === 'reported') {
    return { label: 'Consolidation', reason: 'One plan groups related tasks into runs.' };
  }
  const refs = unclearReferences(title);
  if (refs.length) {
    return { label: 'Unsure', reason: `The title doesn’t explain ${referenceList.format(refs)}.` };
  }
  if (kind === 'outreach') return { label: 'Communication', reason: 'The source identifies this as outreach.' };
  if (kind === 'decide') return { label: 'Decisions', reason: 'The source calls for a decision.' };
  const software = repo || work === 'code';
  const shared = /\b(across|between|cross.project|cross.repo|parity|shared|common|codebases|repos|repositories|projects|apps|packages|services)\b/i.test(title);
  const standardize = /\b(consolidat(?:e|ion)|standardi[sz](?:e|ation)|harmoni[sz]e|unify)\b/i.test(title);
  if ((standardize && (shared || software)) || (shared && /\b(align|sync|normali[sz]e|parity|consistent|consistency)\b/i.test(title))) {
    return { label: 'Consolidation', reason: 'The title calls for a shared standard or consolidation.' };
  }
  const communication = /^(email|reply to|respond to|reach out|follow up with|message|contact|call|(?:draft|send|write)\b.*\b(?:email|message|reply|update|announcement))\b/i;
  if (communication.test(title) && (work !== 'code' || kind === 'errand' || !repo)) {
    return { label: 'Communication', reason: 'The title asks for a message or follow-up.' };
  }
  const tests = /\b(unit|integration|regression|end.to.end|e2e|smoke|flaky|automated) tests?\b|\b(test suite|test coverage|test cases?|flaky .*tests?)\b/i;
  const testingAction = /^(test|retest|smoke.test|regression.test|qa|(?:add|write|run|fix|repair|update) (?:the )?tests?)\b/i;
  if ((software && (kind === 'verify' || testingAction.test(title))) || tests.test(title)) {
    return { label: 'Software testing', reason: 'The task focuses on verifying software or its tests.' };
  }
  if (kind === 'investigate') return { label: 'Investigation', reason: 'The source calls for investigation.' };
  const supplied = workCategory(item.work_category, repo);
  if (supplied) return { label: supplied, reason: 'Work category supplied by the source.' };
  const suggested = workCategory(item.suggestedCategory, repo);
  if (suggested) return { label: suggested, reason: 'Work category suggested by triage.' };
  if (/^(?:write|revise|update|document|add|edit|publish)\b.*\b(?:readme|docs|documentation|guide|manual|release notes)\b/i.test(title)) {
    return { label: 'Documentation', reason: 'The title identifies a documentation change.' };
  }
  if (work === 'code' || (!work && repo && ['build', 'fix'].includes(kind))) {
    return { label: 'Coding', reason: 'The source marks this as code or a repository build or fix.' };
  }
  return { label: 'Other', reason: 'No more specific work category matched.' };
}

// Today also lists jobs, proposals and Task Lake requests, which say what they are in their own fields.
// `task` is the source task behind a job, while its source still lists it.
export function rowCategory(item, task) {
  if (item.proposal) return categoryOf({ ...item.proposal, repo: item.repo, work: 'code' });
  const research = item.kind === 'research' || (item.kind === 'lake' && item.work !== 'code');
  if (research && item.status !== 'reported') return { label: 'Investigation', reason: 'This is a research run.' };
  if (item.approval || research || (!item.id && item.kind !== 'lake')) return categoryOf(item);
  const { title, repo } = item;
  if (task) return categoryOf({ ...task, title, repo: repo || task.repo });
  return categoryOf({ title, repo, work: 'code', kind: item.kind === 'check' ? 'verify' : null });
}

export function grouped(items, category = categoryOf) {
  const groups = new Map();
  for (const item of items) {
    const { label } = category(item);
    if (!groups.has(label)) groups.set(label, []);
    groups.get(label).push(item);
  }
  const extra = [...groups.keys()].filter(label => !coreCategories.includes(label) && label !== 'Other').sort();
  return [...coreCategories, ...extra, 'Other'].filter(label => groups.has(label))
    .map(label => ({ label, items: groups.get(label), category: label }));
}

/** What triage started by itself, newest first: each approval in the trace that carries triage's name. */
function history({ approvals, decisions, jobs, tasks }) {
  const byJob = new Map(jobs.map(job => [job.id, job]));
  const byRef = new Map(tasks.map(task => [task.ref, task]));
  const suggested = new Map(decisions.filter(event => event.job_id).map(event => [event.job_id, event.detail.work_category]));
  const rows = new Map();
  for (const event of [...approvals].reverse()) {
    const { task_ref } = event.detail;
    if (event.actor_role !== 'triager' || rows.has(task_ref)) continue;
    const job = byJob.get(event.job_id);
    const task = byRef.get(task_ref);
    rows.set(task_ref, {
      approval: event, job, task_ref, ref: task_ref, own_ref: ownRef(task_ref),
      title: job?.title || task?.title || task_ref, repo: job?.repo || task?.repo,
      work_category: task?.work_category, suggestedCategory: suggested.get(event.job_id),
      kind: task?.kind, work: task?.work || 'code',
    });
  }
  return grouped(rows.values());
}

/**
 * The lists on Today's Approve: `yours`, what one press would start; `blocked`, what cannot be started now;
 * `agent`, what triage started without a press.
 * @param {object} data
 * @param {object[]} data.approvals The task_sources.approved events, oldest first.
 * @param {object[]} data.decisions The triage.decided events, oldest first.
 */
/** Adds the category triage suggested for a task, when it suggested one for the text it has now. */
export function categorySuggester(decisions) {
  // Don't carry a verdict over from an old job or an earlier version of a task.
  const latest = new Map();
  for (const event of decisions) if (!event.job_id) latest.set(event.detail.task_ref, event);
  return task => {
    const event = latest.get(task.ref);
    return event?.detail.work_category && event.ts >= task.changed_at ? { ...task, suggestedCategory: event.detail.work_category } : task;
  };
}

export function approvalViews({ plans, waiting, ...data }) {
  const pending = waiting.map(categorySuggester(data.decisions));
  return {
    yours: grouped([...plans, ...pending.filter(task => task.can_start)]),
    blocked: grouped(pending.filter(task => !task.can_start)),
    agent: history(data),
  };
}
