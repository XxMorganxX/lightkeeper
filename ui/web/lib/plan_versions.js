// Both views read the same stored report. Never rewrite the work order or guess
// expected benefits from blast_radius (which describes a possible failure).
import { el } from './dom.js';
import { icon } from './icons.js';
import { impactFigures } from './impact_figures.js';
import { impactTexts } from './impact_sections.js';
import { markdownView } from './markdown_view.js';

export function planBrief(view) {
  const [lead, second = ''] = view.summary.trim().split(/\r?\n[ \t]*\r?\n+/);
  const labeled = second.match(/^\**Why together\**\s*:\**\s*([\s\S]+)/i);
  // Previous prompts put the grouping explanation in an unlabelled second paragraph.
  const legacy = /\b(?:both runs|these tasks belong|grouped together|shared cause|share the same)\b/i.test(second);
  return { lead, why: labeled ? labeled[1].trim() : legacy ? second : '' };
}

export function manualCI(block) {
  return block.touches.some(path => /^(?:\.\/)?\.github\//i.test(path));
}

export function planChoices(choose, current = null) {
  return el('div', { class: current ? 'plan-choices segmented' : 'plan-choices', role: 'group', 'aria-label': 'Consolidation views' },
    [['impact', 'Change & impact', 'today'], ['development', 'Development plan', 'code']].map(([mode, title, glyph]) =>
      el('button', { type: 'button', dataset: { key: mode, version: mode },
        'aria-pressed': current ? String(current === mode) : null,
        'aria-haspopup': current ? null : 'dialog', on: { click: () => choose(mode) } },
        icon(glyph, 16), title, current ? null : icon('open', 14))));
}

/** A to-do of top-level steps, numbered in order. Nothing here ticks an item off. */
export function todoList(items, heading) {
  if (!items || !items.length) return null;
  return el('div', { class: 'brief-field todo' }, el('strong', {}, heading),
    el('ol', { class: 'todo-list' }, items.map(text => el('li', { text }))));
}

export function whyTogether(view) {
  const { why } = planBrief(view);
  return el('section', { class: 'plan-why' },
    el('h3', {}, icon('plan', 16), 'Why these tasks belong together'),
    why ? markdownView(why) : el('p', { class: 'quiet', text: 'This report gives no separate grouping rationale.' }),
    todoList(view.todo, 'Plan to-do'),
    view.summary ? el('details', { class: 'fold findings' },
      el('summary', {}, 'Full research findings'), markdownView(view.summary)) : null);
}

export function versionBody(block, mode) {
  const field = (name, text) => text ? el('div', { class: 'brief-field' }, el('strong', {}, name), markdownView(text)) : null;
  const technical = mode === 'development';
  const warning = manualCI(block) ? el('p', { class: 'plan-warning', text: 'Manual step required. Lightkeeper takes no change to .github files from an agent.' }) : null;
  return el('div', { class: 'version-body' }, warning,
    technical ? [
      todoList(block.todo, 'To-do'),
      el('h4', {}, 'Claude’s action plan'),
      block.workOrder ? markdownView(block.workOrder, { exact: true }) : el('p', { class: 'quiet', text: 'No development plan in this report.' }),
      block.touches.length ? el('details', { class: 'fold scope' }, el('summary', {}, 'Files and components · ' + block.touches.length),
        el('ul', {}, block.touches.map(text => el('li', { text })))) : null,
      field('Out of scope', block.leavesAlone),
      block.doneWhen.length ? el('div', { class: 'brief-field' }, el('strong', {}, 'Success criteria'),
        el('ul', { class: 'checks' }, block.doneWhen.map(text => el('li', { text })))) : null,
      field('Risk', block.risk),
    ] : [
      // Visual first, then the words: 3 to 5 graphics, then at most three short texts.
      impactFigures(block),
      impactTexts(block).map(({ name, text }) => field(name, text)),
    ]);
}
