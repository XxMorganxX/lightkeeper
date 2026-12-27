// Open work by project: the sources' open tasks joined to the queue, without needing a job for every
// task, and which project a job or repo belongs to. The Activity page is drawn from it.
import { matches } from './dashboard.js';
import { placeFor } from './job_states.js';
import { overviewModel, WHOSE_WORDS } from './overview.js';
import { jobHolding } from './task_links.js';
import { statusLabel } from './format.js';

export const NO_PROJECT = 'No project';

/**
 * @param {object} input
 * @param {object[]} input.tasks The sources' tasks, each with its full `ref` (`<source>:<ref>`).
 * @param {object[]} input.jobs Newest first, as the service lists them.
 * @param {{repo: string|null, name: string}[]} [input.registry] The project list of Scouts.
 * @returns {{rows: object[], projectOfRepo: (repo: string) => string, projectOfJob: (job: object) => string}}
 */
export function openWork({ tasks, jobs, registry = [] }) {
  const byId = new Map(jobs.map(job => [job.id, job]));
  const byRef = new Map(tasks.map(task => [task.ref, task]));
  function taskLink(ref) {
    const job = jobs.find(one => one.task_ref === ref) || jobHolding(jobs, ref);
    if (job) return '#job=' + job.id;
    const task = byRef.get(ref);
    return task?.ready || task?.awaiting_approval ? '#task=' + encodeURIComponent(ref) : undefined;
  }
  const live = new Map();
  for (const job of jobs) {
    if (job.task_ref && placeFor(job) !== 'finished' && !live.has(job.task_ref)) live.set(job.task_ref, job);
  }
  const names = new Map(registry.filter(one => one.repo).map(one => [one.repo.toLowerCase(), one.name]));
  // A repo can host several projects. Only infer a name when it is unambiguous.
  const byRepo = new Map();
  for (const { repo, project } of tasks) {
    if (!repo || !project) continue;
    const key = repo.toLowerCase();
    if (!byRepo.has(key)) byRepo.set(key, project);
    else if (byRepo.get(key) !== project) byRepo.set(key, null);
  }
  const projectOfRepo = repo => byRepo.get(repo?.toLowerCase()) || names.get(repo?.toLowerCase()) || repo || NO_PROJECT;

  const rows = [];
  const linked = new Set();
  const projectByRef = new Map();
  for (const { project, groups, singles } of overviewModel({ tasks, jobs }).projects) {
    for (const group of groups) {
      const job = byId.get(group.job_id);
      if (job) linked.add(job.id);
      rows.push({ key: 'group:' + group.id, project, group, job, members: group.members,
        title: job?.title || group.bound_by || group.members[0].title });
    }
    for (const task of singles) {
      const job = live.get(task.ref);
      if (job) linked.add(job.id);
      rows.push({ key: job?.id || 'task:' + task.ref, project, job, task, members: [task], title: job?.title || task.title });
    }
  }
  for (const row of rows) {
    // overview.js groups a task that names no project under its repo.
    if (!byRef.get(row.members[0].ref)?.project) row.project = projectOfRepo(row.project);
    for (const task of row.members) {
      projectByRef.set(task.ref, row.project);
      task.href = taskLink(task.ref);
    }
    row.changed = row.job?.updated_at ?? Math.max(...row.members.map(task => Number(byRef.get(task.ref)?.updated_at) || 0));
  }
  const projectOfJob = job => projectByRef.get(job.task_ref) || projectByRef.get(job.ticket_refs?.[0])
    || job.project || projectOfRepo(job.repo);
  for (const job of jobs) {
    if (linked.has(job.id) || placeFor(job) === 'finished') continue;
    rows.push({ key: job.id, title: job.title, changed: job.updated_at, job, project: projectOfJob(job), members: [] });
  }
  rows.sort((a, b) => (b.changed || 0) - (a.changed || 0));
  return { rows, projectOfRepo, projectOfJob };
}

/** True when a row of open work mentions what was typed. */
export function openMatches({ job, members, title }, needle) {
  const contains = value => String(value || '').toLowerCase().includes(needle);
  return contains(title) || Boolean(job && (matches(job, needle) || contains(job.machine) || contains(statusLabel(job))))
    || members.some(t => matches(t, needle) || contains(t.stage) || contains(WHOSE_WORDS[t.whose]));
}
