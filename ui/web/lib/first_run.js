// The first steps, shown over Today from the first start until an agent has come back with something: which
// are done, which is next, and the one thing to do about it. Every step reads what the page already holds.
import { copyable } from './copyable.js';
import { el } from './dom.js';
import { repoName } from './format.js';
import { icon } from './icons.js';

const NOT_BACK_YET = new Set(['held', 'queued', 'claimed', 'running']);

/** Whether a job has come back, one way or another: from then on the person has seen the whole way through. */
export const hasComeBack = (jobs) => jobs.some((job) => !NOT_BACK_YET.has(job.status));

const quantity = (count, one, many) => `${count} ${count === 1 ? one : many}`;

function machineStep(workers, here) {
  const online = workers.filter((worker) => worker.online);
  const ready = online.filter((worker) => worker.state !== 'blocked');
  if (ready.length) return { done: true, text: workers.length === 1 ? `${ready[0].machine} is ready for agents.` : `${quantity(ready.length, 'machine is', 'machines are')} ready for agents.` };
  const blocked = online.find((worker) => worker.machine === here.machine) || online[0];
  if (blocked) {
    return { text: `No agent may run on ${blocked.machine} yet. It says: ${blocked.reason || 'nothing more'}`.replace(/([^.])$/, '$1.'),
      hint: 'Before the first agent, one small session tests that an agent cannot get out. To see what is missing, and to test again:', commands: ['check_here', 'prove'] };
  }
  if (workers.length) return { text: `${workers.map((worker) => worker.machine).join(', ')}: no answer now.`, hint: 'What Lightkeeper does on this machine:', commands: ['status'] };
  return { text: 'This machine has not checked in yet. It does a few seconds after Lightkeeper starts.', hint: 'If it stays like this, see what is missing:', commands: ['check_here'] };
}

function codeStep(workers) {
  // One without a GitHub remote is named local.<machine>/<folder>: its folder says enough here.
  const repos = [...new Set(workers.flatMap((worker) => (Array.isArray(worker.repos) ? worker.repos : [])))].map((repo) => (repo.startsWith('local.') ? repoName(repo) : repo)).sort();
  if (!repos.length) return { text: 'No repository found yet. Lightkeeper looks for them in the folder you keep your code in.', hint: 'To name that folder:', commands: ['code_folder', 'restart'] };
  const named = repos.slice(0, 3).join(', ');
  return { done: true, text: `${quantity(repos.length, 'repository', 'repositories')} found: ${named}${repos.length > 3 ? ` and ${repos.length - 3} more` : ''}.` };
}

/**
 * @param {object} view
 * @param {{machine: string|null}} view.here
 * @param {object[]} view.workers
 * @param {object[]} view.jobs
 * @param {boolean} view.proposed Something is there to decide on or looks for work: a task, a scout, a source, a brain dump.
 * @returns {{key: string, title: string, state: 'done'|'next'|'later', text: string, hint?: string, commands?: string[], acts?: boolean}[]}
 */
export function firstRunSteps({ here, workers, jobs, proposed }) {
  const asked = jobs.length > 0 || proposed;
  const steps = [
    { key: 'machine', title: 'A machine', ...machineStep(workers, here) },
    { key: 'code', title: 'Your code', ...codeStep(workers) },
    { key: 'work', title: 'Something to do', done: asked,
      text: asked ? 'There is work to decide on, or something that looks for it.' : 'Write a job yourself, or let agents look for work and propose it. A proposal starts nothing.', acts: true },
    { key: 'result', title: 'You decide, twice',
      text: 'A session that can only read compares a job with your code first. No agent works on it before you start it here. When it is done, you read the change, then accept it, send it back or reject it.' },
  ];
  // The first that is not done is the one to do. The others wait: their commands would only distract.
  const next = steps.find((step) => !step.done);
  return steps.map(({ done, hint, commands, acts, ...step }) => {
    const state = done ? 'done' : 'later';
    return step.key !== next.key ? { ...step, state } : { ...step, state: 'next', ...(hint ? { hint, commands } : {}), ...(acts ? { acts } : {}) };
  });
}

/**
 * @param {object[]} steps From firstRunSteps.
 * @param {object} options
 * @param {string} options.promise What is never published before you accept it, in its fixed words.
 * @param {(name: string) => string} options.command
 * @param {() => void} options.onNewJob
 * @param {() => void} options.onHide
 */
export function firstRunView(steps, { promise, command, onNewJob, onHide }) {
  const act = (href, name) => el('a', { class: 'button', href, text: name });
  return el('section', { class: 'first-run', 'aria-labelledby': 'first-run-title', dataset: { key: 'first-run' } },
    el('header', {}, el('h2', { id: 'first-run-title', text: 'Start here' }),
      el('button', { type: 'button', class: 'button small', text: 'Hide', dataset: { key: 'hide' }, 'aria-label': 'Hide the first steps', on: { click: onHide } })),
    el('p', { class: 'first-run-promise', text: promise }),
    el('ol', {}, steps.map((step, index) => el('li', { dataset: { state: step.state, key: `step:${step.key}:${step.state}` } },
      el('span', { class: 'first-run-mark', role: 'img', 'aria-label': { done: 'Done', next: 'Next', later: 'Later' }[step.state] }, step.state === 'done' ? icon('check', 14) : String(index + 1)),
      el('div', { class: 'first-run-words' }, el('h3', { text: step.title }), el('p', { text: step.text }),
        step.hint ? el('p', { class: 'label', text: step.hint }) : null,
        step.commands ? copyable(step.commands.map((name) => command(name)).join('\n')) : null,
        step.acts ? [el('div', { class: 'setup-buttons' }, el('button', { type: 'button', class: 'button primary', text: 'Write a job', dataset: { key: 'write' }, on: { click: onNewJob } }),
          act('#scouts', 'Let scouts look'), act('#lake', 'Note down an idea'), act('#sources', 'Connect a source')),
          el('p', { class: 'label', text: 'An agent sends what it reads of your code to Anthropic, and works on your own Claude plan.' })] : null)))));
}
