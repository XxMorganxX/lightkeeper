import test from 'node:test';
import assert from 'node:assert/strict';

function fakeDocument() {
  const byId = new Map();
  const make = (tag) => ({ tag, children: [], attributes: {}, listeners: {}, _text: '', hidden: false,
    set textContent(value) { this._text = value; this.children = []; }, get textContent() { return this._text; },
    setAttribute(name, value) { this.attributes[name] = value; if (name === 'id') byId.set(value, this); },
    addEventListener(name, handler) { this.listeners[name] = handler; },
    append(...nodes) { this.children.push(...nodes); } });
  return { createElement: make, createTextNode: (text) => ({ text }), body: make('body'), getElementById: (id) => byId.get(id) ?? null };
}

test('a line about a job links to it, and a line about nothing has no link', async (t) => {
  globalThis.document = fakeDocument();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const { toast } = await import('../web/core/toast.js');
  toast('Added and queued.', 'jb_0123456789ab');
  const line = document.getElementById('toast');
  assert.deepEqual(line.children.map((node) => [node.tag, node.attributes.href, node.textContent]),
    [['a', '#job=jb_0123456789ab', 'View job']]);
  toast('Saved.');
  assert.deepEqual(line.children, []);
});
