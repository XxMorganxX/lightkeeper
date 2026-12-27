// The words of the project list (web/lib/project_words.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { firstPage, levelWords, pageOf, pageWords, pages, reportWords, standing, suggested, suggestedWords } from '../web/lib/project_words.js';

const LEVELS = [{ key: 'weekly', name: 'Weekly', every_hours: 168, events: ['commit', 'failed_run', 'signal'] }, { key: 'monthly', name: 'Monthly', every_hours: 720, events: ['failed_run'] }, { key: 'off', name: 'Off', every_hours: null, events: [] }];
const project = (fields) => ({ key: 'a/b', name: 'B', repo: 'a/b', listed: true, level: 'weekly', machines: ['buildbox'], start: null, last_look: null, next_look_at: 100, waiting: 0, ...fields });
const SCOUT = { id: 1, enabled: true };

test('a_level_says_how_often_and_what_else_wakes_it', () => {
  assert.equal(levelWords(LEVELS[0]), 'Every 7 days, and when commits land, a coding run fails or a tool reports something');
  assert.equal(levelWords(LEVELS[1]), 'Every 30 days, and when a coding run fails');
  assert.equal(levelWords(LEVELS[2]), 'Not looked at');
});

test('a_project_that_cannot_be_read_says_why', () => {
  assert.match(standing(project({ machines: [] }), LEVELS, SCOUT, 100), /no machine holds this repo/);
});

test('a_placed_project_says_when_it_was_and_will_be_looked_at', () => {
  const day = 86400;
  const last = { status: 'done', requested_at: 0, ended_at: 0, machine: 'buildbox' };
  assert.equal(standing(project({}), LEVELS, SCOUT, 100), 'Not looked at yet. Next as soon as buildbox is free');
  assert.match(standing(project({ last_look: last, next_look_at: 7 * day }), LEVELS, SCOUT, 2 * day), /^Looked at 2 d.* ago\. Next in 5 days$/);
  assert.match(standing(project({ last_look: last }), LEVELS, { enabled: false }, day), /paused$/);
  assert.match(standing(project({ held_back: true, waiting: 4 }), LEVELS, SCOUT, 0), /4 of its tasks wait on you/);
});

test('an_off_project_gives_the_suggested_reason_only_while_it_holds', () => {
  const start = { level: 'off', why: 'It holds notes.' };
  assert.equal(standing(project({ level: null, start }), LEVELS, null, 0), 'It holds notes.');
  assert.equal(standing(project({ level: 'off', start }), LEVELS, null, 0), 'It holds notes.');
  assert.doesNotMatch(standing(project({ start }), LEVELS, SCOUT, 0), /notes/);
});

test('suggestions_leave_alone_what_is_placed_unlisted_or_has_no_repo_to_look_at', () => {
  const start = { level: 'weekly', intentions: ['security'] };
  const projects = [project({ key: '1', name: 'One', level: null, start }), project({ key: '2', start }), project({ key: '3', level: null, listed: false, start }), project({ key: '4', level: null, repo: null, start }), project({ key: '5', level: null, repo: null, start: { level: 'off' } })];
  const changes = suggested(projects, LEVELS);
  assert.deepEqual(changes, [{ key: '1', level: 'weekly', intentions: ['security'] }, { key: '5', level: 'off' }]);
  assert.equal(suggestedWords(changes, projects, LEVELS), 'Weekly: One. Off: 1 project');
});

const LIST = { levels: LEVELS, projects: [project({ repo: 'a/weekly' }), project({ repo: 'a/none', level: null }), project({ repo: 'a/once', level: null, listed: false })] };

test('there_is_a_page_for_each_level_then_what_has_no_place_then_setup', () => {
  const all = pages(LIST, []);
  assert.deepEqual(all.map((page) => [page.name, page.projects.length]), [['Weekly', 1], ['Monthly', 0], ['Off', 0], ['Not placed', 1], ['Setup', 0]]);
  assert.deepEqual(pages({ ...LIST, levels: [{ key: 'daily', name: 'Daily', every_hours: 24, events: [] }] }, []).map((page) => page.key), ['daily', 'unplaced', 'setup']);
});

test('every_waiting_task_is_on_exactly_one_page', () => {
  const tasks = ['A/Weekly', 'a/none', 'a/once', 'a/unknown', null].map((repo, n) => ({ n, repo }));
  const all = pages(LIST, tasks);
  assert.deepEqual(all.map((page) => page.tasks.map((task) => task.n)), [[0], [], [], [1, 2], [3, 4]]);
  assert.equal(pageOf('a/weekly', LIST.projects), 'weekly');
});

test('the_page_that_opens_first_is_the_one_with_something_to_decide', () => {
  assert.equal(firstPage(pages(LIST, [])), 'weekly');
  assert.equal(firstPage(pages(LIST, [{ repo: 'a/none' }])), 'unplaced');
});

test('a_page_says_how_often_and_what_comes_next', () => {
  const [weekly, monthly, off] = pages({ levels: LEVELS, projects: [project({ name: 'Later', next_look_at: 9 * 86400 }), project({ name: 'Sooner', next_look_at: 3 * 86400 }), project({ name: 'Held', next_look_at: 1, held_back: true })] }, []);
  assert.match(pageWords(weekly, SCOUT, 86400), /reports something\. Next is Sooner, in 2 days\.$/);
  assert.match(pageWords(weekly, { enabled: false }, 0), /The scout is paused\.$/);
  assert.equal(pageWords(monthly, SCOUT, 0), 'Every 30 days, and when a coding run fails.');
  assert.equal(pageWords(off, SCOUT, 0), 'Not looked at.');
});

test('each_machine_says_when_it_looked_or_what_stopped_it', () => {
  const report = { machine: 'buildbox', folder: '~/code', problem: null, seen_at: 0 };
  const words = reportWords([report, { ...report, machine: 'desk', problem: 'It is gone.' }, { ...report, machine: 'attic', folder: null }], 60);
  for (const part of [/buildbox looked through ~\/code 1/, /desk: It is gone\. /, /attic looked through no folder/]) assert.match(words, part);
  assert.match(reportWords([], 60), /No machine has looked/);
});
