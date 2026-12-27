// The map of sessions as it is drawn and read (lib/session_map.js): when it asks, and what it touches.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';

// What the map uses of a browser beside tiny_dom.
Object.defineProperties(Node.prototype, {
  style: { get() { return this.styles ||= { setProperty(name, value) { this[name] = value; } }; } },
  clientWidth: { value: 1100 }, clientHeight: { value: 640 },
  disabled: { writable: true, value: false }, title: { set(value) { this.setAttribute('title', value); } },
  remove: { value() { this.parentNode?.removeChild(this); } },
  toggleAttribute: { value(name, on) { if (on) this.setAttribute(name, ''); else this.removeAttribute(name); } },
  dataset: { get() {
    return new Proxy({}, { set: (_, key, value) => { this.setAttribute(`data-${key}`, value); return true; },
      get: (_, key) => this.getAttribute(`data-${key}`) ?? undefined, deleteProperty: (_, key) => { this.removeAttribute(`data-${key}`); return true; } });
  } },
});
globalThis.ResizeObserver = class { observe() {} };
const heard = [];
Object.assign(document, { hidden: false, addEventListener: (name, listener) => { if (name === 'visibilitychange') heard.push(listener); } });
const hide = (on) => { document.hidden = on; heard.forEach((listener) => listener()); };
const { createSessionMap } = await import('../web/lib/session_map.js');

const all = (node, wanted) => node.childNodes.flatMap((child) => [...(wanted(child) ? [child] : []), ...all(child, wanted)]);
const cards = (map) => all(map.node, (node) => node.getAttribute?.('class') === 'map-card');
const now = () => Date.now() / 1000;
const session = (id, fields = {}) => ({ kind: 'job', id, title: `Session ${id}`, project: 'acme/web', machine: 'buildbox', state: 'running', claimed_at: now() - 60, started_at: now() - 60, last_output_at: now(), step: null, lines: [], ...fields });
const settle = (ms = 0) => new Promise((resolve) => { setTimeout(resolve, ms); });

function made(t, answer, more = {}) {
  const made = { asked: 0, opened: [] };
  const map = createSessionMap({ read: async () => { made.asked += 1; return answer(made.asked); }, ended: () => [], open: (card) => made.opened.push(card.id), onDraw() {},
    onError: () => ({ over: false, words: 'It does not answer.' }), limits: { quietSeconds: 180, stallingSeconds: 600, stallingInStepSeconds: 1500 }, pollMs: 10, ...more });
  t.after(() => { map.setVisible(false); document.hidden = false; });
  return Object.assign(made, { map });
}

test('it_asks_only_while_it_is_on_screen_and_the_window_can_be_seen', async (t) => {
  const one = made(t, () => ({ now: now(), sessions: [session('a')] }));
  await settle(30);
  assert.equal(one.asked, 0);
  one.map.setVisible(true);
  await settle(50);
  assert.ok(one.asked >= 2);
  hide(true);
  await settle(5); // one that was under way may still end
  const before = one.asked;
  await settle(50);
  assert.equal(one.asked, before);
  hide(false);
  await settle(5);
  assert.equal(one.asked, before + 1);
  one.map.setVisible(false);
  await settle(50);
  assert.equal(one.asked, before + 1);
});

test('it_stops_asking_once_the_pages_session_ended', async (t) => {
  const one = made(t, () => { throw new Error('401'); }, { onError: () => ({ over: true, words: '' }) });
  one.map.setVisible(true);
  await settle(80);
  hide(false);
  await settle(20);
  assert.equal(one.asked, 1);
});

test('a_card_stays_the_same_node_while_what_it_shows_changes', async (t) => {
  const one = made(t, (n) => ({ now: now(), sessions: [session('a', { lines: [{ kind: 'command', text: `step ${n}` }] })] }));
  one.map.setVisible(true);
  await settle(5);
  const [first] = cards(one.map);
  assert.match(first.textContent, /\$ step 1Working/);
  await settle(40);
  const [later] = cards(one.map);
  assert.equal(later, first);
  assert.doesNotMatch(later.textContent, /step 1Working/);
  first.listeners.click[0]();
  assert.deepEqual(one.opened, ['a']);
});

test('a_read_that_failed_is_not_shown_as_nothing_at_work', async (t) => {
  const one = made(t, () => { throw new Error('down'); });
  assert.equal(one.map.empty(false), true);
  assert.equal(one.map.empty(true), false, 'the jobs say something is at work');
  one.map.setVisible(true);
  await settle(5);
  assert.equal(one.map.empty(false), false);
  assert.match(one.map.node.textContent, /It does not answer\./);
});

test('text_from_a_session_stays_text', async (t) => {
  const one = made(t, () => ({ now: now(), sessions: [session('a', { title: '<img src=x>\u202e', lines: [{ kind: 'say', text: '<b>bold</b>' }] })] }));
  one.map.setVisible(true);
  await settle(5);
  const [card] = cards(one.map);
  assert.ok(card.textContent.includes('<img src=x>') && card.textContent.includes('<b>bold</b>') && !card.textContent.includes('\u202e'));
  assert.doesNotMatch(card.getAttribute('title'), /\u202e/);
});
