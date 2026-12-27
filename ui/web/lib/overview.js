// The open tasks by project: every open task once, by project, inside its group or alone,
// with where each group stands read from the jobs. Pure: a view over tasks and jobs that starts
// and records nothing.
import { boundaryOf, groupTasks } from './task_groups.js';

export const GROUP_STATES = Object.freeze({
  plan_waiting: 'A plan waits for you',
  researching: 'Being researched',
  approved: 'Approved, runs under way',
  kept_separate: 'Research kept these separate',
  dismissed: 'You dismissed its plan',
  unlooked: 'Waiting for the proposer',
  yours: 'Yours to decide',
});
export const WHOSE_WORDS = Object.freeze({ agent: 'Agent', owner: 'Yours', other: 'Someone else' });

const STATE_OF = { held: 'researching', queued: 'researching', claimed: 'researching', running: 'researching', reported: 'plan_waiting', planned: 'approved', declined: 'kept_separate', rejected: 'dismissed' };
const KIND_WORDS = { note: ['shared note', 'shared notes'], folder: ['shared note folder', 'shared note folders'], blocker: ['blocker', 'blockers'] };

function whoseOf(task) {
  if (task.actor === 'agent') return 'agent';
  return task.actor === 'owner' || task.actor === 'owner_decides' ? 'owner' : 'other';
}

/** What binds a group, in a few words: tickets by name, the rest by count. */
export function bindWords(binds) {
  const parts = binds.filter((bind) => bind.kind === 'ticket').map((bind) => `ticket ${bind.id}`);
  for (const [kind, [one, many]] of Object.entries(KIND_WORDS)) {
    const count = binds.filter((bind) => bind.kind === kind).length;
    if (count) parts.push(count === 1 ? `1 ${one}` : `${count} ${many}`);
  }
  if (!parts.length) return '';
  return parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}

/**
 * @param {{tasks: object[], jobs: object[], options?: object}} input Jobs newest first, as the service lists them.
 * @returns {{counts: {open: number, groups: number, grouped: number, agent: number}, projects: object[]}}
 */
export function overviewModel({ tasks, jobs, options = {} }) {
  const open = new Map();
  for (const task of tasks) if (task.state === 'open') open.set(task.ref, task);
  const research = jobs.filter((job) => job.kind === 'research' && STATE_OF[job.status]);
  const covering = (refs) => research.find((job) => {
    const held = new Set([...(job.ticket_refs || []), ...(job.prerequisite_refs || [])]);
    return refs.filter((ref) => held.has(ref)).length * 2 >= refs.length;
  }) || null;
  const row = (ref, score = null) => {
    const task = open.get(ref);
    return { ref, handle: task.own_ref, title: task.title, whose: whoseOf(task), stage: task.stage || null, kind: task.kind || null, repo: task.repo || null, score };
  };
  const projects = new Map();
  const projectOf = (key) => {
    if (!projects.has(key)) projects.set(key, { project: key, groups: [], singles: [], open: 0 });
    return projects.get(key);
  };
  const { groups, singles } = groupTasks([...open.values()], options);
  for (const group of groups) {
    const members = group.members.map((member) => row(member.ref, member.score));
    const job = covering(group.refs);
    const state = job ? STATE_OF[job.status] : (members.some((member) => member.whose === 'agent') ? 'unlooked' : 'yours');
    const project = projectOf(group.project);
    project.open += members.length;
    project.groups.push({ id: group.id, refs: group.refs, cohesion: group.cohesion, bound_by: bindWords(group.binds), state, job_id: job ? job.id : null, job_title: job ? job.title : null, members });
  }
  for (const ref of singles) {
    const project = projectOf(boundaryOf(open.get(ref)));
    project.open += 1;
    project.singles.push(row(ref));
  }
  const list = [...projects.values()].sort((a, b) => (a.project === null) - (b.project === null)
    || b.groups.length - a.groups.length || b.open - a.open || String(a.project).localeCompare(String(b.project)));
  return {
    counts: { open: open.size, groups: groups.length, grouped: groups.reduce((sum, group) => sum + group.refs.length, 0), agent: [...open.values()].filter((task) => whoseOf(task) === 'agent').length },
    projects: list,
  };
}
