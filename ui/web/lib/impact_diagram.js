// System relationships are proposals. All geometry and interaction lives here.
// The report can only fill bounded text slots in an approved model.
import { el, svg } from './dom.js';
import { bindTransit, repositoryLabel } from './transit.js';
import { models } from './impact_models.js';

const ink = '#192e39';
const paint = { existing: '#22599e', added: '#00796b', modified: '#ae5808', gap: '#b52f39', unchanged: '#677381' };
const text = (x, y, s, fill = ink, size = 18, attrs = {}) => svg('text',
  { x, y, fill, 'text-anchor': 'middle', 'font-size': size, 'font-weight': 600, ...attrs }, s);
const line = (d, color, width, attrs = {}) => svg('path', { d, stroke: color, 'stroke-width': width, fill: 'none', ...attrs });
const note = (x, y, s, tone) => text(x, y, s, paint[tone], 15, { 'letter-spacing': '.3' });
const pill = (x, y, width, s, tone) => [
  svg('rect', { x: x - width / 2, y: y - 16, width, height: 30, rx: 15, fill: paint[tone], opacity: .1 }),
  note(x, y + 4, s, tone),
];
const separator = () => line('M25 128H615', '#d9d8ca', 1.5);
const axis = y => [
  line(`M138 ${y}H589`, '#d5d7cf', 5),
  Array.from({ length: 25 }, (_, i) => {
    const height = i % 4 ? 4 : 8;
    return line(`M${147 + i * 18} ${y - height}v${height * 2}`, '#adb5b4', 1.7);
  }),
];

// A station is [x, y, label offset, semantic role, available label width].
// Tracks follow the schema's relationship order, independently of their shape.
const layouts = {
  guardrail: {
    stations: [[98, 83, -31, 'existing', 176], [313, 83, -31, 'existing', 195],
      [536, 83, -31, 'unchanged', 190], [145, 189, 40, 'added', 235]],
    tracks: [['M98 83H313', 'existing', 207, 83], ['M313 83H536', 'unchanged', 425, 83],
      ['M145 189H271Q313 189 313 147V83', 'added', 313, 146, -90]],
    background: () => [
      svg('circle', { cx: 313, cy: 83, r: 23, stroke: paint.gap, 'stroke-dasharray': '3 5', 'stroke-width': 2, fill: 'none' }),
      note(98, 119, 'Existing source', 'existing'), note(536, 122, 'Unchanged', 'unchanged'),
      pill(145, 151, 113, 'New check', 'added'),
      line('M335 102L365 151H389', paint.gap, 1.7, { 'stroke-dasharray': '4 5' }),
      pill(478, 151, 164, 'Unchecked today', 'gap'),
    ],
  },
  bounds: {
    stations: [[363, 78, -30, 'existing', 258], [186, 181, 36, 'added', 230], [539, 181, 36, 'added', 196]],
    tracks: [['M186 181H539', 'modified', null, null, 0, 'interval']],
    background: () => [
      separator(), axis(78), axis(181), note(65, 84, 'Today', 'existing'), note(65, 187, 'Proposed', 'added'),
      note(363, 113, 'One tested set', 'existing'), note(363, 158, 'Test both limits', 'added'),
      text(363, 252, 'No guarantee for versions in between', '#545e60', 14),
    ],
  },
  compare: {
    stations: [[222, 55, 38, 'existing', 204], [496, 55, 38, 'gap', 235],
      [222, 179, 38, 'modified', 204], [496, 179, 38, 'added', 235]],
    tracks: [['M222 55H496', 'gap', 359, 55], ['M222 179H496', 'added', 359, 179]],
    background: () => [separator(), note(65, 61, 'Today', 'existing'), note(65, 185, 'Proposed', 'added')],
  },
  topology: {
    stations: [[83, 124, -36, 'existing', 150], [270, 124, 57, 'modified', 176],
      [512, 72, -33, 'existing', 208], [512, 181, 40, 'existing', 208]],
    tracks: [['M83 124H270', 'existing', 164, 124],
      ['M270 124C347 124 328 72 404 72H512', 'modified', 425, 72],
      ['M270 124C347 124 328 181 404 181H512', 'modified', 425, 181]],
    background: () => [pill(270, 74, 108, 'Modified', 'modified')],
  },
  coverage: {
    stations: [[181, 61, 39, 'existing', 245], [460, 61, 39, 'gap', 252], [460, 181, 39, 'added', 252]],
    tracks: [['M460 61H576Q607 61 607 92V150Q607 181 576 181H460', 'added', 607, 121, 90]],
    background: () => [note(181, 30, 'Retained', 'existing'), note(460, 30, 'Gap today', 'gap'), note(460, 150, 'New coverage', 'added')],
  },
  unknown: {
    stations: [[161, 118, 44, 'existing', 250], [479, 118, 44, 'gap', 250]], tracks: [],
    background: () => [pill(161, 64, 120, 'Known', 'existing'), pill(479, 64, 192, 'Evidence needed', 'gap')],
  },
};
for (const model of ['boundary', 'lineage']) {
  layouts[model] = {
    stations: [[94, 132, 44, 'existing', 168], [320, 132, 44, 'modified', 224], [545, 132, 44, 'existing', 170]],
    tracks: [['M94 132H320', 'existing', 205, 132], ['M320 132H545', 'modified', 435, 132]],
    background: () => [
      model === 'boundary' ? svg('rect', { x: 285, y: 24, width: 335, height: 207, rx: 20,
        fill: '#ae58080a', stroke: paint.modified, 'stroke-dasharray': '5 5' }) : null,
      pill(320, 72, 194, model === 'boundary' ? 'Changed control' : 'Changed handoff', 'modified'),
    ],
  };
}

function label(s, offset, width) {
  let rows = [s];
  if (s.length * 9.5 > width) {
    const middle = Math.ceil(s.length / 2);
    const spaces = [...s.matchAll(/ /g)].map(m => m.index).sort((a, b) => Math.abs(a - middle) - Math.abs(b - middle));
    const split = spaces[0] && Math.abs(spaces[0] - middle) < 5 ? spaces[0] : middle;
    rows = [s.slice(0, split), s.slice(split).trim()];
  }
  return rows.map((s, i) => text(0, offset + (i - (offset < 0 ? rows.length - 1 : 0)) * 19, s, ink, 18,
    { textLength: s.length * 10.5 > width ? width : null, lengthAdjust: 'spacingAndGlyphs' }));
}

export function diagramItems(scene) {
  const layout = layouts[scene.model];
  const links = models[scene.model].links.map(([a, b], i) => ({
    from: String(a), to: String(b), tone: layout.tracks[i][1], note: scene.edges[i],
    title: scene.parts[a].label + (scene.model === 'bounds' ? ' ↔ ' : ' → ') + scene.parts[b].label,
  }));
  const components = scene.parts.map((part, i) => ({
    from: String(i), title: part.label, note: part.detail, tone: layout.stations[i][3],
  }));
  return [...links, ...components];
}

function control(info, index) {
  return { role: 'button', tabindex: 0, 'aria-pressed': 'false', 'data-tone': info.tone, 'data-edge': index,
    'aria-label': info.title + '. ' + info.note };
}

function component([x, y, dy, tone, width], info, i, trackCount) {
  return svg('g', { class: 'transit-node station', 'data-stop': i, transform: `translate(${x} ${y})`,
    ...control(info, trackCount + i) },
    svg('circle', { r: 25, class: 'station-halo' }),
    svg('circle', { r: 14, fill: 'white', stroke: paint[tone], 'stroke-width': 6 }),
    svg('circle', { r: 27, fill: 'transparent' }),
    label(info.title, dy, width));
}

function route([d, tone, x, y, angle = 0, kind], info, index) {
  const interval = kind === 'interval';
  return svg('g', { class: 'transit-track', ...control(info, index) },
    svg('path', { d, class: 'track-halo' }),
    line(d, paint[tone], interval ? 6 : 11, interval ? { 'stroke-dasharray': '5 10' } : {}),
    interval ? null : line('M-4 -4L0 0L-4 4', 'white', 2.5, { transform: `translate(${x} ${y}) rotate(${angle})` }),
    line(d, 'transparent', 45, { class: 'track-target' }));
}

export function impactDiagram(scene, repo) {
  const { stations, tracks, background } = layouts[scene.model];
  const items = diagramItems(scene);
  const figure = el('figure', { class: 'transit impact-model', dataset: { key: 'decision-' + scene.run, model: scene.model } },
    svg('svg', { viewBox: repo ? '0 -40 640 304' : '0 0 640 264', class: 'scene-graph', role: 'group',
      'aria-label': scene.title + '. Focus a stop or line for details. Press Enter to pin.',
      'stroke-linecap': 'round', 'stroke-linejoin': 'round' },
      repositoryLabel(repo),
      svg('g', { 'aria-hidden': 'true' }, background()),
      tracks.map((track, i) => route(track, items[i], i)),
      stations.map((point, i) => component(point, items[tracks.length + i], i, tracks.length))),
    el('figcaption', {},
      items.map(({ title, note, tone }) => el('section', { class: 'edge-info', dataset: { tone } },
        el('strong', {}, title), el('p', {}, note))),
      el('button', { type: 'button', class: 'unpin', hidden: true }, 'Unpin')));
  bindTransit(figure, items);
  return figure;
}
