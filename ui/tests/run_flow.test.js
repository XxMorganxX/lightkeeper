// Where an agent stands in the graph of its run, and the order of the line (lib/run_flow.js).
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { flowModel, whyBack, tracksOf, landedByDay, stepName, stepsDone, waysTaken, whyWaiting } from '../web/lib/run_flow.js';

const LIMITS = { quietSeconds: 180, stallingSeconds: 600, stallingInStepSeconds: 1500 };
const step = (node, ...next) => ({ node, next });
const GRAPH = [{ kind: 'code', steps: [step('understand', 'cross_check', 'parked'), step('cross_check', 'implement', 'understand'), step('implement', 'verify', 'implement'), step('verify', 'finalize', 'implement', 'verify'), step('finalize', 'deliver', 'implement', 'finalize'), step('learn', 'deliver', 'parked')] },
  { kind: 'research', steps: [step('research', 'plan_challenge', 'research'), step('plan_challenge', 'research_report', 'research')] }, { kind: 'check', steps: [step('check', 'check_report')] }];
const NOW = 10000;
const job = (id, status, fields = {}) => ({ id, title: `Job ${id}`, repo: 'octo/demo', status, kind: 'code', created_at: 100, updated_at: 100, attempt: 1, round: 0, machine: null, pin_machine: null, graph_version: 2, ...fields });
const session = (id, node, fields = {}) => ({ kind: 'job', id, title: `Job ${id}`, project: 'octo/demo', machine: 'buildbox', state: 'running', claimed_at: NOW - 30, started_at: NOW - 60, last_output_at: NOW, attempt: 1, round: 0, job_kind: 'code', node, step: null, lines: [], ...fields });
const ended = (seq, node, fields = {}) => ({ kind: 'graph.advanced', attempt: 1, round: 0, detail: { seq, node, duration_ms: 60000 }, ...fields });
const worker = (machine, fields = {}) => ({ machine, repos: ['octo/demo'], online: true, ...fields });
const model = ({ answer = { sessions: [], checks: [] }, ...fields } = {}) => flowModel({ answer: answer && { graph: GRAPH, ...answer }, jobs: [], workers: [worker('buildbox')], eventsByJob: new Map(), now: NOW, limits: LIMITS, ...fields });
const placed = (one, extra = {}) => { const [agent] = model({ answer: { sessions: [one] }, ...extra }).agents; return [agent.track, agent.step]; };

test('every_step_the_service_can_name_has_a_place', () => {
  // The names come from the service's own code, so a step that is added there without a place here fails.
  const source = fs.readFileSync(fileURLToPath(new URL('../../queue_service/execution_graph.py', import.meta.url)), 'utf8');
  const route = source.slice(source.indexOf('def route('), source.indexOf('def advance('));
  const named = new Set([...route.matchAll(/node (?:==|in) (\([^)]*\)|"[a-z_]+")/g)].flatMap((match) => match[1].match(/[a-z_]+/g)));
  assert.ok(named.size >= 10, [...named].join());
  for (const node of named) assert.notEqual(placed(session('a', node))[0], node === 'check' ? '' : null, node);
  const terminals = /TERMINALS = \{([^}]*)\}/.exec(source)[1].match(/"([a-z_]+)":/g).map((name) => name.slice(1, -2));
  for (const node of terminals.filter((name) => name !== 'check_report')) assert.equal(placed(session('a', node))[1], 'end', node);
});

test('an_agent_stands_at_the_step_the_service_names', () => {
  assert.deepEqual(placed(session('a', 'implement')), ['code', 'implement']);
  assert.deepEqual(placed(session('a', 'plan_challenge', { job_kind: 'research' })), ['research', 'plan_challenge']);
  assert.deepEqual(placed(session('a', 'parked', { job_kind: 'research' })), ['research', 'end']);
  assert.deepEqual(placed(session('a', 'reinvestigate')), ['code', 'understand']);
});

test('a_run_without_steps_stands_apart_by_its_kind', () => {
  assert.deepEqual(placed(session('a', null)), [null, 'code']);
  assert.deepEqual(placed(session('a', null, { job_kind: 'fix' })), [null, 'fix']);
  assert.deepEqual(placed(session('a', 'check', { job_kind: 'check' })), [null, 'check']);
  assert.deepEqual(placed({ ...session('s', undefined), kind: 'scout', job_kind: undefined }), [null, 'scout']);
  assert.deepEqual(placed(session('a', null, { job_kind: 'research' })), ['research', 'research']);
  assert.deepEqual(placed(session('a', 'a_step_from_later')), [null, 'code']);
});

test('a_run_that_is_starting_waits_at_its_first_step_when_it_will_have_steps', () => {
  const starting = session('a', null, { state: 'starting' });
  assert.deepEqual(placed(starting, { jobs: [job('a', 'claimed')] }), ['code', 'understand']);
  assert.deepEqual(placed(starting, { jobs: [job('a', 'claimed', { graph_version: undefined })] }), [null, 'code']);
});

test('the_way_so_far_is_read_from_the_trace_of_this_round_alone', () => {
  const events = [ended(2, 'cross_check'), ended(1, 'understand'), ended(1, 'understand'), ended(1, 'implement', { attempt: 2 }), ended(1, 'verify', { round: 1 }), { kind: 'run.started', attempt: 1, round: 0, detail: {} }];
  assert.deepEqual(stepsDone(events, { attempt: 1, round: 0 }, tracksOf(GRAPH)).map((one) => [one.step, one.took]), [['understand', 60], ['cross_check', 60]]);
  assert.deepEqual(stepsDone(undefined, { attempt: 1, round: 0 }, tracksOf(GRAPH)), []);
});

test('a_repair_goes_back_and_the_agent_says_how_often_it_was_here', () => {
  const eventsByJob = new Map([['a', [ended(1, 'understand'), ended(2, 'cross_check'), ended(3, 'implement'), ended(4, 'verify')]]]);
  const [agent] = model({ answer: { sessions: [session('a', 'implement')] }, eventsByJob }).agents;
  assert.deepEqual([...agent.ways], ['understand>cross_check', 'cross_check>implement', 'implement>verify', 'verify>implement']);
  assert.equal(agent.repeats, 1);
  assert.deepEqual([...waysTaken(['implement', 'implement'])], []);
});

test('the_line_is_oldest_first_with_what_was_sent_back_before_what_is_new', () => {
  const jobs = [job('new', 'queued', { created_at: 300 }), job('twin2', 'queued', { created_at: 200 }), job('twin1', 'queued', { created_at: 200 }), job('back', 'changes_requested', { created_at: 250, machine: 'buildbox' }), job('held', 'held')];
  const { line, held } = model({ jobs });
  assert.deepEqual(line.map((one) => one.job.id), ['back', 'twin1', 'twin2', 'new']);
  assert.equal(held, 1);
});

test('a_job_in_line_says_what_keeps_it_there', () => {
  const why = (fields, workers = [worker('buildbox'), worker('desk', { online: false })]) => whyWaiting(job('a', 'queued', fields), workers, NOW);
  assert.equal(why({}), '');
  assert.equal(why({ pin_machine: 'buildbox' }), 'For buildbox');
  assert.equal(why({ pin_machine: 'desk' }), 'For desk, which is off');
  assert.equal(why({ status: 'changes_requested', machine: 'desk' }), 'Sent back, for desk, which is off');
  assert.equal(why({ repo: 'octo/other' }), 'No machine has this repository');
  assert.equal(why({ recovery: { not_before: NOW + 120 } }), 'Tried again in 2 min');
  assert.equal(why({ preflight: { not_before: NOW - 1 } }), '');
});

test('a_job_stands_in_one_place_only', () => {
  // The two reads are never of the same moment: the sessions say where a job is now.
  const jobs = [job('a', 'queued'), job('b', 'queued'), job('c', 'in_review'), job('d', 'in_review')];
  const got = model({ jobs, answer: { sessions: [session('a', 'verify'), session('d', 'understand')], checks: [{ id: 'b', machine: 'desk', since: NOW - 5 }, { id: 'a', machine: 'desk', since: 1 }, { id: 'gone', machine: 'desk', since: 1 }] } });
  assert.deepEqual(got.line, []);
  assert.deepEqual(got.checking.map((one) => [one.id, one.machine, one.job.title]), [['b', 'desk', 'Job b']]);
  assert.deepEqual(got.waits.map((one) => one.id), ['c']);
});

test('what_waits_for_you_is_one_list_newest_first', () => {
  const jobs = [job('r', 'in_review', { updated_at: 1 }), job('p', 'parked', { updated_at: 2 }), job('fixing', 'in_review', { fix_job: 'x' }), job('open', 'pr_open'), job('plan', 'reported', { kind: 'research', updated_at: 3 })];
  assert.deepEqual(model({ jobs }).waits.map((one) => one.id), ['plan', 'p', 'r']);
});

test('steps_are_said_in_words', () => {
  assert.deepEqual(['cross_check', 'deliver', 'define', 'plan_challenge'].map(stepName), ['Cross-check', 'Handing in', 'Define', 'Challenge']);
});

test('the_tracks_are_the_graph_that_the_service_told_and_nothing_of_the_pages_own', () => {
  const [code, research, ...more] = tracksOf(GRAPH);
  assert.deepEqual(code.steps.map((one) => one.name), ['Understand', 'Cross-check', 'Implement', 'Verify', 'Finalize', 'Learn']);
  assert.deepEqual([code.back, research.back, more], [[['cross_check', 'understand'], ['verify', 'implement'], ['finalize', 'implement']], [['plan_challenge', 'research']], []]);
  assert.deepEqual(tracksOf(undefined), []);
});

test('a_state_that_is_new_in_the_service_has_its_own_queue_at_once', () => {
  const graph = [{ kind: 'code', steps: [step('understand', 'planning'), step('planning', 'implement', 'understand'), step('implement', 'deliver')] }];
  const [code] = model({ answer: { graph, sessions: [session('a', 'planning')], checks: [] } }).tracks;
  assert.deepEqual(code.steps.map((one) => [one.name, one.agents.length]), [['Understand', 0], ['Planning', 1], ['Implement', 0]]);
  assert.deepEqual(code.back, [['planning', 'understand']]);
});

test('what_landed_is_counted_by_day_with_today_last', () => {
  const noon = new Date(2026, 0, 15, 12).getTime() / 1000;
  const at = (status, days) => job('x', status, { updated_at: noon - days * 86400 });
  assert.deepEqual(landedByDay([at('merged', 0), at('delivered', 0), at('merged', 2), at('merged', 9), at('failed', 0)], noon), [0, 0, 0, 0, 1, 0, 2]);
});

test('a_way_back_has_words_and_one_that_is_new_has_none', () => {
  assert.deepEqual([whyBack('verify', 'implement'), whyBack('planning', 'understand')], ['not proven, repair', '']);
});

test('the_look_back_is_the_last_state_of_a_coding_run', () => {
  const graph = [{ kind: 'code', steps: [step('finalize', 'learn', 'deliver'), step('learn', 'deliver', 'parked', 'partial', 'no_change')] }];
  const [track] = tracksOf(graph);
  assert.deepEqual(track.steps.map((one) => one.name), ['Finalize', 'Learn']);
  assert.deepEqual(track.back, []);
  assert.equal(stepName('learn'), 'Learn');
});
