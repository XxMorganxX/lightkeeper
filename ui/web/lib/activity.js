// Everything that runs in the background, one record per project: coding jobs,
// research and scout runs from the lists the page already holds. No DOM in here.
import { ago, clockMinutes, statusLabel, statusTone } from './format.js';
import { matches } from './dashboard.js';
import { placeFor } from './job_states.js';
import { RUN_STARTS, dayStart, daysBefore, inOrder, runSpans, summariseLog } from './log_stats.js';
import { shortResearchTitle } from './research_view.js';
import { plural } from './today_words.js';
import { NO_PROJECT, openMatches, openWork } from './work.js';

export const LANES = Object.freeze([
  { key: 'coding', name: 'Coding', icon: 'code' },
  { key: 'research', name: 'Research', icon: 'research' },
  { key: 'scouts', name: 'Scouts', icon: 'agents' },
]);
export const STRIP_DAYS = 7;
// How many scout runs the service lists at most (queue_service/config.json scouts.runs_shown).
export const SCOUT_RUNS_LISTED = 50;

const SECONDS_PER_HOUR = 3600;
const HAS_RUN = new Set(['claimed', 'running', 'in_review', 'merging', 'merged', 'failed', 'reported', 'planned', 'declined', 'checked', 'handled', 'delivering', 'delivered', 'pr_open']);
const LIVE = ['running', 'queued'];

/** A plan check reads a plan and writes no code, so it stands with research. */
export const laneOf = job => (job.kind === 'research' || job.kind === 'check' ? 'research' : 'coding');

/** A run that is over: its job may still wait on you, as a reported plan does. */
const isOver = job => placeFor(job) === 'finished' || job.status === 'reported';

/** When each attempt of a job started, and when one failed. */
function jobMarks(job, events) {
  const starts = events.filter(event => RUN_STARTS.has(event.kind)).map(event => ({ at: event.ts, failed: false }));
  const failures = events.filter(event => event.kind === 'run.failed').map(event => ({ at: event.ts, failed: true }));
  // A job whose start is not in the trace the page holds still ran on the day it last changed.
  if (!starts.length && !failures.length && HAS_RUN.has(job.status)) return [{ at: job.updated_at, failed: job.status === 'failed' }];
  return [...starts, ...failures];
}

function jobResult(job, jobs) {
  if (job.kind !== 'research' || job.status !== 'planned') return { result: statusLabel(job), tone: statusTone(job) };
  const blocks = jobs.filter(one => one.parent_job === job.id && one.kind !== 'check');
  const accepted = blocks.filter(one => ['merged', 'delivered'].includes(one.status)).length;
  return { result: blocks.length ? `${accepted} of ${plural(blocks.length, 'run', 'runs')} accepted` : statusLabel(job), tone: 'good' };
}

function jobRun(job, events, jobs) {
  const spans = runSpans(events);
  return { key: job.id, lane: laneOf(job), job, title: shortResearchTitle(job.title, job.repo), machine: job.machine, at: Number(job.updated_at) || 0,
    took: spans.length ? spans.reduce((sum, span) => sum + Math.max(0, span.end - span.start), 0) : null, ...jobResult(job, jobs) };
}

/** "Security scout", or the scout's own name for one that reads a folder. */
function scoutTitle(run, intentionName) {
  if (!run.project) return run.agent_name;
  const names = (run.intentions || []).map(intentionName);
  return names.length ? `${names.join(', ')} ${names.length === 1 ? 'scout' : 'scouts'}` : 'Scout';
}

function scoutResult(run) {
  if (run.status === 'running') return { result: 'Running', tone: 'live' };
  if (run.status === 'queued') return { result: 'Queued', tone: 'wait' };
  if (run.status === 'failed') return { result: 'Failed', tone: 'bad' };
  if (run.status === 'cancelled') return { result: 'Cancelled', tone: null };
  const proposed = run.sessions.reduce((sum, session) => sum + session.accepted.length, 0);
  return proposed ? { result: `Proposed ${plural(proposed, 'task', 'tasks')}`, tone: 'good' } : { result: 'Found nothing', tone: null };
}

function scoutRun(run, intentionName) {
  return { key: run.id, lane: 'scouts', scout: run, title: scoutTitle(run, intentionName), machine: run.machine,
    at: run.ended_at ?? run.started_at ?? run.requested_at, live: LIVE.includes(run.status),
    took: run.started_at && run.ended_at ? run.ended_at - run.started_at : null, ...scoutResult(run) };
}

/** The projects one scout run read. An agent with a folder names them by folder. */
function projectsOfScout(run, projectOfRepo, registry) {
  if (run.project) return [projectOfRepo(run.project)];
  const named = new Set(run.sessions.map(session => {
    const known = registry.find(one => [one.name, one.folder?.split('/').pop(), one.repo?.split('/').pop()].some(word => word?.toLowerCase() === session.project.toLowerCase()));
    return known?.repo ? projectOfRepo(known.repo) : known?.name || session.project;
  }));
  return named.size ? [...named] : [NO_PROJECT];
}

function scoutMarks(run) {
  if (!run.started_at) return [];
  return [{ at: run.started_at, failed: false }, ...(run.status === 'failed' ? [{ at: run.ended_at ?? run.started_at, failed: true }] : [])];
}

/** The start of each of the last `count` days, oldest first. */
export function lastDays(now, count = STRIP_DAYS) {
  const today = dayStart(now);
  return Array.from({ length: count }, (_, index) => daysBefore(today, count - 1 - index));
}

/** One line per kind of run: per day, how many started and how many failed. */
function stripOf(marks, starts) {
  return LANES.map(lane => ({ ...lane, days: starts.map((start, index) => {
    const end = starts[index + 1] ?? Infinity;
    const day = marks.filter(mark => mark.lane === lane.key && mark.at >= start && mark.at < end);
    return { start, runs: day.filter(mark => !mark.failed).length, failed: day.filter(mark => mark.failed).length };
  }) }));
}

function dayWord(at, now) {
  const days = Math.round((dayStart(at) - dayStart(now)) / 86400);
  if (days <= 0) return `at ${clockMinutes(at)}`;
  if (days === 1) return 'tomorrow';
  const date = new Date(at * 1000);
  return days < 7 ? `on ${date.toLocaleDateString([], { weekday: 'short' })}` : `on ${date.toLocaleDateString([], { day: 'numeric', month: 'short' })}`;
}

/** What runs next in a project, only as far as it is known. */
export function nextRun({ jobs, entries, watched, lane = '' }, now) {
  const queued = jobs.filter(job => placeFor(job) === 'queue' && (!lane || laneOf(job) === lane)).length;
  if (queued) return { text: `${queued} queued`, at: now, title: 'Waiting for a machine' };
  if (!lane || lane === 'scouts') {
    const held = entries.find(one => one.held_back && one.next_look_at != null);
    if (held) return { text: 'Scouts held', at: null, title: `${plural(held.waiting, 'proposed task waits', 'proposed tasks wait')} on you` };
    const next = entries.filter(one => one.next_look_at != null).map(one => one.next_look_at).sort((a, b) => a - b)[0];
    if (next != null) return next <= now ? { text: 'Scouts due', at: next, title: 'As soon as a machine is free' } : { text: `Scouts ${dayWord(next, now)}`, at: next };
  }
  if (watched && lane !== 'scouts') return { text: 'Research watching', at: null, title: 'Research starts when related tasks are found' };
  return { text: '', at: null };
}

function addScouts(log, runs) {
  const failed = runs.filter(run => run.scout?.status === 'failed');
  const days = log.days?.map(day => ({ ...day }));
  for (const run of failed) {
    const day = days?.findLast(one => run.at >= one.start);
    if (day) day.failed += 1;
  }
  return { figures: { ...log.figures, failed: log.figures.failed + failed.length }, days };
}

const ORDERS = {
  recent: (a, b) => b.live - a.live || b.lastAt - a.lastAt,
  name: () => 0,
  failed: (a, b) => b.failed - a.failed,
  open: (a, b) => b.openCount - a.openCount,
};

/**
 * @param {object} input
 * @param {object[]} input.tasks The sources' tasks, each with its full `ref`.
 * @param {object[]} input.jobs Every job the page holds.
 * @param {Map<string, object[]>} input.eventsByJob
 * @param {object[]|null} input.scoutRuns Scout runs, newest first, or null while they are not read.
 * @param {object[]} input.registry The project list of Scouts.
 * @param {(key: string) => string} input.intentionName
 * @param {object[]} input.watches Repos research is watched for.
 * @param {number} input.now Unix seconds
 * @param {number|null} input.days The range of the totals and run lists, today included; null for all.
 * @param {string} [input.lane] Only this kind of run; '' for all.
 */
export function activityModel({ tasks, jobs, eventsByJob, scoutRuns, registry = [], intentionName = key => key, watches = [], now, days, lane = '', query = '', order = 'recent' }) {
  const { rows: openRows, projectOfRepo, projectOfJob } = openWork({ tasks, jobs, registry });
  const since = days === null ? -Infinity : daysBefore(dayStart(now), days - 1);
  const starts = lastDays(now);
  const eventsOf = job => inOrder(eventsByJob.get(job.id) || []);
  const inLane = key => !lane || lane === key;

  const projects = new Map();
  const at = name => {
    if (!projects.has(name)) projects.set(name, { name, repos: new Set(), jobs: [], marks: [], runs: [], open: [], entries: [], watched: false });
    return projects.get(name);
  };
  for (const row of openRows) {
    const project = at(row.project);
    project.open.push(row);
    for (const task of row.members) if (task.repo) project.repos.add(task.repo.toLowerCase());
  }
  for (const job of jobs) {
    const project = at(projectOfJob(job));
    const key = laneOf(job);
    if (job.repo) project.repos.add(job.repo.toLowerCase());
    if (!inLane(key)) continue;
    project.jobs.push(job);
    project.marks.push(...jobMarks(job, eventsOf(job)).map(mark => ({ ...mark, lane: key })));
    if (isOver(job) && Number(job.updated_at) >= since) project.runs.push(jobRun(job, eventsOf(job), jobs));
  }
  const scouts = inLane('scouts') ? scoutRuns || [] : [];
  const counted = [];
  for (const run of scouts) {
    const shown = scoutRun(run, intentionName);
    const inRange = shown.live || shown.at >= since;
    if (inRange) counted.push(shown);
    for (const name of projectsOfScout(run, projectOfRepo, registry)) {
      const project = at(name);
      if (run.project) project.repos.add(run.project.toLowerCase());
      project.marks.push(...scoutMarks(run).map(mark => ({ ...mark, lane: 'scouts' })));
      if (inRange) project.runs.push(shown);
    }
  }
  for (const entry of registry) {
    if (!entry.repo) continue;
    const project = at(projectOfRepo(entry.repo));
    project.repos.add(entry.repo.toLowerCase());
    project.entries.push(entry);
  }
  for (const watch of watches) {
    const project = at(projectOfRepo(watch.repo));
    project.repos.add(watch.repo.toLowerCase());
    project.watched = true;
  }

  const needle = query.trim().toLowerCase();
  const list = [];
  for (const project of projects.values()) {
    const log = addScouts(summariseLog({ jobs: project.jobs, eventsByJob, now, days }), project.runs);
    const next = nextRun({ ...project, lane }, now);
    const live = project.jobs.some(job => placeFor(job) === 'work') || project.runs.some(run => run.scout?.status === 'running');
    const lastAt = Math.max(0, ...project.marks.map(mark => mark.at));
    project.runs.sort((a, b) => Boolean(b.live) - Boolean(a.live) || b.at - a.at);
    // The source and the project list may name one repo differently: say it as Scouts does.
    const label = project.repos.size === 1 && project.entries.length === 1 ? project.entries[0].name : project.name;
    const full = { ...project, label, repos: [...project.repos], log, next, live, lastAt, strip: stripOf(project.marks, starts),
      accepted: log.figures.accepted, failed: log.figures.failed, openCount: project.open.length,
      last: live ? 'Running now' : lastAt ? ago(lastAt, now) : '' };
    // A project nothing runs in, or will, is not a row; with a kind picked, open work alone is not a reason.
    if (!lastAt && !project.runs.length && !next.text && (lane || !project.open.length)) continue;
    if (needle && ![label, project.name].some(name => name.toLowerCase().includes(needle))) {
      full.open = project.open.filter(row => openMatches(row, needle));
      full.runs = project.runs.filter(run => [run.title, run.result, run.machine].some(text => String(text || '').toLowerCase().includes(needle)) || (run.job && matches(run.job, needle)));
      if (!full.open.length && !full.runs.length) continue;
      full.found = true;
    }
    list.push(full);
  }
  list.sort((a, b) => (a.name === NO_PROJECT) - (b.name === NO_PROJECT) || (ORDERS[order] || ORDERS.recent)(a, b) || a.label.localeCompare(b.label));

  const total = addScouts(summariseLog({ jobs: jobs.filter(job => inLane(laneOf(job))), eventsByJob, now, days }), counted);
  return { projects: list, total, starts, listedSince: listedSince(scouts, Math.min(since, starts[0])) };
}

/** From when scout runs are listed, when the service's list ends inside the range; else null. */
function listedSince(runs, since) {
  if (runs.length < SCOUT_RUNS_LISTED) return null;
  const oldest = Math.min(...runs.map(run => run.requested_at));
  return oldest > since + SECONDS_PER_HOUR ? oldest : null;
}

/** The project a link names: by its name, or by one of its repos. */
export function findProject(projects, key) {
  const wanted = String(key || '').toLowerCase();
  return projects.find(one => one.name.toLowerCase() === wanted || one.label.toLowerCase() === wanted) || projects.find(one => one.repos.includes(wanted)) || null;
}
