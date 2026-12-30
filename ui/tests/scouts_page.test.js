// The Scouts page as it is pressed. A redraw keeps the button already shown and its first
// listener (web/lib/reconcile.js), so a button whose meaning changes must become another button.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { Node } from './tiny_dom.js';

document.getElementById('scout-form').elements = Object.fromEntries(['preset', 'by_project', 'name', 'machine', 'path', 'exclude', 'system_prompt', 'request', 'model', 'every_hours', 'projects_max', 'active_days', 'tasks_max', 'scouts_max'].map((name) => [name, new Node('input')]));
const { createScouts } = await import('../web/lib/scouts_page.js');

const all = (node) => [node, ...node.childNodes.flatMap(all)];
const buttons = (id) => all(document.getElementById(id)).filter((node) => node.nodeName === 'BUTTON');
const find = (id, text) => buttons(id).find((node) => node.textContent === text);
const press = async (id, text) => {
  const node = find(id, text);
  assert.ok(node, `no "${text}" among ${buttons(id).map((one) => one.textContent)}`);
  for (const listener of node.listeners.click) listener();
  await new Promise((resolve) => setTimeout(resolve, 5));
};

function setUp() {
  // A new page: nothing shown, so no listener of an earlier test's page is kept.
  for (const id of ['scout-tasks', 'scout-cards', 'project-list', 'scout-start', 'scout-pages', 'scout-filters']) document.getElementById(id).replaceChildren();
  const calls = [];
  const watched = [];
  const research = { list: () => watched, busy: () => false, eligible: (repo) => (repo === 'acme/web' ? 2 : 0), watch: (repo) => calls.push(`watch ${repo}`), unwatch: (repo) => calls.push(`unwatch ${repo}`), open: (repo) => calls.push(`research ${repo}`) };
  const session = { n: 1, project: 'web', accepted: ['SC-1'], refused: [], summary: 'Looked.', cost_usd: 0.4, transcript_bytes: 10 };
  const run = { id: 'sr_0123456789ab', agent_id: 1, agent_name: 'Health', machine: 'desk', status: 'done', requested_at: 1, started_at: 1, ended_at: 2, note: null, survey: [], sessions: [session] };
  const agent = { id: 1, name: 'Health', machine: 'desk', path: null, exclude: [], system_prompt: 's', request: 'What now?', model: 'sonnet', every_hours: 24, projects_max: 3, active_days: 14, tasks_max: 2, enabled: true, waiting: 1, held_back: false, next_run_at: 1, last_run: run };
  const task = { n: 1, ref: 'SC-1', title: 'Fix it', repo: 'acme/web', project: 'web', size: 'small', outcome: 'o', why: 'w', done_when: ['d'], evidence: [], machines: ['buildbox'], state: 'waiting', agent_name: 'Health', created_at: 1, sha: null };
  const project = (key, fields) => ({ key, name: key.split('/')[1], repo: key, folder: key, about: 'It works.', kind: 'software', listed: true, level: null, intentions: ['security', 'user_flow'], machines: ['buildbox'], start: null, last_look: null, next_look_at: null, waiting: 0, held_back: false, ...fields });
  const projects = { reports: [], scout: null, kinds: [{ key: 'agentic', name: 'Agentic system' }, { key: 'software', name: 'Software' }],
    levels: [{ key: 'weekly', name: 'Weekly', every_hours: 168, events: ['commit', 'failed_run'] }, { key: 'off', name: 'Off', every_hours: null, events: [] }],
    projects: [project('acme/web', { start: { level: 'weekly', intentions: ['security'] } }), project('acme/try', { listed: false }), project('acme/old', { level: 'off' })] };
  const page = createScouts({
    api: {
      scouts: async () => ({ agents: [{ ...agent }], limits: { models: ['sonnet'], intentions: [{ key: 'security', name: 'Security', looks_for: 'Ways in.' }, { key: 'user_flow', name: 'User flow', looks_for: 'Dead ends.' }] } }), scoutTasks: async () => [{ ...task }],
      projects: async () => structuredClone(projects), changeProjects: async (changes) => { calls.push(changes); }, addScout: async (definition) => { calls.push(definition); },
      scoutAct: async (id, verb) => { calls.push(verb); if (verb === 'pause') agent.enabled = false; if (verb === 'resume') agent.enabled = true; if (verb === 'run') agent.last_run = { ...run, id: 'sr_aaaaaaaaaaaa', status: 'queued', sessions: [] }; },
      cancelScoutRun: async (id) => { calls.push(`cancel ${id}`); agent.last_run = run; },
      decideScoutTask: async (n, verb) => { calls.push(`${verb} ${n}`); },
      filmVideo: async () => ({}),
    },
    research,
    presets: [{ name: 'Project scout', by_project: true }], machines: () => [], toast: () => {}, onError: (err) => { if (!err.plain) throw err; calls.push(err.plain); }, onJobMade: () => calls.push('board'),
    discuss: { open: (n) => calls.push(`discuss ${n}`), picked: () => 2, ongoing: () => false },
  });
  return { page, calls, watched, agent, task, projects };
}

test('a_button_that_changes_its_words_changes_what_it_does', async () => {
  const { page, calls } = setUp();
  await page.load();
  await press('scout-cards', 'Run now');
  await press('scout-cards', 'Cancel run');
  await press('scout-cards', 'Pause');
  await press('scout-cards', 'Resume');
  assert.deepEqual(calls, ['run', 'cancel sr_aaaaaaaaaaaa', 'pause', 'resume']);
});

test('a_proposal_can_be_talked_through_beside_approve_and_dismiss', async () => {
  const { page, calls, task } = setUp();
  await page.load();
  const row = find('scout-tasks', 'Discuss with an agent').parentNode;
  assert.deepEqual(row.childNodes.map((node) => node.textContent), ['Approve and run', 'Discuss with an agent', 'Dismiss']);
  assert.match(document.getElementById('scout-tasks').textContent, /With 2 details from your discussion/);
  await press('scout-tasks', 'Discuss with an agent');
  assert.deepEqual(calls, ['discuss 1']);
  assert.equal(page.startOf('SC-9'), null);
  page.startOf('SC-1').run();
  await new Promise((done) => setTimeout(done, 5));
  assert.deepEqual(calls.slice(1), ['approve 1', 'board']);
  task.machines = []; // nothing can start it, and it can still be talked through
  await page.load();
  assert.equal(page.startOf('SC-1'), null);
  assert.ok(find('scout-tasks', 'Discuss with an agent'));
});

test('edit_opens_the_agent_as_it_is_now', async () => {
  const { page, agent } = setUp();
  await page.load();
  agent.request = 'Something newer?';
  await page.load();
  await press('scout-cards', 'Edit');
  assert.equal(document.getElementById('scout-form').elements.request.value, 'Something newer?');
});

test('remove_takes_two_presses', async () => {
  const { page, calls } = setUp();
  await page.load();
  await press('scout-cards', 'Remove');
  assert.deepEqual(calls, []);
  await press('scout-cards', 'Press again to remove');
  assert.deepEqual(calls, ['remove']);
});

test('a_task_that_can_no_longer_run_loses_approve_and_keeps_dismiss_meaning_dismiss', async () => {
  const { page, calls, task } = setUp();
  await page.load();
  await press('scout-tasks', 'Approve and run');
  task.machines = [];
  await page.load();
  assert.equal(find('scout-tasks', 'Approve and run'), undefined);
  await press('scout-tasks', 'Dismiss');
  assert.deepEqual(calls, ['approve 1', 'board', 'dismiss 1']);
});

test('a_critical_task_says_why_and_plays_its_film', async () => {
  const { page, task } = setUp();
  Object.assign(task, { importance: 'critical', critical_why: 'Data is lost.', film: { outcome: 'made', seconds: 41.2 } });
  globalThis.URL.createObjectURL = () => 'blob:film';
  await page.load();
  assert.match(document.getElementById('scout-tasks').textContent, /CriticalSC-1|Critical/);
  assert.match(document.getElementById('scout-tasks').textContent, /Data is lost\./);
  await press('scout-tasks', 'Watch the video, 41 seconds');
  const video = all(document.getElementById('scout-tasks')).find((node) => node.nodeName === 'VIDEO');
  assert.equal(video.getAttribute('src'), 'blob:film');
});

test('a_film_that_was_skipped_says_why', async () => {
  const { page, task } = setUp();
  task.film = { outcome: 'skipped', note: 'Codex is signed out on this machine' };
  await page.load();
  assert.match(document.getElementById('scout-tasks').textContent, /No video: Codex is signed out/);
});

// ---------- the project list ----------

const inList = (match) => all(document.getElementById('project-list')).filter(match);
const pick = async (label, value) => {
  const node = inList((one) => one.nodeName === 'SELECT' && one.getAttribute('aria-label') === label)[0];
  node.value = value;
  for (const listener of node.listeners.change) listener({ target: node });
  await new Promise((resolve) => setTimeout(resolve, 5));
};

test('one_press_places_what_is_suggested_and_starts_the_scout', async () => {
  const { page, calls } = setUp();
  await page.load();
  assert.match(document.getElementById('scout-start').textContent, /Weekly: web\./);
  await press('scout-start', 'Start the project scout');
  assert.deepEqual(calls, [[{ key: 'acme/web', level: 'weekly', intentions: ['security'] }], { name: 'Project scout', by_project: true, enabled: true }]);
});

test('a_project_moves_by_its_select_and_a_one_off_joins_by_a_press', async () => {
  const { page, calls } = setUp();
  await page.show('unplaced');
  await pick('How often scouts look at web', 'weekly');
  await press('project-list', 'Add to the list');
  assert.deepEqual(calls, [[{ key: 'acme/web', level: 'weekly' }], [{ key: 'acme/try', listed: true }]]);
});

test('what_a_refused_press_changed_on_screen_goes_back_to_what_is_true', async () => {
  const { page, calls, projects } = setUp();
  projects.projects[2].intentions = ['security'];
  await page.show('off');
  const box = inList((one) => one.nodeName === 'INPUT' && one.parentNode.textContent === 'Security')[0];
  box.checked = false;
  for (const listener of box.listeners.change) listener({ target: box });
  await new Promise((resolve) => setTimeout(resolve, 5));
  assert.match(calls[0], /at least one thing/);
  assert.equal(box.checked, true);
});

test('look_now_is_there_once_a_scout_is_and_names_the_project', async () => {
  const { page, calls, projects } = setUp();
  await page.show('unplaced');
  assert.equal(find('project-list', 'Look now'), undefined);
  projects.scout = { id: 4, name: 'Project scout', enabled: true };
  await page.load();
  await press('project-list', 'Look now');
  assert.deepEqual(calls, ['run']);
});

const parts = () => ['scout-tasks-part', 'scout-projects-part', 'scout-cards-part', 'scout-folder-part'].map((id) => document.getElementById(id).hidden);

test('each_tab_shows_only_what_belongs_to_it', async () => {
  const { page } = setUp();
  await page.show('projects');
  assert.match(document.getElementById('project-list').textContent, /old/);
  assert.match(document.getElementById('project-list').textContent, /web/);
  assert.deepEqual(parts(), [true, false, true, true]);
  await page.show('setup');
  assert.deepEqual(parts(), [true, true, false, false]);
});

test('no_tab_asked_for_opens_what_waits_on_you_and_an_old_address_opens_the_projects', async () => {
  const { page, task } = setUp();
  await page.show(null);
  assert.deepEqual(parts(), [false, true, true, true]);
  assert.match(document.getElementById('scout-pages').textContent, /Proposed tasks1Projects2/);
  task.state = 'dismissed';
  await page.show('weekly');
  assert.deepEqual(parts(), [true, false, true, true]);
});

test('research_is_watched_and_started_from_a_project_with_no_scout_registered', async () => {
  const { page, calls, watched } = setUp();
  watched.push({ id: 1, repo: 'acme/elsewhere', topic: '' });
  await page.show('projects');
  const list = document.getElementById('project-list');
  assert.match(list.textContent, /2 tasks could be researched/);
  assert.match(list.textContent, /Also watched for research.*acme\/elsewhere/);
  const box = inList((one) => one.getAttribute('aria-label') === 'Research watches web')[0];
  box.checked = true;
  for (const listener of box.listeners.change) listener({ target: box });
  await press('project-list', 'Research…');
  assert.deepEqual(calls, ['watch acme/web', 'research acme/web']);
});

test('the status light beside the project name follows the latest scout run', async () => {
  const { page, projects } = setUp();
  const project = projects.projects[0];
  project.level = 'weekly';
  await page.show('weekly');
  const light = () => inList(node => node.getAttribute('class') === 'project-title')[0].childNodes[1];
  assert.equal(light().getAttribute('class'), 'dot');
  assert.equal(light().getAttribute('data-state'), 'off');
  for (const [status, state] of [['queued', 'lamp'], ['running', 'lamp'], ['done', 'on'], ['failed', 'bad'], ['cancelled', 'off']]) {
    project.last_look = { status, machine: 'buildbox', requested_at: 1 };
    await page.load();
    assert.equal(light().getAttribute('data-state'), state);
  }
});
