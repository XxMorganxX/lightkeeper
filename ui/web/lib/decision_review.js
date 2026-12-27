import { el } from './dom.js';
import { icon } from './icons.js';
import { manualCI } from './plan_versions.js';
import { relationships } from './impact_models.js';
import { relationshipDiagram } from './relationship_diagram.js';
import { impactDiagram } from './impact_diagram.js';

function decisionFacts(model, brief) {
  const levels = ['narrow', 'moderate', 'broad'];
  const ranks = model.runs.map(({ block }) => levels.indexOf(block.blast?.level));
  const reach = ranks.includes(-1) ? 'Reach partly unknown' : 'Max reach · ' + levels[Math.max(...ranks)];
  const n = model.runs.length;
  return [relationships[brief.relationship], n + (n === 1 ? ' run' : ' runs'), reach];
}

export function briefRows(summary) {
  return [['Today', summary.gap], ['Impact', summary.impact], ['Risk', summary.risk], ['Your part', summary.owner]];
}

function answers(summary) {
  return el('dl', { class: 'decision-answers' }, briefRows(summary).map(([name, value]) => row(name, value)));
}

export function decisionSummary(model, brief, focused = null) {
  if (!brief.todo) return el('p', { class: 'brief-evidence', text: brief.why });
  return el('section', { class: 'quick-brief', 'aria-label': focused ? 'Run ' + focused.run + ' summary' : 'Overall summary' },
    focused ? el('h3', {}, 'Run ' + focused.run + ' · ' + focused.title) : null,
    answers(focused || brief));
}

export function decisionMeta(model, brief) {
  return el('div', { class: 'decision-meta' }, decisionFacts(model, brief).map(text => el('span', { text })));
}

function row(label, value) {
  return el('div', {}, el('dt', {}, label), el('dd', {}, value));
}

function assessment(s, block) {
  const list = items => el('ul', {}, items.map(text => el('li', { text })));
  return el('details', { class: 'fold scene-facts assessment' },
    el('summary', {}, 'Engineering assessment'),
    el('dl', {},
      row('If deferred', s.inaction),
      row('Unchanged', s.unchanged),
      row('Unknowns', s.unknown),
      row('Recovery', s.recovery),
      block.blast?.why ? row('Reach', block.blast.why) : null,
      block.risk ? row('Research risk', block.risk) : null,
      block.touches.length ? row('Affected files', list(block.touches)) : null,
      block.doneWhen.length ? row('How to verify', list(block.doneWhen)) : row('How to verify', 'No checks provided.')),
    el('details', { class: 'fold' }, el('summary', {}, 'Original research description'),
      el('p', { text: block.explanation || 'No description supplied.' }),
      block.leavesAlone ? el('p', { text: block.leavesAlone }) : null));
}

export function taskNotes(scene, block) {
  const notes = scene?.tasks;
  if (!notes?.length || notes.length !== block.tickets.length ||
      notes.some((n, i) => n.ticket !== block.tickets[i].ref)) return [];
  return notes.map((n, i) => ({ handle: block.tickets[i].handle, text: n.sentences.join(' ') }));
}

export function decisionCard(scene, run, select, focused, repo) {
  const { block, key, child } = run;
  const notes = taskNotes(scene, block);
  const grouped = notes.length > 1;
  return el('article', { class: 'artboard decision-card', dataset: { key: (scene.todo ? 'brief-' : 'decision-') + key } },
    el('header', {},
      el('div', { class: 'scene-meta' },
        el('span', {}, 'Run ' + block.number + ' · ' + (grouped ? notes.length + ' tasks' : block.tickets.map(t => t.handle).join(', '))),
        manualCI(block) ? el('span', { class: 'scene-gate', title: 'Lightkeeper takes no change to .github files from an agent.' }, 'Yours by hand') : null,
        el('span', { class: 'scene-reach', dataset: { level: block.blast?.level } }, block.blast?.word || 'Reach unknown')),
      el('button', { class: 'scene-title', type: 'button', title: focused ? 'All runs' : 'Focus on run ' + block.number,
        on: { click: () => select(focused ? 'overview' : key) } }, scene.title, icon(focused ? 'plan' : 'expand', 16)),
      focused && !grouped ? null : notes.map(n => el('p', { class: 'task-note' },
        grouped ? el('strong', {}, n.handle, ' ') : null, n.text)),
      !focused && !notes.length && scene.todo ? el('p', { class: 'task-note', text: scene.todo }) : null),
    scene.model === 'relations' ? relationshipDiagram(scene, repo) : impactDiagram(scene, repo),
    scene.todo ? null : answers(scene),
    child ? el('a', { class: 'flow-next', href: '#job=' + child.id }, 'Open coding job', icon('open', 16)) : null,
    assessment(scene, block));
}
