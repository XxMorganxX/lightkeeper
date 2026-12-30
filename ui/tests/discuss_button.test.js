// The button that opens a discussion (SPEC, Discussions): one look everywhere, and it says when there is one to go back to.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';

const { discussControl } = await import('../web/lib/discuss_button.js');
const make = (fields) => discussControl({ title: 'Add an export', key: 'discuss:task:demo', onClick() {}, ...fields });

test('it says what it does, in a look of its own', () => {
  const button = make({});
  assert.equal(button.textContent, 'Discuss with an agent');
  assert.equal(button.getAttribute('class'), 'button discuss');
  assert.equal(button.getAttribute('aria-label'), 'Discuss with an agent: Add an export');
  assert.equal(button.getAttribute('data-key'), 'discuss:task:demo');
});

test('a row of a list says it in one word', () => {
  const button = make({ compact: true, small: true });
  assert.equal(button.textContent, 'Discuss');
  assert.equal(button.getAttribute('class'), 'button discuss small');
});

test('an open discussion is named as one to go back to, in a row too', () => {
  for (const compact of [false, true]) {
    const button = make({ ongoing: true, compact });
    assert.equal(button.textContent, 'Continue discussion');
    assert.equal(button.getAttribute('aria-label'), 'Continue discussion: Add an export');
  }
});

test('a press opens it', () => {
  let opened = 0;
  make({ onClick: () => { opened += 1; } }).listeners.click[0]();
  assert.equal(opened, 1);
});
