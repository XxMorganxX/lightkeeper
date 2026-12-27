// The proposer's pass: for each watch, ask the model for candidate sets, then in
// code skip a set already evaluated, one whose task is held, or past the cap; add research for the
// rest with the researcher key, and record every candidate. --preview adds and records nothing.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { runProposePass } from '../research/watch.js';
import { createGrouper } from '../research/grouper.js';
import { candidateKey } from '../research/key.js';
import { createKeyFiles } from '../server/service_client.js';
import { serviceTask } from './service_tasks.js';

const settings = JSON.parse(fs.readFileSync(new URL('../research/config.json', import.meta.url), 'utf8'));
const NOW = 1_800_000_000;
const SOURCE_ID = 'task-tracker';

function task(ref, fields = {}) {
  return serviceTask({ ref, title: `Task ${ref}`, outcome: `Outcome ${ref}.`, why: 'It matters.', done_when: ['Done'], ...fields });
}

let tasks;
let tasksStatus;
let jobs;
let watches;
let reports;
let addAnswers;
let proposals;
let asked;
let calls;
let lines;

const client = {
  async requestJson({ path, role }) {
    calls.push({ method: 'GET', path, role });
    if (path === '/v1/research/watches') return { status: 200, payload: { watches, auto_daily_max: 3 } };
    if (path === '/v1/jobs') return { status: 200, payload: { jobs } };
    if (path === '/v1/sources/tasks') return tasksStatus === 200 ? { status: 200, payload: { tasks } } : { status: tasksStatus, payload: null };
    const report = /^\/v1\/jobs\/([a-z0-9_]+)\/research_report$/.exec(path);
    if (report && reports[report[1]]) return { status: 200, payload: { report: reports[report[1]] } };
    return { status: 404, payload: null };
  },
  async request({ method, path, role, body }) {
    calls.push({ method, path, role, body: JSON.parse(body) });
    if (path === '/v1/research_proposals') return { status: 201, body: Buffer.from('{"recorded":true}') };
    const next = addAnswers.length > 1 ? addAnswers.shift() : addAnswers[0];
    if (next === null) throw Object.assign(new Error('down'), { code: 'ECONNREFUSED' });
    const [status, payload] = next;
    return { status, body: Buffer.from(JSON.stringify(payload)) };
  },
};
const proposer = {
  model: 'stand-in',
  async propose(input) {
    asked.push(input);
    return proposals;
  },
};

const pass = (extra = {}) => runProposePass({ client, proposer, settings, now: () => NOW, log: (line) => lines.push(line), ...extra });
const adds = () => calls.filter((c) => c.method === 'POST' && c.path === '/v1/jobs');
const records = () => calls.filter((c) => c.method === 'POST' && c.path === '/v1/research_proposals').map((c) => c.body);
const held = (...refs) => tasks.filter((t) => refs.includes(t.ref)).map((t) => ({ ref: `${SOURCE_ID}:${t.ref}`, revision: t.revision }));
const keyOf = (...refs) => candidateKey(held(...refs));
const full = (...refs) => refs.map((ref) => `${SOURCE_ID}:${ref}`);

beforeEach(() => {
  tasks = [task('ITEM-1'), task('ITEM-2'), task('ITEM-3'), task('ITEM-4', { why_not: 'Blocked.' })];
  tasksStatus = 200;
  jobs = [];
  watches = [{ id: 7, repo: 'acme/admin', topic: '', added_by: 'ui-approver', added_at: NOW - 86400 }];
  reports = {};
  addAnswers = [[201, { job: { id: 'jb_000000000001', status: 'queued' } }]];
  proposals = { ok: true, candidates: [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], reason: 'Both change the panel.' }], dropped: 0, cost_usd: 0.01 };
  asked = [];
  calls = [];
  lines = [];
});

test('the_model_is_given_the_plannable_tasks_the_topic_and_the_evaluated_sets', async () => {
  watches[0].topic = 'The admin page';
  jobs = [{ id: 'jb_0000000000aa', kind: 'research', repo: 'acme/admin', status: 'declined', ticket_refs: full('ITEM-2', 'ITEM-3'), input_key: 'a'.repeat(64) }];
  reports.jb_0000000000aa = { verdict: 'decline', reason: 'They touch different parts.', blocks: [] };
  await pass();
  const [input] = asked;
  assert.equal(input.repo, 'acme/admin');
  assert.equal(input.topic, 'The admin page');
  assert.deepEqual(input.tasks.map((t) => t.ref), ['task-tracker:ITEM-1', 'task-tracker:ITEM-2', 'task-tracker:ITEM-3']);
  assert.deepEqual(input.evaluated, [{ tasks: ['task-tracker:ITEM-2', 'task-tracker:ITEM-3'], prerequisites: [], end: 'declined', key: 'a'.repeat(64), reason: 'They touch different parts.' }]);
});

test('each_end_state_is_told_to_the_model', async () => {
  const ends = { queued: 'being_researched', reported: 'waiting', planned: 'planned', declined: 'declined', rejected: 'dismissed', failed: 'failed', cancelled: 'failed' };
  jobs = Object.keys(ends).map((status, i) => ({ id: `jb_00000000000${i}`, kind: 'research', repo: 'acme/admin', status, ticket_refs: full('ITEM-9'), input_key: String(i).repeat(64) }));
  await pass();
  assert.deepEqual(asked[0].evaluated.map((e) => e.end), Object.values(ends));
});

test('a_new_candidate_is_added_with_the_researcher_key_and_recorded', async () => {
  await pass();
  const [add] = adds();
  assert.equal(add.role, 'researcher');
  assert.equal(add.body.kind, 'research');
  assert.equal(add.body.watch_id, 7);
  assert.deepEqual(add.body.ticket_refs, full('ITEM-1', 'ITEM-2'));
  assert.ok(add.body.context_refs.includes(`${SOURCE_ID}:ITEM-3`));
  assert.equal(add.body.input_key, keyOf('ITEM-1', 'ITEM-2'));
  // A set with no prerequisite has no such field.
  assert.ok(!('prerequisite_refs' in add.body));
  assert.match(add.body.title, /Both change the panel\./);
  assert.deepEqual(records(), [{
    watch_id: 7, repo: 'acme/admin', ticket_refs: full('ITEM-1', 'ITEM-2'), prerequisite_refs: [], key: keyOf('ITEM-1', 'ITEM-2'),
    reason: 'Both change the panel.', outcome: 'added', job_id: 'jb_000000000001',
  }]);
  for (const call of calls) assert.equal(call.role, 'researcher');
  assert.equal(lines.filter((l) => /added jb_000000000001/.test(l)).length, 1);
});

test('a_set_with_a_research_job_of_its_key_in_any_state_is_skipped_and_recorded', async () => {
  for (const status of ['queued', 'reported', 'planned', 'declined', 'rejected', 'failed']) {
    jobs = [{ id: 'jb_0000000000aa', kind: 'research', repo: 'acme/admin', status, ticket_refs: full('ITEM-9'), input_key: keyOf('ITEM-1', 'ITEM-2') }];
    calls = [];
    await pass();
    assert.equal(adds().length, 0, status);
    assert.equal(records()[0].outcome, 'skipped');
    assert.equal(records()[0].skip_reason, 'already_evaluated');
    assert.equal(records()[0].job_id, undefined);
  }
});

test('a_rewritten_task_gives_a_new_key_and_is_researched_again', async () => {
  jobs = [{ id: 'jb_0000000000aa', kind: 'research', repo: 'acme/admin', status: 'declined', ticket_refs: full('ITEM-1', 'ITEM-2'), input_key: keyOf('ITEM-1', 'ITEM-2') }];
  tasks[0] = task('ITEM-1', { outcome: 'Rewritten.' });
  await pass();
  assert.equal(adds().length, 1);
});

test('a_set_whose_task_another_candidate_just_took_is_skipped_as_held', async () => {
  proposals.candidates.push({ tasks: ['task-tracker:ITEM-2', 'task-tracker:ITEM-3'], reason: 'Same file.' });
  await pass();
  assert.equal(adds().length, 1);
  assert.deepEqual(records().map((r) => [r.outcome, r.skip_reason]), [['added', undefined], ['skipped', 'task_held']]);
});

test('past_the_daily_cap_every_remaining_candidate_is_recorded_as_cap_reached', async () => {
  proposals.candidates = [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], reason: 'a' }, { tasks: ['task-tracker:ITEM-2', 'task-tracker:ITEM-3'], reason: 'b' }];
  watches.push({ id: 8, repo: 'acme/admin', topic: 'x', added_by: 'x', added_at: NOW });
  addAnswers = [[409, { error: { code: 'research_cap_reached', message: 'cap' } }]];
  await pass();
  assert.equal(adds().length, 1);
  assert.deepEqual(records().map((r) => r.skip_reason), ['cap_reached', 'cap_reached']);
  // The next watch's model call is saved: nothing could be added today.
  assert.equal(asked.length, 1);
  assert.ok(lines.some((l) => /daily research cap is reached/.test(l)));
});

test('a_watch_with_too_few_plannable_tasks_asks_nothing', async () => {
  tasks = [task('ITEM-1'), task('ITEM-4', { why_not: 'Blocked.' })];
  await pass();
  assert.equal(asked.length, 0);
  assert.equal(calls.filter((c) => c.method === 'POST').length, 0);
  assert.match(lines.join('\n'), /1 tasks could be started by a press and 0 of your own could go with them, too few for a set of 2/);
});

test('a_failed_model_call_adds_and_records_nothing', async () => {
  proposals = { ok: false, reason: 'timed out after 1 ms' };
  await pass();
  assert.equal(calls.filter((c) => c.method === 'POST').length, 0);
  assert.match(lines.join('\n'), /the proposer could not answer \(timed out after 1 ms\)/);
});

const grouper = (ask) => createGrouper(settings.proposer, settings.grouping, {}, { ask });
const linked = (n) => Array.from({ length: n }, (_, i) => task(`ITEM-${i + 1}`, { links: [`ACME-${Math.floor(i / 2) + 1}`] }));

test('a_failed_group_is_tried_once_a_pass_and_stops_at_the_limit_until_a_task_of_it_changes', async () => {
  tasks = linked(2);
  watches.push({ ...watches[0], id: 8, topic: 'Other topic' });
  let attempts = 0;
  const group = grouper(async () => {
    attempts += 1;
    return { ok: false, reason: 'review timed out' };
  });
  for (let n = 1; n <= 4; n += 1) {
    await pass({ proposer: group });
    assert.equal(attempts, Math.min(n, 3));
  }
  assert.equal(lines.filter((line) => /ITEM-1, task-tracker:ITEM-2 unreviewed.*3 attempts.*review timed out/.test(line)).length, 1);
  tasks = [tasks[0], task('ITEM-2', { links: ['ACME-1'], outcome: 'Revised.' })];
  await pass({ proposer: group });
  assert.equal(attempts, 4);
  assert.deepEqual(records(), []);
  assert.deepEqual(adds(), []);
});

test('a_group_that_failed_does_not_hide_the_others', async () => {
  tasks = linked(6);
  const group = grouper(async (text) => (text.includes('ITEM-3') ? { ok: false, reason: 'the call could not be recorded' }
    : { ok: true, answer: { coherent: text.includes('ITEM-5'), headline: 'Reviewed group' } }));
  await pass({ proposer: group });
  assert.deepEqual(records().map((r) => [r.ticket_refs, r.skip_reason || r.outcome]), [
    [full('ITEM-1', 'ITEM-2'), 'judged_incoherent'], [full('ITEM-5', 'ITEM-6'), 'added'],
  ]);
  assert.ok(lines.some((line) => /ITEM-3.*ITEM-4.*attempt 1 of 3.*the call could not be recorded/.test(line)));
});

test('preview_asks_the_model_and_says_what_it_would_do_but_adds_and_records_nothing', async () => {
  proposals.candidates.push({ tasks: ['task-tracker:ITEM-2', 'task-tracker:ITEM-3'], reason: 'Same file.' });
  jobs = [{ id: 'jb_0000000000aa', kind: 'research', repo: 'acme/admin', status: 'planned', ticket_refs: full('ITEM-2', 'ITEM-3'), input_key: keyOf('ITEM-2', 'ITEM-3') }];
  await pass({ preview: true });
  assert.equal(asked.length, 1);
  assert.equal(calls.filter((c) => c.method === 'POST').length, 0);
  const text = lines.join('\n');
  assert.match(text, /would add research of task-tracker:ITEM-1, task-tracker:ITEM-2/);
  assert.match(text, /would skip task-tracker:ITEM-2, task-tracker:ITEM-3 \(already_evaluated\)/);
});

test('a_watch_the_service_no_longer_keeps_stops_that_watch', async () => {
  proposals.candidates.push({ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-3'], reason: 'b' });
  addAnswers = [[409, { error: { code: 'no_such_watch', message: 'gone' } }]];
  await pass();
  assert.equal(adds().length, 1);
  // Not recorded: the service refuses a proposal for a watch it no longer keeps, and it has
  // already traced its own no_such_watch refusal of the add. The second candidate is not tried.
  assert.equal(records().length, 0);
  assert.match(lines.join('\n'), /no longer keeps this watch/);
});

for (const [name, answer] of [
  ['a_server_error', [500, { error: { code: 'internal', message: 'x' } }]],
  ['an_answer_with_no_job_id', [201, { job: {} }]],
]) {
  // A failed add is not a proposal outcome the service accepts (it has four skip reasons): it is
  // logged here, and a refusal is traced by the service itself.
  test(`a_candidate_whose_add_fails_with_${name}_is_logged_not_recorded`, async () => {
    addAnswers = [answer];
    await pass();
    assert.equal(adds().length, 1);
    assert.equal(records().length, 0);
    assert.match(lines.join('\n'), /could not be added/);
  });
}

test('a_set_the_service_says_was_already_researched_is_recorded_as_already_evaluated', async () => {
  addAnswers = [[409, { error: { code: 'candidate_already_researched', message: 'x' } }]];
  await pass();
  assert.equal(records().length, 1);
  assert.equal(records()[0].outcome, 'skipped');
  assert.equal(records()[0].skip_reason, 'already_evaluated');
});

test('a_candidate_whose_add_hits_a_network_error_is_logged_not_recorded', async () => {
  addAnswers = [null];
  await pass();
  assert.equal(records().length, 0);
  assert.match(lines.join('\n'), /could not be added/);
});

test('every_recorded_skip_reason_is_one_the_service_accepts', async () => {
  const accepted = JSON.parse(fs.readFileSync(new URL('../../queue_service/config.json', import.meta.url), 'utf8')).research.proposal_skip_reasons;
  proposals.candidates.push({ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], reason: 'again' });
  await pass();
  for (const r of records()) if (r.outcome === 'skipped') assert.ok(accepted.includes(r.skip_reason), r.skip_reason);
});

test('tasks_that_cannot_be_read_ask_nothing', async () => {
  tasksStatus = 503;
  await pass();
  assert.equal(asked.length, 0);
  assert.match(lines.join('\n'), /could not read the tasks of your sources \(status 503\)/);
});

test('the_researcher_role_has_a_key_file_of_its_own', () => {
  const keys = createKeyFiles({ researcherFile: '/nowhere/researcher.env' });
  assert.equal(keys.fileFor('researcher'), '/nowhere/researcher.env');
  assert.equal(keys.fileFor('approver'), undefined);
});

test('the_old_rerun_rule_is_gone_from_the_config', () => {
  assert.equal(settings.min_hours_between_runs, undefined);
  assert.equal(settings.poll_seconds, undefined);
});

// ---- Prerequisites: a set may name the owner's own tasks, which no run does.

const owners = (ref, fields = {}) => task(ref, { actor: 'owner_decides', work: 'other', why_not: 'Task Tracker says you have to decide something first.', ...fields });

test('the_model_is_given_the_owners_open_tasks_apart_from_the_plannable_ones', async () => {
  tasks = [task('ITEM-1'), task('ITEM-2'), owners('ITEM-5'), owners('ITEM-6', { actor: 'owner' }), owners('ITEM-7', { state: 'closed' }),
    owners('ITEM-8', { repo: 'acme/other' }), task('ITEM-9', { actor: 'someone_else', why_not: 'Theirs.' }),
    owners('ITEM-10')];
  jobs = [{ id: 'jb_0000000000aa', kind: 'code', repo: 'acme/admin', status: 'running', task_ref: `${SOURCE_ID}:ITEM-10` }];
  await pass();
  assert.deepEqual(asked[0].tasks.map((t) => t.ref), ['task-tracker:ITEM-1', 'task-tracker:ITEM-2']);
  assert.deepEqual(asked[0].prerequisites.map((t) => t.ref), ['task-tracker:ITEM-5', 'task-tracker:ITEM-6']);
});

test('one_plannable_task_and_one_of_the_owners_is_enough_to_ask_and_to_research', async () => {
  tasks = [task('ITEM-1'), owners('ITEM-5')];
  proposals = { ok: true, candidates: [{ tasks: ['task-tracker:ITEM-1'], prerequisites: ['task-tracker:ITEM-5'], reason: 'Rule on the layout, then build it.' }], dropped: 0, cost_usd: 0.01 };
  await pass();
  assert.equal(asked.length, 1);
  const [add] = adds();
  assert.deepEqual(add.body.ticket_refs, full('ITEM-1'));
  assert.deepEqual(add.body.prerequisite_refs, full('ITEM-5'));
  assert.ok(!add.body.context_refs.includes(`${SOURCE_ID}:ITEM-5`));
  const key = candidateKey(held('ITEM-1'), held('ITEM-5'));
  assert.equal(add.body.input_key, key);
  assert.notEqual(key, candidateKey(held('ITEM-1')));
  assert.match(add.body.prompt, /## The owner's own tasks that belong with this set\n\nOnly the owner can do or decide these\. Never plan a run for one/);
  assert.match(add.body.prompt, /### task-tracker:ITEM-5: Task ITEM-5/);
  assert.deepEqual(records(), [{
    watch_id: 7, repo: 'acme/admin', ticket_refs: full('ITEM-1'), prerequisite_refs: full('ITEM-5'), key,
    reason: 'Rule on the layout, then build it.', outcome: 'added', job_id: 'jb_000000000001',
  }]);
  assert.match(lines.join('\n'), /added jb_000000000001 to research task-tracker:ITEM-1 with your own task-tracker:ITEM-5/);
});

test('owners_tasks_alone_ask_nothing', async () => {
  tasks = [owners('ITEM-5'), owners('ITEM-6')];
  await pass();
  assert.equal(asked.length, 0);
  assert.equal(calls.filter((c) => c.method === 'POST').length, 0);
});

test('a_prerequisite_is_not_held_so_two_sets_may_share_it_but_a_shared_plannable_task_still_holds', async () => {
  tasks = [task('ITEM-1'), task('ITEM-2'), owners('ITEM-5')];
  proposals = { ok: true, candidates: [
    { tasks: ['task-tracker:ITEM-1'], prerequisites: ['task-tracker:ITEM-5'], reason: 'First.' },
    { tasks: ['task-tracker:ITEM-2'], prerequisites: ['task-tracker:ITEM-5'], reason: 'Second shares the ruling.' },
    { tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], prerequisites: [], reason: 'Third shares the tasks.' },
  ], dropped: 0, cost_usd: 0.01 };
  addAnswers = [[201, { job: { id: 'jb_000000000001', status: 'queued' } }], [201, { job: { id: 'jb_000000000002', status: 'queued' } }]];
  await pass();
  assert.equal(adds().length, 2);
  assert.deepEqual(records().map((r) => [r.outcome, r.skip_reason]), [['added', undefined], ['added', undefined], ['skipped', 'task_held']]);
});

test('the_same_tasks_with_the_same_prerequisites_are_researched_once_and_told_to_the_model', async () => {
  tasks = [task('ITEM-1'), task('ITEM-2'), owners('ITEM-5')];
  const key = candidateKey(held('ITEM-1'), held('ITEM-5'));
  jobs = [{ id: 'jb_0000000000aa', kind: 'research', repo: 'acme/admin', status: 'planned', ticket_refs: full('ITEM-1'), prerequisite_refs: full('ITEM-5'), input_key: key }];
  proposals = { ok: true, candidates: [{ tasks: ['task-tracker:ITEM-1'], prerequisites: ['task-tracker:ITEM-5'], reason: 'Again.' }], dropped: 0, cost_usd: 0.01 };
  await pass();
  assert.deepEqual(asked[0].evaluated.map(({ key, ...set }) => set), [{ tasks: ['task-tracker:ITEM-1'], prerequisites: ['task-tracker:ITEM-5'], end: 'planned' }]);
  assert.equal(adds().length, 0);
  assert.deepEqual(records().map((r) => r.skip_reason), ['already_evaluated']);
});

test('a_group_the_reviewer_vetoed_is_recorded_once_and_never_added', async () => {
  proposals = { ok: true, candidates: [], vetoed: [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], prerequisites: [], reason: 'Two unrelated items from one note.' }], dropped: 0, cost_usd: 0.02 };
  await pass();
  assert.deepEqual(adds(), []);
  assert.deepEqual(records(), [{
    watch_id: 7, repo: 'acme/admin', ticket_refs: full('ITEM-1', 'ITEM-2'), prerequisite_refs: [], key: keyOf('ITEM-1', 'ITEM-2'),
    reason: 'Two unrelated items from one note.', outcome: 'skipped', skip_reason: 'judged_incoherent',
  }]);
  assert.equal(lines.filter((l) => /judged task-tracker:ITEM-1, task-tracker:ITEM-2 not one initiative/.test(l)).length, 1);
});

test('a_preview_records_no_veto', async () => {
  proposals = { ok: true, candidates: [], vetoed: [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], prerequisites: [], reason: 'Unrelated.' }], dropped: 0, cost_usd: null };
  await pass({ preview: true });
  assert.deepEqual(records(), []);
});

test('the_composer_is_given_a_way_to_key_a_set_and_the_keys_already_researched', async () => {
  jobs = [{ id: 'jb_00000000000a', kind: 'research', repo: 'acme/admin', status: 'declined', ticket_refs: full('ITEM-1', 'ITEM-2'), input_key: keyOf('ITEM-1', 'ITEM-2') }];
  await pass();
  const [input] = asked;
  assert.equal(input.evaluated[0].key, keyOf('ITEM-1', 'ITEM-2'));
  assert.equal(input.keyOf(input.tasks.filter((t) => ['ITEM-1', 'ITEM-2'].includes(t.own_ref)), []), keyOf('ITEM-1', 'ITEM-2'));
});

test('a_veto_naming_a_task_the_composer_was_not_given_is_logged_and_not_recorded', async () => {
  proposals = { ok: true, candidates: [], vetoed: [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-404'], prerequisites: ['task-tracker:ITEM-405'], reason: 'Unrelated.' }], dropped: 0, cost_usd: 0.02 };
  await pass();
  assert.deepEqual(records(), []);
  assert.equal(lines.filter((l) => /ITEM-404/.test(l)).length, 1);
});

test('the_composer_is_given_every_key_already_researched_not_only_those_in_the_prompt', async () => {
  const many = Array.from({ length: settings.proposer.max_evaluated_in_prompt + 2 }, (_, n) => ({
    id: `jb_${String(n).padStart(12, '0')}`, kind: 'research', repo: 'acme/admin', status: 'planned', ticket_refs: full('ITEM-9'), input_key: String(n).padStart(64, '0'),
  }));
  jobs = many;
  await pass();
  const [input] = asked;
  assert.equal(input.evaluated.length, settings.proposer.max_evaluated_in_prompt);
  assert.deepEqual([...input.researchedKeys].sort(), many.map((job) => job.input_key).sort());
});

test('a_veto_that_could_not_be_recorded_is_forgotten_so_it_is_reviewed_again', async () => {
  proposals = { ok: true, candidates: [], vetoed: [{ tasks: ['task-tracker:ITEM-1', 'task-tracker:ITEM-2'], prerequisites: [], reason: 'Unrelated.' }], dropped: 0, cost_usd: null };
  const forgotten = [];
  const down = { ...client, async request() { throw Object.assign(new Error('down'), { code: 'ECONNREFUSED' }); } };
  await runProposePass({ client: down, proposer: { ...proposer, forget: (key) => forgotten.push(key) }, settings, now: () => NOW, log: (line) => lines.push(line) });
  assert.deepEqual(forgotten, [keyOf('ITEM-1', 'ITEM-2')]);
  const kept = [];
  await pass({ proposer: { ...proposer, forget: (key) => kept.push(key) } });
  assert.deepEqual(kept, []);
});
