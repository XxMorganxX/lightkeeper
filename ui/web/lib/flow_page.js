// Flow (SPEC, The page): the line of waiting work, and the graph of each kind of run with every agent on the step
// it is at. It shows and links; it starts, stops and approves nothing. What stands where is in lib/run_flow.js.
//
// Every string shown is untrusted text (lib/dom.js). Each track's chart (lib/flow_chart.js) keeps its own nodes, so
// the frame around it is made once and only what is in it is drawn again.
import { el } from './dom.js';
import { repoName, shortDuration, statusLabel } from './format.js';
import { morphChildren } from './reconcile.js';
import { createFlowChart } from './flow_chart.js';
import { glide, mayMove, positions } from './flow_motion.js';
import { TRACKS, flowModel, stepName } from './run_flow.js';
import { plural } from './today_words.js';

// How many rows a list shows before it only counts the rest.
const LINE_SHOWN = 8;
const ENDS_SHOWN = 3;
const KINDS = { code: 'Code', research: 'Research', check: 'Plan check', fix: 'Merge repair' };
const ORDINAL = ['', '2nd time here', '3rd time here'];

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
  let charts = [];
  const choose = (id) => {
    chosen = chosen === id ? null : id;
    draw();
    if (!chosen || !mayMove()) return;
    for (const { chart, agents } of charts) { const agent = agents.find((one) => one.id === chosen); if (agent) chart.replay(agent); }
  };

  // A boat and its card are one thing: over either, both are lit, and the boat says its name.
  function point(event) {
    const over = event.type === 'pointerleave' ? null : event.target.closest?.('.fc-boat, .fl-agent');
    const id = over ? over.dataset.id || over.parentNode.dataset.key : null;
    if (id === pointed) return;
    pointed = id;
    for (const node of root.querySelectorAll('.fc-boat, .fl-agent')) node.toggleAttribute('data-pointed', id !== null && (node.dataset.id || node.parentNode.dataset.key) === id);
    for (const { chart } of charts) chart.name(id);
  }
  let pointed = null;
  root.addEventListener('pointerover', point);
  root.addEventListener('pointerleave', point);

  const clock = (since) => (since === null || since === undefined ? null
    : el('span', { class: 'fl-clock', dataset: { since: String(Math.round(since + feed.offset())) }, text: shortDuration(feed.now() - since) }));

  function agentCard(agent, { withStep = false } = {}) {
    const said = [withStep ? stepName(agent.node) : '', agent.round ? `round ${agent.round + 1}` : '', ORDINAL[agent.repeats] ?? `${agent.repeats + 1}th time here`].filter(Boolean).join(', ');
    return el('li', { dataset: { key: agent.id } },
      el('button', { type: 'button', class: 'fl-agent', 'aria-pressed': chosen === agent.id ? 'true' : 'false', title: agent.title, dataset: { state: agent.state }, on: { click: () => choose(agent.id) } },
        el('strong', { text: agent.title }),
        el('span', { class: 'fl-where', text: [agent.project ? repoName(agent.project) : '', agent.machine].filter(Boolean).join(' · ') }),
        said ? el('span', { class: 'fl-said', text: said }) : null,
        el('span', { class: 'fl-state' }, el('span', { class: 'fl-dot', 'aria-hidden': 'true' }), agent.word, clock(agent.since))));
  }

  const rest = (count, href, words) => (count > 0 ? el('li', { dataset: { key: 'rest' }, class: 'fl-rest' }, el('a', { href, text: words(count) })) : null);

  function stepNode(step, extra = [], tone = null) {
    const busy = step.agents.length;
    return el('div', { class: 'fl-step', dataset: { key: step.key, busy: busy ? 'yes' : null, tone } },
      el('div', { class: 'fl-head' }, el('h3', {}, step.name, busy ? el('span', { class: 'fl-count', title: plural(busy, 'agent', 'agents') + ' here', text: String(busy) }) : null), el('p', { text: step.does })),
      el('ul', { class: 'fl-agents' }, step.agents.map((agent) => agentCard(agent, { withStep: agent.step === 'end' || stepName(agent.node) !== step.name && Boolean(agent.node) })), extra));
  }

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

  // What of a track is there from the start: its chart, and places for what is drawn again.
  function trackFrame(track) {
    const chart = createFlowChart({ track, press: choose });
    const title = el('h2'), steps = el('div', { class: 'fl-steps' }), about = el('div');
    const node = el('section', { class: 'fl-track', dataset: { steps: String(track.steps.length + 1) } }, title, chart.node, steps, about);
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(() => chart.resize(chart.node.clientWidth)).observe(chart.node);
    return { node, chart, title, steps, about };
  }

  function drawTrack(track, frame, agent, moves) {
    const mine = agent?.track === track.key ? agent : null;
    const ends = track.ends.jobs;
    const waits = [...ends.slice(0, ENDS_SHOWN).map((job) => el('li', { dataset: { key: job.id } }, el('a', { class: 'fl-waits', href: `#job=${job.id}` }, el('strong', { text: job.title }), el('span', { text: statusLabel(job) })))),
      rest(ends.length - ENDS_SHOWN, track.key === 'research' ? '#today' : '#merges', (count) => `${count} more`)].filter(Boolean);
    morphChildren(frame.title, [document.createTextNode(track.name), el('span', { class: 'quiet', text: track.count ? `${track.count} at work` : 'No agent now' })]);
    morphChildren(frame.steps, [...track.steps.map((step) => stepNode(step)), stepNode(track.ends, waits, ends.length ? 'waits' : null)]);
    morphChildren(frame.about, mine ? [details(mine)] : []);
    const agents = [...track.steps, track.ends].flatMap((step) => step.agents);
    frame.chart.update({ agents, waits: ends.length, chosen: mine, moves });
    return { chart: frame.chart, agents };
  }

  function singlesNode(singles, agent) {
    if (!singles.length) return null;
    return el('section', { class: 'fl-track', dataset: { key: 'singles' } },
      el('h2', {}, 'In one step', el('span', { class: 'quiet', text: 'One session from start to end' })),
      el('div', { class: 'fl-singles' }, singles.map((one) => el('div', { class: 'fl-single', dataset: { key: one.key } }, el('h3', { text: one.name }), el('ul', { class: 'fl-agents' }, one.agents.map((each) => agentCard(each)))))),
      agent && !agent.track ? details(agent) : null);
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

  let board = null;
  let answered = false;
  function boardFrame() {
    const queue = el('div', { class: 'fl-side' }), singles = el('div');
    const tracks = TRACKS.map(trackFrame);
    root.replaceChildren(el('div', { class: 'fl-board' }, queue, el('div', { class: 'fl-tracks' }, tracks.map((one) => one.node), singles)));
    return { queue, singles, tracks };
  }

  function draw() {
    const { ready, ...held } = read();
    if (!ready) {
      about.textContent = feed.problem() || 'Reading…';
      return;
    }
    const model = flowModel({ answer: feed.answer(), now: feed.now(), limits, ...held });
    const agent = model.agents.find((one) => one.id === chosen) || null;
    if (!agent) chosen = null;
    const atWork = model.agents.length + model.checking.length;
    about.textContent = feed.problem() || (!atWork && !model.line.length ? 'All quiet. An agent sails in when a job starts.' : `${plural(atWork, 'agent', 'agents')} at work, ${model.line.length} in line`);
    // Only a change between two answers happened. What the first one corrects of the board's own word did not.
    const before = answered && mayMove() ? positions(root) : null;
    // A card that moves to another column is a new node: whoever was on it stays on it.
    const focused = document.activeElement?.closest?.('.fl-agent')?.parentNode.getAttribute('data-key');
    answered = feed.answer() !== null;
    board ||= boardFrame();
    morphChildren(board.queue, [lineNode(model)]);
    charts = model.tracks.map((track, i) => drawTrack(track, board.tracks[i], agent, Boolean(before)));
    morphChildren(board.singles, [singlesNode(model.singles, agent)].filter(Boolean));
    if (before) glide(root, before);
    if (focused && !root.contains(document.activeElement)) root.querySelector(`li[data-key="${focused}"] .fl-agent`)?.focus({ preventScroll: true });
  }

  return { draw };
}
