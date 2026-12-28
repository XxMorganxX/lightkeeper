// Flow (SPEC, The page) as one graph: the queue, a frame for every agent with the loop of its steps, what waits for
// the owner, and what landed. It shows and links; it starts, stops and approves nothing. What stands where is in
// lib/run_flow.js.
//
// Every string shown is untrusted text (lib/dom.js). The wires are drawn from where the boxes are, after each draw.
import { el, svg } from './dom.js';
import { glide, mayMove, positions } from './flow_motion.js';
import { repoName, shortDuration, statusLabel } from './format.js';
import { morphChildren } from './reconcile.js';
import { SINGLES, TRACKS, flowModel, stepName } from './run_flow.js';
import { plural } from './today_words.js';

// How many rows a list shows before it only counts the rest.
const LINE_SHOWN = 8;
const ENDS_SHOWN = 6;
// With more agents than this their frames are small, two beside each other.
const ROOMY = 4;
const KINDS = { code: 'Code', research: 'Research', check: 'Plan check', fix: 'Merge repair' };
const ORDINAL = ['', '2nd time', '3rd time'];

/** The loop of an agent's steps, as a ring: done ones are joined, and the one it is at is filled. */
export function loopOf(agent) {
  const steps = TRACKS.find((track) => track.key === agent.track)?.steps || [];
  const count = Math.max(1, steps.length);
  const at = agent.step === 'end' ? count : steps.length ? steps.findIndex((step) => step.key === agent.step) : 0;
  const point = (k, r = 36) => { const a = (k / count) * Math.PI * 2 - Math.PI / 2; return [50 + r * Math.cos(a), 50 + r * Math.sin(a)].map((n) => n.toFixed(1)).join(' '); };
  const gap = count > 1 ? 0.2 : 0.1;
  const arcs = Array.from({ length: count }, (_, k) => svg('path', { class: 'fl-arc', 'data-done': k < at ? '' : null, d: `M${point(k + gap)}A36 36 0 ${(1 - 2 * gap) / count > 0.5 ? 1 : 0} 1 ${point(k + 1 - gap)}` }));
  const nodes = Array.from({ length: count }, (_, k) => {
    const [cx, cy] = point(k).split(' ');
    return svg('circle', { class: 'fl-node', cx, cy, r: 7, 'data-done': k < at ? '' : null, 'data-now': k === at ? '' : null });
  });
  return svg('svg', { class: 'fl-loop', viewBox: '0 0 100 100', 'aria-hidden': 'true' }, arcs, nodes);
}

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

  /** One agent: its loop, what it works on, and its states by name. */
  function agentFrame(agent) {
    const steps = TRACKS.find((track) => track.key === agent.track)?.steps;
    const at = steps ? steps.findIndex((step) => step.key === agent.step) : -1;
    const said = [agent.repeats ? ORDINAL[agent.repeats] ?? `${agent.repeats + 1}th time` : '', agent.round ? `round ${agent.round + 1}` : ''].filter(Boolean).join(', ');
    return el('li', { dataset: { key: agent.id } },
      el('button', { type: 'button', class: 'fl-agent', 'aria-pressed': chosen === agent.id ? 'true' : 'false', title: agent.title, dataset: { state: agent.state, again: agent.repeats ? '' : null }, on: { click: () => choose(agent.id) } },
        loopOf(agent),
        el('span', { class: 'fl-body' },
          el('strong', { text: agent.title }),
          el('span', { class: 'fl-where', text: [agent.project ? repoName(agent.project) : '', agent.machine].filter(Boolean).join(' on ') }),
          el('span', { class: 'fl-steps' }, steps
            ? steps.map((step, i) => el('span', { dataset: { is: i === at ? 'now' : i < at || at < 0 ? 'done' : 'ahead' } }, step.name))
            : el('span', { dataset: { is: 'now' }, text: agent.node ? stepName(agent.node) : SINGLES[agent.step] })),
          el('span', { class: 'fl-state' }, el('span', { class: 'fl-dot', 'aria-hidden': 'true' }), agent.step === 'end' ? 'Handing in' : agent.word, clock(agent.since), said ? el('span', { class: 'fl-said', text: said }) : null))),
      chosen === agent.id ? details(agent) : null);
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

  function agentsNode(agents) {
    return el('section', { class: 'fl-work', dataset: { key: 'work', many: agents.length > ROOMY ? '' : null }, 'aria-label': 'Agents at work' },
      agents.length ? el('ul', { class: 'fl-agents' }, agents.map(agentFrame))
        : el('p', { class: 'fl-idle', text: 'No agent is at work. A frame opens here when a job starts.' }));
  }

  function gateNode(tracks) {
    const waits = tracks.flatMap((track) => track.ends.jobs).sort((a, b) => b.updated_at - a.updated_at);
    const plans = tracks.find((track) => track.key === 'research').ends.jobs.length;
    return el('section', { class: 'fl-gate', dataset: { key: 'gate', waits: waits.length ? '' : null }, 'aria-label': 'Waiting for you' },
      waits.length ? el('ul', { class: 'fl-reviews' }, waits.slice(0, ENDS_SHOWN).map((job) => el('li', { dataset: { key: job.id } }, el('a', { class: 'fl-waits', href: `#job=${job.id}`, title: job.title }, el('strong', { text: job.title }), el('span', { text: statusLabel(job) })))),
        rest(waits.length - ENDS_SHOWN, plans === waits.length ? '#today' : '#merges', (count) => `${count} more`)) : null,
      el('div', { class: 'fl-decide' },
        svg('svg', { class: 'fl-diamond', viewBox: '0 0 72 72', 'aria-hidden': 'true' }, svg('path', { d: 'M36 2L70 36L36 70L2 36Z' }), svg('circle', { cx: 36, cy: 29, r: 6 }), svg('path', { class: 'fl-person', d: 'M24 49q0-12 12-12t12 12z' })),
        el('h2', { text: 'Your move' }), el('p', { class: 'fl-hint', text: waits.length ? `${plural(waits.length, 'thing', 'things')} to decide` : 'Nothing waits for you' })));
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
  const back = el('p', { class: 'fl-back' }, el('strong', { text: 'Sent back' }), ' with your note, it goes before anything new');

  function wire() {
    if (!graph.getBoundingClientRect || !graph.clientWidth) return;
    const from = graph.getBoundingClientRect();
    const box = (node) => { const b = node.getBoundingClientRect(); return { left: b.left - from.left, right: b.right - from.left, top: b.top - from.top, bottom: b.bottom - from.top, x: (b.left + b.right) / 2 - from.left, y: (b.top + b.bottom) / 2 - from.top }; };
    const [queue, gate, landed] = ['.fl-queue', '.fl-gate', '.fl-landed'].map((name) => graph.querySelector(name)).map((node) => node && box(node));
    const diamond = graph.querySelector('.fl-diamond');
    // One under the other there is nothing to join.
    if (!queue || !gate || !landed || !diamond || gate.left < queue.right) { wires.replaceChildren(); return; }
    const d = box(diamond), list = graph.querySelector('.fl-reviews'), into = list ? [box(list).left - 2, box(list).y] : [d.left - 2, d.y];
    const qy = Math.min(queue.top + 60, queue.y);
    const parts = [];
    const join = (a, b, more = {}, head = true) => parts.push(svg('path', { class: 'fl-wire', d: bend(a, b), ...more }), head ? svg('path', { class: 'fl-tip', d: tip(b) }) : null);
    const frames = [...graph.querySelectorAll('.fl-agent')];
    for (const frame of frames) {
      const f = box(frame), on = { 'data-on': frame.getAttribute('aria-pressed') === 'true' ? '' : null };
      join([queue.right, qy], [f.left - 2, f.y], on);
      join([f.right, f.y], into, on, false);
    }
    if (!frames.length) join([queue.right, qy], into);
    else parts.push(svg('path', { class: 'fl-tip', d: tip(into) }));
    if (list) parts.push(svg('path', { class: 'fl-wire', d: `M${d.x} ${box(list).bottom + 2}V${d.top - 2}` }));
    if (landed.left > d.right) join([d.right, d.y], [landed.left - 2, landed.y]);
    const under = Math.max(...[...graph.children].filter((node) => node !== wires).map((node) => box(node).bottom)) + 26;
    parts.push(svg('path', { class: 'fl-wire', 'data-back': '', d: `M${d.x} ${gate.bottom + 6}V${under - 14}Q${d.x} ${under} ${d.x - 14} ${under}H${queue.x + 14}Q${queue.x} ${under} ${queue.x} ${under - 14}V${queue.bottom + 10}` }),
      svg('path', { class: 'fl-tip', d: `M${queue.x - 4} ${queue.bottom + 12}L${queue.x} ${queue.bottom + 4}L${queue.x + 4} ${queue.bottom + 12}Z` }));
    wires.setAttribute('width', graph.clientWidth);
    wires.setAttribute('height', under + 4);
    wires.replaceChildren(...parts.filter(Boolean));
  }

  let answered = false;
  let framed = false;
  const parts = Object.fromEntries(['queue', 'work', 'gate', 'landed'].map((name) => [name, el('div', { class: `fl-col fl-col-${name}` })]));
  function frame() {
    framed = true;
    graph.append(wires, ...Object.values(parts));
    root.replaceChildren(graph, back);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(wire).observe(graph);
  }

  function draw() {
    const { ready, ...held } = read();
    if (!ready) {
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
    morphChildren(parts.work, [agentsNode(model.agents)]);
    morphChildren(parts.gate, [gateNode(model.tracks)]);
    morphChildren(parts.landed, [landedNode(model.landed)]);
    wire();
    if (before) glide(root, before);
    if (focused && !root.contains(document.activeElement)) root.querySelector(`li[data-key="${focused}"] .fl-agent`)?.focus({ preventScroll: true });
  }

  return { draw };
}
