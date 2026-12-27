// The project list on the Scouts page (SPEC, Scouts): what the workers found,
// where each project is placed, and the presses that move one. All text comes from repos, so it goes
// through el() as text. The page around it owns the loading, the busy marks and the redraws.
import { byId, el } from './dom.js';
import { morphChildren } from './reconcile.js';
import { icon } from './icons.js';
import { visibleText } from './visible_text.js';
import { ago } from './format.js';
import { plural } from './today_words.js';
import { tags } from './tags.js';
import { UNPLACED, oneOffs, reportWords, standing, suggested, suggestedWords } from './project_words.js';

/** A kept node remembers what the person last did to it (lib/reconcile.js). The service's word wins. */
function settle(node) {
  if (node.nodeType !== 1) return;
  const want = node.getAttribute('data-want');
  if (want !== null) {
    if (node.nodeName === 'SELECT') node.value = want;
    else node.checked = want === 'true';
  }
  for (const child of Array.from(node.childNodes)) settle(child);
}

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {object|undefined} options.preset The project scout a press can start (ui/config.json).
 * @param {(key: string, call: () => Promise, done?: string) => Promise} options.press
 * @param {Function} options.button The page's keyed button.
 * @param {() => {key: string, name: string, looks_for: string}[]} options.intentions
 */
export function createProjectsList({ api, preset, press, button, intentions, research }) {
  let list = null;
  let counts = new Map(); // waiting proposals by repo
  const watchesOf = (repo) => (research.list() || []).filter((watch) => watch.repo.toLowerCase() === repo.toLowerCase());

  function researchSwitch(repo, name) {
    const known = research.list() !== null;
    const on = watchesOf(repo).length > 0;
    return el('label', { class: 'research-switch', title: !known ? 'The watch list is not read yet' : on ? 'Research starts by itself when related tasks are found' : 'Research runs only when you start it' },
      el('input', { type: 'checkbox', role: 'switch', 'aria-label': `Research watches ${name}`, checked: on, disabled: !known || research.busy(repo),
        dataset: { want: String(on) }, on: { change: (event) => (event.target.checked ? research.watch(repo) : research.unwatch(repo)) } }),
      el('span', { text: on ? 'Watching' : 'Off' }));
  }

  function researchLine(repo) {
    const count = research.eligible(repo);
    const topics = watchesOf(repo).map((watch) => watch.topic).filter(Boolean);
    return el('div', { class: 'project-research' },
      el('span', { text: [count ? `${plural(count, 'task', 'tasks')} could be researched` : 'No task to research now', topics.length ? `Watched for: ${topics.join(', ')}` : ''].filter(Boolean).join('. ') }),
      count ? el('button', { type: 'button', class: 'button small', text: 'Research…', 'aria-label': `Research ${repo}`, on: { click: () => research.open(repo) } }) : null);
  }

  /** Watched repos with no row above: their switch has to be somewhere. */
  function otherWatches() {
    const listed = new Set((list.projects || []).filter((entry) => entry.listed && entry.repo).map((entry) => entry.repo.toLowerCase()));
    const repos = new Map((research.list() || []).filter((watch) => !listed.has(watch.repo.toLowerCase())).map((watch) => [watch.repo.toLowerCase(), watch.repo]));
    return repos.size ? el('section', { class: 'project-panel project-watches', dataset: { key: 'watches' } }, el('h2', { text: 'Also watched for research' }),
      el('ul', {}, [...repos.values()].map((repo) => el('li', { class: 'project-watch', dataset: { key: `watch:${repo}` } }, el('span', { text: repo }), researchSwitch(repo, repo))))) : null;
  }
  const project = (key) => list.projects.find((one) => one.key === key);
  const change = (key, fields, done) => press(`project:${key}`, () => api.changeProjects([{ key, ...fields }]), done);
  const levelName = (key) => list.levels.find((level) => level.key === key)?.name || 'Not placed';

  function pickIntention(key, name) {
    const now = project(key).intentions;
    const next = now.includes(name) ? now.filter((one) => one !== name) : [...now, name];
    if (!next.length) return press(`project:${key}`, async () => { throw Object.assign(new Error('none'), { plain: 'Leave at least one thing to look for, or turn the project off.' }); });
    return change(key, { intentions: next });
  }

  function select(value, entries, label, onPick) {
    return el('select', { 'aria-label': label, dataset: { want: value }, on: { change: (event) => onPick(event.target.value) } },
      entries.map(([key, text, disabled]) => el('option', { value: key, text, disabled: Boolean(disabled), selected: key === value })));
  }

  function row(entry, now, level) {
    const { key, repo, name } = entry;
    const last = entry.last_look;
    const line = standing(entry, list.levels, list.scout, now);
    const levels = [...(entry.level ? [] : [['', 'Not placed']]), ...list.levels.map((item) => [item.key, item.name, item.every_hours != null && !repo])];
    const count = repo ? counts.get(repo.toLowerCase()) || 0 : 0;
    const link = repo ? `#scouts=tasks?project=${encodeURIComponent(repo)}` : null;
    const activity = repo ? `#activity=${encodeURIComponent(repo)}` : null;
    const words = { done: 'Succeeded', running: 'Running', queued: 'Queued', failed: 'Failed', cancelled: 'Cancelled' };
    const light = { done: 'on', running: 'lamp', queued: 'lamp', failed: 'bad' }[last?.status] || 'off';
    const label = words[last?.status] || 'Never run';
    const at = last?.ended_at ?? last?.requested_at;
    const when = !last || at == null ? '' : new Date(at * 1000).toDateString() === new Date(now * 1000).toDateString() ? 'today' : ago(at, now);
    const lastWords = !last ? 'Never' : last.status === 'done' ? when || 'Done' : last.status === 'failed' ? `Failed ${when}`.trim() : words[last.status] || last.status;
    return el('li', { class: 'project-row', dataset: { key: `project:${key}` } },
      el('details', {},
        el('summary', { title: line },
          el('span', { class: 'project-title' }, icon('next', 15),
            level.on ? el('span', { class: 'dot', dataset: { state: light }, role: 'img', 'aria-label': label, title: label }) : null,
            el('strong', { text: name })),
          el('span', { class: 'project-purpose', title: entry.about || '', text: entry.about || '–' }),
          count ? el('a', { class: 'proposal-count', href: link, 'aria-label': `${plural(count, 'proposal', 'proposals')} for ${name}`, text: String(count) }) : el('span', { class: 'project-none', text: '–' }),
          el(last && activity ? 'a' : 'span', { class: 'project-last', href: last ? activity : null, dataset: { status: last?.status || 'none' }, title: last && at != null ? ago(at, now) : null }, lastWords)),
        el('div', { class: 'project-detail' },
          el('div', { class: 'project-info' }, icon('repo'), repo || `${entry.folder}, no GitHub repo`, tags(entry.machines),
            list.scout && entry.machines.length ? button('Look now', `project:${key}`, () => press(`project:${key}`, () => api.scoutAct(list.scout.id, 'run', { project: key }), `A scout looks at ${name} next.`), { primary: true, label: `Look at ${name} now` }) : null),
          entry.about ? el('p', { text: entry.about }) : null,
          level.on ? el('p', { text: level.about }) : null,
          line ? el('p', { class: 'label', text: line }) : null,
          el('fieldset', { class: 'scout-checks' }, el('legend', { text: 'Look for' }), el('div', {}, intentions().map((one) => el('label', { class: 'scout-check', title: one.looks_for },
            el('input', { type: 'checkbox', dataset: { want: String(entry.intentions.includes(one.key)) }, checked: entry.intentions.includes(one.key), on: { change: () => pickIntention(key, one.key) } }), el('span', { text: one.name }))))),
          repo ? researchLine(repo) : null,
          el('div', { class: 'project-side' },
            repo ? [el('a', { href: link, text: plural(count, 'proposal', 'proposals') }), el('a', { href: activity, text: 'Activity' })] : null,
            el('label', {}, el('span', { text: 'It is' }), select(entry.kind, list.kinds.map((one) => [one.key, one.name]), `What ${name} is`, (value) => change(key, { kind: value }))),
            button('Take off the list', `project:${key}`, () => change(key, { listed: false }, `${name} is off the list. It is under One-offs if you want it back.`), { label: `Take ${name} off the list` })))),
      repo ? researchSwitch(repo, name) : null,
      select(entry.level || '', levels, `How often scouts look at ${name}`, (value) => change(key, { level: value }, `${name} moved to ${levelName(value)}.`)));
  }

  /** The first press: suggested places, and the scout that looks at them. */
  async function start() {
    const changes = suggested(list.projects, list.levels);
    if (changes.length) await api.changeProjects(changes);
    if (!list.scout) await api.addScout({ ...preset, enabled: true });
  }

  function startCard() {
    const changes = suggested(list.projects, list.levels);
    if (!list.scout && preset && !list.projects.length) {
      return el('div', { class: 'project-start', dataset: { key: 'start:none' } }, el('p', {}, 'Your projects appear here once a machine has found a repository. ', el('a', { class: 'link', href: '#machines', text: 'Look at your machines' })));
    }
    if (list.scout ? !changes.length : !preset) return null;
    const words = changes.length ? `${suggestedWords(changes, list.projects, list.levels)}.` : '';
    return el('div', { class: 'project-start', dataset: { key: `start:${Boolean(list.scout)}` } },
      el('p', {}, list.scout ? `Suggested places. ${words}` : `Nothing looks at your projects yet. A scout is an agent that reads a copy of one project at a time and proposes tasks. None starts until you approve it. Each look is a session on your own Claude plan. ${words}`),
      button(list.scout ? 'Use these places' : 'Start the project scout', 'project-start', () => press('project-start', start, list.scout ? 'Placed.' : 'The project scout is on. Its first looks start when a machine is free.'), { primary: true }));
  }

  /**
   * @param levels the levels of project_words.js pages(), and what is not placed
   * @param filter one level's key, or '' for all
   */
  function draw(next, levels, filter, query, tasks, now) {
    list = next;
    const shown = byId('project-list');
    if (!list) {
      morphChildren(byId('scout-start'), []);
      morphChildren(shown, [el('p', { class: 'empty', text: 'Loading' })]);
      return;
    }
    counts = new Map();
    for (const task of tasks) {
      const repo = task.repo?.toLowerCase();
      if (repo) counts.set(repo, (counts.get(repo) || 0) + 1);
    }
    byId('project-folder-note').textContent = visibleText(reportWords(list.reports, now));
    morphChildren(byId('scout-start'), [startCard()].filter(Boolean));
    const term = query.trim().toLowerCase();
    const matches = (entry) => [entry.name, entry.repo, entry.folder, entry.about].some((text) => text?.toLowerCase().includes(term));
    const others = !filter || filter === UNPLACED ? oneOffs(list.projects).filter(matches) : [];
    const groups = levels.filter((level) => !filter || filter === level.key)
      .map((level) => ({ ...level, projects: level.projects.filter(matches) })).filter((level) => level.projects.length);
    const rows = groups.flatMap((group) => group.projects.map((entry) => row(entry, now, group)));
    morphChildren(shown, [
      filter && groups[0]?.on ? el('p', { class: 'label', dataset: { key: 'level' }, text: groups[0].about }) : null,
      rows.length ? el('ul', { class: 'project-panel', dataset: { key: 'projects' } },
        el('li', { class: 'project-columns' }, ['Project', 'What it is', 'Proposed', 'Last scout run', 'Research', 'Scouts look'].map((text) => el('span', { text }))),
        rows) : null,
      !groups.length && !others.length ? el('p', { class: 'empty', dataset: { key: 'none' }, text: term ? 'No matching projects.' : 'No projects here yet.' }) : null,
      others.length ? el('details', { class: 'fold project-others', open: Boolean(term), dataset: { key: 'others' } }, el('summary', { text: `One-offs · ${others.length}` }),
        el('ul', {}, others.map((entry) => el('li', { class: 'project', dataset: { key: `project:${entry.key}` } },
          el('div', { class: 'project-words' }, el('p', { class: 'project-name' }, el('strong', { text: entry.name }), tags([{ text: entry.repo || entry.folder, kind: 'code' }])), entry.about ? el('p', { class: 'project-about', text: entry.about }) : null),
          el('div', { class: 'project-place' }, button('Add to the list', `project:${entry.key}`, () => change(entry.key, { listed: true }, `${entry.name} is on the list, not placed.`), { label: `Add ${entry.name} to the list` })))))) : null,
      !filter && !term ? otherWatches() : null,
    ].filter(Boolean));
    settle(shown);
  }

  return { draw };
}
