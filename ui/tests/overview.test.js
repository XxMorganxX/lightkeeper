// The Overview's model: every open task once, and where each group stands.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

import { bindWords, overviewModel } from '../web/lib/overview.js';
import { pageTask } from './service_tasks.js';
import { GROUPING_DEFAULTS } from '../web/lib/task_groups.js';

const task = (ref, fields = {}) => pageTask({ ref, project: 'shop', repo: 'acme/shop', actor: 'owner', stage: 'proposed', ...fields });
const TASKS = [
  task('ITEM-15', { links: ['ACME-203'] }), task('ITEM-25', { links: ['ACME-203'], actor: 'agent' }),
  task('ITEM-16', { links: ['ACME-51'], actor: 'owner_decides' }), task('ITEM-61', { links: ['ACME-51'], actor: 'owner_decides' }),
  task('ITEM-9'), task('ITEM-70', { project: 'web', repo: 'acme/web' }), task('ITEM-2', { state: 'closed', links: ['ACME-51'] }),
  task('ITEM-71', { project: null, repo: null }),
];
const model = (jobs = []) => overviewModel({ tasks: TASKS, jobs });
const full = (ref) => `task-tracker:${ref}`;
const group = (result, id) => result.projects.flatMap((project) => project.groups).find((entry) => entry.id === id.split('+').map(full).join('+'));

test('every_open_task_is_shown_exactly_once', () => {
  const result = model();
  const shown = result.projects.flatMap((project) => [...project.groups.flatMap((entry) => entry.refs), ...project.singles.map((single) => single.ref)]);
  assert.deepEqual([...shown].sort(), ['ITEM-15', 'ITEM-16', 'ITEM-25', 'ITEM-61', 'ITEM-70', 'ITEM-71', 'ITEM-9'].map(full).sort());
  assert.deepEqual(result.counts, { open: 7, groups: 2, grouped: 4, agent: 1 });
});

test('projects_with_consolidations_come_first_and_no_project_last', () => {
  assert.deepEqual(model().projects.map((project) => project.project), ['shop', 'web', null]);
});

test('a_group_with_no_agent_task_is_the_owners_to_decide_and_one_with_an_agent_task_waits_for_the_proposer', () => {
  const result = model();
  assert.equal(group(result, 'ITEM-16+ITEM-61').state, 'yours');
  assert.equal(group(result, 'ITEM-15+ITEM-25').state, 'unlooked');
  assert.equal(group(result, 'ITEM-15+ITEM-25').bound_by, 'ticket ACME-203');
  assert.deepEqual(group(result, 'ITEM-15+ITEM-25').members.map((member) => member.whose), ['owner', 'agent']);
});

test('a_group_takes_its_state_from_the_newest_research_job_that_covers_it', () => {
  const job = (id, status) => ({ id, kind: 'research', status, title: `Research ${id}`, ticket_refs: ['task-tracker:ITEM-25'], prerequisite_refs: ['task-tracker:ITEM-15'] });
  const covered = group(model([job('jb_00000000000b', 'reported'), job('jb_00000000000a', 'declined')]), 'ITEM-15+ITEM-25');
  assert.deepEqual([covered.state, covered.job_id], ['plan_waiting', 'jb_00000000000b']);
  assert.equal(group(model([job('jb_00000000000c', 'failed')]), 'ITEM-15+ITEM-25').state, 'unlooked');
  const elsewhere = { id: 'jb_00000000000d', kind: 'research', status: 'reported', ticket_refs: ['task-tracker:ITEM-9'] };
  assert.equal(group(model([elsewhere]), 'ITEM-15+ITEM-25').job_id, null);
});

test('what_binds_a_group_is_said_in_a_few_words', () => {
  assert.equal(bindWords([{ kind: 'ticket', id: 'ACME-203' }, { kind: 'note', id: 'a' }, { kind: 'note', id: 'b' }, { kind: 'folder', id: 'x/y' }]), 'ticket ACME-203, 2 shared notes and 1 shared note folder');
  assert.equal(bindWords([]), '');
});

test('the_page_and_the_proposer_group_by_the_same_numbers', () => {
  const { grouping } = JSON.parse(fs.readFileSync(new URL('../research/config.json', import.meta.url), 'utf8'));
  assert.deepEqual(grouping, { threshold: GROUPING_DEFAULTS.threshold, words_floor: GROUPING_DEFAULTS.words_floor, weights: { ...GROUPING_DEFAULTS.weights } });
});
