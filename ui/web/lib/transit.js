// Only text crosses the model boundary. The app owns every SVG path.
import { el, svg } from './dom.js';
import { connections } from './transit_routes.js';

const symbols = {
  branch: 'M-10 -10V10 M-10 6C-10 -2 10 7 10 -8 M-14 -12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0 M-14 12a4 4 0 1 0 8 0a4 4 0 1 0 -8 0 M6 -11a4 4 0 1 0 8 0a4 4 0 1 0 -8 0',
  lock: 'M-8 -3v-6a8 8 0 0 1 16 0v6 M-12 -3h24v17h-24Z M0 4v4',
  package: 'M0 -16L16 -8V8L0 16L-16 8V-8Z M-16 -8L0 0L16 -8 M0 0V16 M-8 -12L8 -4V2',
  terminal: 'M-17 -12h34v24h-34Z M-10 -5l5 5 -5 5 M0 5h8',
  file: 'M-11 -16H4l8 8v24h-23Z M4 -16v9h8 M-5 0h11 M-5 7h8',
  cloud: 'M-9 10a8 8 0 0 1 -2 -16a11 11 0 0 1 21 0a8 8 0 0 1 0 16Z',
  database: 'M-14 -10a14 5 0 1 0 28 0a14 5 0 1 0 -28 0v20a14 5 0 0 0 28 0v-20 M-14 0a14 5 0 0 0 28 0',
  person: 'M-7 -8a7 7 0 1 0 14 0a7 7 0 1 0 -14 0 M-14 14a14 10 0 0 1 28 0Z',
  scan: 'M-13 -3a10 10 0 1 0 20 0a10 10 0 1 0 -20 0 M5 5L15 15 M-7 -5h8 M-7 0h4',
  gear: 'M-11 0a11 11 0 1 0 22 0a11 11 0 1 0 -22 0 M-4 0a4 4 0 1 0 8 0a4 4 0 1 0 -8 0 M0 -11v-5M0 11v5M11 0h5M-11 0h-5 M8 -8l4 -4 M-8 -8l-4 -4 M8 8l4 4 M-8 8l-4 4',
  test: 'M-7 -15H7 M-4 -15V-4L-14 12Q-15 15 -11 15H11Q15 15 14 12L4 -4V-15 M-8 5H8 M-1 0h.1 M2 10h.1',
  code: 'M-8 -8l-8 8 8 8 M8 -8l8 8 -8 8 M4 -14l-8 28',
};

// Each track has a separate hit area, including the scale between the two limits.
const maps = {
  fork: {
    stops: [[76, 158, -49], [245, 158, 97], [446, 78, -29], [446, 238, 47], [642, 158, -89]],
    tracks: [
      ['blue', 'M76 158H245', 154, 158],
      ['red', 'M245 158C305 158 314 78 376 78H446', 313, 117, -49],
      ['green', 'M245 158C305 158 314 238 376 238H446', 313, 199, 49],
      ['red', 'M446 78H513C572 78 590 158 642 158', 569, 107, 45],
      ['green', 'M446 238H513C572 238 590 158 642 158', 569, 209, -45],
    ],
  },
  range: {
    stops: [[84, 74, 49], [274, 74, -37], [175, 220, 51], [460, 220, 51], [595, 74, 49]],
    tracks: [
      ['blue', 'M84 74H274', 170, 74],
      ['red', 'M274 74V109Q274 129 257 146L188 191Q175 201 175 220', 222, 169, 147],
      ['red', 'M274 74H350Q369 74 380 89L449 176Q460 190 460 220', 415, 133, 52],
      ['green', 'M175 220H460'],
      ['green', 'M460 220H646Q688 220 688 180V111Q688 74 651 74H595', 688, 151, -90],
    ],
  },
  chain: {
    stops: [[76, 159, -46], [218, 159, 61], [360, 159, -46], [502, 159, 61], [644, 159, -46]],
    tracks: [
      ['blue', 'M76 159H218', 147, 159],
      ['red', 'M218 159H360', 289, 159],
      ['red', 'M360 159H502', 431, 159],
      ['green', 'M502 159H644', 573, 159],
    ],
  },
};

const stops = ['origin', 'action', 'first', 'second', 'result'];
const group = (x, y, ...children) => svg('g', { transform: `translate(${x} ${y})` }, ...children);

function nameplate(label, y, width) {
  const max = Math.floor(width / 10);
  let lines = [label];
  if (label.length > max) {
    const mid = label.length / 2;
    const cuts = [...label.matchAll(/ /g)].map(m => m.index).sort((a, b) => Math.abs(a - mid) - Math.abs(b - mid));
    const at = cuts[0] || Math.ceil(mid);
    lines = [label.slice(0, at), label.slice(at).trim()];
  }
  return lines.map((line, i) => svg('text', {
    x: 0, y: y + (i - (y < 0 ? lines.length - 1 : 0)) * 21,
    'text-anchor': 'middle', 'font-size': 19, 'font-weight': 650,
    textLength: line.length * 11 > width ? width : null, lengthAdjust: 'spacingAndGlyphs',
  }, line));
}

function station(scene, [x, y, dy], i) {
  const key = stops[i];
  const { label, symbol } = scene[key];
  const terminal = ['origin', 'action', 'result'].includes(key);
  const radius = terminal ? 15 : 12;
  const glyph = terminal && !(scene.layout === 'range' && i === 1);
  const textWidth = scene.layout === 'chain' ? 137 : Math.min(180, 2 * Math.min(x, 720 - x) - 12);
  return svg('g', { transform: `translate(${x} ${y})`, class: 'station', 'data-stop': key, 'aria-hidden': 'true' },
    svg('circle', { r: radius + 10, class: 'station-halo' }),
    svg('circle', { r: radius, class: 'station-ring' }),
    svg('circle', { r: radius - 5.5, fill: 'white' }),
    glyph ? group(0, dy < 0 ? 53 : -46, svg('path', { d: symbols[symbol], fill: 'none',
      stroke: 'currentColor', 'stroke-width': 2.4, transform: 'scale(.8)' })) : null,
    nameplate(label, dy, textWidth));
}

function track([tone, d, x, y, angle = 0], info, index) {
  const ticks = x ? null : Array.from({ length: 15 }, (_, i) => {
    const size = i % 7 === 0 ? 14 : i % 2 ? 6 : 9;
    return svg('path', { d: `M${214 + i * 14.75} ${220 - size}v${2 * size}`, 'stroke-width': 3 });
  });
  return svg('g', { class: 'transit-track', 'data-tone': tone, 'data-edge': index,
    tabindex: '0', role: 'button', 'aria-pressed': 'false', 'aria-label': info.title + '. ' + info.note },
    svg('path', { d, class: 'track-halo' }),
    svg('path', { d, 'stroke-width': x ? 12 : 6 }),
    x ? group(x, y, svg('path', { d: 'M-4 -4.2L1 0L-4 4.2', 'stroke-width': 2.4, stroke: 'white', transform: `rotate(${angle})` })) : ticks,
    svg('path', { d, class: 'track-target', stroke: 'transparent', 'stroke-width': 42 }));
}

// Morphing on a live board update keeps the element and its handlers. Reapply
// interaction state to that same instance, never to a new run or report.
const interactions = new WeakMap();
export function refreshTransit(root) {
  for (const map of root.querySelectorAll('.transit')) interactions.get(map)?.show();
}

export function dismissTransit(container) {
  const maps = container.querySelectorAll('.transit[data-inspecting]');
  for (const map of maps) interactions.get(map)?.reset();
  return maps.length > 0;
}

export function bindTransit(root, edges) {
  let pinned = null, preview = null;
  const tracks = [...root.querySelectorAll('.transit-track, .transit-node')];
  const panels = [...root.querySelectorAll('.edge-info')];
  const stopNodes = [...root.querySelectorAll('[data-stop]')];
  const summary = root.querySelector('.route-summary');
  const clear = root.querySelector('.unpin');
  function show() {
    const active = preview ?? pinned;
    const info = edges[active];
    root.toggleAttribute('data-inspecting', !!info);
    summary?.toggleAttribute('inert', !!info);
    if (!summary && info) {
      // Place the code note opposite the inspected part, without moving the map.
      const target = tracks[active].getBoundingClientRect();
      const graph = root.querySelector('.scene-graph').getBoundingClientRect();
      root.toggleAttribute('data-note-above', target.top + target.height / 2 > graph.top + graph.height / 2);
    }
    clear.hidden = pinned === null;
    tracks.forEach((line, i) => {
      line.setAttribute('aria-pressed', String(i === pinned));
      line.toggleAttribute('data-lit', active === i);
      panels[i].toggleAttribute('data-lit', active === i);
      panels[i].toggleAttribute('data-pinned', pinned === i);
    });
    for (const stop of stopNodes) {
      const key = stop.dataset.stop;
      stop.toggleAttribute('data-lit', !!info && (key === info.from || key === info.to ||
        (info.from === 'interval' && (key === 'first' || key === 'second'))));
    }
  }
  interactions.set(root, { show, reset });
  function reset() {
    pinned = preview = null;
    show();
  }
  function toggle(i) {
    pinned = pinned === i ? null : i;
    preview = null;
    show();
  }
  tracks.forEach((line, i) => {
    const peek = () => { preview = i; show(); };
    const leave = () => { if (preview === i) { preview = null; show(); } };
    line.addEventListener('pointerenter', event => { if (event.pointerType !== 'touch' && pinned === null) peek(); });
    line.addEventListener('pointerleave', leave);
    line.addEventListener('focus', peek);
    line.addEventListener('blur', leave);
    line.addEventListener('click', () => toggle(i));
    line.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        if (!event.repeat) toggle(i);
      }
    });
  });
  clear.addEventListener('click', () => {
    tracks[pinned]?.focus({ preventScroll: true });
    reset();
  });
  root.addEventListener('keydown', event => {
    if (event.key === 'Escape' && (preview !== null || pinned !== null)) {
      event.preventDefault();
      event.stopPropagation();
      reset();
    }
  });
}

// The repository comes from the job, never from generated diagram text.
export function repositoryLabel(repo) {
  if (!repo) return null;
  const name = repo.split('/').at(-1);
  const label = name.length > 32 ? name.slice(0, 20) + '…' + name.slice(-10) : name;
  return svg('g', { class: 'diagram-repo', transform: 'translate(21 -24)', fill: '#465968' },
    svg('title', {}, repo),
    svg('path', { d: 'M3 14V1Q3 -2 6 -2H18V12H6Q3 12 3 15T6 18H18V12M7 2V8',
      stroke: 'currentColor', color: '#465968', 'stroke-width': 2, fill: 'none' }),
    svg('text', { x: 28, y: 15, 'font-size': 18, 'font-weight': 600 }, label));
}

export function transitFigure(scene, repo) {
  const map = maps[scene.layout];
  const edges = connections(scene);
  const fact = (name, body) => el('div', {}, el('strong', {}, name), el('span', {}, body));
  const root = el('figure', { class: 'transit', dataset: { key: 'transit-' + scene.run + (scene.edges ? '-v2' : '-v1') } },
    svg('svg', { viewBox: repo ? '0 -40 720 360' : '0 0 720 320', class: 'scene-graph', role: 'group',
      'aria-label': scene.title + '. Focus a connection for details. Press Enter to pin it.',
      'stroke-linejoin': 'round', 'stroke-linecap': 'round' },
      repositoryLabel(repo),
      map.tracks.map((line, i) => track(line, edges[i], i)),
      scene.layout === 'fork' ? group(446, 158, svg('rect', { x: -78, y: -18, width: 156, height: 36, rx: 18, fill: '#eeeadd' }),
        svg('text', { y: 6, 'text-anchor': 'middle', 'font-size': 17, 'font-weight': 550 }, 'Parallel paths')) : null,
      map.stops.map((point, i) => station(scene, point, i))),
    el('figcaption', {},
      el('section', { class: 'route-summary' }, fact('Today', scene.before), fact('Impact', scene.impact), fact('Unchanged', scene.unchanged)),
      edges.map(({ title, note }, i) => el('section', { class: 'edge-info', dataset: { tone: map.tracks[i][0] } },
        el('strong', {}, title), el('p', {}, note), el('small', {}, 'Select line to pin'))),
      el('button', { type: 'button', class: 'unpin', hidden: true }, 'Unpin')));
  bindTransit(root, edges);
  return root;
}
