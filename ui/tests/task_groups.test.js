// Groups of tasks made in code: what binds, what never binds, and that the answer
// is the same whatever order the tasks arrive in.
import assert from 'node:assert/strict';
import test from 'node:test';

import { GROUPING_DEFAULTS, groupTasks } from '../web/lib/task_groups.js';

let next = 1;
function task(fields = {}) {
  const ref = fields.ref || `ITEM-${next++}`;
  // Only the number tells titles apart: a word they all share would tie them.
  return { ref, title: `Task ${ref.slice(5)}`, outcome: '', done_when: [], project: 'web', repo: 'acme/web', note_ids: [], links: [], blocked_by: [], reading: [], ...fields };
}
const refsOf = (result) => result.groups.map((group) => group.refs);

test('groups_tasks_that_cite_the_same_note', () => {
  const result = groupTasks([task({ ref: 'ITEM-1', note_ids: ['note-aaaa'] }), task({ ref: 'ITEM-2', note_ids: ['note-aaaa'] }), task({ ref: 'ITEM-3' })]);
  assert.deepEqual(refsOf(result), [['ITEM-1', 'ITEM-2']]);
  assert.deepEqual(result.singles, ['ITEM-3']);
});

test('groups_tasks_that_link_the_same_ticket_and_names_what_binds_them', () => {
  const [group] = groupTasks([task({ ref: 'ITEM-1', links: ['ACME-51'] }), task({ ref: 'ITEM-2', links: ['ACME-51', 'ACME-8'] })]).groups;
  assert.deepEqual(group.binds, [{ kind: 'ticket', id: 'ACME-51', refs: ['ITEM-1', 'ITEM-2'] }]);
  assert.equal(group.id, 'ITEM-1+ITEM-2');
  assert.equal(group.project, 'web');
  assert.equal(group.cohesion, 1);
  assert.deepEqual(group.members.map((member) => member.score), [1, 1]);
});

test('never_groups_across_projects', () => {
  const result = groupTasks([task({ ref: 'ITEM-1', note_ids: ['note-aaaa'] }), task({ ref: 'ITEM-2', note_ids: ['note-aaaa'], project: 'shop', repo: 'acme/shop' })]);
  assert.deepEqual(result.groups, []);
});

test('a_shared_project_alone_binds_nothing', () => {
  assert.deepEqual(groupTasks([task(), task(), task()]).groups, []);
});

test('falls_back_to_the_repo_as_the_boundary_when_no_project_is_given', () => {
  const same = groupTasks([task({ ref: 'ITEM-1', project: null, links: ['ACME-8'] }), task({ ref: 'ITEM-2', project: null, links: ['ACME-8'] })]);
  assert.deepEqual(refsOf(same), [['ITEM-1', 'ITEM-2']]);
  const apart = groupTasks([task({ ref: 'ITEM-1', project: null, links: ['ACME-8'] }), task({ ref: 'ITEM-2', project: null, repo: 'o/other', links: ['ACME-8'] })]);
  assert.deepEqual(apart.groups, []);
});

test('an_anchor_many_tasks_share_binds_none_of_them', () => {
  const many = Array.from({ length: 20 }, (_, index) => task({ ref: `ITEM-${index + 1}`, note_ids: ['busy-note'] }));
  assert.deepEqual(groupTasks(many).groups, []);
});

test('a_blocker_binds_the_blocked_task_to_it', () => {
  const result = groupTasks([task({ ref: 'ITEM-1' }), task({ ref: 'ITEM-2', blocked_by: ['ITEM-1'] })]);
  assert.deepEqual(refsOf(result), [['ITEM-1', 'ITEM-2']]);
  assert.deepEqual(result.groups[0].binds, [{ kind: 'blocker', id: 'ITEM-1', refs: ['ITEM-1', 'ITEM-2'] }]);
});

test('a_long_chain_does_not_become_one_group', () => {
  // 1-2, 2-3, 3-4, 4-5 each share a different note; 1 and 5 share nothing.
  const chain = [1, 2, 3, 4, 5].map((n) => task({ ref: `ITEM-${n}`, note_ids: [`note-${n - 1}-${n}`, `note-${n}-${n + 1}`] }));
  const result = groupTasks(chain);
  assert.ok(result.groups.every((group) => group.refs.length <= 3), JSON.stringify(refsOf(result)));
  assert.ok(result.groups.length >= 2);
});

test('keeps_a_group_within_the_size_cap', () => {
  const tasks = Array.from({ length: 6 }, (_, index) => task({ ref: `ITEM-${index + 1}`, links: ['ACME-9'] }));
  const result = groupTasks(tasks, { max_size: 4 });
  assert.ok(result.groups.every((group) => group.refs.length <= 4));
  assert.equal(result.groups.reduce((count, group) => count + group.refs.length, 0) + result.singles.length, 6);
});

test('words_alone_bind_nothing_and_never_cross_a_project', () => {
  const words = { title: 'Wire the report export lock token into the export tests', outcome: 'report export lock token tests' };
  assert.deepEqual(groupTasks([task({ ref: 'ITEM-1', ...words }), task({ ref: 'ITEM-2', ...words })]).groups.length, 0);
});

test('a_shared_folder_and_shared_words_together_bind', () => {
  const words = { title: 'Wire the report export lock token into the export tests', outcome: 'report export lock token tests' };
  const result = groupTasks([
    task({ ref: 'ITEM-1', ...words, reading: [{ path: 'Projects/Notes/reports/export.md' }] }),
    task({ ref: 'ITEM-2', ...words, reading: [{ path: 'Projects/Notes/reports/lock.md' }] }),
    task({ ref: 'ITEM-3', title: 'Unrelated billing page', reading: [{ path: 'Projects/Notes/billing/page.md' }] }),
  ]);
  assert.deepEqual(refsOf(result), [['ITEM-1', 'ITEM-2']]);
  assert.deepEqual(result.groups[0].binds, [{ kind: 'folder', id: 'Projects/Notes/reports', refs: ['ITEM-1', 'ITEM-2'] }]);
});

test('is_the_same_for_any_input_order', () => {
  const tasks = [
    task({ ref: 'ITEM-10', note_ids: ['note-aaaa'] }), task({ ref: 'ITEM-9', note_ids: ['note-aaaa'], links: ['ACME-1'] }),
    task({ ref: 'ITEM-3', links: ['ACME-1'] }), task({ ref: 'ITEM-4', links: ['ACME-2'] }), task({ ref: 'ITEM-5', links: ['ACME-2'] }),
  ];
  const forward = groupTasks(tasks);
  const backward = groupTasks([...tasks].reverse());
  assert.deepEqual(forward, backward);
  assert.deepEqual(refsOf(forward), [['ITEM-3', 'ITEM-9', 'ITEM-10'], ['ITEM-4', 'ITEM-5']]);
});

test('ignores_closed_tasks_and_repeated_refs', () => {
  const result = groupTasks([task({ ref: 'ITEM-1', links: ['ACME-1'] }), task({ ref: 'ITEM-1', links: ['ACME-1'] }), task({ ref: 'ITEM-2', links: ['ACME-1'], closed: true })]);
  assert.deepEqual(result, { groups: [], singles: ['ITEM-1'] });
});

test('its_defaults_are_the_measured_ones', () => {
  assert.equal(GROUPING_DEFAULTS.threshold, 0.25);
  assert.equal(GROUPING_DEFAULTS.max_size, 8);
});
