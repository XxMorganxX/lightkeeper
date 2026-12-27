// Draws a run's Change & impact sections: the graphic first, its description under
// it. Which sections exist is decided in impact_sections.js; this only draws them. Every
// graphic is the page's own, built with el() and svg(): the report's text appears as text only.
import { el, svg } from './dom.js';
import { icon } from './icons.js';
import { impactSections } from './impact_sections.js';

const SHOWN = 5; // marks drawn before a row of tasks or checks ends in "+n"
const RINGS = { narrow: 1, moderate: 2, broad: 3, unknown: 0 };

function marks(count, glyph) {
  const drawn = Math.min(count, SHOWN);
  return [Array.from({ length: drawn }, () => el('span', { class: 'figure-mark' }, icon(glyph, 15))),
    count > drawn ? el('span', { class: 'figure-more', text: '+' + (count - drawn) }) : null];
}

/** Three rings around a point; as many are lit as the change reaches. None lit: not stated. */
function reachArt(level) {
  const lit = RINGS[level] || 0;
  return svg('svg', { class: 'reach-rings', width: 52, height: 52, viewBox: '0 0 52 52', 'aria-hidden': 'true', 'data-level': level },
    [22, 15, 8].map((r, index) => svg('circle', { cx: 26, cy: 26, r, 'data-on': 3 - index <= lit ? '' : null })),
    svg('circle', { class: 'reach-core', cx: 26, cy: 26, r: 2.5 }));
}

const ART = {
  shift: (section) => [
    el('div', { class: 'shift-side' }, el('small', {}, 'Today'), el('span', { text: section.today })),
    icon('arrow', 20),
    el('div', { class: 'shift-side', dataset: { side: 'after' } }, el('small', {}, 'After'), el('span', { text: section.after }))],
  audience: () => el('span', { class: 'figure-badge' }, icon('people', 24)),
  reach: (section) => reachArt(section.level),
  tasks: (section) => [marks(section.count, 'task'), icon('arrow', 16), el('span', { class: 'figure-badge' }, icon('review', 18))],
  checks: (section) => section.count ? marks(section.count, 'check') : el('span', { class: 'figure-mark', dataset: { empty: '' } }),
};

function description(section) {
  if (section.kind === 'shift') return null; // the diagram carries its own words
  if (section.items) {
    return section.items.length ? el('ul', {}, section.items.map((text) => el('li', { text }))) : null;
  }
  return el('p', { text: section.text });
}

export function impactFigures(block) {
  return el('div', { class: 'impact-figures' }, impactSections(block).map((section) =>
    el('figure', { class: 'impact-figure', dataset: { kind: section.kind } },
      el('div', { class: 'figure-art' }, ART[section.kind](section)),
      el('figcaption', {}, el('strong', { text: section.label }), description(section)))));
}
