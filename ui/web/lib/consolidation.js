// One decision, multiple independent jobs. The report is the only source of edges.
import { el, svg } from './dom.js';
import { icon } from './icons.js';
import { quantity, displayTitle } from './dashboard.js';
import { leftOutSays } from './plan_blocks.js';
import { taskSays } from './context_blocks.js';
import { manualCI, planChoices, versionBody, whyTogether } from './plan_versions.js';
import { taskNotes } from './decision_review.js';
import { visualReport } from './visual_report.js';
import { statusLabel, statusTone } from './format.js';

/** `changed` marks a task that says something else than when this plan was made. Approving is refused then. */
export function flowModel(view, job, jobs, sourceTasks = []) {
  const approved = job.status === 'planned';
  const changed = new Set(approved ? [] : sourceTasks.filter(t => job.source_keys?.[t.ref]
    && (t.state !== 'open' || t.revision !== job.source_keys[t.ref])).map(t => t.ref));
  // A plan's check job shares the parent but is not one of its runs.
  const children = jobs.filter(child => child.parent_job === job.id && child.kind !== 'check');
  const runs = view.blocks.map(block => ({
    key: 'run-' + block.number, number: block.number, block,
    child: children.find(child => Number(child.block) === block.number),
  }));
  // Keep the diagram bounded by the number of runs for large reports. A group opens
  // every member of that run, including tasks whose source has since disappeared.
  const tasks = runs.flatMap(({ block, number }) => block.tickets.map((ticket, index) => ({
    key: 'task-' + number + '-' + index, number, ticket, changed: changed.has(ticket.ref),
  })));
  const inputs = tasks.length <= 5 ? tasks : runs.flatMap(({ number }) => {
    const members = tasks.filter(t => t.number === number);
    return members.length > 1 ? [{ key: 'group-' + number, number, members }] : members;
  });
  return { runs, inputs, tasks, approved };
}

function line(side, index, total, number) {
  // Both lists use equal-height grid tracks. Their centres stay aligned with the
  // paths without measuring the DOM or using inline styles on resize.
  const y = (index + 0.5) * 1000 / total;
  const d = side === 'in'
    ? 'M0 ' + y + ' C270 ' + y + ' 215 500 500 500'
    : 'M500 500 C785 500 730 ' + y + ' 1000 ' + y;
  return svg('path', { d, 'vector-effect': 'non-scaling-stroke', 'data-route': number });
}

function trace(button, on) {
  const map = button.closest('.flow-map');
  if (!map) return;
  const number = on ? button.dataset.route : null;
  for (const node of map.querySelectorAll('[data-route]')) {
    if (number) node.dataset.trace = node.dataset.route === number ? 'match' : 'dim';
    else delete node.dataset.trace;
  }
}

// Reconciliation updates attributes even on a passive clock tick.
export function restoreTrace(root) {
  const active = root.querySelector('.flow-node:hover') || root.querySelector('.flow-node:focus-visible');
  if (active) trace(active, true);
}

function nodeButton(node, label, selection, select, ...contents) {
  const active = selection?.key === node.key;
  return el('button', {
    type: 'button', class: 'flow-node', title: label, 'aria-label': label,
    'aria-pressed': selection ? String(active) : null,
    dataset: { key: node.key, route: node.number, related: selection?.number === node.number || undefined },
    on: {
      click: () => select(node.key),
      pointerenter: e => trace(e.currentTarget, true),
      pointerleave: e => trace(e.currentTarget, false),
      focus: e => trace(e.currentTarget, true),
      blur: e => trace(e.currentTarget, false),
    },
  }, contents);
}

function inputButton(input, selection, select) {
  if (input.members) {
    const count = quantity(input.members.length, 'task');
    const changed = input.members.filter(t => t.changed).length;
    return nodeButton(input, count + ' in run ' + input.number + (changed ? ' · ' + changed + ' changed' : ''), selection, select,
      el('span', { class: 'flow-ref' }, icon('task', 13), count, changed ? el('span', { class: 'flow-changed', text: changed + ' changed' }) : null),
      el('span', { class: 'flow-title', text: input.members.slice(0, 3).map(t => t.ticket.handle).join(', ') + (input.members.length > 3 ? ' +' + (input.members.length - 3) : '') }));
  }
  const ticket = input.ticket;
  const name = ticket.title || 'Source unavailable';
  return nodeButton(input, ticket.handle + (input.changed ? ' · Changed' : '') + ' · ' + name + ' → Run ' + input.number, selection, select,
    el('span', { class: 'flow-ref' }, icon('task', 13), ticket.handle, input.changed ? el('span', { class: 'flow-changed', text: 'Changed' }) : null),
    el('span', { class: 'flow-title', text: name }));
}

function outputButton(run, approved, selection, select) {
  const { child, block, number } = run;
  const status = approved ? (child ? statusLabel(child) : 'Job unavailable') : (block.blast?.word || 'Unknown reach');
  const manual = manualCI(block);
  return nodeButton(run, 'Run ' + number + ' · ' + block.title + ' · ' + status + (manual ? ' · Manual CI step' : ''), selection, select,
    el('span', { class: 'flow-num', text: String(number) }),
    el('span', { class: 'result-label' },
      el('span', { class: 'flow-title', text: block.title }),
      approved ? el('span', { class: 'result', dataset: { tone: child ? statusTone(child) : null }, text: status })
        : el('span', { class: 'reach', dataset: { reach: block.blast?.level || 'unknown' } },
          el('i', { 'aria-hidden': 'true' }), status),
      manual ? el('span', { class: 'manual-ci', text: 'Manual CI step' }) : null));
}

export function planMap(model, select, selection = null) {
  const { inputs, tasks, runs, approved } = model;
  const center = el('button', { class: 'flow-center', type: 'button', title: 'All runs',
    'aria-label': 'View all runs', 'aria-pressed': selection ? String(selection.key === 'overview') : null,
    on: { click: () => select('overview') } }, icon('plan', 24));
  return el('section', { class: 'flow-map', 'aria-label': 'Consolidation map', dataset: { dense: runs.length > 5 || undefined } },
    el('div', { class: 'flow-labels' },
      el('h3', {}, 'Source tasks', el('span', { class: 'num', text: String(tasks.length) })),
      el('h3', {}, approved ? 'Approved runs' : 'Proposed runs', el('span', { class: 'num', text: String(runs.length) }))),
    el('div', { class: 'flow-grid' },
      el('div', { class: 'flow-list flow-inputs' }, inputs.map(t => inputButton(t, selection, select))),
      el('div', { class: 'junction' },
        svg('svg', { viewBox: '0 0 1000 1000', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
          inputs.map((t, i) => line('in', i, inputs.length, t.number)),
          runs.map((r, i) => line('out', i, runs.length, r.number))),
        center),
      el('div', { class: 'flow-list flow-outputs' }, runs.map(r => outputButton(r, approved, selection, select)))));
}

function nextButton(text, key, select) {
  return el('button', { class: 'flow-next', type: 'button', dataset: { key },
    on: { click: () => select(key) } }, el('span', { text }), icon('arrow', 16));
}

function detail(model, view, selected, select, tasks, version) {
  const header = (label, title) => el('header', { class: 'flow-detail-title' },
    el('span', { text: label }), el('h3', { text: title }));
  if (selected.ticket) {
    const { ticket, number } = selected;
    const original = tasks.find(t => t.ref === ticket.ref);
    const run = model.runs.find(r => r.number === number);
    return [
      header(ticket.handle + (selected.changed ? ' · Changed since this plan was made' : ''), ticket.title || 'Source task unavailable'),
      nextButton('Run ' + number + ' · ' + run.block.title, run.key, select),
      original ? taskSays(original) : el('p', { class: 'quiet', text: 'Lightkeeper no longer lists this task.' }),
    ];
  }
  if (selected.members) {
    return [header('Source tasks', quantity(selected.members.length, 'task') + ' in run ' + selected.number),
      ...selected.members.map(t => nextButton(t.ticket.handle + (t.changed ? ' · Changed' : '') + ' · ' + (t.ticket.title || 'Source unavailable'), t.key, select)),
      nextButton('Open run ' + selected.number, 'run-' + selected.number, select)];
  }
  const runs = selected.block ? [selected] : model.runs;
  return [
    selected.block ? el('button', { class: 'all-runs', type: 'button', on: { click: () => select('overview') } },
      icon('plan', 15), 'All runs') : null,
    ...runs.map(({ block, child }) => el('section', { class: 'version-run', dataset: { key: 'brief-' + block.number } },
      header('Run ' + block.number + ' · ' + block.tickets.map(t => t.handle).join(', '), block.title),
      child ? el('a', { class: 'flow-next', href: '#job=' + child.id }, 'Open job · ' + statusLabel(child), icon('open', 16)) : null,
      versionBody(block, version))),
    view.leftOut.length ? el('details', { class: 'fold more' },
      el('summary', {}, 'Excluded tasks · ' + view.leftOut.length), leftOutSays(view.leftOut, 'Why these stay separate')) : null,
  ];
}

export function expandedPlan({ job, jobs, view, key, select, close, tasks, actions, version, switchVersion, scenes, brief, film }) {
  const model = flowModel(view, job, jobs, tasks);
  const selected = [...model.tasks, ...model.inputs, ...model.runs].find(n => n.key === key) || { key: 'overview' };
  const diagram = planMap(model, select, selected);
  if (selected.number) {
    for (const path of diagram.querySelectorAll('path[data-route]')) {
      if (path.dataset.route === String(selected.number)) path.dataset.related = 'true';
    }
  }
  const illustrated = version === 'impact' && scenes?.length === model.runs.length && !selected.ticket && !selected.members;
  const focus = illustrated && selected.block ? scenes[selected.number - 1] : null;
  const notes = focus ? taskNotes(focus, selected.block) : [];
  const change = notes.length === 1 ? notes[0].text : illustrated && (focus || brief)?.todo;
  return [
    el('header', { class: 'flow-heading' },
      el('div', {}, el('span', { class: 'flow-kicker' }, icon('plan', 16), 'Consolidation · ', job.repo, focus?.todo ? ' · Run ' + focus.run : null),
        el('h2', { id: 'flow-title', tabindex: '-1', title: job.title, text: brief?.title || displayTitle(job) }),
        change ? el('p', { class: 'flow-change', text: change }) : null),
      el('a', { href: '#job=' + job.id, on: { click: close } }, 'Full report', icon('open', 15)),
      el('button', { class: 'flow-icon', type: 'button', 'aria-label': 'Close consolidation', on: { click: close } }, icon('close', 20))),
    film ? el('div', { class: 'flow-film' }, film) : null,
    illustrated
      ? visualReport({ repo: job.repo, model, view, selected, select, switchVersion, scenes, brief, map: diagram })
      : el('div', { class: 'flow-split' },
      el('div', { class: 'flow-left' }, diagram, whyTogether(view)),
      el('section', { class: 'flow-detail', tabindex: '-1', dataset: { key: selected.key } },
        !selected.ticket && !selected.members ? planChoices(switchVersion, version) : null,
        el('div', { class: 'flow-reading', 'aria-live': 'polite', dataset: { key: version } },
          detail(model, view, selected, select, tasks, version)))),
    actions,
  ].filter(Boolean);
}
