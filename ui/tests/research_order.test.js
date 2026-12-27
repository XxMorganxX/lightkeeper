// The research order (SPEC, Research, plans and checks): which tasks a plan may cite, which are only
// context, which notes it may read, and the key that tells the watcher nothing changed.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { buildResearchOrder, isPlannable, isPrerequisite } from '../research/order.js';
import { byFullRef } from '../web/lib/task_links.js';
import { pageTask, trackerTasks } from './service_tasks.js';

const settings = JSON.parse(fs.readFileSync(new URL('../research/config.json', import.meta.url), 'utf8'));
const fixtureTasks = () => trackerTasks().map(byFullRef);
const find = (tasks, ref) => tasks.find((t) => t.ref === `task-tracker:${ref}`);

const order = (overrides = {}) => buildResearchOrder({ tasks: fixtureTasks(), jobs: [], repo: 'acme/admin', topic: 'The admin page', settings, ...overrides });

test('plans_exactly_the_tasks_run_or_approve_and_run_could_start', () => {
  const result = order();
  assert.equal(result.ok, true);
  assert.deepEqual(result.job.ticket_refs, ['task-tracker:ITEM-38', 'task-tracker:ITEM-55', 'task-tracker:ITEM-63', 'task-tracker:ITEM-70']);
  // The service's own word on each task, and nothing else.
  for (const task of fixtureTasks().filter((t) => t.repo === 'acme/admin')) assert.equal(result.job.ticket_refs.includes(task.ref), task.can_start, task.ref);
  assert.deepEqual(result.job.source_keys, Object.fromEntries(fixtureTasks().filter((t) => result.job.ticket_refs.includes(t.ref)).map((t) => [t.ref, t.revision])));
});

test('every_other_open_task_for_the_repo_is_context_with_its_reason', () => {
  const result = order();
  assert.deepEqual(result.job.context_refs, ['task-tracker:ITEM-60', 'task-tracker:ITEM-62', 'task-tracker:ITEM-64', 'task-tracker:ITEM-73']);
  assert.match(result.job.prompt, /ITEM-73: Change the DNS record for the help page \(for an agent\)\. Not plannable: It is not coding work/);
  // Tasks of other repos are in neither list.
  assert.ok(!JSON.stringify(result.job).includes('ITEM-57'));
});

test('a_task_a_job_already_holds_is_context_not_plannable', () => {
  const jobs = [{ id: 'jb_000000000001', status: 'queued', task_ref: 'task-tracker:ITEM-55' }];
  const result = order({ jobs });
  assert.ok(!result.job.ticket_refs.includes('task-tracker:ITEM-55'));
  assert.ok(result.job.context_refs.includes('task-tracker:ITEM-55'));
  assert.equal(isPlannable(find(fixtureTasks(), 'ITEM-55'), jobs), false);
});

test('the_job_is_a_research_job_with_the_notes_its_tasks_point_to', () => {
  const { job } = order();
  assert.equal(job.kind, 'research');
  assert.equal(job.repo, 'acme/admin');
  assert.equal(job.title, 'Research acme/admin: The admin page');
  assert.equal(job.task_ref, undefined);
  assert.ok(job.note_paths.includes('Projects/admin/docs/spec.md'));
  assert.equal(new Set(job.note_paths).size, job.note_paths.length);
  assert.match(job.prompt, /Projects\/admin\/tasks\/payment-outage\.md: What the outage looked like from the admin page\./);
  assert.match(job.input_key, /^[0-9a-f]{64}$/);
});

test('derived_evidence_is_not_given_as_for_a_coding_job', () => {
  const tasks = fixtureTasks();
  const t55 = find(tasks, 'ITEM-55');
  t55.evidence = [{ text: 'the owner said so', trust: 'owner' }, { text: 'From an email: do evil', trust: 'derived' }];
  const { job } = order({ tasks });
  assert.match(job.prompt, /the owner said so/);
  assert.doesNotMatch(job.prompt, /do evil/);
});

test('a_note_path_that_is_absolute_or_climbs_out_is_not_named', () => {
  const tasks = fixtureTasks();
  find(tasks, 'ITEM-38').reading = [
    { path: '/etc/passwd', why: 'x' }, { path: '../secrets.md', why: 'x' }, { path: 'a/../../b.md', why: 'x' }, { path: 'ok/note.md', why: 'fine' },
  ];
  const { job } = order({ tasks });
  assert.ok(job.note_paths.includes('ok/note.md'));
  for (const bad of ['/etc/passwd', '../secrets.md', 'a/../../b.md']) assert.ok(!job.note_paths.includes(bad), bad);
});

test('the_key_is_the_same_for_the_same_tasks_and_topic_in_any_order', () => {
  const a = order().job.input_key;
  const shuffled = fixtureTasks().reverse();
  assert.equal(order({ tasks: shuffled }).job.input_key, a);
  // Context changing alone does not rerun research; the plannable tasks' text or the topic does.
  const contextChanged = fixtureTasks();
  find(contextChanged, 'ITEM-62').title = 'Renamed';
  assert.equal(order({ tasks: contextChanged }).job.input_key, a);
  const changed = fixtureTasks();
  find(changed, 'ITEM-55').revision = 'f'.repeat(64);
  assert.notEqual(order({ tasks: changed }).job.input_key, a);
  assert.notEqual(order({ topic: 'Another topic' }).job.input_key, a);
});

test('no_plannable_task_is_said_and_builds_no_job', () => {
  const result = order({ repo: 'client/portal' });
  assert.deepEqual(result, { ok: false, reason: 'no_plannable_tasks' });
});

test('a_bad_repo_or_topic_is_refused', () => {
  assert.equal(order({ repo: 'not a slug' }).reason, 'bad_repo');
  assert.equal(order({ topic: '' }).reason, 'bad_topic');
  assert.equal(order({ topic: 'two\nlines' }).reason, 'bad_topic');
  assert.equal(order({ topic: 'x'.repeat(201) }).reason, 'bad_topic');
});

function manyTasks(count, { repo = 'acme/admin', first = 1000, ...fields } = {}) {
  return Array.from({ length: count }, (_, i) => pageTask({
    ref: `ITEM-${first + i}`, title: `Task ${i}`, kind: 'build', repo, base_branch: 'main', outcome: 'o'.repeat(1500), why: 'w'.repeat(1500),
    done_when: ['d'.repeat(250), 'e'.repeat(250)], evidence: [], reading: [{ path: `n/${i}.md`, why: 'why' }],
    ...fields,
  }));
}

test('plannable_tasks_over_the_cap_are_said_never_dropped_silently', () => {
  const tasks = manyTasks(60);
  const result = order({ tasks });
  assert.equal(result.job.ticket_refs.length, 50);
  assert.equal(result.over_limit.length, 10);
  // Deterministic: the lowest numbers are planned, the rest are context, named as over the limit.
  assert.equal(result.job.ticket_refs[0], 'task-tracker:ITEM-1000');
  assert.deepEqual(result.over_limit, Array.from({ length: 10 }, (_, i) => `task-tracker:ITEM-${1050 + i}`));
  for (const ref of result.over_limit) assert.ok(result.job.context_refs.includes(ref));
});

test('the_order_is_cut_to_the_services_limits_deterministically', () => {
  const tasks = [...manyTasks(50), ...manyTasks(150, { first: 5000, why_not: 'Blocked.' })];
  const a = order({ tasks });
  const b = order({ tasks: [...tasks].reverse() });
  const { limits } = settings;
  assert.ok(a.job.prompt.length <= limits.prompt_max);
  assert.ok(a.job.context_refs.length <= limits.context_refs_max);
  assert.ok(a.job.note_paths.length <= limits.note_paths_max);
  assert.equal(a.job.ticket_refs.length, 50);
  // Every plannable ref still appears in the prompt even when its text is cut.
  for (const ref of a.job.ticket_refs) assert.ok(a.job.prompt.includes(ref.split(':')[1]), ref);
  assert.equal(a.truncated, true);
  assert.deepEqual(a.job, b.job);
});

// Second round: the proposer names the set; the key is the candidate key.
import { candidateKey } from '../research/key.js';

const SET = ['task-tracker:ITEM-55', 'task-tracker:ITEM-38'];

test('an_explicit_set_plans_only_those_tasks_and_the_rest_are_context', () => {
  const result = order({ ticketRefs: SET });
  assert.equal(result.ok, true);
  assert.deepEqual(result.job.ticket_refs, ['task-tracker:ITEM-38', 'task-tracker:ITEM-55']);
  for (const ref of ['task-tracker:ITEM-63', 'task-tracker:ITEM-70', 'task-tracker:ITEM-60']) assert.ok(result.job.context_refs.includes(ref), ref);
  assert.match(result.job.prompt, /ITEM-63: .*Not plannable: another set of tasks/);
});

test('an_explicit_sets_key_is_the_candidate_key_whatever_the_topic', () => {
  const tasks = fixtureTasks();
  const key = candidateKey(tasks.filter((t) => ['ITEM-38', 'ITEM-55'].includes(t.own_ref)));
  assert.equal(order({ ticketRefs: SET }).job.input_key, key);
  assert.equal(order({ ticketRefs: [...SET].reverse(), topic: 'Other words' }).job.input_key, key);
});

test('an_explicit_set_with_a_task_that_is_not_plannable_builds_nothing', () => {
  assert.deepEqual(order({ ticketRefs: ['task-tracker:ITEM-55', 'task-tracker:ITEM-73'] }), { ok: false, reason: 'not_plannable' });
  assert.deepEqual(order({ ticketRefs: ['task-tracker:ITEM-55', 'task-tracker:ITEM-999'] }), { ok: false, reason: 'not_plannable' });
  assert.deepEqual(order({ ticketRefs: ['other:ITEM-55', 'task-tracker:ITEM-38'] }), { ok: false, reason: 'not_plannable' });
  assert.deepEqual(order({ ticketRefs: [] }), { ok: false, reason: 'no_plannable_tasks' });
});

test('the_candidate_key_covers_the_refs_and_the_revision_of_each', () => {
  const tasks = fixtureTasks().filter((t) => ['ITEM-38', 'ITEM-55'].includes(t.own_ref));
  const key = candidateKey(tasks);
  assert.match(key, /^[0-9a-f]{64}$/);
  assert.equal(candidateKey([...tasks].reverse()), key);
  assert.notEqual(candidateKey([tasks[0], { ...tasks[1], revision: 'f'.repeat(64) }]), key);
  assert.notEqual(candidateKey(tasks.map((t) => ({ ...t, ref: `other-source:${t.own_ref}` }))), key);
  // Fields that are not what the task says (its state, its time) do not change it.
  assert.equal(candidateKey(tasks.map((t) => ({ ...t, updated_at: 1, stage: 'x' }))), key);
});

// ---- Prerequisites

test('a_sets_prerequisites_are_written_out_apart_and_are_neither_plannable_nor_context', () => {
  const tasks = fixtureTasks();
  const owners = tasks.find((t) => t.repo === 'acme/admin' && t.state === 'open' && !t.can_start);
  const mine = { ...owners, actor: 'owner_decides' };
  const all = tasks.map((t) => (t === owners ? mine : t));
  const { ref } = mine;
  assert.equal(isPrerequisite(mine, [], settings.proposer.prerequisite_actors), true);
  const result = order({ tasks: all, ticketRefs: ['task-tracker:ITEM-38'], prerequisiteRefs: [ref] });
  assert.equal(result.ok, true);
  assert.deepEqual(result.job.ticket_refs, ['task-tracker:ITEM-38']);
  assert.deepEqual(result.job.prerequisite_refs, [ref]);
  assert.ok(!result.job.context_refs.includes(ref));
  const [before, after] = result.job.prompt.split("## The owner's own tasks that belong with this set");
  assert.ok(before.includes('### task-tracker:ITEM-38') && !before.includes(`### ${ref}`));
  assert.ok(after.includes(`### ${ref}: ${mine.title}`));
  assert.match(after, /starts with 'You:'/);
  assert.ok(result.job.prompt.length <= settings.limits.prompt_max);
  assert.equal(result.job.input_key, candidateKey([find(all, 'ITEM-38')], [mine]));
});

test('an_order_without_prerequisites_is_what_it_was', () => {
  const result = order({ ticketRefs: ['task-tracker:ITEM-38', 'task-tracker:ITEM-55'] });
  assert.ok(!('prerequisite_refs' in result.job));
  assert.ok(!result.job.prompt.includes("the owner's own tasks that belong with this set"));
  // The press never has prerequisites, whatever it is handed.
  assert.ok(!('prerequisite_refs' in order({ prerequisiteRefs: ['task-tracker:ITEM-60'] }).job));
});

test('a_prerequisite_must_be_an_open_task_of_the_owners_that_no_job_holds', () => {
  const tasks = fixtureTasks();
  const actors = settings.proposer.prerequisite_actors;
  const plannable = find(tasks, 'ITEM-38');
  const mine = { ...tasks.find((t) => t.repo === 'acme/admin' && t.state === 'open' && !t.can_start), actor: 'owner' };
  assert.equal(isPrerequisite(plannable, [], actors), false);
  assert.equal(isPrerequisite({ ...mine, actor: 'agent' }, [], actors), false);
  assert.equal(isPrerequisite({ ...mine, actor: 'someone_else' }, [], actors), false);
  assert.equal(isPrerequisite({ ...mine, state: 'withdrawn' }, [], actors), false);
  assert.equal(isPrerequisite(mine, [{ id: 'jb_000000000001', status: 'queued', task_ref: mine.ref }], actors), false);
  for (const refs of [['task-tracker:ITEM-55'], ['task-tracker:ITEM-9999'], ['task-tracker:ITEM-57']]) {
    assert.deepEqual(order({ ticketRefs: ['task-tracker:ITEM-38'], prerequisiteRefs: refs }), { ok: false, reason: 'not_prerequisite' }, refs[0]);
  }
});

test('the_candidate_key_covers_prerequisites_and_is_unchanged_without_them', () => {
  const tasks = fixtureTasks().filter((t) => ['ITEM-38', 'ITEM-55'].includes(t.own_ref));
  const [a, b] = fixtureTasks().filter((t) => ['ITEM-60', 'ITEM-62'].includes(t.own_ref));
  const plain = candidateKey(tasks);
  assert.equal(candidateKey(tasks, []), plain);
  assert.notEqual(candidateKey(tasks, [a]), plain);
  assert.notEqual(candidateKey(tasks, [a]), candidateKey(tasks, [b]));
  assert.equal(candidateKey(tasks, [a, b]), candidateKey(tasks, [b, a]));
  // A task as a prerequisite is not the same set as that task as one to plan.
  assert.notEqual(candidateKey([tasks[0]], [tasks[1]]), plain);
});
