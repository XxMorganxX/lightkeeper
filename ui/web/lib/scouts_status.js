// How the scouts are doing, for their light in the sidebar and the panel behind it.
// No DOM in here. A scout is what the owner sees as one: a project the project scout looks at, or a
// registered agent with a folder of its own. A later kind of scout adds its entries in scoutsFrom().
import { ago, duration, whenNext } from './format.js';
import { plural } from './today_words.js';

/** What each kind of scout searches. */
export const KINDS = { project: 'Project scout', directory: 'Directory scout' };

export const kindOf = (agent) => (agent.by_project ? 'project' : 'directory');

const LIVE = new Set(['queued', 'running']);
const BROKEN = new Set(['failed', 'offline']);
const COUNTED = new Set(['active', 'up', ...BROKEN]);

/** The state of one scout. `machines` are those that could do its next look. */
function entry({ key, name, kind, last, outcome = last, events = [], machines, enabled, heldBack, waiting, nextAt }, workers, now) {
  const scout = { key, name, kind, note: '', next: '' };
  if (last?.status === 'running') return { ...scout, state: 'active', note: `On ${last.machine} for ${duration(now - (last.started_at ?? last.requested_at))}` };
  const queued = last?.status === 'queued';
  // A look the owner asked for runs, paused or not.
  if (!enabled && !queued) return { ...scout, state: 'paused', note: 'Paused' };
  if (!machines.length) return { ...scout, state: 'waiting', note: 'No machine holds this repo' };

  // A look the owner asked for is given to one machine; any other look goes to whichever asks first.
  const able = queued ? [last.machine] : machines;
  const off = able.every((machine) => workers.some((worker) => worker.machine === machine && worker.online === false));
  const failed = outcome?.status === 'failed';
  const failure = failed ? `Failed ${ago(outcome.ended_at ?? outcome.requested_at, now)}. ${outcome.note || ''}`.trim() : '';
  const soon = `When ${able.join(' or ')} is ${off ? 'back' : 'free'}`;
  const next = queued ? soon : heldBack ? 'Held back' : nextAt == null ? (last && events.length ? 'When something happens there' : 'When you press Run now') : nextAt <= now ? soon : whenNext(nextAt, now);
  const held = heldBack && !queued ? `${plural(waiting, 'task waits', 'tasks wait')} on you` : '';
  return {
    ...scout, state: off ? 'offline' : failed ? 'failed' : 'up',
    note: [off ? `${able.join(' and ')} ${able.length > 1 ? 'are' : 'is'} off` : '', failure, held].filter(Boolean).join('. ').replace(/\.\./g, '.'),
    next,
  };
}

/**
 * Every scout: one for each project placed at a level that is looked at, or that the owner asked for a look
 * at wherever it is placed, and one for each folder agent.
 */
function scoutsFrom(agents, list, workers, now) {
  const shared = agents.find((agent) => agent.by_project);
  const looked = new Set(list.levels.filter((level) => level.every_hours != null).map((level) => level.key));
  const projects = !shared ? [] : list.projects.filter((project) => project.repo && (looked.has(project.level) || LIVE.has(project.last_look?.status))).map((project) => entry({
    key: `project:${project.key}`, name: project.name, kind: 'project', last: project.last_look, outcome: project.last_outcome, machines: project.machines,
    enabled: shared.enabled, heldBack: project.held_back || shared.held_back, waiting: project.held_back ? project.waiting : shared.waiting,
    nextAt: project.next_look_at,
  }, workers, now));
  const folders = agents.filter((agent) => !agent.by_project).map((agent) => entry({
    key: `scout:${agent.id}`, name: agent.name, kind: 'directory', last: agent.last_run, outcome: agent.last_outcome, events: agent.events, machines: [agent.machine],
    enabled: agent.enabled, heldBack: agent.held_back, waiting: agent.waiting, nextAt: agent.next_run_at,
  }, workers, now));
  return [...projects, ...folders];
}

/**
 * The light and the words beside it: green when every scout works, yellow when some do not, red when
 * none does. A paused scout, or one no machine can start, is listed and does not change the colour.
 * @param {{agents: object[]|null, projects: object|null, error: string|null, unsupported: boolean}} held
 */
export function scoutsStatus(held, workers, now) {
  if (held.unsupported) return { dot: 'off', words: 'Needs a newer service', scouts: [] };
  if (held.error) return { dot: 'bad', words: `Cannot read the scouts. ${held.error}`, scouts: [] };
  if (!held.agents || !held.projects) return { dot: 'off', words: 'Checking', scouts: [] };
  const scouts = scoutsFrom(held.agents, held.projects, workers, now);
  const counted = scouts.filter((scout) => COUNTED.has(scout.state));
  const broken = counted.filter((scout) => BROKEN.has(scout.state)).length;
  if (!counted.length) {
    const paused = scouts.some((scout) => scout.state === 'paused');
    return { dot: 'off', words: !scouts.length ? 'None set up' : paused ? 'Paused' : 'No machine can run them', scouts };
  }
  return { dot: !broken ? 'on' : broken < counted.length ? 'lamp' : 'bad',
    words: !broken ? `${counted.length === 1 ? 'It is' : `All ${counted.length} are`} up` : broken < counted.length ? `${counted.length - broken} of ${counted.length} up` : `${counted.length === 1 ? 'It is' : `All ${counted.length} are`} down`,
    scouts };
}
