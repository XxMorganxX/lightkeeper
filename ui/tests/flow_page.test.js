// Flow as it is drawn and pressed (lib/flow_page.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { createFlowPage, waysOf } from '../web/lib/flow_page.js';
import { TRACKS } from '../web/lib/run_flow.js';

const NOW = 10000;
const all = (node) => [node, ...node.childNodes.flatMap(all)];
const byClass = (root, name) => all(root).filter((node) => node.nodeType === 1 && (node.getAttribute('class') || '').split(' ').includes(name));
const job = (id, status, fields = {}) => ({ id, title: `Job ${id}`, repo: 'octo/demo', status, kind: 'code', created_at: 1, updated_at: 1, attempt: 1, round: 0, graph_version: 2, ...fields });
const session = (id, node, fields = {}) => ({ kind: 'job', id, title: `Job ${id}`, project: 'octo/demo', machine: 'buildbox', state: 'running', claimed_at: NOW - 30, started_at: NOW - 60, last_output_at: NOW, attempt: 1, round: 0, job_kind: 'code', node, step: null, lines: [], ...fields });

function made({ sessions = [], checks = [], jobs = [], ready = true, problem = '', events = [] } = {}) {
  const held = { answer: { sessions, checks }, jobs, ready };
  const root = new Node('div'), about = new Node('p');
  const page = createFlowPage({ root, about, limits: { quietSeconds: 180, stallingSeconds: 600, stallingInStepSeconds: 1500 },
    feed: { answer: () => held.answer, problem: () => problem, offset: () => 0, now: () => NOW },
    read: () => ({ jobs: held.jobs, workers: [{ machine: 'buildbox', repos: ['octo/demo'], online: true }], eventsByJob: new Map([['a', events]]), ready: held.ready }) });
  page.draw();
  return { root, about, page, held };
}

test('an_agent_is_under_its_step_and_moves_with_it', () => {
  const one = made({ sessions: [session('a', 'implement')] });
  const steps = () => byClass(one.root, 'fl-step').filter((step) => byClass(step, 'fl-agent').length).map((step) => step.getAttribute('data-key'));
  assert.deepEqual(steps(), ['implement']);
  one.held.answer = { sessions: [session('a', 'verify')], checks: [] };
  one.page.draw();
  assert.deepEqual(steps(), ['verify']);
  assert.equal(one.about.textContent, '1 agent at work, 0 in line');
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
  one.held.answer = { sessions: [], checks: [] };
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

test('there_is_a_way_into_every_step_and_back_where_the_graph_goes_back', () => {
  const ways = waysOf(TRACKS[0], 900);
  assert.deepEqual(ways.map((one) => one.way), ['line>understand', 'understand>cross_check', 'cross_check>implement', 'implement>verify', 'verify>end', 'cross_check>understand', 'verify>implement']);
  assert.ok(ways.every((one) => !/NaN|undefined/.test(one.line + one.tip)));
});
