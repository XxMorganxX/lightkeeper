// The tabs over Activity, Flow and Terminals: one row, shared by the three.
import test from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { createPageTabs } from '../web/lib/page_tabs.js';

const PAGES = [{ name: 'today', nav: { label: 'Today' } }, { name: 'activity', nav: { label: 'Activity' } },
  { name: 'flow', title: 'Flow', under: 'activity' }, { name: 'terminals', title: 'Terminals', under: 'activity', tabCount: true }];
const links = (row) => row.childNodes.map((link) => [link.getAttribute('href'), link.textContent, link.getAttribute('aria-current')]);

test('the_row_holds_the_page_and_those_under_it_and_marks_the_open_one', () => {
  const tabs = createPageTabs(PAGES);
  const row = tabs.show('flow');
  assert.deepEqual(links(row), [['#activity', 'Activity', null], ['#flow', 'Flow', 'page'], ['#terminals', 'Terminals', null]]);
  assert.equal(tabs.show('activity'), row);
  assert.deepEqual(links(row).map((link) => link[2]), ['page', null, null]);
  assert.equal(row.childNodes[2].childNodes.at(-1).getAttribute('id'), 'nav-terminals-count');
});

test('a_page_without_tabs_has_no_row', () => {
  assert.equal(createPageTabs(PAGES).show('today'), null);
});

test('a_tab_pressed_by_keyboard_is_the_one_to_focus_on_the_page_it_opens', () => {
  const tabs = createPageTabs(PAGES);
  const row = tabs.show('activity');
  const press = (detail) => { for (const listener of row.childNodes[1].listeners.click) listener({ detail }); };
  press(1); // A mouse press counts its clicks.
  assert.equal(tabs.focusFor('flow'), null);
  press(0);
  assert.equal(tabs.focusFor('flow'), row.childNodes[1]);
  assert.equal(tabs.focusFor('flow'), null);
  press(0);
  assert.equal(tabs.focusFor('today'), null);
});
