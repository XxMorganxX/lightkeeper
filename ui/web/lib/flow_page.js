// Flow (SPEC, The page): the line of waiting work, and the graph of each kind of run with every agent on the step
// it is at. It shows and links; it starts, stops and approves nothing. What stands where is in lib/run_flow.js.
//
// Every string shown is untrusted text (lib/dom.js). The ways between the steps are drawn from the width of
// their track alone, so they are drawn again only when that or the pressed agent changed.
import { el, svg } from './dom.js';
import { repoName, shortDuration, statusLabel } from './format.js';
import { morphChildren } from './reconcile.js';
import { flowModel, stepName } from './run_flow.js';
import { plural } from './today_words.js';

// How many rows a list shows before it only counts the rest.
const LINE_SHOWN = 8;
const ENDS_SHOWN = 3;
// In pixels, the same as in flow.css: between two steps, the height of a step's head, and the room over it for the ways back.
const GAP = 34;
const HEAD = 66;
const OVER = 34;
const ARROW = 5;

const KINDS = { code: 'Code', research: 'Research', check: 'Plan check', fix: 'Merge repair' };
const ORDINAL = ['', '2nd time here', '3rd time here'];

const arrowRight = (x, y) => `M${x - ARROW - 1} ${y - ARROW}L${x} ${y}L${x - ARROW - 1} ${y + ARROW}`;
const arrowDown = (x, y) => `M${x - ARROW} ${y - ARROW - 1}L${x} ${y}L${x + ARROW} ${y - ARROW - 1}`;

/**
 * The ways of a track, for one that is `width` wide: `{way, line, tip, back}`. One leads in from the line of
 * waiting work, one from each step to the next, and one over them for each way back.
 */
export function waysOf(track, width) {
  const keys = [...track.steps.map((step) => step.key), track.ends.key];
  const step = (width - GAP * (keys.length - 1)) / keys.length;
  const left = (key) => keys.indexOf(key) * (step + GAP);
  const y = OVER + HEAD / 2;
  const on = keys.map((key, i) => ({ way: i ? `${keys[i - 1]}>${key}` : `line>${key}`, line: `M${left(key) - GAP} ${y}H${left(key)}`, tip: arrowRight(left(key), y), back: false }));
  const back = track.back.map(([from, to]) => {
    // Off the middle, so that what leaves a step and what comes back to it are two lines.
    const x0 = left(from) + step * 0.62, x1 = left(to) + step * 0.38, top = OVER - 22, r = 10;
    return { way: `${from}>${to}`, line: `M${x0} ${OVER}V${top + r}Q${x0} ${top} ${x0 - r} ${top}H${x1 + r}Q${x1} ${top} ${x1} ${top + r}V${OVER}`, tip: arrowDown(x1, OVER), back: true };
  });
  return [...on, ...back];
}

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
  const widths = new Map();
  const seen = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver((entries) => {
    let changed = false;
    for (const { target } of entries) {
      const key = target.getAttribute('data-track');
      if (target.clientWidth && widths.get(key) !== target.clientWidth) { widths.set(key, target.clientWidth); changed = true; }
    }
    if (changed) draw();
  });
  const watched = new WeakSet();

  const choose = (id) => { chosen = chosen === id ? null : id; draw(); };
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

  function wires(track, agent) {
    const width = widths.get(track.key);
    if (!width) return null;
    const taken = agent?.track === track.key ? agent.ways : null;
    // The way in is part of every run's way.
    const isTaken = (way) => taken && (taken.has(way) || way.startsWith('line>'));
    const ways = waysOf(track, width);
    // Lit ones last, so that they lie over the others.
    ways.sort((a, b) => Boolean(isTaken(a.way)) - Boolean(isTaken(b.way)));
    return svg('svg', { class: 'fl-ways', width, height: OVER + HEAD, 'aria-hidden': 'true' }, ways.map(({ way, line, tip, back }) => svg('g', { class: 'fl-way', 'data-key': way, 'data-back': back ? '' : null, 'data-taken': isTaken(way) ? '' : null },
      svg('path', { class: 'fl-line', d: line }), svg('path', { class: 'fl-tip', d: tip }))));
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

  function trackNode(track, agent) {
    const mine = agent?.track === track.key ? agent : null;
    const ends = track.ends.jobs;
    const research = track.key === 'research';
    const waits = [...ends.slice(0, ENDS_SHOWN).map((job) => el('li', { dataset: { key: job.id } }, el('a', { class: 'fl-waits', href: `#job=${job.id}` }, el('strong', { text: job.title }), el('span', { text: statusLabel(job) })))),
      rest(ends.length - ENDS_SHOWN, research ? '#today' : '#merges', (count) => `${count} more`)];
    return el('section', { class: 'fl-track', dataset: { key: track.key, chosen: mine ? '' : null } },
      el('h2', {}, track.name, el('span', { class: 'quiet', text: track.count ? `${track.count} at work` : 'No agent now' })),
      el('div', { class: 'fl-lane', dataset: { track: track.key, steps: String(track.steps.length + 1) } },
        wires(track, agent), track.steps.map((step) => stepNode(step)), stepNode(track.ends, waits, ends.length ? 'waits' : null)),
      mine ? details(mine) : null);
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
    about.textContent = feed.problem() || `${plural(atWork, 'agent', 'agents')} at work, ${model.line.length} in line`;
    morphChildren(root, [el('div', { class: 'fl-board', dataset: { key: 'board' } }, lineNode(model),
      el('div', { class: 'fl-tracks', dataset: { key: 'tracks' } }, model.tracks.map((track) => trackNode(track, agent)), singlesNode(model.singles, agent)))]);
    if (!seen) return;
    for (const lane of root.querySelectorAll('.fl-lane')) if (!watched.has(lane)) { watched.add(lane); seen.observe(lane); }
  }

  return { draw };
}
