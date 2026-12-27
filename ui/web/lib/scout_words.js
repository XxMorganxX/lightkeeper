// The words and form values of the Scouts page (SPEC, Scouts). No DOM in here.
import { ago, clockMinutes, fill } from './format.js';
import { plural } from './today_words.js';

/** "Every day", "Every 3 days", "Every 6 hours", or by hand. */
export function scheduleWords(everyHours) {
  if (everyHours == null) return 'Only when you press Run now';
  if (everyHours % 24 === 0) return everyHours === 24 ? 'Every day' : `Every ${everyHours / 24} days`;
  return everyHours === 1 ? 'Every hour' : `Every ${everyHours} hours`;
}

const NUMBERS = ['projects_max', 'active_days', 'tasks_max', 'scouts_max'];

export const EVENT_WORDS = { commit: 'New commits land', failed_run: 'A coding run fails', signal: 'Another tool reports something' };

/** The definition a filled form means, or `{problem}` in plain words. `value(name)` reads a field. */
export function definitionFrom(value, enabled, picked = {}) {
  const text = (name) => value(name).trim();
  const definition = {
    name: text('name'), machine: text('machine'), path: text('path') || null,
    exclude: text('exclude').split(',').map((name) => name.trim()).filter(Boolean),
    system_prompt: text('system_prompt'), request: text('request'), model: text('model'),
    every_hours: text('every_hours') === '' ? null : Number(text('every_hours')), enabled,
    intentions: [...(picked.intentions || [])], events: [...(picked.events || [])], film: picked.film === true,
  };
  definition.by_project = text('by_project') === 'yes';
  // The list says where, how often and what for.
  if (definition.by_project) Object.assign(definition, { machine: '', path: null, exclude: [], every_hours: null, intentions: [], events: [] });
  for (const name of NUMBERS) definition[name] = Number(text(name));
  if (!definition.name || !(definition.machine || definition.by_project) || !definition.system_prompt || !definition.request) return { problem: 'Name, machine, system prompt and request are needed.' };
  if (definition.path && !/^(~$|~\/|\/)/.test(definition.path)) return { problem: 'Give the folder in full: start it with / or ~/.' };
  if (NUMBERS.some((name) => !Number.isInteger(definition[name]) || definition[name] < 1)) return { problem: 'The numbers must be whole and at least 1.' };
  return { definition };
}

/** What a run came to, with the dot that goes with it. */
export function runWords(run, now) {
  const proposed = run.sessions.reduce((sum, session) => sum + session.accepted.length, 0);
  if (run.status === 'queued') return { dot: 'wait', text: `Waiting for ${run.machine}` };
  if (run.status === 'running') return { dot: 'on', text: `Running on ${run.machine} for ${ago(run.started_at, now).replace(/ ago$/, '')}` };
  const when = ago(run.ended_at ?? run.requested_at, now);
  if (run.status === 'cancelled') return { dot: 'off', text: `Cancelled ${when}` };
  if (run.status === 'failed') return { dot: 'bad', text: `Failed ${when}. ${run.note || ''}`.trim() };
  return { dot: 'done', text: proposed ? `Proposed ${plural(proposed, 'task', 'tasks')} ${when}` : `Proposed nothing ${when}. ${run.note || ''}`.trim() };
}

/** When it runs next, in one phrase, from what the service worked out. */
export function nextWords(agent, now) {
  if (agent.last_run && ['queued', 'running'].includes(agent.last_run.status)) return '';
  if (!agent.enabled) return 'Paused';
  if (agent.held_back) return `Held back: ${agent.waiting} of its tasks wait on you`;
  if (agent.next_run_at == null) return '';
  if (agent.next_run_at <= now) return `Runs as soon as ${agent.machine} is free`;
  return agent.next_run_at - now < 86400 ? `Next at ${clockMinutes(agent.next_run_at)}` : `Next in ${plural(Math.round((agent.next_run_at - now) / 86400), 'day', 'days')}`;
}

/** Why a waiting task has no Approve button, or null when it has one. */
export function cannotApproveWhy(task) {
  if (!task.repo) return 'It names no repository, so no job can be made from it.';
  if (!task.machines.length) return `No machine holds ${task.repo}, so a job would never start.`;
  return null;
}

export function costWords(run) {
  const cost = run.sessions.reduce((sum, session) => sum + (Number(session.cost_usd) || 0), 0);
  return cost ? fill('${cost}', { cost: cost.toFixed(2) }) : '';
}

/** "a new commit in web", for a run an event started; '' for one by the clock or by hand. */
export function triggerWords(trigger) {
  if (!trigger) return '';
  const what = { commit: 'New commits', failed_run: 'A failed run', signal: 'A signal' }[trigger.kind] || trigger.kind;
  return `${what} in ${trigger.repo.split('/').pop()}`;
}

const ORDER = { critical: 0, high: 1, normal: 2 };

/** What matters most first, then the newest. */
export function byImportance(tasks) {
  return [...tasks].sort((a, b) => (ORDER[a.importance] ?? 2) - (ORDER[b.importance] ?? 2) || b.n - a.n);
}

/** What an approval did. The service may hold the job for a second look. */
export function approvedWords(answer) {
  if (answer?.job?.status !== 'held') return 'Approved. An agent starts on it when a machine is free.';
  const reason = answer.job.preflight?.reason;
  return `Approved, and held for you on Today. ${reason || 'Read it there before it runs.'}`;
}
