import test from 'node:test';
import assert from 'node:assert/strict';
import { emptyTabs, syncTabs, endedRuns, pickTab, followNewest, closeTab, pinTab, stepTab, tabDirection, promptOf, tabKey, tabWords, liveCount } from '../web/lib/terminal_tabs.js';

const OPTIONS = { closeAfterSeconds: 600, maxTabs: 4, watching: true };
const job = (id, fields = {}) => ({ id: `jb_${id.repeat(12).slice(0, 12)}`, status: 'running', attempt: 1, round: 0, started_at: 100, title: `Job ${id}`, repo: 'acme/web', machine: 'buildbox', ...fields });
const keys = (state) => state.tabs.map((tab) => tab.key);

test('opens_a_tab_for_each_run_that_is_claimed_or_running_and_for_nothing_else', () => {
  const jobs = [job('a'), job('b', { status: 'claimed' }), job('c', { status: 'queued' }), job('d', { status: 'in_review' })];
  const state = syncTabs(emptyTabs(), jobs, 1000, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(jobs[0]), tabKey(jobs[1])]);
  assert.equal(liveCount(state), 2);
});

test('follows_the_newest_run_until_a_tab_is_picked', () => {
  const a = job('a', { started_at: 100 });
  let state = syncTabs(emptyTabs(), [a], 1000, OPTIONS);
  assert.equal(state.selected, tabKey(a));
  const b = job('b', { started_at: 500 });
  state = syncTabs(state, [a, b], 1010, OPTIONS);
  assert.equal(state.selected, tabKey(b));
  state = pickTab(state, tabKey(a));
  state = syncTabs(state, [a, b, job('c', { started_at: 900 })], 1020, OPTIONS);
  assert.equal(state.selected, tabKey(a));
  state = syncTabs(followNewest(state), [a, b, job('c', { started_at: 900 })], 1030, OPTIONS);
  assert.equal(state.selected, tabKey(job('c')));
});

test('a_run_still_starting_is_followed_only_when_nothing_is_running', () => {
  const starting = job('a', { status: 'claimed', started_at: null });
  let state = syncTabs(emptyTabs(), [starting], 1000, OPTIONS);
  assert.equal(state.selected, tabKey(starting));
  const running = job('b', { started_at: 500 });
  state = syncTabs(emptyTabs(), [running, starting], 1000, OPTIONS);
  assert.equal(state.selected, tabKey(running));
});

test('a_run_that_ended_keeps_its_tab_then_the_tab_closes_itself', () => {
  const a = job('a');
  const b = job('b', { started_at: 500 });
  let state = syncTabs(emptyTabs(), [a, b], 1000, OPTIONS);
  const done = { ...a, status: 'in_review' };
  state = syncTabs(state, [done, b], 1100, OPTIONS);
  assert.equal(state.tabs.find((tab) => tab.key === tabKey(a)).endedAt, 1100);
  state = syncTabs(state, [done, b], 1699, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(a), tabKey(b)]);
  state = syncTabs(state, [done, b], 1700, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(b)]);
});

test('a_pinned_tab_and_the_tab_being_watched_do_not_close_themselves', () => {
  const a = job('a');
  const b = job('b', { started_at: 500 });
  let state = syncTabs(emptyTabs(), [a, b], 1000, OPTIONS);
  state = pinTab(state, tabKey(a));
  state = pickTab(state, tabKey(b));
  const ended = [{ ...a, status: 'failed' }, { ...b, status: 'in_review' }];
  state = syncTabs(state, ended, 1100, OPTIONS);
  state = syncTabs(state, ended, 5000, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(a), tabKey(b)]);
  // Not on the Terminals page any more: the open tab is no longer being watched.
  state = syncTabs(state, ended, 5001, { ...OPTIONS, watching: false });
  assert.deepEqual(keys(state), [tabKey(a)]);
  state = syncTabs(pinTab(state, tabKey(a)), ended, 5002, { ...OPTIONS, watching: false });
  assert.deepEqual(keys(state), []);
  assert.equal(state.selected, null);
});

test('a_tab_closed_by_hand_stays_closed_for_that_round_and_opens_for_the_next', () => {
  const a = job('a');
  let state = syncTabs(emptyTabs(), [a], 1000, OPTIONS);
  state = closeTab(state, tabKey(a));
  state = syncTabs(state, [a], 1010, OPTIONS);
  assert.deepEqual(keys(state), []);
  const again = { ...a, round: 1 };
  state = syncTabs(state, [again], 1020, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(again)]);
});

test('a_new_round_of_the_same_job_is_a_new_tab_and_the_old_one_ends', () => {
  const a = job('a');
  let state = syncTabs(emptyTabs(), [a], 1000, OPTIONS);
  const again = { ...a, round: 1, started_at: 2000 };
  state = syncTabs(state, [again], 2000, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(a), tabKey(again)]);
  assert.equal(state.tabs[0].endedAt, 2000);
  assert.equal(state.selected, tabKey(again));
});

test('runs_of_one_plan_sit_together_in_block_order', () => {
  const plan = 'jb_999999999999';
  const jobs = [job('a', { started_at: 300 }), job('b', { parent_job: plan, block: 2, started_at: 200 }), job('c', { parent_job: plan, block: 1, started_at: 400 })];
  const state = syncTabs(emptyTabs(), jobs, 1000, OPTIONS);
  assert.deepEqual(keys(state), [tabKey(jobs[2]), tabKey(jobs[1]), tabKey(jobs[0])]);
});

test('past_the_most_tabs_the_oldest_ended_unpinned_ones_go_first', () => {
  const ended = ['a', 'b', 'c'].map((id, index) => job(id, { started_at: 100 + index }));
  let state = syncTabs(emptyTabs(), ended, 1000, OPTIONS);
  state = pinTab(state, tabKey(ended[0]));
  const now = [...ended.map((one) => ({ ...one, status: 'in_review' })), job('d', { started_at: 900 }), job('e', { started_at: 950 }), job('f', { started_at: 990 })];
  state = syncTabs(state, now, 1100, OPTIONS);
  assert.equal(state.tabs.length, 4);
  assert.ok(keys(state).includes(tabKey(ended[0])), 'the pinned tab stays');
  for (const id of ['d', 'e', 'f']) assert.ok(keys(state).includes(tabKey(job(id))), 'a running tab stays');
});

test('says_what_a_tab_is_in_a_few_words', () => {
  const plan = 'jb_999999999999';
  assert.deepEqual(tabWords(job('a'), false), { title: 'Job a', sub: 'web · buildbox', state: 'live', word: 'Running' });
  assert.deepEqual(tabWords(job('a', { status: 'claimed' }), false), { title: 'Job a', sub: 'web · buildbox', state: 'wait', word: 'Starting' });
  assert.deepEqual(tabWords(job('a', { parent_job: plan, block: 2, round: 1 }), false), { title: 'Job a', sub: 'Block 2 · web · buildbox · round 2', state: 'live', word: 'Running' });
  assert.deepEqual(tabWords(job('a', { stalled: true }), false), { title: 'Job a', sub: 'web · buildbox', state: 'bad', word: 'Stalled' });
  assert.deepEqual(tabWords(job('a', { status: 'in_review' }), true), { title: 'Job a', sub: 'web · buildbox', state: 'done', word: 'Result ready' });
  assert.deepEqual(tabWords(job('a', { status: 'failed' }), true), { title: 'Job a', sub: 'web · buildbox', state: 'bad', word: 'Failed' });
  assert.deepEqual(tabWords(job('a', { kind: 'research', status: 'reported' }), true).word, 'Plan reported');
  assert.deepEqual(tabWords(null, true), { title: 'A run that is no longer listed', sub: '', state: 'done', word: 'Ended' });
});

test('a_tab_whose_round_failed_says_so_whatever_the_job_says_now', () => {
  // A failed feedback round leaves the job in review: the tab is still a failure.
  const inReview = job('a', { status: 'in_review', round: 1 });
  assert.deepEqual(tabWords(inReview, true, { round: 1 }, { word: 'Failed' }), { title: 'Job a', sub: 'web · buildbox · round 2', state: 'bad', word: 'Failed' });
  assert.equal(tabWords(inReview, true, { round: 1 }).word, 'New result ready');
  assert.deepEqual(tabWords(job('a', { status: 'failed' }), true, null, { word: 'Blocked' }), { title: 'Job a', sub: 'web · buildbox', state: 'bad', word: 'Blocked' });
  // While the run is still at work the job's state leads.
  assert.equal(tabWords(job('a'), false, null, { word: 'Failed' }).word, 'Running');
});

test('steps_to_the_tab_before_or_after_and_round_the_ends', () => {
  const jobs = [job('a', { started_at: 100 }), job('b', { started_at: 200 }), job('c', { started_at: 300 })];
  let state = syncTabs(emptyTabs(), jobs, 1000, OPTIONS);
  assert.equal(state.selected, tabKey(jobs[2]));
  state = stepTab(state, 1);
  assert.deepEqual([state.selected, state.picked], [tabKey(jobs[0]), true]);
  state = stepTab(state, -1);
  assert.equal(state.selected, tabKey(jobs[2]));
  state = stepTab(state, -1);
  assert.equal(state.selected, tabKey(jobs[1]));
  assert.deepEqual(stepTab(emptyTabs(), 1), emptyTabs());
});

test('a_prompt_names_the_machine_and_the_repo', () => {
  assert.equal(promptOf(job('a')), 'buildbox:web agent$ ');
  assert.equal(promptOf(job('a', { machine: null })), 'web agent$ ');
  assert.equal(promptOf(null), 'agent$ ');
});

test('tab shortcuts respect focus, text selection, and handled events', () => {
  const right = { metaKey: true, shiftKey: true, key: 'ArrowRight' };
  assert.equal(tabDirection(right, false), 1);
  assert.equal(tabDirection({ ...right, key: 'ArrowLeft' }, false), -1);
  assert.equal(tabDirection({ ctrlKey: true, shiftKey: true, key: 'ArrowLeft' }, false), -1);
  assert.equal(tabDirection({ key: 'ArrowRight' }, false), 0);
  assert.equal(tabDirection({ key: 'ArrowRight' }, true), 1);
  for (const override of [{ target: { nodeName: 'TEXTAREA' } }, { target: { isContentEditable: true } },
    { target: { nodeName: 'INPUT' } }, { defaultPrevented: true }, { isComposing: true }, { altKey: true }, { shiftKey: false }]) {
    assert.equal(tabDirection({ ...right, ...override }, false), 0);
  }
});

test('a_run_that_is_over_is_one_run_however_many_steps_had_a_tab', () => {
  const step = (seq, node, fields = {}) => job('a', { graph_version: 2, execution: { seq, node }, ...fields });
  let state = emptyTabs();
  for (const [seq, node] of [[1, 'understand'], [2, 'cross_check'], [3, 'implement']]) state = syncTabs(state, [step(seq, node)], 1000 + seq, OPTIONS);
  assert.equal(state.tabs.length, 3);
  assert.deepEqual(endedRuns(state, [step(3, 'implement')]), [], 'it is still at work');
  const done = job('a', { status: 'in_review' });
  state = syncTabs(state, [done, job('b')], 1010, OPTIONS);
  assert.deepEqual(endedRuns(state, [done, job('b')]).map((tab) => tab.execution.node), ['implement']);
});
