// Each peer has a single, directed link with the focal component. Only the
// renderer chooses the positions, icons and paths. Model text is always inert.
import { el, svg } from './dom.js';
import { icon } from './icons.js';
import { bindTransit } from './transit.js';

const glyphs = {
  tool: 'code', service: 'machine', data: 'today', policy: 'task',
  check: 'check', package: 'plan', person: 'people', source: 'repo',
};
const states = { added: 'New', changed: 'Changed', removed: 'Removed', unchanged: 'Unchanged' };

export function relationItems({ parts, edges }) {
  const entity = (part, i) => ({
    from: String(i), part, title: part.label, note: part.detail, tone: 'entity',
  });
  const items = [entity(parts[0], 0)];
  edges.forEach((edge, i) => {
    const [from, to] = edge.direction === 'out' ? [0, i + 1] : [i + 1, 0];
    const title = parts[from].label + ' ' + edge.verb + ' ' + parts[to].label;
    items.push({ from: String(from), to: String(to), title, edge, tone: edge.state,
      note: states[edge.state] + '. Today: ' + edge.before + ' Proposed: ' + edge.after });
    items.push(entity(parts[i + 1], i + 1));
  });
  return items;
}

function relationControl(item, i, count) {
  const { part, edge, title, note, tone } = item;
  const attrs = { type: 'button', 'aria-pressed': 'false', 'aria-label': title + '. ' + note,
    dataset: { edge: i, tone, stop: part ? item.from : undefined } };
  if (part) return el('button', { ...attrs, class: 'transit-node entity-card' },
    el('strong', {}, icon(glyphs[part.kind], 16), part.label),
    el('small', {}, part.kind), el('span', {}, part.role));

  // The paths occupy equal-height rows. Their inner ends touch separate ports
  // on the subject, even when three peers fan out above and below it.
  const bend = (i - count) / 2;
  const start = 50 - bend * (count === 2 ? 64 : 74);
  const d = bend === 0 ? 'M0 50H200' :
    'M0 ' + start + 'H12Q20 ' + start + ' 20 ' + (start + 8 * Math.sign(bend)) +
    'V' + (50 - 8 * Math.sign(bend)) + 'Q20 50 28 50H200';
  return el('button', { ...attrs, class: 'transit-track relation-link', 'data-direction': edge.direction },
    svg('svg', { class: 'relation-wire', viewBox: '0 0 200 100', preserveAspectRatio: 'none', 'aria-hidden': 'true' },
      svg('path', { d, fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke' }),
      svg('path', { d: edge.direction === 'out' ? 'M190 45L200 50L190 55Z' :
        'M10 ' + (start - 5) + 'L0 ' + start + 'L10 ' + (start + 5) + 'Z', fill: 'currentColor' })),
    el('span', { class: 'relation-verb' }, el('small', {}, states[edge.state]), edge.verb),
    el('span', { class: 'relation-delta' }, edge.delta));
}

function relationDetail({ edge, title, note, tone }) {
  const field = (name, body) => el('div', {}, el('b', {}, name), el('span', {}, body));
  return el('section', { class: 'edge-info', dataset: { tone } },
    el('strong', {}, title),
    edge ? [field('Today', edge.before), field('Proposed', edge.after)] : el('p', {}, note));
}

export function relationshipDiagram(scene, repo) {
  const items = relationItems(scene);
  const count = scene.edges.length;
  const root = el('figure', { class: 'transit relation-map', dataset: { key: 'relations-' + scene.run, count } },
    el('div', { class: 'scene-graph entity-graph', role: 'group',
      'aria-label': scene.title + '. Focus a component or relationship for details. Press Enter to pin.' },
      el('div', { class: 'relation-heading' },
        el('span', { class: 'diagram-repo', title: repo }, icon('repo', 15), repo?.split('/').at(-1)),
        el('span', {}, 'Hover for details · Click to pin')),
      el('div', { class: 'relation-grid' }, items.map((item, i) => relationControl(item, i, count))),
      count ? null : el('p', { class: 'no-links' }, 'No direct relationship documented.')),
    el('figcaption', {}, items.map(relationDetail),
      el('button', { type: 'button', class: 'unpin', hidden: true }, 'Unpin')));
  bindTransit(root, items);
  return root;
}
