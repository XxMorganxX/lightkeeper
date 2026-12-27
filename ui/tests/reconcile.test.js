// The page re-renders the board and the lantern room on every refresh and event. These tests pin
// down that a re-render keeps the nodes a person is using (the button under the pointer, the
// focused button, the textarea being typed in, an open disclosure) instead of replacing them.
// node --test has no DOM, so a minimal stand-in implements the few node methods reconcile.js uses.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { placeChildren, morphChildren } from '../web/lib/reconcile.js';

let detachCount = new Map();

class FakeNode {
  constructor(nodeType, nodeName) {
    this.nodeType = nodeType;
    this.nodeName = nodeName;
    this.childNodes = [];
    this.parentNode = null;
    this.attrs = new Map();
    this.data = '';
    this.listeners = [];
  }
  getAttributeNames() { return [...this.attrs.keys()]; }
  getAttribute(name) { return this.attrs.has(name) ? this.attrs.get(name) : null; }
  setAttribute(name, value) { this.attrs.set(name, String(value)); }
  removeAttribute(name) { this.attrs.delete(name); }
  detach() {
    if (!this.parentNode) return;
    const siblings = this.parentNode.childNodes;
    siblings.splice(siblings.indexOf(this), 1);
    this.parentNode = null;
    detachCount.set(this, (detachCount.get(this) || 0) + 1);
  }
  insertBefore(node, reference) {
    node.detach();
    const index = reference ? this.childNodes.indexOf(reference) : this.childNodes.length;
    this.childNodes.splice(index, 0, node);
    node.parentNode = this;
    return node;
  }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) { node.detach(); return node; }
  replaceChild(node, old) {
    this.insertBefore(node, old);
    old.detach();
    return old;
  }
}

function h(tag, attrs = {}, ...children) {
  const node = new FakeNode(1, tag.toUpperCase());
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  for (const child of children) node.appendChild(typeof child === 'string' ? text(child) : child);
  return node;
}
function text(value) {
  const node = new FakeNode(3, '#text');
  node.data = value;
  return node;
}
function textOf(node) {
  return node.nodeType === 3 ? node.data : node.childNodes.map(textOf).join('');
}

test('placeChildren keeps nodes that are already in order where they are', () => {
  detachCount = new Map();
  const list = h('ol');
  const a = h('li', {}, 'a');
  const b = h('li', {}, 'b');
  const c = h('li', {}, 'c');
  placeChildren(list, [a, b, c]);
  detachCount = new Map();
  const d = h('li', {}, 'd');
  placeChildren(list, [a, b, d, c]);
  assert.deepEqual(list.childNodes, [a, b, d, c]);
  assert.equal(detachCount.get(a) || 0, 0);
  assert.equal(detachCount.get(b) || 0, 0);
});

test('placeChildren removes nodes that are no longer wanted', () => {
  const list = h('ol');
  const a = h('li');
  const b = h('li');
  placeChildren(list, [a, b]);
  placeChildren(list, [b]);
  assert.deepEqual(list.childNodes, [b]);
  assert.equal(a.parentNode, null);
});

test('a re-render with the same content keeps every node, so the button under the pointer survives', () => {
  detachCount = new Map();
  const build = (ago) => [
    h('li', { class: 'slip', 'data-job-id': 'jb_a' },
      h('button', { class: 'slip-title' }, 'Fix the bug'),
      h('div', { class: 'slip-side' }, h('button', { class: 'button lamp small', 'aria-label': 'Release Fix the bug' }, 'Release')),
      h('div', { class: 'slip-facts' }, h('span', {}, `added ${ago} ago`))),
  ];
  const list = h('ol');
  morphChildren(list, build('4 min'));
  const slip = list.childNodes[0];
  const release = slip.childNodes[1].childNodes[0];
  detachCount = new Map();
  morphChildren(list, build('4 min'));
  morphChildren(list, build('5 min'));
  assert.equal(list.childNodes[0], slip);
  assert.equal(slip.childNodes[1].childNodes[0], release);
  assert.equal(detachCount.get(release) || 0, 0);
  assert.equal(textOf(slip.childNodes[2]), 'added 5 min ago');
});

test('a changed attribute is updated in place on the kept node', () => {
  const list = h('ol');
  morphChildren(list, [h('li', { class: 'slip', 'data-job-id': 'jb_a', 'data-tone': 'lamp' }, 'x')]);
  const kept = list.childNodes[0];
  morphChildren(list, [h('li', { class: 'slip', 'data-job-id': 'jb_a', 'aria-current': 'true' }, 'x')]);
  assert.equal(list.childNodes[0], kept);
  assert.equal(kept.getAttribute('data-tone'), null);
  assert.equal(kept.getAttribute('aria-current'), 'true');
});

test('a node for a different job, or of a different kind, is replaced rather than patched', () => {
  const list = h('ol');
  morphChildren(list, [h('li', { class: 'slip', 'data-job-id': 'jb_a' }, 'a')]);
  const first = list.childNodes[0];
  morphChildren(list, [h('li', { class: 'slip', 'data-job-id': 'jb_b' }, 'b')]);
  assert.notEqual(list.childNodes[0], first);
  assert.equal(textOf(list.childNodes[0]), 'b');
  morphChildren(list, [h('p', { class: 'empty' }, 'Nothing waiting.')]);
  assert.equal(list.childNodes[0].nodeName, 'P');
  morphChildren(list, [h('p', { class: 'notice' }, 'Nothing waiting.')]);
  assert.equal(list.childNodes[0].getAttribute('class'), 'notice');
});

test('a slip that moves position is kept (matched by its job), not rebuilt', () => {
  const list = h('ol');
  const slipFor = (id) => h('li', { class: 'slip', 'data-job-id': id }, id);
  morphChildren(list, [slipFor('jb_a'), slipFor('jb_b')]);
  const [a, b] = list.childNodes;
  morphChildren(list, [slipFor('jb_c'), slipFor('jb_a'), slipFor('jb_b')]);
  assert.equal(list.childNodes.length, 3);
  assert.equal(list.childNodes[1], a);
  assert.equal(list.childNodes[2], b);
  assert.equal(textOf(list.childNodes[0]), 'jb_c');
});

test('an open disclosure stays open when it is patched', () => {
  const box = h('div');
  morphChildren(box, [h('details', { class: 'prompt' }, h('summary', {}, 'Prompt'))]);
  const details = box.childNodes[0];
  details.setAttribute('open', '');
  morphChildren(box, [h('details', { class: 'prompt' }, h('summary', {}, 'Prompt'))]);
  assert.equal(box.childNodes[0], details);
  assert.equal(details.getAttribute('open'), '');
});

test('fewer children than before: the extra ones are removed', () => {
  const box = h('dl');
  morphChildren(box, [h('dt', {}, 'a'), h('dd', {}, '1'), h('dt', {}, 'b'), h('dd', {}, '2')]);
  morphChildren(box, [h('dt', {}, 'a'), h('dd', {}, '1')]);
  assert.equal(box.childNodes.length, 2);
  assert.equal(textOf(box), 'a1');
});
