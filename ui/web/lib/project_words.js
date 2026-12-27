// The words of the project list (SPEC, Scouts). No DOM in here.
import { ago, clockMinutes } from './format.js';
import { plural } from './today_words.js';

const EVENTS = { commit: 'commits land', failed_run: 'a coding run fails', signal: 'a tool reports something' };

/** "Every 7 days, and when commits land or a coding run fails", for the heading of a level. */
export function levelWords(level) {
  if (level.every_hours == null) return 'Not looked at';
  const events = level.events.map((key) => EVENTS[key] || key);
  const when = events.length > 1 ? `${events.slice(0, -1).join(', ')} or ${events.at(-1)}` : events[0];
  return `Every ${plural(Math.round(level.every_hours / 24), 'day', 'days')}${when ? `, and when ${when}` : ''}`;
}

// The pages of Scouts that are no level.
export const UNPLACED = 'unplaced';
export const SETUP = 'setup';

/** The page a repo's tasks belong on: where its project is placed now, or Setup for one not known. */
export function pageOf(repo, projects) {
  const project = repo && projects.find((one) => one.repo && one.repo.toLowerCase() === repo.toLowerCase());
  return project ? project.level || UNPLACED : SETUP;
}

/** Every page in order, each with its projects and the tasks that wait there. */
export function pages(list, waiting) {
  const tasks = (key) => waiting.filter((task) => pageOf(task.repo, list.projects) === key);
  const listed = list.projects.filter((project) => project.listed);
  return [
    ...list.levels.map((level) => ({ key: level.key, name: level.name, about: levelWords(level), on: level.every_hours != null, projects: listed.filter((project) => project.level === level.key) })),
    { key: UNPLACED, name: 'Not placed', about: 'Nothing looks at these until you give them a place', on: false, projects: listed.filter((project) => !project.level) },
    { key: SETUP, name: 'Setup', about: '', on: false, projects: [] },
  ].map((page) => ({ ...page, tasks: tasks(page.key) }));
}

/** The page to open when none was asked for: the first with a task to decide on, else the first with a project, else Setup. */
export function firstPage(all) {
  return (all.find((page) => page.tasks.length) || all.find((page) => page.projects.length) || all.at(-1)).key;
}

/** The line under the tabs: how often, and what comes next. */
export function pageWords(page, scout, now) {
  if (!page.on) return page.about ? `${page.about}.` : '';
  const next = page.projects.filter((project) => project.next_look_at != null && !project.held_back).sort((a, b) => a.next_look_at - b.next_look_at)[0];
  if (scout && !scout.enabled) return `${page.about}. The scout is paused.`;
  if (!next) return `${page.about}.`;
  return `${page.about}. Next is ${next.name}, ${next.next_look_at <= now ? 'as soon as a machine is free' : nextTime(next.next_look_at, now)}.`;
}

const nextTime = (at, now) => (at - now < 86400 ? `at ${clockMinutes(at)}` : `in ${plural(Math.round((at - now) / 86400), 'day', 'days')}`);

export const oneOffs = (projects) => projects.filter((project) => !project.listed);

const isOn = (project, levels) => levels.some((level) => level.key === project.level && level.every_hours != null);

/** Where a project stands, in one line. `scout` is null until one is registered. */
export function standing(project, levels, scout, now) {
  if (!project.level) return project.start?.why || '';
  if (!isOn(project, levels)) return project.start?.level === project.level ? project.start.why || '' : '';
  if (!project.machines.length) return 'Waits: no machine holds this repo, so no scout can read it';
  const last = project.last_look;
  if (last?.status === 'running') return `A scout is looking now, on ${last.machine}`;
  if (last?.status === 'queued') return `Waits for ${last.machine}`;
  const looked = last ? `${last.status === 'failed' ? 'The last look failed' : 'Looked at'} ${ago(last.ended_at ?? last.requested_at, now)}` : 'Not looked at yet';
  if (!scout) return looked;
  if (!scout.enabled) return `${looked}. The scout is paused`;
  if (project.held_back) return `${looked}. Held back: ${project.waiting} of its tasks wait on you`;
  const next = project.next_look_at;
  if (next == null) return looked;
  if (next <= now) return `${looked}. Next as soon as ${project.machines.join(' or ')} is free`;
  return `${looked}. Next ${nextTime(next, now)}`;
}

/** The changes that put each listed project with a suggestion, and no place yet, where it is suggested. */
export function suggested(projects, levels) {
  const names = new Map(levels.map((level) => [level.key, level]));
  return projects.filter((project) => project.listed && !project.level && names.has(project.start?.level)
    && (project.repo || names.get(project.start.level).every_hours == null))
    .map((project) => ({ key: project.key, level: project.start.level, ...(project.start.intentions ? { intentions: project.start.intentions } : {}) }));
}

/** "Weekly: web, shop. Off: 6 projects." */
export function suggestedWords(changes, projects, levels) {
  const name = (key) => projects.find((project) => project.key === key).name;
  return levels.map((level) => [level, changes.filter((change) => change.level === level.key)]).filter(([, picked]) => picked.length)
    .map(([level, picked]) => `${level.name}: ${level.every_hours == null ? plural(picked.length, 'project', 'projects') : picked.map((change) => name(change.key)).join(', ')}`).join('. ');
}

/** Where the list comes from: what each machine last said about its code folders. */
export function reportWords(reports, now) {
  if (!reports.length) return 'No machine has looked through its code folders yet. Each one does within a minute of being free.';
  return ['The list is made of the repositories in your machines’ code folders, which each looks through once an hour.', ...reports.map((report) => (report.problem
    ? `${report.machine}: ${report.problem.replace(/\.$/, '')}.` : `${report.machine} looked through ${report.folder || 'no folder, for it has none,'} ${ago(report.seen_at, now)}.`))].join(' ');
}
