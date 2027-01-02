// The Activity page: one row per project over everything that runs in the
// background, and a page for one project. It shows and links; it starts, stops and approves nothing.
import { byId, el, svg } from './dom.js';
import { icon } from './icons.js';
import { morphChildren } from './reconcile.js';
import { quantity } from './dashboard.js';
import { shortDuration, statusLabel, statusTone, whenLabel } from './format.js';
import { voiceTag } from './task_lake_page.js';
import { GROUP_STATES, WHOSE_WORDS } from './overview.js';
import { ticketLine } from './plan_blocks.js';
import { proposalRows, shortResearchTitle } from './research_view.js';
import { stageWord } from './waiting_tasks.js';
import { LANES, activityModel, findProject } from './activity.js';
import { CUTS, paintWater } from './activity_water.js';
import { sceneryOn, stillPicture } from './picture.js';
import { activeByDay, strokes } from './reflections.js';
import { createScoutRuns } from './scout_runs.js';

// What an opened row shows of each list; the project's own page has the rest.
const ROWS_SHOWN = 6;
const outcomes = ['accepted', 'rejected', 'failed'];
const glyphs = { accepted: 'check', merged: 'check', delivered: 'check', delivering: 'work', pr_open: 'review', rejected: 'rejected', failed: 'failed', running: 'work', claimed: 'work',
  merging: 'work', in_review: 'review', reported: 'plan', queued: 'log', held: 'approve' };
const laneIcons = Object.fromEntries(LANES.map(lane => [lane.key, lane.icon]));

export const activityLink = (name, run = '') => '#activity=' + encodeURIComponent(name) + (run ? '?run=' + run : '');
const cell = (text, name = '', title = text) => el('span', { class: name, title: title || null, text: text || '–' });
const weekday = start => new Date(start * 1000).toLocaleDateString([], { weekday: 'short', day: 'numeric' });

// ---------- the totals ----------

const outcomeWords = { accepted: 'Accepted', rejected: 'Rejected', failed: 'Failed' };

// In the water the bars stand on the inlet's horizon. Across, everything is in percent, so the words keep
// their size at any width.
const WATERLINE = 96;

/** One project's stroke in the water under a day. */
function reflection({ name, depth, width, height, flip, shift, cut }, x, wide, water) {
  const mark = svg('path', { class: 'project-cut', d: CUTS[cut], transform: `translate(${shift} 0) scale(${flip * width} ${height})`,
    'data-key': name, 'data-traced': water.traced === name ? '' : null });
  mark.addEventListener('pointerenter', () => water.trace(name));
  mark.addEventListener('pointerleave', () => water.trace(null));
  return svg('svg', { x: `${x - wide / 2}%`, y: WATERLINE + depth - 6, width: `${wide}%`, height: 12, viewBox: '-60 -6 120 12',
    preserveAspectRatio: 'none', overflow: 'visible', 'data-key': name }, mark);
}

/** @param {object} [water] With scenery on: who ran on each day, which project is traced, and how to say which is. */
function chart(days, water) {
  const peak = Math.max(1, ...days.map(d => d.accepted + d.rejected + d.failed));
  const across = water ? 100 : 350;
  const base = water ? WATERLINE : 56;
  const tall = water ? 84 : 54;
  const step = across / days.length;
  const width = step * (days.length <= 7 ? water ? .5 : .54 : .74);
  const place = value => (water ? `${value}%` : value);
  const dateFormat = new Intl.DateTimeFormat(undefined, days.length <= 7 ? { weekday: 'short' } : { day: 'numeric', month: 'short' });
  const bars = days.map((day, index) => {
    const date = new Date(day.start * 1000);
    const x = (index + .5) * step;
    const group = svg('g', {}, svg('title', {}, date.toLocaleDateString() + ' · ' + outcomes.map(k => day[k] + ' ' + k).join(', ')));
    let y = base;
    for (const k of outcomes) {
      if (!day[k]) continue;
      const height = tall * day[k] / peak;
      y -= height;
      group.append(svg('rect', { class: 'bar ' + k, x: place(x - width / 2), y, width: place(width), height: Math.max(1, height - 1), rx: 2 }));
    }
    if (water) group.append(...strokes(water.active[index].map(project => project.name)).map(one => reflection(one, x, width * 1.4, water)));
    if (days.length <= 7 || index % 6 === 3) group.append(svg('text', { x: place(x), y: water ? 191 : 74 }, dateFormat.format(date)));
    return group;
  });
  return svg('svg', { class: 'chart', viewBox: water ? null : '0 0 350 80', 'data-tracing': water?.traced ? '' : null, role: 'img', 'aria-label': 'Daily outcomes, oldest first' }, bars);
}

/** What the strokes are, or which days the traced project ran. It repeats what its row says. */
function waterKey(days, active, traced) {
  const project = active.flat().find(one => one.name === traced);
  const ran = days.filter((day, index) => active[index].some(one => one.name === traced)).map(day => weekday(day.start));
  return el('div', { class: 'activity-key', 'aria-hidden': 'true' },
    el('strong', { text: traced ? project?.label || traced : 'Project reflections' }),
    el('span', { text: !traced ? 'One stroke per active project each day' : ran.join(' · ') || 'No runs on these days' }));
}

let pool = null; // The inlet, painted once and kept between drawings.
function chartParts(days, projects, water) {
  if (!sceneryOn()) return [chart(days)];
  pool ||= el('div', { class: 'activity-water' });
  const active = activeByDay(days.map(day => day.start), projects);
  const picture = pool.childNodes[0] || stillPicture('activity-picture', paintWater);
  morphChildren(pool, [picture, chart(days, { ...water, active })]);
  return [waterKey(days, active, water.traced), pool];
}

function summary({ figures, days }, projects, water) {
  const stats = outcomes.map(k => el('li', { class: k },
    el('span', {}, icon(glyphs[k], 16), outcomeWords[k]), el('b', { text: figures[k] })));
  stats.push(el('li', { title: 'Median time from release to a result' },
    el('span', {}, icon('log', 16), 'Median to a result'), el('b', { text: shortDuration(figures.medianToResult) || '–' })));
  morphChildren(byId('activity-stats'), stats);
  byId('activity-chart').hidden = !days;
  if (sceneryOn()) byId('activity').setAttribute('data-water', '');
  else byId('activity').removeAttribute('data-water');
  morphChildren(byId('activity-chart'), days ? chartParts(days, projects, water) : []);
}

// ---------- seven days ----------

const dayState = ({ runs, failed }) => (failed ? 'failed' : runs ? 'ran' : 'none');
const dayWords = (lane, day) => `${lane.name}, ${weekday(day.start)}: ${day.runs || day.failed ? [quantity(day.runs, 'run'), day.failed ? day.failed + ' failed' : ''].filter(Boolean).join(', ') : 'no run'}`;

function strip(project) {
  const words = project.strip.map(lane => {
    const days = lane.days.filter(day => dayState(day) !== 'none').length;
    const failed = lane.days.filter(day => day.failed).length;
    return `${lane.name} on ${quantity(days, 'day')}${failed ? `, failed on ${failed}` : ''}`;
  }).join('. ');
  return el('span', { class: 'strip', role: 'img', 'aria-label': 'Last 7 days. ' + words },
    project.strip.flatMap(lane => lane.days.map(day => el('i', { title: dayWords(lane, day), dataset: { day: dayState(day) } }))));
}

function lanes(project) {
  return el('section', { class: 'activity-card activity-lanes', dataset: { key: 'lanes' } },
    el('h2', { text: 'How often it runs' }),
    el('div', { class: 'lane lane-days' }, el('span', { text: 'Last 7 days' }), project.strip[0].days.map(day => el('span', { text: weekday(day.start) }))),
    project.strip.map(lane => el('div', { class: 'lane' },
      el('span', { class: 'lane-name' }, icon(lane.icon, 16), lane.name, el('small', { text: quantity(lane.days.reduce((sum, day) => sum + day.runs, 0), 'run') })),
      lane.days.map(day => el('span', { class: 'lane-day', role: 'img', title: dayWords(lane, day), 'aria-label': dayWords(lane, day), dataset: { day: dayState(day) }, text: day.runs > 1 ? String(day.runs) : '' })))));
}

// ---------- open tasks and jobs ----------

function membersOf({ group, job, members }) {
  return el('div', { class: 'work-members' },
    el('div', { class: 'work-binding' }, icon('connection', 15),
      [GROUP_STATES[group.state], group.bound_by, Math.round(group.cohesion * 100) + '% tied'].filter(Boolean).join(' · '),
      job && el('a', { href: '#job=' + job.id }, 'Open plan ', icon('open', 14))),
    members.map(t => el(t.href ? 'a' : 'div', { class: 'work-line', href: t.href, dataset: { key: t.ref } },
      el('span', { class: 'work-name' }, cell(t.title, '', t.ref + ' · ' + t.title)),
      cell(stageWord(t), 'work-state'), cell(WHOSE_WORDS[t.whose], 'work-kind'))));
}

function openRow({ job, group, task, title, changed, key }, now) {
  const tone = job ? statusTone(job) : task?.whose === 'agent' ? 'agent' : '';
  const symbol = group ? 'plan' : job ? glyphs[job.status] || 'task' : task.whose === 'agent' ? 'idea' : 'people';
  const state = job ? statusLabel(job) : group ? GROUP_STATES[group.state] : stageWord(task) || 'Open';
  const kind = group ? (job ? 'Plan' : 'Group') + ' · ' + quantity(group.members.length, 'task')
    : job ? { research: 'Research', check: 'Plan check', fix: 'Merge fix' }[job.kind] || 'Coding' : 'Task · ' + WHOSE_WORDS[task.whose];
  const href = group ? undefined : job ? '#job=' + job.id : task?.href;
  const words = task && job ? task.title : shortResearchTitle(title, job?.repo);
  const line = el(group ? 'summary' : href ? 'a' : 'div', { class: 'work-line', href, dataset: { key, tone } },
    el('span', { class: 'work-name' }, icon(symbol), cell(words, '', [task?.ref, words, job?.machine].filter(Boolean).join(' · ')), job && voiceTag(job)),
    cell(state, 'work-state'), cell(kind, 'work-kind'), cell(changed ? whenLabel(changed, now) : '', 'work-time'));
  return group ? el('details', { class: 'work-plan', dataset: { key } }, line, membersOf({ job, group, members: group.members })) : line;
}

const columns = labels => el('div', { class: 'work-columns' }, labels.map(label => cell(label)));

function openList(rows, now, limit = Infinity) {
  if (!rows.length) return el('p', { class: 'activity-none', text: 'Nothing open.' });
  return el('div', { class: 'work-card', dataset: { list: 'open' } }, columns(['Work', 'State', 'Kind', 'Changed']), rows.slice(0, limit).map(row => openRow(row, now)));
}

export function createActivityPage({ defaultDays, api, read, onError }) {
  const search = byId('find-activity');
  const order = byId('activity-order');
  const lane = byId('activity-lane');
  const range = byId('activity-days');
  const opened = new Set();
  // Null on the list; else what the link named, and the scout run it asked for.
  let target = null;
  let wanted = null;
  // The range in use before a link to one run widened it.
  let rangeBefore = null;
  let held = { runs: null, error: null, of: null };
  let revision = 0;
  let input = null;
  // The project whose strokes are picked out: the one under the pointer, else the one whose row has focus.
  let pointed = null;
  let focused = null;
  let drawing = false;
  range.value = defaultDays === null ? 'all' : Number(defaultDays) === 30 ? '30' : '7';

  const scouts = createScoutRuns({ read: api.scoutTranscript, intentionName: key => input.intentionName(key), redraw: () => draw() });

  /** The project page reads its own runs: the service's list of all of them ends sooner. */
  async function load() {
    const request = ++revision;
    const of = target;
    const repos = target ? scoutedRepos(target) : [];
    try {
      const [all, ...each] = await Promise.all([api.scoutRuns(), ...repos.map(repo => api.scoutRuns({ project: repo }))]);
      if (request !== revision) return;
      const own = each.flat();
      const seen = new Set(own.map(run => run.id));
      held = { of, error: null, own: repos.length > 0, runs: [...own, ...all.filter(run => !seen.has(run.id))].sort((a, b) => b.requested_at - a.requested_at) };
    } catch (err) {
      if (request !== revision) return;
      held = { of, runs: held.runs, error: err.status === 404 ? 'The queue service is older than this page and has no scout runs.' : 'Scout runs cannot be read. ' + (err.plain || String(err)) };
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  function modelOf(options = {}) {
    input = read();
    return activityModel({ ...input, scoutRuns: held.runs, days: range.value === 'all' ? null : Number(range.value),
      lane: lane.value, query: target ? '' : search.value, order: order.value, ...options });
  }

  /** The repos of a project that scouts may have read; a link by repo works before the list is there. */
  function scoutedRepos(name) {
    const entries = findProject(modelOf({ lane: '', query: '' }).projects, name)?.entries || [];
    return entries.length ? entries.map(entry => entry.repo) : name.includes('/') ? [name] : [];
  }

  // ---------- runs ----------

  function runRow(run, now) {
    const facts = [el('span', { class: 'work-name' }, icon(laneIcons[run.lane]), cell(run.title, '', [run.title, run.machine].filter(Boolean).join(' · ')), run.job && voiceTag(run.job)),
      el('span', { class: 'work-result', title: run.scout?.note || null, dataset: { tone: run.tone } }, run.result),
      cell(shortDuration(run.took), 'work-num'), cell(whenLabel(run.at, now), 'work-time')];
    if (run.job) return el('a', { class: 'work-line', href: '#job=' + run.job.id, dataset: { key: run.key } }, facts);
    return el('details', { class: 'work-plan', open: wanted === run.key, dataset: { key: run.key } }, el('summary', { class: 'work-line' }, facts), scouts.detail(run.scout));
  }

  function runList(runs, now, limit = Infinity) {
    if (!runs.length) return el('p', { class: 'activity-none', text: held.runs || held.error ? 'No runs in this range.' : 'Reading scout runs…' });
    return el('div', { class: 'work-card', dataset: { list: 'runs' } }, columns(['Run', 'Result', 'Took', 'When']), runs.slice(0, limit).map(run => runRow(run, now)));
  }

  // ---------- the list ----------

  const traced = () => pointed || focused;
  /** A change of which project is traced draws the page again; one said while it is drawn waits for the next. */
  function trace(change) {
    const before = traced();
    change();
    if (sceneryOn() && traced() !== before && !drawing) draw();
  }

  const rangeWords = () => ({ 7: 'Runs in the last 7 days', 30: 'Runs in the last 30 days' })[range.value] || 'Every run';

  function toggle(name) {
    if (opened.has(name)) opened.delete(name);
    else opened.add(name);
    draw();
  }

  function projectRow(project, now) {
    const { name } = project;
    const open = project.found || opened.has(name);
    const count = (value, tone) => el('span', { class: 'activity-count', dataset: { tone: value ? tone : 'none' }, text: String(value) });
    const more = (all, words) => all.length > ROWS_SHOWN ? el('a', { href: activityLink(name), text: `${words} ${all.length}` }) : null;
    const traces = { pointerenter: () => trace(() => { pointed = name; }), pointerleave: () => trace(() => { pointed = null; }),
      focus: () => trace(() => { focused = name; }), blur: () => trace(() => { focused = null; }) };
    return el('section', { class: 'activity-project', dataset: { key: name } },
      el('button', { type: 'button', class: 'activity-row', 'aria-expanded': String(open), dataset: { traced: sceneryOn() && traced() === name ? '' : null }, on: { click: () => toggle(name), ...traces } },
        el('span', { class: 'activity-name' }, icon('folder', 18), el('strong', { text: project.label })),
        strip(project), count(project.accepted), count(project.failed, 'bad'), count(project.openCount),
        el('span', { class: 'activity-last', dataset: { live: project.live || null }, text: project.last || '–' }),
        el('span', { class: 'activity-next', title: project.next.title || null, text: project.next.text || '–' }), icon('next', 15)),
      open ? el('div', { class: 'activity-open' },
        el('section', {}, el('h3', {}, 'Open tasks and jobs', more(project.open, 'All')), openList(project.open, now, ROWS_SHOWN)),
        el('section', {}, el('h3', {}, rangeWords(), el('a', { href: activityLink(name), text: 'Full history' })), runList(project.runs, now, ROWS_SHOWN))) : null);
  }

  function drawList(model, now) {
    byId('activity-title').textContent = 'Activity';
    byId('activity-about').textContent = '';
    morphChildren(byId('activity-list'), [model.projects.length ? el('div', { class: 'activity-card', dataset: { key: 'list' } },
      el('div', { class: 'activity-columns' }, ['Project', 'Last 7 days', 'Accepted', 'Failed', 'Open', 'Last run', 'Next run', ''].map(text => el('span', { text }))),
      model.projects.map(project => projectRow(project, now)))
      : el('p', { class: 'empty', text: search.value.trim() ? 'No matches.' : input.ready ? 'Nothing has run yet.' : 'Loading…' })]);
  }

  // ---------- one project ----------

  function suggestions(project, now) {
    const events = input.researchEvents.filter(event => project.repos.includes(String(event.detail?.repo || '').toLowerCase()));
    const rows = proposalRows(events, input.tasks, { limit: input.proposalsShown });
    if (!rows.length) return null;
    return el('details', { class: 'fold activity-card activity-suggested', dataset: { key: 'suggested' } },
      el('summary', {}, 'Research suggestions', el('span', { class: 'num', text: String(rows.length) })),
      el('ol', {}, rows.map(row => el('li', { dataset: { key: 'proposal:' + row.seq } },
        el('p', {}, el('strong', { text: row.reason || 'No reason given.' })),
        el('p', { class: 'label' }, row.jobId ? el('a', { href: '#job=' + row.jobId, text: row.words }) : row.words, ' · ', whenLabel(row.at, now)),
        el('ul', { class: 'tickets' }, row.tickets.map(ticketLine))))));
  }

  function drawProject(model, now) {
    const project = findProject(model.projects, target);
    byId('activity-title').textContent = project?.label || (target.includes('/') ? target.split('/').pop() : target);
    byId('activity-about').textContent = project ? [project.live ? 'Running now' : project.last ? 'Last run ' + project.last : 'No run yet', project.next.text].filter(Boolean).join(' · ') : '';
    const repo = project?.entries[0]?.repo;
    byId('activity-settings').hidden = !repo;
    if (repo) byId('activity-settings').setAttribute('href', '#scouts?project=' + encodeURIComponent(repo));
    if (!project) return morphChildren(byId('activity-list'), [el('p', { class: 'empty', text: !input.ready || !held.runs && !held.error ? 'Loading…' : 'Nothing has run here yet.' })]);
    morphChildren(byId('activity-list'), [
      lanes(project),
      el('div', { class: 'activity-halves', dataset: { key: 'halves' } },
        el('section', {}, el('h2', {}, 'Open tasks and jobs', el('span', { class: 'num', text: String(project.open.length) })), openList(project.open, now)),
        el('section', {}, el('h2', {}, rangeWords(), el('span', { class: 'num', text: String(project.runs.length) })), runList(project.runs, now))),
      suggestions(project, now),
    ].filter(Boolean));
  }

  function draw() {
    if (byId('activity').hidden) return;
    drawing = true;
    try { drawPage(); } finally { drawing = false; }
  }

  function drawPage() {
    const model = modelOf();
    const now = input.now;
    byId('activity').setAttribute('data-page', target ? 'project' : 'list');
    byId('activity-back').hidden = byId('activity-settings').hidden = !target;
    byId('activity-order').hidden = byId('activity-search').hidden = Boolean(target);
    const project = target && findProject(model.projects, target);
    // The chart counts every project, whatever the search shows of the list.
    const ran = target ? project ? [project] : [] : sceneryOn() && search.value.trim() ? modelOf({ query: '' }).projects : model.projects;
    summary(target ? project?.log || { figures: { accepted: 0, rejected: 0, failed: 0 }, days: null } : model.total, ran,
      { traced: traced(), trace: name => trace(() => { pointed = name; }) });
    // A project's own page reads that project's list, which the note about the list of all is not about.
    const listed = model.listedSince && !(target && held.own) ? `The oldest scout run listed is from ${whenLabel(model.listedSince, now)}. A project's own page goes further back.` : '';
    byId('activity-note').textContent = held.error || listed;
    if (target) drawProject(model, now);
    else drawList(model, now);
    if (wanted && held.of === target && held.runs) wanted = null;
  }

  search.addEventListener('input', draw);
  range.addEventListener('change', () => { rangeBefore = null; });
  for (const control of [order, lane, range]) control.addEventListener('change', draw);
  return { draw, load,
    /** Opens the list, or one project's page, from what the address names. */
    route({ project = null, run = null, only = '', days = null }) {
      target = project;
      wanted = run;
      pointed = focused = null;
      lane.value = only;
      // The run a link names may be older than the range in use.
      if (rangeBefore) range.value = rangeBefore;
      rangeBefore = run ? range.value : null;
      if (run) range.value = 'all';
      else if (days) range.value = days;
      search.value = '';
    } };
}
