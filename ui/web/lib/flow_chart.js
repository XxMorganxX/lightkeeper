// One track of Flow as a sea chart: its steps lie along a channel, every agent is a boat at the step it is at, and
// the lighthouse at the end is lit while something there waits for the owner. The boats are a picture of the cards
// under them (lib/flow_page.js), which say the same in words, so the chart is hidden from screen readers.
//
// What moves by itself moves by transform and opacity alone, which cost no drawing again, and only while somebody
// looks (flow.css, lib/awake.js). Positions are set through .style, which the page's CSP allows.
import { el, svg } from './dom.js';
import { lasts, placesAlong } from './flow_motion.js';
import { HEIGHT, curvesOf, moorings, pathOf, pointAt, stationsOf, voyage } from './flow_route.js';

const WAVE = 64;
const HORIZON = 40;
const TAG_TOP = 141; // clear of the channel, which none of the ways goes under
const REPLAY_MS = 4200; // the longest, however many steps
const SWELL = [[62, 2], [92, 3], [136, 4.5], [168, 6]]; // each line of it: how far down, how high
const STARS = [[4, 9], [11, 22], [19, 6], [27, 17], [36, 10], [44, 25], [53, 7], [61, 19], [70, 11], [78, 24], [90, 8]]; // across in percent, down in pixels
const HULL = 'M3 19H33L28 27H9Z';
// Boats beside each other do not move as one: each starts somewhere else in the same swell, by its id.
const phaseOf = (id) => [...id].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 997, 7) / 997;

function waveLine(width, y, height) {
  let d = `M${-WAVE} ${y}`;
  for (let x = -WAVE; x < width + WAVE; x += WAVE) d += `q${WAVE / 4} ${-height} ${WAVE / 2} 0t${WAVE / 2} 0`;
  return d;
}

/** The far shore along the horizon: low hills, the same at every width. */
function farShore(width) {
  let d = `M0 ${HORIZON}`;
  for (let x = 0, i = 0; x < width; x += 90, i += 1) d += `q45 ${-[9, 4, 13, 6, 3][i % 5] * 1.6} 90 0`;
  return `${d}Z`;
}

function boatNode(id, onPress) {
  const drawing = svg('svg', { width: 42, height: 40, viewBox: '0 0 36 34' },
    svg('path', { class: 'fc-mast', d: 'M18 19V5' }), svg('path', { class: 'fc-sail', d: 'M20 7Q29 12 29 17H20Z' }), svg('path', { class: 'fc-cabin', d: 'M9 19V13H16V19Z' }),
    svg('path', { class: 'fc-hull', d: HULL }), svg('circle', { class: 'fc-lantern', cx: 18, cy: 5, r: 3 }));
  const node = el('button', { type: 'button', class: 'fc-boat', tabindex: '-1', on: { click: onPress } },
    el('span', { class: 'fc-glow' }), el('span', { class: 'fc-hold' }, drawing), el('span', { class: 'fc-foam' }));
  node.style.setProperty('--phase', phaseOf(id).toFixed(3));
  return node;
}

function lighthouse(x) {
  return svg('g', { class: 'fc-light', transform: `translate(${x} 0)` },
    svg('path', { class: 'fc-land', d: 'M-62 196Q-50 146 -16 134Q12 125 36 134Q80 146 190 134V196Z' }), svg('path', { class: 'fc-surf', d: 'M-66 196Q-54 143 -18 131' }),
    svg('path', { class: 'fc-tree', d: 'M44 134l7 -18l7 18zM60 138l9 -24l9 24z' }),
    svg('path', { class: 'fc-tower', d: 'M4 130L8 70H22L26 130Z' }), svg('path', { class: 'fc-band', d: 'M6.7 90H23.3L24.6 108H5.4Z' }),
    svg('path', { class: 'fc-gallery', d: 'M4 70H26M7 58H23V70H7Z' }), svg('path', { class: 'fc-roof', d: 'M5 58L15 48L25 58Z' }), svg('circle', { class: 'fc-lamp', cx: 15, cy: 64, r: 4 }));
}

/** @param press called with an agent's id. */
export function createFlowChart({ track, press }) {
  const boats = new Map(); // id -> {node, x, y, step}
  const waves = svg('svg', { class: 'fc-waves', height: HEIGHT });
  const ways = svg('g');
  const wakes = svg('g');
  const marks = svg('g');
  const land = svg('g');
  const sky = svg('svg', { class: 'fc-sky', height: HORIZON });
  const drawing = svg('svg', { class: 'fc-drawing', height: HEIGHT }, ways, wakes, marks, land);
  const beam = el('div', { class: 'fc-beam' });
  const fleet = el('div', { class: 'fc-fleet' });
  const tag = el('div', { class: 'fc-tag', hidden: true });
  const node = el('div', { class: 'fc-chart', 'aria-hidden': 'true', dataset: { track: track.key } }, sky, waves, beam, drawing, fleet, tag);
  let width = 0;
  let drawnAt = 0;
  let replaying = null;
  let last = null;

  function drawWater() {
    for (const one of [sky, waves, drawing]) one.setAttribute('width', width);
    sky.replaceChildren(...STARS.map(([x, y], i) => svg('circle', { class: 'fc-star', cx: `${x}%`, cy: y, r: i % 3 ? 0.9 : 1.4 })), svg('path', { class: 'fc-far', d: farShore(width) }));
    waves.replaceChildren(...SWELL.map(([y, height], i) => svg('path', { class: 'fc-wave', 'data-wave': i, d: waveLine(width, y, height) })));
    const { stations, spacing } = stationsOf(track, width);
    ways.replaceChildren(...[...curvesOf(track, width)].map(([way, curve]) => svg('path', { class: 'fc-way', pathLength: 1, 'data-way': way, 'data-back': track.back.some((pair) => pair.join('>') === way) ? '' : null, d: pathOf(curve) })));
    marks.replaceChildren(...stations.slice(0, -1).map(({ key, x, y }) => svg('circle', { class: 'fc-mark', 'data-step': key, cx: x, cy: y, r: 5 })));
    const x = Math.min(width - 38, stations.at(-1).x + Math.min(34, spacing * 0.22));
    land.replaceChildren(lighthouse(x));
    beam.style.left = `${x + 15}px`;
    beam.style.top = '64px';
  }

  const put = (boat) => { boat.node.style.transform = `translate(${boat.x}px, ${boat.y}px)`; };

  /** A ring that opens where something arrived. */
  function ripple(x, y) {
    const ring = svg('circle', { class: 'fc-ripple', cx: x, cy: y, r: 7 });
    wakes.append(ring);
    ring.animate([{ transform: 'scale(1)', opacity: 0.9 }, { transform: 'scale(4.5)', opacity: 0 }], { duration: 1300, easing: 'ease-out' }).finished.then(() => ring.remove(), () => ring.remove());
  }

  function wake(curves, duration) {
    const each = duration / curves.length;
    curves.forEach((curve, i) => {
      const line = svg('path', { class: 'fc-wake', d: pathOf(curve), pathLength: 1 });
      wakes.append(line);
      line.animate([{ strokeDashoffset: 1, opacity: 1 }, { strokeDashoffset: 0, opacity: 1, offset: 0.4 }, { strokeDashoffset: 0, opacity: 0 }], { duration: each * 2.5, delay: i * each, fill: 'both', easing: 'linear' })
        .finished.then(() => line.remove(), () => line.remove());
    });
  }

  function sail(boat, from, stations) {
    const curves = voyage(track, width, boat.step, from.next);
    const to = stations.find((one) => one.key === from.next);
    if (!curves) return;
    const places = placesAlong(curves, [from.x, from.y], [boat.x, boat.y]);
    const duration = lasts(curves);
    boat.node.toggleAttribute('data-west', to.x < curves[0][0][0]);
    boat.trip?.cancel();
    boat.trip = boat.node.animate(places.map(([x, y]) => ({ transform: `translate(${x}px, ${y}px)` })), { duration, easing: 'cubic-bezier(.4, 0, .3, 1)' });
    boat.trip.finished.then(() => { boat.node.removeAttribute('data-west'); ripple(to.x, to.y); }, () => {});
    wake(curves, duration);
  }

  /** One whose run is over: into the harbour when it had handed in, else it fades where it lies. */
  function leave(boat) {
    const harbour = boat.step === track.ends.key ? 46 : 0;
    boat.node.animate([{ opacity: 1 }, { transform: `translate(${boat.x + harbour}px, ${boat.y}px)`, opacity: 0 }], { duration: 1400, easing: 'ease-in', fill: 'forwards' }).finished.then(() => boat.node.remove(), () => boat.node.remove());
  }

  function update({ agents, waits, chosen, moves: told = false }) {
    last = { agents, waits, chosen };
    node.toggleAttribute?.('data-waits', waits > 0);
    if (!width) return;
    const moves = told && drawnAt === width; // at first, and after a change of size, all is simply there
    drawnAt = width;
    const { stations, spacing } = stationsOf(track, width);
    const here = new Set(agents.map((agent) => agent.id));
    for (const [id, boat] of boats) if (!here.has(id)) { boats.delete(id); if (moves) leave(boat); else boat.node.remove(); }
    for (const { key, x, y } of stations) {
      const crew = agents.filter((agent) => agent.step === key);
      const places = moorings(crew.length, spacing);
      crew.forEach((agent, i) => {
        let boat = boats.get(agent.id);
        if (!boat) { boat = { step: 'line', x: -40, y: stations[0].y, node: boatNode(agent.id, () => press(agent.id)) }; boats.set(agent.id, boat); fleet.append(boat.node); }
        const place = places[i];
        boat.node.hidden = !place;
        const was = { x: boat.x, y: boat.y, next: key };
        if (place) Object.assign(boat, { x: x + place.x, y: y + place.y });
        if (place && moves && boat.step !== key) sail(boat, was, stations);
        else if (place && moves && was.x !== boat.x) boat.node.animate([{ transform: `translate(${was.x}px, ${was.y}px)` }, {}], { duration: 700, easing: 'ease-in-out' });
        boat.step = key;
        put(boat);
        boat.node.dataset.state = agent.state;
        boat.node.dataset.id = agent.id;
        boat.title = agent.title;
        boat.node.toggleAttribute('data-chosen', agent.id === chosen?.id);
      });
      marks.querySelector(`[data-step="${key}"]`)?.toggleAttribute('data-busy', crew.length > 0);
    }
    const taken = chosen ? chosen.ways : null;
    for (const way of ways.children) {
      const name = way.getAttribute('data-way');
      way.toggleAttribute('data-taken', Boolean(taken && (taken.has(name) || name.startsWith('line>'))));
    }
    name(chosen?.id);
  }

  /** The name of one boat under it, or of the chosen one. */
  function name(id) {
    const boat = boats.get(id) || boats.get(last?.chosen?.id);
    tag.hidden = !boat || boat.node.hidden;
    if (tag.hidden) return;
    tag.replaceChildren(el('span', { text: boat.title }));
    // Inside the chart, also for a boat near its edge.
    const half = tag.offsetWidth / 2 + 8;
    const x = Math.min(width - half, Math.max(half, boat.x));
    tag.style.transform = `translate(${x}px, ${TAG_TOP}px)`;
    tag.style.setProperty('--at', `${boat.x - x}px`);
  }

  /** Runs a light along the whole way an agent went, from the line to where it is, and lights the way behind it. */
  function replay(agent) {
    if (!width) return;
    const steps = ['line', ...agent.done.map((one) => one.step), agent.step].filter(Boolean);
    const legs = steps.slice(1).map((step, i) => [steps[i], step]).filter(([from, to]) => from !== to).map(([from, to]) => ({ way: `${from}>${to}`, to, curves: voyage(track, width, from, to) })).filter((leg) => leg.curves);
    if (!legs.length) return;
    const each = Math.min(620, REPLAY_MS / legs.length);
    const places = legs.flatMap(({ curves }) => curves.flatMap((curve) => Array.from({ length: 12 }, (_, i) => pointAt(curve, i / 12))));
    places.push(pointAt(legs.at(-1).curves.at(-1), 1));
    replaying?.forEach((one) => one.cancel());
    const spark = svg('circle', { class: 'fc-spark', r: 6 });
    marks.append(spark);
    const run = spark.animate(places.map(([x, y]) => ({ transform: `translate(${x}px, ${y}px)` })), { duration: each * legs.length });
    run.finished.then(() => { spark.remove(); }, () => spark.remove());
    replaying = [run];
    const lit = new Set();
    const { stations } = stationsOf(track, width);
    legs.forEach(({ way, to }, i) => {
      const at = stations.find((one) => one.key === to);
      setTimeout(() => { if (run.playState !== 'idle') ripple(at.x, at.y); }, each * (i + 1));
      if (lit.has(way)) return;
      lit.add(way);
      const line = [...ways.children].find((one) => one.getAttribute('data-way') === way);
      if (line) replaying.push(line.animate([{ strokeDasharray: '1 1', strokeDashoffset: 1 }, { strokeDasharray: '1 1', strokeDashoffset: 0 }], { duration: each, delay: i * each, fill: 'backwards' }));
    });
  }

  return {
    node,
    update,
    name,
    replay,
    resize(to) {
      if (!to || to === width) return;
      width = to;
      drawWater();
      if (last) update(last);
    },
  };
}
