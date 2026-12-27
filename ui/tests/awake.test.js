// Whether the page is being looked at: nothing on it moves while it is hidden or its window has no focus.
import test from 'node:test';
import fs from 'node:fs';
import assert from 'node:assert/strict';

import { createAwake } from '../web/lib/awake.js';

function browser({ hidden = false, focused = true } = {}) {
  const listeners = {};
  const root = { dataset: {} };
  const add = (name, fn) => (listeners[name] ||= []).push(fn);
  const document = { hidden, hasFocus: () => focused, addEventListener: add, documentElement: root };
  const window = { addEventListener: add };
  return {
    document,
    window,
    root,
    set(next, event) {
      if ('hidden' in next) document.hidden = next.hidden;
      if ('focused' in next) focused = next.focused;
      for (const fn of listeners[event] || []) fn();
    },
  };
}

test('rests_while_the_window_has_no_focus_or_the_document_is_hidden', () => {
  const page = browser();
  const awake = createAwake(page);
  const heard = [];
  awake.onChange((is) => heard.push(is));
  assert.equal(awake.is(), true);
  assert.equal('resting' in page.root.dataset, false);

  page.set({ focused: false }, 'blur');
  assert.equal(awake.is(), false);
  assert.equal('resting' in page.root.dataset, true);
  page.set({ focused: true }, 'focus');
  page.set({ hidden: true }, 'visibilitychange');
  page.set({ hidden: false }, 'visibilitychange');
  assert.deepEqual(heard, [false, true, false, true]);
});

test('a_page_opened_out_of_focus_is_resting_from_the_start', () => {
  const page = browser({ focused: false });
  assert.equal(createAwake(page).is(), false);
  assert.equal('resting' in page.root.dataset, true);
});

test('at_rest_only_what_moves_without_end_stands_still_so_nothing_stays_faded_out', () => {
  const web = new URL('../web/', import.meta.url);
  const css = fs.readdirSync(web).filter((file) => file.endsWith('.css')).map((file) => fs.readFileSync(new URL(file, web), 'utf8')).join('\n').replace(/\/\*[^]*?\*\//g, '');
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selector, body]) => [selector.trim(), body]);
  const endless = rules.filter(([, body]) => /animation[^;]*\binfinite\b/.test(body)).map(([selector]) => selector);
  const paused = rules.filter(([, body]) => /animation-play-state:\s*paused/.test(body)).map(([selector]) => selector);
  assert.ok(endless.length);
  assert.deepEqual(paused.sort(), endless.map((selector) => `html[data-resting] ${selector}`).sort());
});
