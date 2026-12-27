// The map in Terminals (SPEC, The page): a card for every session at work, by project, to see
// at a glance how each is going. It takes no input but a press that opens the run's tab.
//
// Left open all day, so it does little: one read for all sessions every few seconds, only while it can
// be seen; a card's nodes stay and change only where what they show changed; cards are placed again only
// when sessions come or go or the window changes. Every string shown is untrusted text (lib/dom.js).
// Positions are set through .style, which the page's CSP allows; a style attribute it does not.
import { el, svg } from './dom.js';
import { icon } from './icons.js';
import { visibleText } from './visible_text.js';
import { repoName, nowSeconds, shortDuration } from './format.js';
import { BUCKETS, tally, verdict } from './session_state.js';
import { CARD, PLAN, READABLE, grouped, layOut } from './session_layout.js';

const MARGIN = 28;
const SCALE = { min: 0.12, max: 2, fit: 1.1 };
const DRAG_PX = 5;
const CLOCK_SLACK_SECONDS = 2;
const FILTERS = [['all', 'sessions'], ['live', 'working'], ['quiet', 'quiet'], ['stalled', 'stalled'], ['bad', 'failed']];
const MARKS = { command: '$ ', change: '\u270e ', error: '! ', say: '' };

const setText = (node, text) => { if (node.textContent !== text) node.textContent = text; };
const place = (node, x, y, w, h) => { Object.assign(node.style, { left: `${x}px`, top: `${y}px`, width: `${w}px`, ...(h ? { height: `${h}px` } : {}) }); };

/**
 * @param read `() => Promise<{now, sessions}>`
 * @param onError given what a read failed with, answers `{over, words}`: whether to stop asking, and what to say
 * @param ended `() => object[]`: cards for runs that just ended, as `{id, title, project, planId, planTitle, block, machine, state, word, why, since}`
 * @param open called with a card's session when it is pressed
 */
export function createSessionMap({ read, ended, open, onError, onDraw, limits, pollMs }) {
  let sessions = null; // null until the service has answered once
  let visible = false;
  let reading = false;
  let timer = null;
  let offset = 0; // this clock minus the service's
  let filter = 'all';
  let camera = null; // null while the map fits the window by itself
  let map = null;
  let shape = '';
  let problem = '';
  let over = false; // the page's own session ended: nothing more can be read
  let shown = [];
  const nodes = new Map();

  const wires = svg('path', { class: 'map-wires' });
  const live = el('div', { class: 'map-cards' });
  const names = el('div', { class: 'map-names' });
  const world = el('div', { class: 'map-world' }, svg('svg', { class: 'map-lines', width: 1, height: 1, 'aria-hidden': 'true' }, wires), names, live);
  const view = el('div', { class: 'map-view', role: 'group', 'aria-label': 'Sessions at work' }, world);
  const filters = el('div', { class: 'map-filters', role: 'group', 'aria-label': 'Show' });
  const counts = new Map(FILTERS.map(([key, word]) => {
    const number = el('strong', { text: '0' });
    const name = el('span', { text: word });
    const button = el('button', { type: 'button', dataset: { bucket: key }, 'aria-pressed': key === 'all' ? 'true' : 'false', on: { click: () => { filter = key; draw(); } } }, number, ' ', name);
    filters.append(button);
    return [key, { number, button }];
  }));
  const zoom = el('input', { type: 'range', min: 0, max: 100, 'aria-label': 'Zoom', on: { input: () => zoomTo(SCALE.min * (SCALE.max / SCALE.min) ** (zoom.value / 100), view.clientWidth / 2, view.clientHeight / 2) } });
  const fit = el('button', { type: 'button', class: 'map-fit', title: 'Fit every session in the window', on: { click: () => { camera = null; frame(); } } }, 'Fit');
  const title = el('span', { text: 'Sessions at work' });
  const note = el('span', { class: 'map-note', role: 'status' });
  const node = el('div', { class: 'term-window map-window' },
    el('div', { class: 'term-titlebar' },
      el('span', { class: 'term-lights', 'aria-hidden': 'true' }, ['close', 'minimise', 'zoom'].map((light) => el('span', { dataset: { light } }))),
      el('span', { class: 'term-title' }, icon('terminals', 16), title), el('span', { class: 'term-readonly' }, icon('lock', 13), 'Read only')),
    view, el('div', { class: 'term-metrics map-foot' }, filters, note, el('div', { class: 'map-zoom' }, zoom, fit)));

  // ---------- reading ----------

  function schedule(delay) {
    if (timer !== null) clearTimeout(timer);
    timer = visible && !over && !document.hidden ? setTimeout(refresh, delay) : null;
  }

  async function refresh() {
    timer = null;
    if (reading) return;
    reading = true;
    try {
      const got = await read();
      const drift = nowSeconds() - got.now;
      // Held steady, or every answer's delay would move every clock on the map.
      if (sessions === null || Math.abs(drift - offset) > CLOCK_SLACK_SECONDS) offset = drift;
      sessions = Array.isArray(got.sessions) ? got.sessions : [];
      problem = '';
    } catch (err) {
      const said = onError(err);
      over = said.over;
      problem = said.words || 'The sessions could not be read. Trying again.';
    } finally {
      reading = false;
    }
    if (!visible) return;
    draw();
    schedule(problem ? pollMs * 3 : pollMs);
  }

  document.addEventListener('visibilitychange', () => schedule(0));

  // ---------- cards ----------

  function cardsNow() {
    const now = nowSeconds() - offset;
    const atWork = (sessions || []).map((s) => {
      const said = verdict(s, now, limits);
      return { id: s.id, title: s.title, project: s.project, planId: s.parent_job && s.block ? s.parent_job : null, planTitle: s.parent_title, block: s.block || 0,
        order: s.claimed_at ?? 0, machine: s.machine, node: s.node, round: s.round || 0, lines: s.lines || [], scout: s.kind === 'scout', session: s,
        ...said, since: said.since === null || said.since === undefined ? null : said.since + offset };
    });
    const ids = new Set(atWork.map((card) => card.id));
    return [...atWork, ...ended().filter((card) => !ids.has(card.id))];
  }

  function cardNode(card) {
    const refs = { title: el('span', { class: 'map-title' }), about: el('span', { class: 'map-about' }), lines: el('span', { class: 'map-traces' }), word: el('span', { class: 'map-word' }), clock: el('span', { class: 'map-clock' }), machine: el('span', { class: 'map-machine' }) };
    const button = el('button', { type: 'button', class: 'map-card', on: { click: () => { if (!moved) open(nodes.get(card.id).card); } } },
      refs.title, refs.about, refs.lines, el('span', { class: 'map-state' }, el('span', { class: 'map-dot', 'aria-hidden': 'true' }), refs.word, refs.clock, refs.machine));
    return { button, refs, card, mark: '' };
  }

  function update(one, card) {
    one.card = card;
    const since = card.since === null || card.since === undefined ? '' : String(Math.round(card.since));
    const dim = filter !== 'all' && BUCKETS[card.state] !== filter;
    const mark = JSON.stringify([card.title, card.state, card.word, card.why, since, card.machine, card.node, card.round, card.lines, dim]);
    if (mark === one.mark) return;
    one.mark = mark;
    const { button, refs } = one;
    button.dataset.state = card.state;
    button.toggleAttribute('data-dim', dim);
    button.setAttribute('title', visibleText(card.title));
    refs.title.replaceChildren(...el('span', { text: card.title }).childNodes);
    refs.about.replaceChildren(...el('span', { text: card.why || '' }).childNodes);
    refs.about.hidden = !card.why;
    refs.lines.replaceChildren(...(card.lines || []).map((line) => el('span', { dataset: { kind: line.kind } }, MARKS[line.kind] ?? '', line.text)));
    setText(refs.word, card.word);
    if (since) { refs.clock.dataset.since = since; setText(refs.clock, shortDuration(nowSeconds() - Number(since))); }
    else { delete refs.clock.dataset.since; setText(refs.clock, ''); }
    refs.machine.replaceChildren(...el('span', { text: [card.node, card.round ? `round ${card.round + 1}` : '', card.machine].filter(Boolean).join(' \u00b7 ') }).childNodes);
  }

  function arrange() {
    const groups = grouped(shown.map((card) => ({ id: card.id, project: card.project ?? null, planId: card.planId, planTitle: card.planTitle, block: card.block, since: card.order || 0 })));
    const next = JSON.stringify([groups, view.clientWidth, view.clientHeight]);
    if (next === shape) return;
    shape = next;
    map = layOut(groups, Math.max(1, view.clientWidth - MARGIN * 2), Math.max(1, view.clientHeight - MARGIN * 2));
    world.toggleAttribute('data-compact', map.compact);
    for (const [id, at] of map.cards) place(nodes.get(id).button, at.x, at.y, CARD.w, map.cardHeight);
    // The order of the nodes is the order of the Tab key.
    live.replaceChildren(...[...map.cards.keys()].map((id) => nodes.get(id).button));
    names.replaceChildren(...map.labels.map((label) => {
      const name = el('h2', { title: label.project || '' }, label.project ? repoName(label.project) : 'No project');
      place(name, label.x, label.y, label.width);
      return name;
    }), ...map.plans.map((plan) => {
      const box = el('div', { class: 'map-plan', title: plan.title }, el('span', {}, plan.title));
      place(box, plan.x, plan.y, PLAN.w, PLAN.h);
      return box;
    }));
    wires.setAttribute('d', map.plans.flatMap((plan) => plan.cards.map((id) => wire(plan, map.cards.get(id)))).join(''));
    frame();
  }

  function wire(plan, card) {
    const x0 = plan.x + PLAN.w / 2, x1 = card.x + CARD.w / 2, bus = card.y - 18, turn = Math.sign(x1 - x0), r = 9;
    if (Math.abs(x1 - x0) < r * 2) return `M${x0} ${plan.y + PLAN.h}V${card.y}`;
    return `M${x0} ${plan.y + PLAN.h}V${bus - r}Q${x0} ${bus} ${x0 + turn * r} ${bus}H${x1 - turn * r}Q${x1} ${bus} ${x1} ${bus + r}V${card.y}`;
  }

  function draw() {
    if (!visible) return;
    shown = cardsNow();
    const ids = new Set(shown.map((card) => card.id));
    for (const [id, one] of nodes) if (!ids.has(id)) { one.button.remove(); nodes.delete(id); }
    const totals = tally(shown.map((card) => card.state));
    // A filter whose last session is gone would leave every card dimmed and nothing to press.
    if (filter !== 'all' && !totals[filter]) filter = 'all';
    for (const card of shown) {
      if (!nodes.has(card.id)) nodes.set(card.id, cardNode(card));
      update(nodes.get(card.id), card);
    }
    for (const [key, { number, button }] of counts) {
      setText(number, String(totals[key]));
      button.hidden = totals[key] === 0 && key !== 'all' && key !== 'live';
      button.setAttribute('aria-pressed', filter === key ? 'true' : 'false');
    }
    setText(note, problem || (sessions === null ? 'Reading sessions\u2026' : ''));
    onDraw();
    if (!node.hidden) arrange();
  }

  // ---------- moving about ----------

  function fitted() {
    const scale = Math.min(SCALE.fit, Math.max(SCALE.min, map.scale));
    return { scale, x: (view.clientWidth - map.width * scale) / 2, y: (view.clientHeight - map.height * scale) / 2 };
  }
  function frame() {
    if (!map) return;
    const { scale, x, y } = camera || fitted();
    world.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
    world.style.setProperty('--k', String(1 / scale));
    world.toggleAttribute('data-near', scale >= READABLE);
    zoom.value = String(Math.round(100 * Math.log(scale / SCALE.min) / Math.log(SCALE.max / SCALE.min)));
    fit.disabled = !camera;
  }
  function zoomTo(wanted, px, py) {
    if (!map) return;
    const from = camera || fitted();
    const scale = Math.min(SCALE.max, Math.max(SCALE.min, wanted));
    const by = scale / from.scale;
    camera = { scale, x: px - (px - from.x) * by, y: py - (py - from.y) * by };
    frame();
  }

  let grip = null;
  let moved = false;
  view.addEventListener('pointerdown', (event) => { if (event.button === 0 && map) { moved = false; grip = { id: event.pointerId, x: event.clientX, y: event.clientY, from: camera || fitted() }; } });
  view.addEventListener('pointermove', (event) => {
    if (!grip || event.pointerId !== grip.id) return;
    const dx = event.clientX - grip.x, dy = event.clientY - grip.y;
    if (!moved && Math.hypot(dx, dy) < DRAG_PX) return;
    if (!moved) { moved = true; view.setPointerCapture(event.pointerId); }
    camera = { ...grip.from, x: grip.from.x + dx, y: grip.from.y + dy };
    frame();
  });
  const letGo = () => { grip = null; setTimeout(() => { moved = false; }, 0); };
  view.addEventListener('pointerup', letGo);
  view.addEventListener('pointercancel', letGo);
  view.addEventListener('wheel', (event) => {
    if (!map) return;
    event.preventDefault();
    const at = camera || fitted();
    const box = view.getBoundingClientRect();
    if (event.ctrlKey || event.metaKey) zoomTo(at.scale * Math.exp(-event.deltaY * 0.01), event.clientX - box.left, event.clientY - box.top);
    else { camera = { ...at, x: at.x - event.deltaX, y: at.y - event.deltaY }; frame(); }
  }, { passive: false });
  // The browser scrolls a clipped box to what gets the focus; the camera decides instead.
  view.addEventListener('scroll', () => { view.scrollTop = 0; view.scrollLeft = 0; });
  view.addEventListener('focusin', (event) => {
    const at = camera && event.target.closest?.('.map-card') && map.cards.get([...nodes].find(([, one]) => one.button === event.target)?.[0]);
    if (!at || moved || grip) return;
    camera = { ...camera, x: view.clientWidth / 2 - (at.x + CARD.w / 2) * camera.scale, y: view.clientHeight / 2 - (at.y + map.cardHeight / 2) * camera.scale };
    frame();
  });
  new ResizeObserver(() => { if (visible && !node.hidden && nodes.size) arrange(); }).observe(view);

  return {
    node,
    draw,
    /** Nothing at work and nothing that just ended. Until the first answer, `atWork` decides. A read that failed
     * says nothing of the kind: then the map stands, with why. */
    empty: (atWork) => shown.length === 0 && !problem && !(sessions === null && atWork),
    /** Whether the map is on screen: only then is anything read. */
    setVisible(on) {
      if (visible === Boolean(on)) return;
      visible = Boolean(on);
      if (visible) draw();
      schedule(0);
    },
  };
}
