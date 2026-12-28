// Flow (SPEC, The page) as one graph: the line of work, a queue for every state of a run, what waits for the
// owner, and what landed. The states and the ways between them are the service's own. It shows and links; it starts, stops and approves nothing. What stands where is in
// lib/run_flow.js.
//
// Every string shown is untrusted text (lib/dom.js). The wires are drawn from where the boxes are, after each draw.
import { el, svg } from './dom.js';
import { glide, mayMove, positions } from './flow_motion.js';
import { repoName, shortDuration, statusLabel } from './format.js';
import { morphChildren } from './reconcile.js';
import { flowModel, stepName } from './run_flow.js';
import { plural } from './today_words.js';

// How many rows a list shows before it only counts the rest.
const LINE_SHOWN = 8;
const ENDS_SHOWN = 6;
const KINDS = { code: 'Code', research: 'Research', check: 'Plan check', fix: 'Merge repair' };
const ORDINAL = ['', '2nd time', '3rd time'];

const bend = ([x0, y0], [x1, y1]) => `M${x0} ${y0}C${(x0 + x1) / 2} ${y0} ${(x0 + x1) / 2} ${y1} ${x1} ${y1}`;
const tip = ([x, y]) => `M${x - 8} ${y - 4}L${x} ${y}L${x - 8} ${y + 4}Z`;

/**
 * @param {object} given
 * @param {HTMLElement} given.root What it is drawn in.
 * @param {HTMLElement} given.about The words beside the page's name.
 * @param given.feed See session_feed.js.
 * @param {() => object} given.read `{jobs, workers, eventsByJob, ready}`, as the page holds them.
 * @param {object} given.limits See session_state.js.
 */
export function createFlowPage({ root, about, feed, read, limits }) {
  let chosen = null; // the id of the agent whose way is shown
  const choose = (id) => { chosen = chosen === id ? null : id; draw(); };

  const clock = (since) => (since === null || since === undefined ? null
    : el('span', { class: 'fl-clock', dataset: { since: String(Math.round(since + feed.offset())) }, text: shortDuration(feed.now() - since) }));

  function agentCard(agent) {
    const said = [agent.repeats ? ORDINAL[agent.repeats] ?? `${agent.repeats + 1}th time` : '', agent.round ? `round ${agent.round + 1}` : '', agent.step === 'end' ? 'handing in' : ''].filter(Boolean).join(', ');
    return el('li', { dataset: { key: agent.id } },
      el('button', { type: 'button', class: 'fl-agent', 'aria-pressed': chosen === agent.id ? 'true' : 'false', title: agent.title, dataset: { state: agent.state }, on: { click: () => choose(agent.id) } },
        el('strong', { text: agent.title }),
        el('span', { text: [agent.project ? repoName(agent.project) : '', agent.machine].filter(Boolean).join(' on ') }),
        el('span', { class: 'fl-state' }, el('span', { class: 'fl-dot', 'aria-hidden': 'true' }), agent.word, clock(agent.since)),
        said ? el('span', { class: 'fl-said', text: said }) : null));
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

  /** The queue of one state: everything that is in it now. */
  const stateNode = ({ key, name, does, agents }) => el('div', { class: 'fl-queue-of', dataset: { key, busy: agents.length ? '' : null } },
    el('h3', {}, name, el('span', { class: 'fl-count', text: String(agents.length) })), does ? el('p', { class: 'fl-hint', text: does }) : null,
    agents.length ? el('ul', { class: 'fl-agents' }, agents.map(agentCard)) : el('p', { class: 'fl-none', text: 'Empty' }));

  function lanesNode({ tracks, singles, agents }) {
    const agent = agents.find((one) => one.id === chosen);
    const lane = (key, name, states, mine) => el('section', { class: 'fl-lane', dataset: { key, track: key } }, el('h2', { text: name }), el('div', { class: 'fl-states' }, states.map(stateNode)), mine ? details(agent) : null);
    // What is handing its result in is still held by its machine, at the last step.
    return [...tracks.map((track) => lane(track.key, track.name, track.steps.map((step, i) => (i === track.steps.length - 1 ? { ...step, agents: [...step.agents, ...track.handing] } : step)), agent?.track === track.key)),
      singles.length ? lane('singles', 'In one step', singles, agent && !agent.track) : null].filter(Boolean);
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
    return el('section', { class: 'fl-landed', dataset: { key: 'landed' }, 'aria-label': 'Landed' }, el('h2', { text: 'Landed' }),
      el('p', { class: 'fl-hint', text: `${total} in 7 days` }),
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
    const q = box(queue), d = box(diamond), dy = (d.top + d.bottom) / 2, drawn = [];
    const join = (a, b) => drawn.push(svg('path', { class: 'fl-wire', d: bend(a, b) }), svg('path', { class: 'fl-tip', d: tip(b) }));
    for (const track of drawnTracks) {
      const at = new Map([...graph.querySelectorAll(`[data-track="${track.key}"] .fl-queue-of`)].map((node) => [node.getAttribute('data-key'), box(node)]));
      const boxes = track.steps.map((step) => at.get(step.key));
      if (boxes.some((one) => !one) || (boxes[1] && boxes[1].left < boxes[0].right)) continue;
      const y = boxes[0].top + 22;
      join([q.right, q.top + 40], [boxes[0].left - 2, y]);
      boxes.slice(1).forEach((one, i) => join([boxes[i].right, y], [one.left - 2, y]));
      // Down or up in the space beside the list of what waits, not across it.
      const last = boxes.at(-1).right;
      drawn.push(svg('path', { class: 'fl-wire', d: `M${last} ${y}C${last + 34} ${y} ${last + 10} ${dy} ${d.left - 2} ${dy}` }), svg('path', { class: 'fl-tip', d: tip([d.left - 2, dy]) }));
      for (const [a, b] of track.back) {
        const x0 = at.get(a).x + 12, x1 = at.get(b).x - 12, top = boxes[0].top;
        drawn.push(svg('path', { class: 'fl-wire', 'data-back': '', d: `M${x0} ${top}C${x0} ${top - 34} ${x1} ${top - 34} ${x1} ${top - 3}` }), svg('path', { class: 'fl-tip', d: `M${x1 - 4} ${top - 9}L${x1} ${top - 1}L${x1 + 4} ${top - 9}Z` }));
      }
    }
    wires.setAttribute('width', graph.clientWidth);
    wires.setAttribute('height', graph.clientHeight);
    wires.replaceChildren(...drawn);
  }

  let drawnTracks = [];
  let answered = false;
  let framed = false;
  const parts = Object.fromEntries(['queue', 'work', 'gate'].map((name) => [name, el('div', { class: `fl-col fl-col-${name}` })]));
  function frame() {
    framed = true;
    graph.append(wires, ...Object.values(parts));
    root.replaceChildren(graph);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(wire).observe(graph);
  }

  function draw() {
    const { ready, ...held } = read();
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
    morphChildren(parts.work, lanesNode(model));
    morphChildren(parts.gate, [gateNode(model.waits), landedNode(model.landed)]);
    wire();
    if (before) glide(root, before);
    if (focused && !root.contains(document.activeElement)) root.querySelector(`li[data-key="${focused}"] .fl-agent`)?.focus({ preventScroll: true });
  }

  return { draw };
}
