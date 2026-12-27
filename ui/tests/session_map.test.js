import test from 'node:test';
import assert from 'node:assert/strict';
import { verdict, tally } from '../web/lib/session_state.js';
import { grouped, layOut, CARD } from '../web/lib/session_layout.js';
import { resolveApiRoute } from '../server/route_allowlist.js';

const LIMITS = { quietSeconds: 180, stallingSeconds: 600, stallingInStepSeconds: 1500 };
const session = (fields = {}) => ({ kind: 'job', id: 'jb_a', title: 'A', project: 'acme/web', machine: 'buildbox', state: 'running', claimed_at: 0, started_at: 0, last_output_at: 1000, step: null, lines: [], ...fields });
const at = (now, fields) => verdict(session(fields), now, LIMITS);

test('a_session_that_wrote_lately_is_working', () => {
  assert.deepEqual(at(1100), { state: 'live', word: 'Working', since: 0, why: '' });
});

test('silence_makes_it_quiet_and_then_maybe_stalled', () => {
  assert.deepEqual(at(1180), { state: 'quiet', word: 'Quiet', since: 1000, why: 'No output' });
  assert.deepEqual(at(1600), { state: 'stalling', word: 'May be stalled', since: 1000, why: 'No output' });
});

test('a_command_that_has_not_returned_may_be_silent_for_longer', () => {
  const step = { text: 'npm test', since: 990 };
  assert.deepEqual(at(1600, { step }), { state: 'quiet', word: 'Quiet', since: 1000, why: 'Waiting on npm test' });
  assert.equal(at(2500, { step }).state, 'stalling');
});

test('silence_with_no_output_at_all_is_counted_from_the_claim', () => {
  // A feedback round starts long after the job did, so started_at would make it look stalled at once.
  assert.equal(at(5100, { last_output_at: null, claimed_at: 5000, started_at: 10 }).state, 'live');
  assert.equal(at(5700, { last_output_at: null, claimed_at: 5000, started_at: 10 }).state, 'stalling');
});

test('a_machine_that_went_quiet_is_stalled_whatever_was_written', () => {
  assert.deepEqual(at(1001, { state: 'stalled', lease_until: 990 }), { state: 'stalled', word: 'Stalled', since: 990, why: 'buildbox stopped reporting' });
});

test('a_session_still_starting_is_never_called_stalled_for_its_silence', () => {
  assert.deepEqual(at(9000, { state: 'starting', claimed_at: 8000, last_output_at: null }), { state: 'starting', word: 'Starting', since: 8000, why: '' });
});

test('a_scout_is_silent_by_nature_and_counts_as_working', () => {
  assert.deepEqual(at(9000, { kind: 'scout', last_output_at: null, started_at: 100 }), { state: 'live', word: 'Working', since: 100, why: 'Its output comes when it ends' });
});

test('counts_every_card_once', () => {
  assert.deepEqual(tally(['live', 'live', 'starting', 'quiet', 'stalling', 'stalled', 'bad', 'done']),
    { all: 8, live: 3, quiet: 1, stalled: 2, bad: 1 });
});

const card = (id, project, fields = {}) => ({ id, project, planId: null, planTitle: null, block: 0, since: 0, ...fields });

test('groups_by_project_in_a_steady_order_with_plans_first_and_blocks_in_order', () => {
  const groups = grouped([card('z', 'b/two'), card('p2', 'a/one', { planId: 'P', planTitle: 'Plan', block: 2 }), card('l', 'a/one'), card('p1', 'a/one', { planId: 'P', planTitle: 'Plan', block: 1 }), card('n', null)]);
  assert.deepEqual(groups.map((g) => [g.project, g.clusters.map((c) => [c.plan?.title ?? null, c.cards.map((x) => x.id)])]),
    [['a/one', [['Plan', ['p1', 'p2']], [null, ['l']]]], ['b/two', [[null, ['z']]]], [null, [[null, ['n']]]]]);
});

const overlaps = (map) => {
  const all = [...map.cards.values()];
  return all.some((a, i) => all.some((b, j) => j > i && a.x < b.x + CARD.w && b.x < a.x + CARD.w && a.y < b.y + map.cardHeight && b.y < a.y + map.cardHeight));
};

test('no_card_covers_another_and_all_are_inside_the_map', () => {
  for (const count of [1, 2, 7, 24, 120]) {
    const cards = Array.from({ length: count }, (_, i) => card('c' + i, 'acme/p' + (i % 9), i % 4 === 0 ? { planId: 'P' + (i % 9), planTitle: 'Plan', block: i } : {}));
    const map = layOut(grouped(cards), 1100, 640);
    assert.equal(map.cards.size, count);
    assert.equal(overlaps(map), false, `${count} cards overlap`);
    for (const p of map.cards.values()) assert.ok(p.x >= 0 && p.y >= 0 && p.x + CARD.w <= map.width + 0.01 && p.y + map.cardHeight <= map.height + 0.01);
  }
});

test('many_cards_drop_their_lines_so_that_the_state_stays_readable', () => {
  const cards = (n) => Array.from({ length: n }, (_, i) => card('c' + i, 'acme/p' + (i % 6)));
  assert.equal(layOut(grouped(cards(6)), 1100, 640).compact, false);
  assert.equal(layOut(grouped(cards(90)), 1100, 640).compact, true);
});

test('lays_out_hundreds_of_sessions_without_a_noticeable_wait', () => {
  const cards = Array.from({ length: 600 }, (_, i) => card('c' + i, 'acme/p' + (i % 60)));
  const start = performance.now();
  layOut(grouped(cards), 1400, 800);
  assert.ok(performance.now() - start < 100);
});

test('the_page_may_read_the_sessions_and_nothing_else_of_them', () => {
  const route = resolveApiRoute('GET', '/v1/sessions', new URLSearchParams());
  assert.deepEqual([route.allowed, route.upstreamPath, route.keyRole], [true, '/v1/sessions', 'approver']);
  assert.equal(resolveApiRoute('POST', '/v1/sessions', new URLSearchParams()).allowed, false);
});
