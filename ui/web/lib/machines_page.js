// The Machines page: a card per machine with whether agents may run there and why not,
// the code it found, the health of each Claude login on it, and what it works on. It shows, links and gives
// commands to copy; it can start nothing on a machine. Another machine's words are text, never markup.
import { copyable } from './copyable.js';
import { el, svg } from './dom.js';
import { icon } from './icons.js';
import { machineState } from './job_words.js';
import { placeFor, isStalled } from './job_states.js';
import { mergesByItself } from './merge_stops.js';
import { codexWords, loginWords, machineFacts, repoFacts, sharedRepos } from './machine_facts.js';
import { steps } from './setup_words.js';
import { tags } from './tags.js';

function windowRow(window) {
  return el('li', { class: 'login-window', dataset: { tone: window.tone } },
    el('span', { text: window.name }),
    svg('svg', { class: 'login-bar', height: 6, 'aria-hidden': 'true' },
      svg('rect', { class: 'login-bar-ground', width: '100%', height: 6, rx: 3 }),
      svg('rect', { class: 'login-bar-used', width: `${window.share * 100}%`, height: 6, rx: 3 })),
    el('span', { class: 'login-used', text: [window.used, window.resets].filter(Boolean).join(', ') }));
}

function loginBlock(words) {
  return el('section', { class: 'machine-login', dataset: { dot: words.dot } },
    el('header', {},
      el('h3', { text: words.name }),
      words.runs ? el('span', { class: 'tag', text: 'Runs use this' }) : null,
      el('span', { class: 'machine-state' }, el('span', { class: 'dot', dataset: { state: words.dot } }), words.state)),
    el('p', { class: 'machine-email', text: words.title }),
    words.detail ? el('p', { class: 'label', text: words.detail }) : null,
    words.note ? el('p', { class: 'label', text: words.note }) : null,
    words.ends ? el('p', { class: 'login-ends', text: words.ends }) : null,
    words.windows.length ? el('ul', { class: 'login-windows' }, words.windows.map(windowRow)) : null);
}

/** Why no agent starts here now, with what to do about it, or null. */
function trouble(worker, { here, command }) {
  const block = (tone, title, why, ...more) => el('section', { class: 'machine-login machine-trouble', dataset: { dot: tone } },
    el('h3', { text: title }), why ? el('p', { class: 'machine-why', text: why }) : null, more);
  if (!worker.online) return block('off', 'It does not answer', null,
    el('p', { class: 'label', text: worker.machine === here.machine ? 'Lightkeeper sees nothing of this machine\'s worker. What it does now:' : 'It goes on by itself once it is on and Lightkeeper runs there. Work that is only on it waits for it.' }),
    worker.machine === here.machine ? copyable(command('status')) : null);
  if (worker.state === 'blocked') return block('bad', 'No agent may run here yet', worker.reason,
    el('p', { class: 'label', text: worker.machine === here.machine ? 'To see what is missing, and to test again:' : 'To see what is missing, run this on the host. To test again, add --isolation.' }),
    copyable(worker.machine === here.machine ? `${command('check_here')}\n${command('prove')}` : command('check', { name: worker.machine })));
  if (worker.has_room === false && worker.waiting_for) return block('wait', 'It takes nothing new now', worker.waiting_for);
  return null;
}

function repoRow(repo) {
  return el('li', {}, el('span', { text: repo.name }), tags([repo.onlyBranch ? { text: 'Branches only', kind: 'quiet', title: 'What an agent makes here can become a branch. A pull request needs a GitHub remote, and gh signed in on this machine.' } : null]),
    repo.path ? el('span', { class: 'label', text: repo.path }) : null,
    repo.problem ? el('span', { class: 'machine-problem', text: repo.problem }) : null);
}

function code(worker, { here, command }) {
  const repos = repoFacts(worker);
  if (repos.length) return el('section', { class: 'machine-repos' }, el('h3', { text: `Repositories (${repos.length})` }), el('ul', {}, repos.map(repoRow)));
  return el('section', { class: 'machine-repos' }, el('h3', { text: 'No repositories yet' }),
    worker.machine === here.machine && !here.joined
      ? [el('p', { class: 'label', text: 'Lightkeeper looks for them in the folder you keep your code in. To name one:' }), copyable(`${command('code_folder')}\n${command('restart')}`)]
      : el('p', { class: 'label', text: 'Its code folders are in your settings, under this machine\'s name. Lightkeeper looks for repositories in them.' }));
}

function card(worker, jobs, about) {
  const { here } = about;
  const doing = machineState(worker, jobs);
  const logins = worker.about && Array.isArray(worker.about.logins) ? worker.about.logins : null;
  const atWork = jobs.filter((one) => one.machine === worker.machine && placeFor(one) === 'work' && !mergesByItself(one));
  const isHere = worker.machine === here.machine;
  const repos = repoFacts(worker);
  return el('li', { class: 'machine-card', dataset: { key: `card:${worker.machine}` } },
    el('header', {},
      icon('machine', 22),
      el('h2', { text: worker.machine }),
      tags([isHere ? 'This machine' : null, isHere && !here.joined ? 'Host' : null]),
      el('span', { class: 'machine-state' }, el('span', { class: 'dot', dataset: { state: doing.dot } }), doing.words)),
    trouble(worker, about),
    // Without code the machine has nothing to do, so that comes before how it is.
    repos.length ? null : code(worker, about),
    atWork.map((job) => el('p', { class: 'machine-job' }, isStalled(job) ? 'Stalled: ' : 'Working on ', el('a', { href: `#job=${job.id}`, text: job.title }))),
    logins
      ? logins.map((login) => loginBlock(loginWords(login, worker.about_stale === true)))
      : el('section', { class: 'machine-login' }, el('h3', { text: 'Claude logins' }), el('p', { class: 'label', text: 'Not reported yet.' })),
    worker.about && worker.about.codex ? loginBlock(codexWords(worker.about.codex, worker.about_stale === true)) : null,
    el('dl', { class: 'machine-facts' }, machineFacts(worker).map(([label, value]) =>
      el('div', {}, el('dt', { text: label }), el('dd', { text: value })))),
    repos.length ? code(worker, about) : null);
}

/**
 * @param {object} about
 * @param {{machine: string|null, joined: string|null}} about.here The machine this page is on, and the host it joined, if it did.
 * @param {(name: string, values?: object) => string} about.command
 */
export function machineCards(workers, jobs, loaded, about) {
  // The one you sit at first: with one machine there is only that one.
  const order = (worker) => (worker.machine === about.here.machine ? 0 : 1);
  if (workers.length) return [...workers].sort((a, b) => order(a) - order(b)).map((worker) => card(worker, jobs, about));
  if (!loaded) return [el('li', { class: 'empty', dataset: { key: 'empty' }, text: 'Loading' })];
  return [el('li', { class: 'machine-card', dataset: { key: 'none' } }, el('p', { text: 'No machine has checked in yet. This one does a few seconds after Lightkeeper starts. If it stays like this:' }),
    copyable(about.command('check_here')))];
}

/** The line under the title. With one machine it says that this is enough. */
export function machinesWords(workers) {
  if (workers.length > 1) return 'The computers your agents work on. A job goes to one that has its repository, and its result stays there until you accept it.';
  return 'The computers your agents work on. One is enough. Another lets more work happen at once, or goes on while this one sleeps.';
}

/** A row for each repo several machines hold: which of them should work on it. */
export function preferredRows(workers, preferred, choose) {
  return sharedRepos(workers, preferred).map((one) => el('li', { dataset: { key: `prefer:${one.repo}:${one.preferred}` } },
    el('span', { text: one.repo }),
    el('select', { 'aria-label': `Machine for ${one.repo}`, on: { change: (event) => choose(one.repo, event.target.value || null) } },
      [['', 'No preference'], ...one.machines.map((name) => [name, name])]
        .map(([value, text]) => el('option', { value, text, selected: value === one.preferred })))));
}

/** How to add a machine: commands to copy, because the page can start nothing on another computer. */
export function addMachineDialog({ here, command, machines }) {
  const host = here.joined || here.machine || 'buildbox';
  const others = machines.filter((name) => name !== (here.joined || here.machine)); // the host cannot be taken away
  const dialog = el('dialog', { class: 'add-job', 'aria-labelledby': 'add-machine-title' },
    el('form', { method: 'dialog' },
      el('header', {}, el('h2', { id: 'add-machine-title', text: 'Add a machine' }),
        el('p', { text: 'Any computer of yours that ssh can reach, with a Mac or Linux on it. The two talk over ssh only.' })),
      el('section', { class: 'setup-part' }, el('h3', { text: 'A computer you sit at' }), steps([
        ['On that computer, clone Lightkeeper and install what docs/getting-started.md lists.'],
        [`There, let it join ${host}. Write the host as you would type it after ssh.`, copyable(command('join', { host }))],
        ['Start it. It gets this page too, unless you add --no-page to the line before.', copyable(command('up'))]])),
      el('section', { class: 'setup-part' }, el('h3', { text: 'A server you only reach by ssh' }), steps([
        [`On ${here.joined || 'this machine'}, the host, add it. buildbox is its name here, and after --ssh what you type after ssh.`, copyable(command('add_machine'))],
        ['See what it still needs.', copyable(command('check_added'))]]),
      el('p', { class: 'label', text: 'It gets no page and no key that can approve. A Mac should join, not be added: ssh cannot open its Claude login.' })),
      others.length ? el('details', { class: 'fold' }, el('summary', { text: 'Take one away' }),
        el('p', { class: 'label', text: 'On the host. It is refused while the machine holds a result you have not decided on.' }),
        others.map((name) => copyable(command('remove_machine', { name })))) : null,
      el('footer', {}, el('button', { type: 'button', class: 'button primary', text: 'Done', on: { click: () => dialog.close() } }))));
  dialog.addEventListener('close', () => dialog.remove(), { once: true });
  return dialog;
}
