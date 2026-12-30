import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { pageTask } from './service_tasks.js';
import { createTodayBatch } from '../web/lib/today_batch.js';
import { decision } from '../web/lib/today_selection.js';

const head = 'a'.repeat(40);
const release = decision({ id: 'jb_a', title: 'Release me', status: 'held' });
const merge = decision({ id: 'jb_b', title: 'Merge me', status: 'pr_open', head_sha: head });
const read = decision({ id: 'jb_c', title: 'Read me', status: 'in_review', head_sha: head });
const accept = decision({ id: 'jb_d', title: 'Accept me', status: 'in_review', head_sha: head, can_deliver: ['merge'], change: { files: 1, added: 2, removed: 0, sensitive: 0 } });
const task = (ref, purpose) => decision(pageTask({ ref, title: ref, purpose }));
const tick = () => new Promise((resolve) => setImmediate(resolve));

function harness(t, items, act = async () => ({})) {
  const original = globalThis.document;
  const elements = new Map();
  const get = (id) => {
    if (!elements.has(id)) elements.set(id, Object.assign(new Node('div'), { before() {}, focus() {} }));
    return elements.get(id);
  };
  globalThis.document = { ...original, getElementById: get, addEventListener() {} };
  t.after(() => { globalThis.document = original; });
  const draw = () => batch.update();
  const batch = createTodayBatch({ current: (key) => items.find((row) => row.key === key), redraw: draw, repaint: draw,
    refresh: async () => true, api: { act }, reportFailure() {} });
  batch.setup();
  const click = (id) => get('selection-' + id).listeners.click[0]();
  const show = (page, rows = items) => {
    batch.setPage(page);
    get(page === 'source' ? 'source-list' : 'queue').querySelectorAll = () => rows.map(({ key }) => ({ dataset: { key }, disabled: false, closest: () => null }));
    draw();
  };
  const all = () => {
    const box = get('select-visible');
    box.checked = true;
    box.listeners.change[0]();
  };
  return { batch, get, click, show, all, confirm: () => get('selection-confirm').onclick(), count: () => get('selection-count').textContent };
}

test('each page offers only its own actions: Today starts, Review & merge only what ends in a merge', (t) => {
  const { batch, get, show, all, count } = harness(t, [release, merge, read]);
  show('today');
  all();
  assert.equal(count(), '1 selected');
  assert.equal(get('selection-approve').textContent, 'Release selected');
  show('merges');
  assert.equal(count(), 'Select all eligible');
  all();
  assert.equal(count(), '1 selected');
  assert.equal(get('selection-approve').textContent, 'Merge selected');
  batch.pick(read.key, {}, true);
  assert.equal(count(), '1 selected');
});

test('several results are accepted and merged with one confirmation, which says they were not shown', async (t) => {
  const writes = [];
  const { get, click, show, all, count, confirm } = harness(t, [release, merge, read, accept], async (id, action) => { writes.push([id, action]); return {}; });
  show('merges');
  all();
  assert.equal(count(), '2 selected');
  assert.equal(get('selection-approve').textContent, 'Accept and merge');
  click('approve');
  assert.equal(get('selection-confirm').textContent, 'Accept and merge 2 changes');
  assert.match(get('selection-warning').textContent, /accepts 1 result without showing the change here.*You accepted the other 1 before\..*cannot be undone/);
  confirm();
  await tick();
  assert.deepEqual(writes, [['jb_b', 'merge'], ['jb_d', 'accept']]);
});

test('a preview left open does nothing after the page changed', (t) => {
  const writes = [];
  const { batch, get, click, show } = harness(t, [release, merge], async (id) => { writes.push(id); return {}; });
  show('today', [release]);
  batch.pick(release.key, {}, true);
  click('approve');
  const stale = get('selection-confirm').onclick;
  show('merges', [merge]);
  assert.equal(get('selection-dialog').open, false);
  stale();
  assert.deepEqual(writes, []);
  assert.deepEqual(batch.held(), []);
});

test('a failed press is selected again only on the page that confirmed it', async (t) => {
  const { batch, show, click, confirm, count } = harness(t, [release], async () => { throw new Error('Unavailable'); });
  show('today');
  batch.pick(release.key, {}, true);
  click('approve');
  confirm();
  await tick();
  assert.equal(count(), '1 selected');
  show('job', []);
  show('today');
  assert.equal(count(), 'Select all eligible');
});

test('Select all and a Shift range never sweep in an idea', (t) => {
  const items = [task('ITEM-1'), task('ITEM-2', 'idea'), task('ITEM-3', 'surface'), task('ITEM-4')];
  const { batch, click, show, all, count } = harness(t, items);
  show('today');
  all();
  assert.equal(count(), '2 selected');
  click('clear');
  batch.pick(items[0].key, {}, true);
  batch.pick(items[3].key, { shiftKey: true });
  assert.equal(count(), '2 selected');
  batch.pick(items[1].key, {}, true); // One at a time is your own choice.
  assert.equal(count(), '3 selected');
});
