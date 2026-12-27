// Activity's records: what counts as a run, on which day, and under which project.
import test from 'node:test';
import assert from 'node:assert/strict';
import { SCOUT_RUNS_LISTED, activityModel, findProject, nextRun } from '../web/lib/activity.js';

const DAY = 86400;
// Midday, so that a few hours either way stay on the same local day.
const now = Math.floor(new Date(2026, 11, 14, 12).getTime() / 1000);
const job = (id, status, extra = {}) => ({ id, title: id, status, updated_at: now - 3600, repo: 'octo/web', ...extra });
const event = (kind, ts, seq = ts) => ({ kind, ts, seq });
const scout = (id, extra = {}) => ({ id, agent_name: 'Project scout', machine: 'buildbox', status: 'done', project: 'octo/web', intentions: ['security'], requested_at: now - 7200, started_at: now - 7200, ended_at: now - 7000, note: null, sessions: [{ n: 1, project: 'web', accepted: ['SC-1', 'SC-2'], refused: [] }], ...extra });
const entry = (repo, extra = {}) => ({ repo, name: repo.split('/')[1], folder: repo.split('/')[1], next_look_at: null, held_back: false, waiting: 0, ...extra });
const input = { tasks: [], jobs: [], eventsByJob: new Map(), scoutRuns: [], registry: [entry('octo/web')], intentionName: key => ({ security: 'Security' })[key] || key, now, days: 7 };
const model = options => activityModel({ ...input, ...options });
const web = options => findProject(model(options).projects, 'web');
const lane = (project, key) => project.strip.find(one => one.key === key).days;

test('coding, research and scout runs of one repo are one project', () => {
  const project = web({ jobs: [job('code', 'merged'), job('plan', 'planned', { kind: 'research' }), job('part', 'merged', { parent_job: 'plan' })], scoutRuns: [scout('sr_1')] });
  assert.equal(model({ jobs: [job('code', 'merged')], scoutRuns: [scout('sr_1')] }).projects.length, 1);
  assert.deepEqual(project.runs.map(run => [run.key, run.lane, run.title, run.result]).sort(), [
    ['code', 'coding', 'code', 'Merged'], ['part', 'coding', 'part', 'Merged'],
    ['plan', 'research', 'plan', '1 of 1 run accepted'], ['sr_1', 'scouts', 'Security scout', 'Proposed 2 tasks'],
  ]);
  assert.equal(project.accepted, 2);
});

test('a day is marked by the attempts that started on it, and failed when one failed, even if a retry merged', () => {
  const eventsByJob = new Map([['code', [event('run.started', now - 2 * DAY), event('run.failed', now - 2 * DAY + 60), event('run.started', now - DAY), event('run.ready', now - DAY + 600)]]]);
  const project = web({ jobs: [job('code', 'merged')], eventsByJob });
  const days = lane(project, 'coding');
  assert.deepEqual(days.map(day => [day.runs, day.failed]), [[0, 0], [0, 0], [0, 0], [0, 0], [1, 1], [1, 0], [0, 0]]);
  assert.equal(project.failed, 0);
  assert.equal(project.runs[0].took, 660);
});

test('the range sets the totals and the runs listed, and the seven days stay', () => {
  const jobs = [job('new', 'merged'), job('old', 'failed', { updated_at: now - 14 * DAY })];
  assert.deepEqual([web({ jobs }).failed, web({ jobs }).runs.length], [0, 1]);
  for (const days of [30, null]) {
    const project = web({ jobs, days });
    assert.deepEqual([project.failed, project.runs.length, lane(project, 'coding').length], [1, 2, 7]);
  }
});

test('a failed scout counts as failed, once in the totals however many projects it read', () => {
  const run = scout('sr_1', { project: null, agent_name: 'Health', status: 'failed', sessions: ['web', 'api'].map((project, n) => ({ n, project, accepted: [], refused: [] })) });
  const all = model({ scoutRuns: [run], registry: [entry('octo/web'), entry('octo/api')] });
  assert.deepEqual(all.projects.map(one => [one.name, one.failed, one.runs[0].title]), [['api', 1, 'Health'], ['web', 1, 'Health']]);
  assert.equal(all.total.figures.failed, 1);
  assert.equal(all.total.days.at(-1).failed, 1);
});

test('one kind of run leaves the others out of the days, the totals and the list', () => {
  const jobs = [job('code', 'failed'), job('plan', 'failed', { kind: 'research' })];
  const only = model({ jobs, scoutRuns: [scout('sr_1')], lane: 'research' });
  assert.deepEqual(only.projects[0].runs.map(run => run.key), ['plan']);
  assert.equal(only.total.figures.failed, 1);
  assert.ok(lane(only.projects[0], 'coding').every(day => !day.runs && !day.failed));
  assert.deepEqual(model({ jobs: [job('code', 'merged')], lane: 'scouts' }).projects, []);
});

test('a reported plan is a run that ended and open work that waits', () => {
  const project = web({ jobs: [job('plan', 'reported', { kind: 'research' })] });
  assert.deepEqual([project.runs[0].result, project.openCount], ['Plan waiting', 1]);
});

test('the next run says only what is known', () => {
  const next = (entries, extra = {}) => nextRun({ jobs: [], entries, watched: false, ...extra }, now).text;
  assert.equal(next([entry('octo/web', { next_look_at: now + DAY })]), 'Scouts tomorrow');
  assert.equal(next([entry('octo/web', { next_look_at: now - 5 })]), 'Scouts due');
  assert.equal(next([entry('octo/web', { next_look_at: now + DAY, held_back: true, waiting: 4 })]), 'Scouts held');
  assert.equal(next([], { watched: true }), 'Research watching');
  assert.equal(next([entry('octo/web', { next_look_at: now + DAY })], { jobs: [job('q', 'queued')] }), '1 queued');
  assert.equal(next([entry('octo/web')]), '');
});

test('a project with nothing open, run or due is no row', () => {
  assert.deepEqual(model({ registry: [entry('octo/web'), entry('octo/quiet')], jobs: [job('code', 'merged')] }).projects.map(one => one.name), ['web']);
  assert.deepEqual(model({ watches: [{ repo: 'octo/quiet' }] }).projects.map(one => one.name), ['octo/quiet']);
});

test('live projects come first, and a search keeps the runs it found', () => {
  const jobs = [job('older', 'merged', { repo: 'octo/api' }), job('busy', 'running'), job('Fix login', 'merged', { repo: 'octo/api' })];
  const registry = [entry('octo/web'), entry('octo/api')];
  assert.deepEqual(model({ jobs, registry }).projects.map(one => [one.name, one.last === 'Running now']), [['web', true], ['api', false]]);
  const [found, ...others] = model({ jobs, registry, query: 'LOGIN' }).projects;
  assert.deepEqual([found.name, found.runs.map(run => run.key), others], ['api', ['Fix login'], []]);
  assert.equal(model({ jobs, registry, query: 'api' }).projects[0].runs.length, 2);
});

test('it says from when scout runs are listed once the service has cut the list', () => {
  const runs = count => Array.from({ length: count }, (_, n) => scout('sr_' + n, { requested_at: now - n * 3600 }));
  assert.equal(model({ scoutRuns: runs(5) }).listedSince, null);
  assert.equal(model({ scoutRuns: runs(SCOUT_RUNS_LISTED) }).listedSince, now - (SCOUT_RUNS_LISTED - 1) * 3600);
});

test('a project of one repo is called what Scouts calls it, and is found by either name', () => {
  const task = (ref, repo) => ({ ref, state: 'open', title: ref, project: 'shop', repo, actor: 'agent', stage: 'approved', links: [] });
  const registry = [entry('octo/shopfront', { name: 'Shop App' })];
  const { projects } = model({ tasks: [task('dev:ITEM-1', 'octo/shopfront')], registry });
  assert.deepEqual(projects.map(one => [one.name, one.label]), [['shop', 'Shop App']]);
  assert.equal(findProject(projects, 'shop app'), findProject(projects, 'shop'));
  assert.equal(model({ tasks: [task('dev:ITEM-1', 'octo/shopfront')], registry, query: 'Shop App' }).projects.length, 1);
  assert.equal(model({ tasks: [task('dev:ITEM-1', 'octo/shopfront'), task('dev:ITEM-2', 'octo/other')], registry }).projects[0].label, 'shop');
});

test('a project is found by its name or by a repo, whatever the case', () => {
  const { projects } = model({ jobs: [job('code', 'merged')] });
  assert.equal(findProject(projects, 'WEB'), projects[0]);
  assert.equal(findProject(projects, 'Octo/Web'), projects[0]);
  assert.equal(findProject(projects, 'other'), null);
});
