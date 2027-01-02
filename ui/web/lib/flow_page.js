// Flow (SPEC, The page) as one graph: the line of work, a table with a list for every state of a run, what waits for
// the owner, and what landed. The states and the ways between them are the service's own. It shows and links; it
// starts, stops and approves nothing. What stands where is in lib/run_flow.js.
//
// Every string shown is untrusted text (lib/dom.js). The wires are drawn from where the boxes are, after each draw.
import { el, svg } from './dom.js';
import { glide, mayMove, positions } from './flow_motion.js';
import { repoName, shortDuration, statusLabel } from './format.js';
import { morphChildren } from './reconcile.js';
import { flowModel, stepName, whyBack } from './run_flow.js';
import { glideTitles } from './title_glide.js';
import { plural } from './today_words.js';

// How many rows a list shows before it only counts the rest.
const LINE_SHOWN = 8;
const ENDS_SHOWN = 6;
const KINDS = { code: 'Code', research: 'Research', check: 'Plan check', fix: 'Merge repair' };
const ORDINAL = ['', '2nd time', '3rd time'];

const bend = ([x0, y0], [x1, y1]) => `M${x0} ${y0}C${(x0 + x1) / 2} ${y0} ${(x0 + x1) / 2} ${y1} ${x1} ${y1}`;
/** An agent's loop: the steps that are done are joined, the one it is at is filled. */
export function loopOf(agent, steps) {
  const count = Math.max(1, steps.length);
  const at = agent.step === 'end' ? count : Math.max(0, steps.findIndex((step) => step.key === agent.step));
  const point = (k) => { const a = (k / count) * Math.PI * 2 - Math.PI / 2; return [12 + 8.5 * Math.cos(a), 12 + 8.5 * Math.sin(a)].map((n) => n.toFixed(1)); };
  // A run that ended early goes to the look back past steps it never took: only those it went through are joined.
  const skips = agent.step === 'learn' && agent.done?.length > 0;
  const done = (k) => ((skips ? agent.done.some((one) => one.step === steps[k]?.key) : k < at) ? '' : null), gap = 0.07 * count;
  const all = Array.from({ length: count }, (_, k) => k);
  return svg('svg', { class: 'fl-loop', viewBox: '0 0 24 24', 'aria-hidden': 'true' },
    all.map((k) => svg('path', { 'data-done': done(k), d: `M${point(k + gap)}A8.5 8.5 0 ${(1 - 2 * gap) / count > 0.5 ? 1 : 0} 1 ${point(k + 1 - gap)}` })),
    all.map((k) => { const [cx, cy] = point(k); return svg('circle', { cx, cy, r: k === at ? 3.4 : 1.9, 'data-done': done(k), 'data-now': k === at ? '' : null }); }));
}

const tip = ([x, y]) => `M${x - 8} ${y - 4}L${x} ${y}L${x - 8} ${y + 4}Z`;

/**
 * @param {object} given
 * @param {HTMLElement} given.root What it is drawn in.
 * @param {HTMLElement} given.about The words beside the page's name.
 * @param given.feed See session_feed.js.
 * @param {() => object} given.read `{jobs, workers, eventsByJob, ready, learnings}`, as the page holds them.
 *   `learnings` is how many wait to be read, and none for a reader who may not read them.
 * @param {object} given.limits See session_state.js.
 */
export function createFlowPage({ root, about, feed, read, limits }) {
  glideTitles(root);
  let chosen = null; // the id of the agent whose way is shown
  const choose = (id) => { chosen = chosen === id ? null : id; draw(); };

  const clock = (since) => (since === null || since === undefined ? null
    : el('span', { class: 'fl-clock', dataset: { since: String(Math.round(since + feed.offset())) }, text: shortDuration(feed.now() - since) }));

  /** One agent as a line of its state's list. That it works is said by the clock; only something else needs words. */
  function agentLine(agent, steps) {
    const said = [agent.repeats ? ORDINAL[agent.repeats] ?? `${agent.repeats + 1}th time` : '', agent.round ? `round ${agent.round + 1}` : '', agent.step === 'end' ? 'handing in' : ''].filter(Boolean).join(', ');
    const where = [agent.project ? repoName(agent.project) : '', agent.machine].filter(Boolean).join(' on ');
    return el('li', { dataset: { key: agent.id } },
      el('button', { type: 'button', class: 'fl-agent', 'aria-pressed': chosen === agent.id ? 'true' : 'false', title: [agent.title, where, agent.word].filter(Boolean).join('\n'), dataset: { state: agent.state, again: agent.repeats ? '' : null }, on: { click: () => choose(agent.id) } },
        loopOf(agent, steps),
        el('span', { class: 'fl-body' }, el('strong', { text: agent.title }), el('span', { class: 'fl-where', text: where }),
          el('span', { class: 'fl-state' }, agent.state === 'live' ? null : el('span', { class: 'fl-word', text: agent.word }), clock(agent.since), said ? el('span', { class: 'fl-said', text: said }) : null))));
  }

  const rest = (count, href, words) => (count > 0 ? el('li', { dataset: { key: 'rest' }, class: 'fl-rest' }, el('a', { href, text: words(count) })) : null);

  /** The pressed agent: the steps it went through, what it does now, and where to go on. */
  function details(agent) {
    const now = agent.node ? stepName(agent.node) : agent.word;
    return el('section', { class: 'fl-details', 'aria-label': 'The chosen agent', dataset: { key: `about:${agent.id}` } },
      el('div', { class: 'fl-details-head' },
        el('div', {}, el('h3', { text: agent.title }), el('p', { class: 'quiet', text: [agent.project, agent.machine, agent.why].filter(Boolean).join(' · ') })),
        el('div', { class: 'fl-buttons' },
          agent.scout ? el('a', { class: 'button small', href: agent.project ? `#activity=${encodeURIComponent(agent.project)}?run=${agent.id}` : '#scouts=runs', text: 'Open its run' })
            : [el('a', { class: 'button small', href: `#terminals=${agent.id}`, text: 'Watch it' }), el('a', { class: 'button small', href: `#job=${agent.id}`, text: 'Open job' })],
          el('button', { type: 'button', class: 'button small', text: 'Close', on: { click: () => choose(agent.id) } }))),
      agent.track ? el('ol', { class: 'fl-path', 'aria-label': 'Its way so far' },
        agent.done.map((one) => el('li', {}, stepName(one.node), one.took === null ? null : el('small', { text: shortDuration(one.took) }))),
        el('li', { 'aria-current': 'step' }, now)) : null,
      agent.lines.length ? el('div', { class: 'fl-lines' }, agent.lines.map((line) => el('code', { dataset: { kind: line.kind } }, line.kind === 'command' ? '$ ' : '', line.text))) : null);
  }

  function lineNode({ checking, line, held }) {
    const about = (job) => [KINDS[job.kind] || 'Code', job.repo ? repoName(job.repo) : ''].filter(Boolean).join(' · ');
    const row = (job, mark, words) => el('li', { dataset: { key: job.id } }, el('a', { href: `#job=${job.id}`, title: job.title }, mark, el('span', { class: 'fl-words' }, el('strong', { text: job.title }), el('span', { text: about(job) }), words)));
    return el('section', { class: 'fl-queue', dataset: { key: 'queue' }, 'aria-label': 'Waiting work' },
      checking.length ? el('div', { dataset: { key: 'checking' } }, el('h2', { text: 'First look' }), el('p', { class: 'fl-hint', text: 'An agent reads whether the work is still needed' }),
        el('ul', {}, checking.map((check) => row(check.job, el('span', { class: 'fl-dot', dataset: { state: 'live' }, 'aria-hidden': 'true' }), el('span', { class: 'fl-why' }, `on ${check.machine} `, clock(check.since)))))) : null,
      el('div', { dataset: { key: 'line' } }, el('h2', {}, 'In line', line.length ? el('span', { class: 'fl-count', text: String(line.length) }) : null),
        line.length ? el('ol', {}, line.slice(0, LINE_SHOWN).map(({ job, why }, i) => row(job, el('span', { class: 'fl-number', text: String(i + 1) }), why ? el('span', { class: 'fl-why', text: why }) : null)),
          rest(line.length - LINE_SHOWN, '#today', (count) => `${count} more`))
          : el('p', { class: 'fl-hint', text: 'Nothing waits for a machine.' })),
      held ? el('a', { class: 'fl-held', href: '#today', dataset: { key: 'held' }, text: `${plural(held, 'job waits', 'jobs wait')} for you to start ${held === 1 ? 'it' : 'them'}` }) : null);
  }

  /** Under the look back: that not every run that comes there ended well, and what it left to be read. */
  const lookBack = (waiting) => el('div', { class: 'fl-note', dataset: { key: 'note' } },
    el('p', { text: 'However the run ended' }),
    waiting > 0 ? el('a', { href: '#learnings', text: `${plural(waiting, 'learning', 'learnings')} to read` }) : null);

  /** The list of one state: everything that is in it now. */
  const stateNode = ({ key, name, does, agents }, steps, waiting) => el('div', { class: 'fl-queue-of', dataset: { key, busy: agents.length ? '' : null } },
    el('h3', { title: does || null }, el('span', { text: name }), el('span', { class: 'fl-many', text: String(agents.length) })),
    agents.length ? el('ul', { class: 'fl-agents' }, agents.map((agent) => agentLine(agent, steps))) : el('p', { class: 'fl-none', text: 'empty' }),
    key === 'learn' ? lookBack(waiting) : null);

  const laneNode = (key, name, states, steps, waiting) => el('section', { class: 'fl-lane', 'aria-label': name, dataset: { key, track: key, wide: states.length < 3 ? '' : null } },
    el('h2', { text: name }), el('div', { class: 'fl-states' }, states.map((state) => stateNode(state, steps, waiting))));

  /** Two tracks share a table: the ways back of the upper one run over it, those of the lower one under it. */
  function tablesNode({ tracks, singles, agents }, waiting) {
    const agent = agents.find((one) => one.id === chosen);
    // What is handing its result in is still held by its machine, at the last step.
    const lanes = tracks.map((track) => laneNode(track.key, track.name, track.steps.map((step, i) => (i === track.steps.length - 1 ? { ...step, agents: [...step.agents, ...track.handing] } : step)), track.steps, waiting));
    const tables = [];
    for (let i = 0; i < lanes.length; i += 2) tables.push(el('div', { class: 'fl-table', dataset: { key: `table:${i}` } }, lanes.slice(i, i + 2)));
    return [...tables, agent ? details(agent) : null,
      singles.length ? el('div', { class: 'fl-table', dataset: { key: 'singles' } }, laneNode('singles', 'In one step', singles, [])) : null].filter(Boolean);
  }

  function gateNode(waits) {
    return el('section', { class: 'fl-gate', dataset: { key: 'gate', waits: waits.length ? '' : null }, 'aria-label': 'Waiting for you' },
      el('div', { class: 'fl-decide' },
        svg('svg', { class: 'fl-diamond', viewBox: '0 0 72 72', 'aria-hidden': 'true' }, svg('path', { d: 'M36 2L70 36L36 70L2 36Z' }), svg('circle', { cx: 36, cy: 29, r: 6 }), svg('path', { class: 'fl-person', d: 'M24 49q0-12 12-12t12 12z' })),
        el('h2', { text: 'Your move' }), el('p', { class: 'fl-hint', text: waits.length ? `${plural(waits.length, 'thing', 'things')} to decide` : 'Nothing waits for you' })),
      waits.length ? el('ul', { class: 'fl-reviews' }, waits.slice(0, ENDS_SHOWN).map((job) => el('li', { dataset: { key: job.id } }, el('a', { class: 'fl-waits', href: `#job=${job.id}`, title: job.title }, el('strong', { text: job.title }), el('span', { text: statusLabel(job) })))),
        rest(waits.length - ENDS_SHOWN, waits.every((job) => job.kind === 'research') ? '#today' : '#merges', (count) => `${count} more`)) : null);
  }

  function landedNode(days) {
    const most = Math.max(1, ...days);
    const total = days.reduce((sum, n) => sum + n, 0);
    return el('section', { class: 'fl-landed', dataset: { key: 'landed' }, 'aria-label': 'Landed' }, el('h2', { text: String(total) }),
      el('p', { class: 'fl-hint', text: 'landed in 7 days' }),
      svg('svg', { class: 'fl-bars', viewBox: '0 0 98 60', role: 'img', 'aria-label': `By day, today last: ${days.join(', ')}` },
        days.map((n, i) => svg('rect', { x: i * 14, y: 60 - Math.max(2, (n / most) * 60), width: 10, height: Math.max(2, (n / most) * 60), 'data-today': i === days.length - 1 ? '' : null }))));
  }

  // ---------- the wires ----------

  const wires = svg('svg', { class: 'fl-wires', 'aria-hidden': 'true' });
  const graph = el('div', { class: 'fl-graph' });

  function wire() {
    if (!graph.getBoundingClientRect || !graph.clientWidth) return;
    const from = graph.getBoundingClientRect();
    const box = (node) => { const b = node.getBoundingClientRect(); return { left: b.left - from.left, right: b.right - from.left, top: b.top - from.top, bottom: b.bottom - from.top, x: (b.left + b.right) / 2 - from.left }; };
    const queue = graph.querySelector('.fl-queue'), diamond = graph.querySelector('.fl-diamond');
    // One under the other there is nothing to join.
    if (!queue || !diamond || box(diamond).left < box(queue).right) { wires.replaceChildren(); return; }
    const q = box(queue), d = box(diamond), dy = (d.top + d.bottom) / 2, drawn = [], named = [];
    const line = (d, more = {}) => drawn.push(svg('path', { class: 'fl-wire', d, ...more }));
    const head = (d) => drawn.push(svg('path', { class: 'fl-tip', d }));
    const words = (x, y, text, anchor) => { if (text) named.push(svg('text', { class: 'fl-why-back', x, y, 'text-anchor': anchor }, text)); };
    drawnTracks.forEach((track, i) => {
      const states = [...graph.querySelectorAll(`[data-track="${track.key}"] .fl-queue-of`)];
      const at = new Map(states.map((node) => [node.getAttribute('data-key'), box(node)]));
      const boxes = track.steps.map((step) => at.get(step.key));
      if (boxes.some((one) => !one) || (boxes[1] && boxes[1].left < boxes[0].right - 2)) return;
      const y = boxes[0].top + 18, last = boxes.at(-1).right;
      line(bend([q.right, Math.min(y, q.bottom - 14)], [boxes[0].left - 2, y])); head(tip([boxes[0].left - 2, y]));
      // Up in the space beside the list of what waits, not across it.
      line(`M${last} ${y}C${last + 26} ${y} ${last + 6} ${dy} ${d.left - 2} ${dy}`); head(tip([d.left - 2, dy]));
      const under = i % 2 === 1, edge = under ? boxes[0].bottom : boxes[0].top, out = under ? 1 : -1;
      const spans = [];
      for (const [a, b] of track.back) {
        const x0 = at.get(a).left + 40, x1 = at.get(b).right - 40;
        // Two ways back over the same states would run and be named on top of each other: the later one runs flat
        // over the earlier one and its words, and comes down at the far side of the state, clear of both.
        const over = spans.some(([l, r]) => Math.min(x0, x1) < r && Math.max(x0, x1) > l);
        spans.push([Math.min(x0, x1), Math.max(x0, x1)]);
        const end = over ? at.get(b).left + 24 : x1, flat = edge + out * 56;
        line(over
          ? `M${x0} ${edge}V${flat - out * 14}Q${x0} ${flat} ${x0 - 14} ${flat}H${end + 14}Q${end} ${flat} ${end} ${flat - out * 14}V${edge + out * 3}`
          : `M${x0} ${edge}C${x0} ${edge + out * 40} ${x1} ${edge + out * 40} ${x1} ${edge + out * 3}`);
        head(`M${end - 4} ${edge + out * 9}L${end} ${edge + out}L${end + 4} ${edge + out * 9}Z`);
        if (under) words(x0 + 10, edge + (over ? 70 : 24), whyBack(a, b), 'start'); else words((x0 + end) / 2 + (over ? 60 : 0), edge - (over ? 64 : 38), whyBack(a, b), 'middle');
      }
    });
    const landed = graph.querySelector('.fl-landed') && box(graph.querySelector('.fl-landed')), gate = box(graph.querySelector('.fl-gate'));
    if (landed && landed.left >= gate.right) {
      line(`M${d.right} ${dy}H${landed.left - 2}`); head(tip([landed.left - 2, dy]));
      // What the owner sends back goes round under everything to the head of the line.
      const low = graph.clientHeight - 14;
      line(`M${d.x} ${gate.bottom + 8}V${low - 14}Q${d.x} ${low} ${d.x - 14} ${low}H${q.x + 14}Q${q.x} ${low} ${q.x} ${low - 14}V${q.bottom + 10}`, { 'data-back': '' });
      head(`M${q.x - 4} ${q.bottom + 12}L${q.x} ${q.bottom + 4}L${q.x + 4} ${q.bottom + 12}Z`);
      words((q.x + d.x) / 2, low - 8, 'sent back with your note', 'middle');
    }
    wires.setAttribute('width', graph.clientWidth);
    wires.setAttribute('height', graph.clientHeight);
    wires.replaceChildren(...drawn, ...named);   // words over every wire, so that none runs through them
  }

  let drawnTracks = [];
  let answered = false;
  let framed = false;
  const parts = Object.fromEntries(['queue', 'work', 'gate', 'landed'].map((name) => [name, el('div', { class: `fl-col fl-col-${name}` })]));
  function frame() {
    framed = true;
    graph.append(wires, ...Object.values(parts));
    root.replaceChildren(graph);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(wire).observe(graph);
  }

  function draw() {
    const { ready, learnings, ...held } = read();
    // Without the service's answer there is no graph to draw: this page has none of its own.
    if (!ready || !feed.answer()) {
      about.textContent = feed.problem() || 'Reading…';
      return;
    }
    const model = flowModel({ answer: feed.answer(), now: feed.now(), limits, ...held });
    if (!model.agents.some((one) => one.id === chosen)) chosen = null;
    const atWork = model.agents.length + model.checking.length;
    about.textContent = feed.problem() || `${plural(atWork, 'agent', 'agents')} at work, ${model.line.length} in line`;
    // Only a change between two answers happened. What the first one corrects of the board's own word did not.
    const before = answered && mayMove() ? positions(root) : null;
    // What moves to another column is a new node: whoever was on it stays on it.
    const focused = document.activeElement?.closest?.('.fl-agent')?.parentNode.getAttribute('data-key');
    answered = feed.answer() !== null;
    if (!framed) frame();
    morphChildren(parts.queue, [lineNode(model)]);
    drawnTracks = model.tracks;
    morphChildren(parts.work, tablesNode(model, learnings));
    morphChildren(parts.gate, [gateNode(model.waits)]);
    morphChildren(parts.landed, [landedNode(model.landed)]);
    wire();
    if (before) glide(root, before);
    if (focused && !root.contains(document.activeElement)) root.querySelector(`li[data-key="${focused}"] .fl-agent`)?.focus({ preventScroll: true });
  }

  return { draw };
}
