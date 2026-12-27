import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { originOf } from '../web/lib/task_links.js';
import { approvedWords, byImportance, cannotApproveWhy, definitionFrom, nextWords, runWords, scheduleWords, triggerWords } from '../web/lib/scout_words.js';

const none = new URLSearchParams();
const NOW = 1_800_000_000;
const RUN = 'sr_0123456789ab';
const form = (fields) => (name) => ({ name: 'Health', machine: 'desk', path: '~/code', exclude: ' notes, old ,', system_prompt: 'You look.', request: 'What now?', model: 'sonnet', every_hours: '24', projects_max: '3', active_days: '14', tasks_max: '2', scouts_max: '3', by_project: '', ...fields })[name];
const run = (fields) => ({ status: 'done', machine: 'desk', requested_at: NOW - 900, started_at: NOW - 800, ended_at: NOW - 600, note: null, sessions: [], ...fields });

test('every_scout_press_goes_out_with_the_approver_token', () => {
  for (const [method, path] of [['GET', '/v1/scouts'], ['POST', '/v1/scouts'], ['POST', '/v1/scouts/3/run'], ['POST', '/v1/scouts/3/update'], ['GET', '/v1/scout_runs'], ['POST', `/v1/scout_runs/${RUN}/cancel`], ['GET', '/v1/scout_tasks'], ['POST', '/v1/scout_tasks/4/approve']]) {
    const route = resolveApiRoute(method, path, none);
    assert.equal(route.allowed, true, path);
    assert.equal(route.keyRole, 'approver');
    assert.equal(route.upstreamPath, path);
  }
});

test('the_page_cannot_reach_a_workers_source_calls', () => {
  for (const [method, path] of [['POST', '/v1/source_claims'], ['POST', `/v1/scout_runs/${RUN}/finish`], ['POST', `/v1/scout_runs/${RUN}/renew`], ['PUT', `/v1/scout_runs/${RUN}/survey`], ['PUT', `/v1/scout_runs/${RUN}/sessions/1`], ['POST', '/v1/scouts/3/delete'], ['POST', '/v1/scout_tasks/x/approve'], ['GET', '/v1/scout_runs/../jobs/transcript']]) {
    assert.equal(resolveApiRoute(method, path, none).allowed, false, path);
  }
});

test('a_filled_form_becomes_the_definition_the_service_takes', () => {
  const { definition } = definitionFrom(form({}), true);
  assert.deepEqual(definition.exclude, ['notes', 'old']);
  assert.deepEqual([definition.every_hours, definition.projects_max, definition.enabled], [24, 3, true]);
  const byHand = definitionFrom(form({ path: ' ', every_hours: '' }), false).definition;
  assert.deepEqual([byHand.path, byHand.every_hours, byHand.enabled], [null, null, false]);
});

test('a_project_scout_leaves_where_when_and_what_for_to_the_list', () => {
  const { definition } = definitionFrom(form({ by_project: 'yes', machine: '' }), true, { intentions: ['security'], events: ['commit'] });
  assert.deepEqual([definition.by_project, definition.machine, definition.path, definition.exclude, definition.every_hours, definition.intentions, definition.events], [true, '', null, [], null, [], []]);
});

test('the_page_reaches_the_project_list_and_its_two_presses', () => {
  for (const [method, path] of [['GET', '/v1/projects'], ['POST', '/v1/projects/change']]) assert.equal(resolveApiRoute(method, path, none).upstreamPath, path);
  for (const [method, path] of [['POST', '/v1/projects'], ['GET', '/v1/projects/change'], ['POST', '/v1/projects/remove']]) assert.equal(resolveApiRoute(method, path, none).allowed, false, path);
});

test('a_form_that_cannot_work_says_why', () => {
  for (const fields of [{ name: ' ' }, { request: '' }, { path: 'code' }, { tasks_max: '0' }, { projects_max: 'x' }]) assert.ok(definitionFrom(form(fields), true).problem, JSON.stringify(fields));
});

test('every_shipped_preset_is_a_whole_definition_but_for_its_machine', () => {
  const presets = JSON.parse(readFileSync(new URL('../config.json', import.meta.url))).page.scout_presets;
  const known = JSON.parse(readFileSync(new URL('../../queue_service/config.json', import.meta.url))).scouts;
  for (const preset of presets) {
    const filled = definitionFrom((name) => String({ scouts_max: 3, ...preset, machine: 'desk', path: preset.path || '', every_hours: preset.every_hours || '', exclude: (preset.exclude || []).join(','), by_project: preset.by_project ? 'yes' : '' }[name]), true, preset);
    assert.equal(filled.problem, undefined);
    assert.deepEqual(filled.definition.intentions.filter((key) => !known.intentions.some((entry) => entry.key === key)), []);
    assert.deepEqual(filled.definition.events.filter((key) => !known.events.includes(key)), []);
  }
  assert.ok(presets[0].by_project);
});

test('schedules_and_states_read_as_plain_words', () => {
  assert.deepEqual([null, 1, 6, 24, 72].map(scheduleWords), ['Only when you press Run now', 'Every hour', 'Every 6 hours', 'Every day', 'Every 3 days']);
  assert.match(runWords(run({ sessions: [{ accepted: ['SC-1', 'SC-2'] }] }), NOW).text, /^Proposed 2 tasks/);
  assert.match(runWords(run({ status: 'failed', note: 'No folder.' }), NOW).text, /^Failed .*No folder\.$/);
  const agent = { enabled: true, machine: 'desk', waiting: 12, held_back: true, next_run_at: NOW + 60, last_run: null };
  assert.match(nextWords(agent, NOW), /12 of its tasks wait on you/);
  assert.equal(nextWords({ ...agent, enabled: false }, NOW), 'Paused');
});

test('a_task_that_could_never_run_says_why_and_one_that_can_does_not', () => {
  assert.match(cannotApproveWhy({ repo: null, machines: [] }), /no repository/);
  assert.match(cannotApproveWhy({ repo: 'acme/web', machines: [] }), /No machine holds acme\/web/);
  assert.equal(cannotApproveWhy({ repo: 'acme/web', machines: ['buildbox'] }), null);
});

test('an_approval_whose_job_is_held_says_so_and_why', () => {
  assert.match(approvedWords({ job: { status: 'queued' } }), /^Approved\. An agent starts/);
  const held = approvedWords({ job: { status: 'held', preflight: { reason: 'Review a possible request for CI configuration.' } } });
  assert.match(held, /held for you.*CI configuration/);
});

test('a_job_from_a_scout_says_so_and_has_no_source_to_close_it_in', () => {
  const origin = originOf({ task_ref: 'scouts:SC-3', source: 'ui-approver' }, { 'task-tracker': 'Task Tracker' });
  assert.deepEqual(origin, { sourceId: null, ref: 'SC-3', label: 'Scout, SC-3' });
});

test('a_film_goes_out_as_a_video_and_nothing_else_does', () => {
  for (const path of ['/v1/films/research_plan/jb_0123456789ab-1/video']) assert.equal(resolveApiRoute('GET', path, none).upstreamPath, path);
  for (const path of ['/v1/films/research_plan/SC-3/video', '/v1/films/scout_task/jb_0123456789ab-1/video', '/v1/films/research_plan/jb_0123456789ab/video']) assert.equal(resolveApiRoute('GET', path, none).allowed, false, path);
  const route = resolveApiRoute('GET', '/v1/films/scout_task/SC-3/video', none);
  assert.deepEqual([route.allowed, route.video, route.keyRole], [true, true, 'approver']);
  assert.equal(resolveApiRoute('GET', '/v1/scout_tasks', none).video, false);
  for (const [method, path] of [['PUT', '/v1/films/scout_task/SC-3/video'], ['GET', '/v1/films/scout_task/..%2F3/video'], ['POST', '/v1/scout_signals']]) assert.equal(resolveApiRoute(method, path, none).allowed, false, path);
});

test('critical_tasks_come_first_and_an_event_run_says_what_woke_it', () => {
  assert.deepEqual(byImportance([{ n: 3 }, { n: 1, importance: 'critical' }, { n: 2, importance: 'high' }, { n: 4 }]).map((task) => task.n), [1, 2, 4, 3]);
  assert.equal(triggerWords({ kind: 'commit', repo: 'acme/web' }), 'New commits in web');
  assert.equal(triggerWords(null), '');
});

