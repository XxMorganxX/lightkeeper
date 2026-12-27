// Claude supplies graph semantics, never markup, styling, attributes or URLs.
// Every path and coordinate below belongs to the app.
import { decisionCard, decisionMeta, decisionSummary } from './decision_review.js';
import { transitFigure } from './transit.js';
import { el } from './dom.js';
import { icon } from './icons.js';
import { manualCI, planChoices, versionBody, whyTogether } from './plan_versions.js';
import { leftOutSays } from './plan_blocks.js';

function artboard(scene, run, select, focused, repo) {
  const { block, key, child } = run;
  return el('article', { class: 'artboard', dataset: { key } },
    el('header', {},
      el('div', { class: 'scene-meta' },
        el('span', {}, 'Run ' + block.number + ' · ' + block.tickets.map(t => t.handle).join(', ')),
        manualCI(block) ? el('span', { class: 'scene-gate', title: 'Lightkeeper takes no change to .github files from an agent.' }, 'CI file by hand') : null,
        el('span', { class: 'scene-reach', dataset: { level: block.blast?.level } }, block.blast?.word || 'Reach unknown')),
      el('button', { class: 'scene-title', type: 'button', title: focused ? 'All runs' : 'Focus on run ' + block.number,
        on: { click: () => select(focused ? 'overview' : key) } }, scene.title, icon(focused ? 'plan' : 'expand', 16))),
    transitFigure(scene, repo),
    child ? el('a', { class: 'flow-next', href: '#job=' + child.id }, 'Open coding job', icon('open', 16)) : null,
    el('details', { class: 'fold scene-facts' }, el('summary', {}, 'Original findings, risks & checks'),
      el('h4', {}, block.title), versionBody(block, 'impact'),
      block.doneWhen.length ? el('ul', { class: 'checks' }, block.doneWhen.map(text => el('li', { text }))) : null));
}

export function visualReport({ repo, model, view, selected, select, switchVersion, scenes, brief, map }) {
  const runs = selected.block ? [selected] : model.runs;
  const card = brief ? decisionCard : artboard;
  return el('section', { class: brief ? 'flow-detail illustrated decision' : 'flow-detail illustrated', tabindex: '-1', dataset: { key: selected.key } },
    el('div', { class: 'illustration-tools' },
      planChoices(switchVersion, 'impact'),
      selected.block ? el('button', { type: 'button', class: 'all-runs', on: { click: () => select('overview') } },
        icon('plan', 15), 'All runs') : null,
      brief ? decisionMeta(model, brief) : el('span', { class: 'route-hint' }, 'Hover a line for details. Click to pin.'),
      el('span', { class: 'visual-credit' }, model.approved ? 'Approved scope' : 'Proposed changes')),
    el('div', { class: 'scene-grid' }, runs.map(run => card(scenes[run.number - 1], run, select, Boolean(selected.block), repo))),
    brief ? decisionSummary(model, brief, selected.block ? scenes[selected.number - 1] : null) : null,
    el('details', { class: 'fold scene-map' },
      el('summary', {}, brief ? 'Task map, rationale & evidence' : 'Task map & grouping rationale', view.leftOut.length ? ' · ' + view.leftOut.length + ' excluded' : ''),
      brief ? el('p', { class: 'brief-evidence' }, brief.why, ' ', brief.evidence) : null,
      el('div', {}, map, whyTogether(view)),
      view.leftOut.length ? leftOutSays(view.leftOut, 'Why these stay separate') : null));
}
