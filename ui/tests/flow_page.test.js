// Flow as it is drawn and pressed (lib/flow_page.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { createFlowPage, loopOf } from '../web/lib/flow_page.js';

const step = (node, ...next) => ({ node, next });
const GRAPH = [{ kind: 'code', steps: [step('understand', 'cross_check', 'parked'), step('cross_check', 'implement', 'understand'), step('implement', 'verify', 'implement'), step('verify', 'deliver', 'implement', 'verify')] },
  { kind: 'research', steps: [step('research', 'plan_challenge', 'research'), step('plan_challenge', 'research_report', 'research')] }, { kind: 'check', steps: [step('check', 'check_report')] }];
const NOW = 10000;
const all = (node) => [node, ...node.childNodes.flatMap(all)];
const byClass = (root, name) => all(root).filter((node) => node.nodeType === 1 && (node.getAttribute('class') || '').split(' ').includes(name));
const job = (id, status, fields = {}) => ({ id, title: `Job ${id}`, repo: 'octo/demo', status, kind: 'code', created_at: 1, updated_at: 1, attempt: 1, round: 0, graph_version: 2, ...fields });
const session = (id, node, fields = {}) => ({ kind: 'job', id, title: `Job ${id}`, project: 'octo/demo', machine: 'buildbox', state: 'running', claimed_at: NOW - 30, started_at: NOW - 60, last_output_at: NOW, attempt: 1, round: 0, job_kind: 'code', node, step: null, lines: [], ...fields });

function made({ sessions = [], checks = [], jobs = [], ready = true, problem = '', events = [], graph = GRAPH, learnings = 0 } = {}) {
  const held = { answer: { graph, sessions, checks }, jobs, ready, learnings };
  const root = new Node('div'), about = new Node('p');
  const page = createFlowPage({ root, about, limits: { quietSeconds: 180, stallingSeconds: 600, stallingInStepSeconds: 1500 },
    feed: { answer: () => held.answer, problem: () => problem, offset: () => 0, now: () => NOW },
    read: () => ({ jobs: held.jobs, workers: [{ machine: 'buildbox', repos: ['octo/demo'], online: true }], eventsByJob: new Map([['a', events]]), ready: held.ready, learnings: held.learnings }) });
  page.draw();
  return { root, about, page, held };
}

test('every_state_has_a_queue_of_its_own_and_an_agent_moves_from_one_to_the_next', () => {
  const one = made({ sessions: [session('a', 'implement')] });
  const queues = () => byClass(one.root, 'fl-queue-of').map((node) => [node.getAttribute('data-key'), byClass(node, 'fl-agent').length]).slice(0, 4);
  assert.deepEqual(queues(), [['understand', 0], ['cross_check', 0], ['implement', 1], ['verify', 0]]);
  one.held.answer = { graph: GRAPH, sessions: [session('a', 'verify')], checks: [] };
  one.page.draw();
  assert.deepEqual(queues(), [['understand', 0], ['cross_check', 0], ['implement', 0], ['verify', 1]]);
  one.held.answer = { graph: GRAPH, sessions: [session('a', 'deliver')], checks: [] };
  one.page.draw();
  assert.match(byClass(one.root, 'fl-queue-of')[3].textContent, /handing in/);
});

test('pressing_an_agent_shows_its_way_and_pressing_again_hides_it', () => {
  const events = ['understand', 'cross_check'].map((node, i) => ({ kind: 'graph.advanced', attempt: 1, round: 0, detail: { seq: i + 1, node, duration_ms: 60000 } }));
  const one = made({ sessions: [session('a', 'implement', { lines: [{ kind: 'command', text: 'npm test' }] })], events });
  const press = () => byClass(one.root, 'fl-agent')[0].listeners.click[0]();
  press();
  const [details] = byClass(one.root, 'fl-details');
  assert.match(details.textContent, /Understand1m 00sCross-check1m 00sImplement.*\$ npm test/);
  assert.deepEqual(all(details).filter((node) => node.nodeName === 'A').map((node) => node.getAttribute('href')), ['#terminals=a', '#job=a']);
  press();
  assert.equal(byClass(one.root, 'fl-details').length, 0);
});

test('an_agent_that_ended_takes_its_details_with_it', () => {
  const one = made({ sessions: [session('a', 'implement')] });
  byClass(one.root, 'fl-agent')[0].listeners.click[0]();
  one.held.answer = { graph: GRAPH, sessions: [], checks: [] };
  one.page.draw();
  assert.equal(byClass(one.root, 'fl-details').length, 0);
});

test('the_line_the_checks_and_what_waits_for_you_are_said', () => {
  const one = made({ jobs: [job('q', 'queued'), job('c', 'queued'), job('h', 'held'), job('r', 'in_review')], checks: [{ id: 'c', machine: 'buildbox', since: NOW - 5 }] });
  const queue = byClass(one.root, 'fl-queue')[0].textContent;
  assert.match(queue, /First look.*Job c.*on buildbox 0m 05s.*In line1.*Job q.*1 job waits for you to start it/);
  assert.match(byClass(one.root, 'fl-waits')[0].textContent, /Job rResult to read/);
});

test('nothing_is_claimed_before_it_was_read_and_a_failed_read_is_said', () => {
  const unread = made({ ready: false });
  assert.deepEqual([unread.about.textContent, unread.root.childNodes.length], ['Reading…', 0]);
  assert.equal(made({ problem: 'It does not answer.' }).about.textContent, 'It does not answer.');
});

test('text_from_a_job_stays_text', () => {
  const one = made({ sessions: [session('a', 'implement', { title: '<img src=x>\u202e' })] });
  const card = byClass(one.root, 'fl-agent')[0];
  assert.ok(card.textContent.includes('<img src=x>') && !card.textContent.includes('\u202e'));
});

test('with_nothing_at_work_it_says_so', () => {
  const one = made();
  assert.match(one.root.textContent, /Understand0empty.*Nothing waits for you/);
});

test('coding_and_research_share_a_table_and_work_of_one_step_has_its_own', () => {
  const one = made({ sessions: [session('a', 'implement'), session('p', 'plan_challenge', { job_kind: 'research' }), session('f', null, { job_kind: 'fix' })] });
  const lanes = byClass(one.root, 'fl-table').map((table) => byClass(table, 'fl-lane').map((lane) => lane.getAttribute('data-track')));
  assert.deepEqual(lanes, [['code', 'research'], ['singles']]);
  assert.deepEqual(byClass(one.root, 'fl-lane').map((lane) => byClass(lane, 'fl-agent').length), [1, 1, 1]);
});

test('only_what_is_not_simply_at_work_needs_a_word', () => {
  const one = made({ sessions: [session('a', 'implement'), session('b', 'implement', { claimed_at: NOW - 6000, started_at: NOW - 6000, last_output_at: NOW - 5000 })] });
  assert.deepEqual(byClass(one.root, 'fl-agent').map((node) => byClass(node, 'fl-word').length), [0, 1]);
});

test('the_loop_joins_what_is_done_and_fills_the_step_it_is_at', () => {
  const steps = GRAPH[0].steps.map((one) => ({ key: one.node }));
  const marks = (step, of = steps) => ['data-done', 'data-now'].map((mark) => all(loopOf({ step }, of)).filter((node) => node.nodeName.toLowerCase() === 'circle').map((node) => (node.getAttribute(mark) === null ? 0 : 1)).join(''));
  assert.deepEqual(marks('implement'), ['1100', '0010']);
  assert.deepEqual(marks('end'), ['1111', '0000']);
  assert.deepEqual(marks('fix', []), ['0', '1']);
});

const LEARNING = [{ kind: 'code', steps: [step('understand', 'cross_check', 'learn'), step('cross_check', 'implement', 'understand'), step('implement', 'verify', 'implement'), step('verify', 'learn', 'implement'), step('learn', 'deliver', 'parked', 'partial', 'no_change')] }];

test('the_learn_state_says_that_every_ending_comes_there_and_how_much_waits_to_be_read', () => {
  const one = made({ graph: LEARNING, sessions: [session('a', 'learn')], learnings: 3 });
  const learn = () => byClass(one.root, 'fl-queue-of').find((node) => node.getAttribute('data-key') === 'learn');
  assert.match(learn().textContent, /Learn/);
  assert.match(learn().textContent, /However the run ended/);
  const links = () => all(learn()).filter((node) => node.nodeName === 'A').map((node) => [node.getAttribute('href'), node.textContent]);
  assert.deepEqual(links(), [['#learnings', '3 learnings to read']]);
  one.held.learnings = 0;
  one.page.draw();
  assert.deepEqual(links(), []);
});

test('the_loop_of_a_look_back_joins_only_the_steps_that_the_run_went_through', () => {
  const steps = LEARNING[0].steps.map((one) => ({ key: one.node }));
  const marks = (agent) => all(loopOf(agent, steps)).filter((node) => node.nodeName.toLowerCase() === 'circle').map((node) => (node.getAttribute('data-done') === null ? 0 : 1)).join('');
  assert.equal(marks({ step: 'learn', done: [{ step: 'understand' }] }), '10000');
});
