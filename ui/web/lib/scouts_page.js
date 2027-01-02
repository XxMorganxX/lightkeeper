// The Scouts page (SPEC, Scouts): what the scouts proposed, grouped by project beside the open one, the
// projects they look at and the scouts themselves. Their runs are on Activity. All shown text comes from files and models, so it goes through
// el() as text. The page holds its own data; app.js only says when to load and when to draw.
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { YOU_READ_IT } from './dashboard.js';
import { ago, nowSeconds } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';
import { visibleText } from './visible_text.js';
import { createFilmPlayer } from './film_player.js';
import { pickedWords } from './discussion_words.js';
import { discussControl } from './discuss_button.js';
import { createProjectsList } from './projects_list.js';
import { icon } from './icons.js';
import { SETUP, pages } from './project_words.js';
import { KINDS, kindOf, scoutsStatus } from './scouts_status.js';
import { EVENT_WORDS, approvedWords, byImportance, cannotApproveWhy, definitionFrom, nextWords, runWords, scheduleWords } from './scout_words.js';

const ARMED_SECONDS = 6;
const HOURS = [['', 'Only when I press Run now'], ['6', 'Every 6 hours'], ['12', 'Every 12 hours'], ['24', 'Every day'], ['72', 'Every 3 days'], ['168', 'Every 7 days']];
const BLANK = { name: '', path: '', exclude: [], system_prompt: '', request: '', model: 'sonnet', every_hours: 24, projects_max: 3, active_days: 14, tasks_max: 2, scouts_max: 3, intentions: [], events: [], film: false };

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {object[]} options.presets Definitions a new agent can start from (ui/config.json).
 * @param {() => object[]} options.machines The workers the page knows.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 * @param {{open: (n: number) => void, picked: (task: object) => number, ongoing: (task: object) => boolean}} options.discuss Talking a proposal through.
 * @param {() => void} options.onLoaded What the sidebar shows of the scouts may have changed.
 * @param {() => void} options.onJobMade An approval queued a job: the board needs reading again.
 */
export function createScouts({ api, presets, machines, toast, onError, onJobMade, discuss, research, onLoaded = () => {} }) {
  const held = { agents: null, tasks: [], limits: null, projects: null, error: null, unsupported: false };
  let shown = null; // the tab asked for; null until the first load says whether something waits on you
  let status = 'waiting';
  let project = ''; // the repo the proposals are narrowed to, in lower case
  let search = '';
  let selected = null;
  let revision = 0;
  const busy = new Set();
  let armed = null;
  let editing = null;
  const films = createFilmPlayer({ fetchVideo: api.filmVideo, redraw: () => draw() });
  const picked = { intentions: new Set(), events: new Set() };
  const intentionName = (key) => (held.limits?.intentions || []).find((entry) => entry.key === key)?.name || key;

  const waiting = () => byImportance(held.tasks.filter((task) => task.state === 'waiting'));

  async function load() {
    const request = ++revision; // an older answer never replaces a newer one
    try {
      const [agents, tasks, projects] = await Promise.all([api.scouts(), api.scoutTasks(), api.projects()]);
      if (request !== revision) return;
      Object.assign(held, { agents: agents.agents, limits: agents.limits, tasks, projects, error: null, unsupported: false });
    } catch (err) {
      if (request !== revision) return;
      // A service from before scouts answers 404: the page says so and nothing else breaks.
      held.unsupported = err.status === 404;
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
    onLoaded();
  }

  const TABS = [['tasks', 'Proposed tasks'], ['projects', 'Projects']];

  /** The tab on screen. A level's own old address shows the project list. */
  function tab() {
    if (shown === 'tasks' || shown === SETUP) return shown;
    if (shown) return 'projects';
    if (waiting().length) return 'tasks';
    return held.projects.projects.some((one) => one.listed) ? 'projects' : SETUP;
  }

  /** `#scouts=<key>` was opened, or `#scouts` with no key. A link may name a repo. */
  function show(key, repo = null) {
    if (key !== 'tasks' || shown !== 'tasks') status = 'waiting';
    // A link to one project's settings names its repo: the list opens on that row.
    if (key === 'tasks') project = (repo || '').toLowerCase();
    else if (repo) search = repo;
    else if (key === 'projects' || key === SETUP) search = '';
    shown = key;
    draw();
    return load();
  }

  /** One press at a time per thing; the lists are read again whatever happened. */
  async function press(key, call, done) {
    if (busy.has(key)) return;
    busy.add(key);
    draw();
    try {
      const answer = await call();
      if (done) toast(typeof done === 'function' ? done(answer) : done);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    await load();
    busy.delete(key);
    draw();
  }

  // A redraw keeps the node already shown, with its first listener (lib/reconcile.js). So each button
  // is keyed by what it does, and a listener may close over an id but never over something that changes.
  function button(text, key, onClick, { primary = false, label } = {}) {
    return el('button', { type: 'button', dataset: { key: `${key}:${text}` }, class: primary ? 'button small primary' : 'button small', text, 'aria-label': label || null, disabled: busy.has(key), on: { click: onClick } });
  }

  const projects = createProjectsList({ api, preset: presets.find((one) => one.by_project), press, button, research, intentions: () => held.limits?.intentions || [] });

  // ---------- proposed tasks ----------

  function part(title, ...content) {
    return el('section', {}, el('h4', { text: title }), ...content);
  }

  async function decide(n, action) {
    const answer = await api.decideScoutTask(n, action);
    // The list is right even if reading it again fails.
    if (answer?.task) held.tasks = [answer.task, ...held.tasks.filter((task) => task.n !== n)];
    if (action === 'approve') onJobMade();
    return answer;
  }

  const approve = (n) => press(`task:${n}`, () => decide(n, 'approve'), approvedWords);

  /** What starts a proposal from its discussion, or null when it cannot start. */
  function startOf(ref) {
    const task = waiting().find((one) => one.ref === ref);
    return !task || cannotApproveWhy(task) || busy.has(`task:${task.n}`) ? null
      : { label: 'Approve and run', note: YOU_READ_IT, run: () => approve(task.n) };
  }

  const groupKey = (task) => task.repo?.toLowerCase() || `folder:${task.project}`;
  const projectName = (repo) => held.projects?.projects.find((one) => one.repo?.toLowerCase() === repo.toLowerCase())?.name || repo;
  const taskName = (task) => (task.repo ? projectName(task.repo) : task.project || 'Folder');
  const capital = (word) => word.charAt(0).toUpperCase() + word.slice(1);

  function priorityMark(importance) {
    const bars = importance === 'normal' ? 2 : 3;
    return el('span', { class: 'priority-mark', 'aria-hidden': 'true' }, [1, 2, 3].map((n) => el('i', { class: n > bars ? 'dim' : null })));
  }

  function proposalRow(task) {
    return el('li', { dataset: { key: `proposal:${task.n}` } },
      el('button', { type: 'button', class: 'pick', 'aria-current': String(task.n === selected), on: { click: () => chooseTask(task.n) } },
        el('span', { class: 'pick-label' },
          el('span', { class: 'pick-title', text: task.title, title: task.title }),
          el('span', { class: 'pick-meta' }, rankFacts(task))),
        icon('next', 16)));
  }

  /** How much a proposal matters, how large it is and what it is for, as facts of a row. */
  function rankFacts(task) {
    const importance = task.importance || 'normal';
    return [el('span', { class: 'proposal-priority', dataset: { importance } }, priorityMark(importance), capital(importance)),
      task.size ? el('span', { text: capital(task.size) }) : null,
      task.intention ? el('span', { text: intentionName(task.intention) }) : null].filter(Boolean);
  }

  /** The one proposal open beside the list, and on Today. */
  function paneOf(task) {
    const key = `task:${task.n}`;
    const why = cannotApproveWhy(task);
    const pending = task.state === 'waiting';
    const kept = pending ? discuss.picked(task) : 0;
    return el('div', { class: 'proposal-pane', dataset: { key } },
      el('div', { class: 'scout-task-body' },
        el('div', { class: 'project-info' }, icon('repo'), task.repo || task.project, tags([{ text: task.ref, kind: 'ref' }, task.intention ? intentionName(task.intention) : null].filter(Boolean))),
        pending ? el('span', { class: 'approval-badge', dataset: { approval: 'pending' }, text: 'Needs your approval' }) : null,
        el('h3', { text: task.title }),
        task.critical_why ? part('Why it is critical', el('p', { text: task.critical_why })) : null,
        films.view('scout_task', task.ref, task.film),
        part('Outcome', el('p', { text: task.outcome })),
        part('Why it matters', el('p', { text: task.why })),
        part('Done when', el('ul', {}, task.done_when.map((item) => el('li', { text: item })))),
        task.evidence.length ? part('Where it was seen', task.evidence.map((entry) => el('figure', {},
          el('figcaption', {}, el('code', { text: `${entry.path}:${entry.line}` }), ` ${entry.shows}`), el('pre', { text: entry.quote })))) : el('p', { class: 'label', text: 'Not pinned to a line of code.' }),
        task.run_id && task.repo ? el('a', { class: 'proposal-run', href: `#activity=${encodeURIComponent(task.repo)}?run=${task.run_id}`, text: 'See the scout run that found this' }) : null,
        el('p', { class: 'label', text: `Proposed by ${task.agent_name} ${ago(task.created_at, nowSeconds())}${task.sha ? `, reading commit ${task.sha.slice(0, 7)}` : ''}.` }),
        pending && why ? el('p', { class: 'label scout-cannot', text: why }) : null,
        kept ? el('p', { class: 'label', dataset: { key: `${key}:picked` }, text: pickedWords(kept) }) : null),
      el('div', { class: 'scout-buttons' }, pending ? [
        why ? null : button('Approve and run', key, () => approve(task.n), { primary: true, label: `Approve and run ${task.title}` }),
        discussControl({ title: task.title, key: `${key}:Discuss`, small: true, ongoing: discuss.ongoing(task), onClick: () => discuss.open(task.n) }),
        button('Dismiss', key, () => press(key, () => decide(task.n, 'dismiss'), 'Moved to the Trash. It will not be proposed again.'), { label: `Dismiss ${task.title}` }),
      ] : [el('span', { text: capital(task.state) }), task.decided_at ? el('span', { class: 'label', text: ago(task.decided_at, nowSeconds()) }) : null,
        task.job_id ? el('a', { href: `#job=${task.job_id}`, text: task.job_status || 'Open job' }) : null]));
  }

  function chooseTask(n) {
    selected = n;
    draw();
    if (globalThis.matchMedia?.('(max-width: 860px)').matches) byId('scout-tasks').querySelector('.proposal-pane')?.scrollIntoView({ block: 'start' });
  }

  /** The list grouped by project, and the open one beside it. */
  function boardOf(tasks) {
    if (!tasks.length) return [el('p', { class: 'empty', dataset: { key: 'empty' }, text: status === 'waiting' ? 'Nothing waits on you.' : `No ${status} proposals.` })];
    const groups = new Map();
    for (const task of tasks) {
      if (!groups.has(groupKey(task))) groups.set(groupKey(task), []);
      groups.get(groupKey(task)).push(task);
    }
    const open = tasks.find((one) => one.n === selected) || tasks[0];
    selected = open.n;
    return [el('div', { class: 'proposal-list', dataset: { key: 'list' } }, Array.from(groups, ([key, items]) => {
      const found = held.projects?.projects.find((one) => one.repo?.toLowerCase() === key);
      const level = held.projects?.levels.find((one) => one.key === found?.level);
      return el('section', { class: 'bundle', dataset: { key } },
        el('h2', {}, taskName(items[0]), level ? el('span', { class: 'label', text: level.name }) : null),
        el('ol', { class: 'picks' }, items.map(proposalRow)));
    })), paneOf(open)];
  }

  // ---------- agents ----------

  function remove(agent) {
    const key = `scout:${agent.id}`;
    if (armed !== agent.id) {
      armed = agent.id;
      setTimeout(() => { if (armed === agent.id) { armed = null; draw(); } }, ARMED_SECONDS * 1000);
      return draw();
    }
    armed = null;
    return press(key, () => api.scoutAct(agent.id, 'remove'), `Removed ${agent.name}. What it proposed stays.`);
  }

  function agentCard(agent, now) {
    const key = `scout:${agent.id}`;
    const last = agent.last_run && runWords(agent.last_run, now);
    const live = agent.last_run && ['queued', 'running'].includes(agent.last_run.status);
    const act = (verb, done) => () => press(key, () => api.scoutAct(agent.id, verb), done);
    return el('li', { class: 'scout-card', dataset: { key } },
      el('header', {}, el('h3', { text: agent.name }), tags([KINDS[kindOf(agent)], agent.enabled ? null : 'Paused'].filter(Boolean))),
      el('p', { class: 'scout-request', text: agent.request }),
      el('dl', { class: 'machine-facts' }, (agent.by_project ? [
        ['Looks at', 'The projects that have a place, each as often as its page says'],
        ['Each run', `One project, up to ${agent.scouts_max} looks, ${agent.tasks_max} tasks, ${agent.model}`],
      ] : [
        ['Looks at', agent.path ? `${agent.path} on ${agent.machine}` : `Nothing, runs on ${agent.machine}`],
        ['Runs', scheduleWords(agent.every_hours)],
        agent.events?.length ? ['Also when', agent.events.map((key) => EVENT_WORDS[key] || key).join(', ')] : null,
        agent.intentions?.length ? ['Looks for', `${agent.intentions.map(intentionName).join(', ')}. ${Math.min(agent.scouts_max, agent.intentions.length)} at a time, in turn`] : null,
        ['Each run', `Up to ${agent.projects_max} projects, ${agent.tasks_max} tasks each, ${agent.model}`],
        agent.exclude.length ? ['Skips', agent.exclude.join(', ')] : null,
      ]).filter(Boolean).map(([label, value]) => el('div', {}, el('dt', { text: label }), el('dd', { text: value })))),
      el('p', { class: 'scout-state' }, el('span', { class: 'dot', dataset: { state: last ? last.dot : 'off' } }), el('span', { text: [last ? last.text : 'Has not run yet', nextWords(agent, now)].filter(Boolean).join('. ').replace(/\.\./g, '.') })),
      el('div', { class: 'scout-buttons' },
        live ? button('Cancel run', key, () => press(key, () => api.cancelScoutRun(held.agents.find((one) => one.id === agent.id).last_run.id), 'Cancelled.')) : agent.by_project ? null : button('Run now', key, act('run', `${agent.name} runs when ${agent.machine} is free.`)),
        button('Edit', key, () => open(held.agents.find((one) => one.id === agent.id))),
        button(agent.enabled ? 'Pause' : 'Resume', key, act(agent.enabled ? 'pause' : 'resume')),
        el('button', { type: 'button', class: 'button small danger', text: armed === agent.id ? 'Press again to remove' : 'Remove', disabled: busy.has(key), dataset: { key: `${key}:remove`, armed: armed === agent.id ? 'true' : null }, on: { click: () => remove(agent) } })));
  }

  // ---------- drawing ----------

  function filterButton(key, name, count, current, select) {
    return el('button', { type: 'button', dataset: { key: `filter:${key}` }, 'aria-pressed': String(current), on: { click: select } },
      name, el('span', { text: String(count) }));
  }

  function projectMenu() {
    const choices = new Map();
    for (const item of held.projects?.projects || []) if (item.repo) choices.set(item.repo.toLowerCase(), item.name);
    for (const task of held.tasks) choices.set(groupKey(task), taskName(task));
    if (project && !choices.has(project)) choices.set(project, project);
    return el('select', { 'aria-label': 'Filter by project', dataset: { key: 'project' }, on: { change: (event) => {
      location.hash = `#scouts=tasks${event.target.value ? `?project=${encodeURIComponent(event.target.value)}` : ''}`;
    } } }, el('option', { value: '', text: 'All projects' }),
    [...choices].sort((a, b) => a[1].localeCompare(b[1])).map(([value, text]) => el('option', { value, text, selected: value === project })));
  }

  function draw() {
    if (byId('scouts').hidden) return;
    const now = nowSeconds();
    const empty = (text) => [el('li', { class: 'empty', dataset: { key: 'empty' }, text })];
    byId('scouts-error').textContent = held.error ? visibleText(held.error) : '';
    byId('new-scout').disabled = Boolean(held.error) || !held.limits;
    const loading = held.projects === null;
    const here = loading ? null : tab();
    const tasks = waiting();
    const levels = loading ? [] : pages(held.projects, tasks).filter((one) => one.key !== SETUP);
    const total = levels.reduce((sum, level) => sum + level.projects.length, 0);
    const level = levels.find((one) => one.key === shown)?.key || '';
    byId('scout-settings').setAttribute('aria-current', here === SETUP ? 'page' : 'false');
    morphChildren(byId('scout-pages'), loading ? [] : TABS.map(([key, name]) => el('a', { class: 'tab', href: `#scouts=${key}`, 'aria-current': key === here ? 'page' : null, dataset: { key } }, name,
      el('span', { class: key === 'tasks' ? 'proposal-count' : 'scout-page-count', text: String(key === 'tasks' ? tasks.length : total) }))));
    byId('scout-tasks-part').hidden = here !== 'tasks';
    byId('scout-projects-part').hidden = here !== 'projects';
    byId('scout-start').hidden = here === 'tasks';
    byId('scout-cards-part').hidden = byId('scout-folder-part').hidden = here !== SETUP;

    const scoped = held.tasks.filter((task) => !project || groupKey(task) === project);
    const buttons = [];
    if (here === 'projects') {
      const options = [['', 'All', total], ...levels.map((one) => [one.key, one.name, one.projects.length])];
      for (const [key, name, count] of options) {
        buttons.push(filterButton(key || 'all', name, count, key === level, () => { location.hash = `#scouts=${key || 'projects'}`; }));
      }
    } else if (here === 'tasks') {
      for (const key of ['waiting', 'approved', 'dismissed']) {
        buttons.push(filterButton(key, capital(key), scoped.filter((task) => task.state === key).length, status === key, () => { status = key; draw(); }));
      }
    }
    const menu = here === 'projects'
      ? el('label', { class: 'search', dataset: { key: 'search' } }, icon('find'), el('input', { type: 'search', value: search, placeholder: 'Find project', 'aria-label': 'Find project', on: { input: (event) => { search = event.target.value; draw(); } } }))
      : projectMenu();
    morphChildren(byId('scout-filters'), buttons.length ? [el('div', { class: 'scout-choices', dataset: { key: 'choices' } }, buttons), menu] : []);
    // A node that is kept keeps what was typed or chosen in it, so what the page holds is put back.
    const [, kept] = byId('scout-filters').childNodes;
    if (kept && here === 'tasks') kept.value = project;

    projects.draw(held.projects, levels, level, search, tasks, now);
    const matching = scoped.filter((task) => task.state === status);
    morphChildren(byId('scout-tasks'), here === 'tasks' ? boardOf(status === 'waiting' ? byImportance(matching) : matching) : []);
    morphChildren(byId('scout-cards'), held.agents?.length ? held.agents.map((agent) => agentCard(agent, now)) : empty('None registered. A scout looks at your projects and proposes tasks. Nothing it proposes runs until you approve it.'));
  }

  /** What Activity names projects and checks by. */
  const registry = () => ({ projects: held.projects?.projects.filter((one) => one.listed) || [], intentionName });

  // ---------- the form ----------

  const form = byId('scout-form');
  const field = (name) => form.elements[name];

  function choices(select, entries, value) {
    select.replaceChildren(...entries.map(([key, text]) => el('option', { value: key, text })));
    select.value = value;
  }

  /** Checkboxes whose state is kept here: `set` holds the picked keys. */
  function checks(id, entries, set) {
    byId(id).replaceChildren(...entries.map(([key, text, help]) => el('label', { class: 'scout-check', title: help || null },
      el('input', { type: 'checkbox', checked: set.has(key), on: { change: () => { if (set.has(key)) set.delete(key); else set.add(key); } } }), el('span', { text }))));
  }

  function fillForm(definition) {
    picked.intentions = new Set(definition.intentions || []);
    picked.events = new Set([...(definition.events || []), ...(definition.film === true ? ['film'] : [])]);
    checks('scout-intentions', (held.limits.intentions || []).map((entry) => [entry.key, entry.name, entry.looks_for]), picked.intentions);
    choices(field('by_project'), [['yes', 'Projects: the project list, each at its own pace'], ['', 'A directory: one folder, on one machine']], definition.by_project ? 'yes' : '');
    showFolderFields();
    for (const name of ['name', 'path', 'system_prompt', 'request', 'projects_max', 'active_days', 'tasks_max', 'scouts_max']) field(name).value = definition[name] ?? BLANK[name] ?? '';
    field('exclude').value = (definition.exclude || []).join(', ');
    const names = [...new Set([...machines().map((worker) => worker.machine), definition.machine].filter(Boolean))];
    choices(field('machine'), names.map((name) => [name, name]), definition.machine || names[0] || '');
    choices(field('model'), held.limits.models.map((name) => [name, name]), definition.model);
    const hours = definition.every_hours == null ? '' : String(definition.every_hours);
    choices(field('every_hours'), HOURS.some(([key]) => key === hours) ? HOURS : [...HOURS, [hours, scheduleWords(Number(hours))]], hours);
  }

  function open(agent) {
    editing = agent || null;
    byId('scout-form-error').textContent = '';
    byId('scout-form-title').textContent = editing ? 'Edit scout' : 'New scout';
    byId('scout-save').textContent = editing ? 'Save' : 'Register';
    byId('scout-preset').hidden = Boolean(editing);
    const taken = new Set(held.agents.map((one) => one.name.toLowerCase()));
    const first = presets.findIndex((preset) => !taken.has(preset.name.toLowerCase()));
    choices(field('preset'), [...presets.map((preset, index) => [String(index), preset.name]), ['', 'Blank']], first < 0 ? '' : String(first));
    fillForm(editing || presets[first] || BLANK);
    byId('scout-dialog').showModal();
  }

  /** What a project's place decides is not asked of the scout. */
  function showFolderFields() {
    const byProject = field('by_project').value === 'yes';
    for (const node of form.querySelectorAll('[data-folder-only]')) node.hidden = byProject;
    checks('scout-events', [...(byProject ? [] : held.limits.events || []).map((key) => [key, EVENT_WORDS[key] || key]), ['film', 'Make a film of anything critical. Only with films on in your settings: it sends the text of the task to OpenAI']], picked.events);
  }

  field('by_project').addEventListener('change', showFolderFields);
  field('preset').addEventListener('change', () => fillForm(presets[Number(field('preset').value || -1)] || BLANK));
  byId('new-scout').addEventListener('click', () => open());
  byId('scout-cancel').addEventListener('click', () => byId('scout-dialog').close());
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const { definition, problem } = definitionFrom((name) => field(name).value, editing ? editing.enabled : true, {
      intentions: picked.intentions, events: [...picked.events].filter((key) => key !== 'film'), film: picked.events.has('film'),
    });
    byId('scout-form-error').textContent = problem || '';
    if (problem) return;
    byId('scout-save').disabled = true;
    try {
      await (editing ? api.scoutAct(editing.id, 'update', definition) : api.addScout(definition));
      byId('scout-dialog').close();
      toast(editing ? 'Saved. Its next run uses this.' : `Registered ${definition.name}.`);
      await load();
    } catch (err) {
      onError(err);
      byId('scout-form-error').textContent = visibleText(err.plain || String(err));
    } finally {
      byId('scout-save').disabled = false;
    }
  });

  /** What the Scouts row in the sidebar shows. */
  const light = () => ({ status: scoutsStatus(held, machines(), nowSeconds()), toDecide: waiting().length });

  /** What waits on you, for Today: the same proposals the Scouts page shows, and the same pane for one. */
  const proposals = () => (held.error ? [] : waiting());
  const wasRead = () => held.agents !== null && !held.error;
  function proposalPane(n) {
    const task = waiting().find((one) => one.n === n);
    return task ? paneOf(task) : null;
  }

  return { wasRead, proposals, proposalPane, rankFacts, startOf, load, draw, show, light, registry, anyScout: () => Boolean(held.agents?.length) };
}
