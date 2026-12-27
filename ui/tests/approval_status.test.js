// The badge that says who approved what a row is about (web/lib/approval_status.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { approvalStatus } from '../web/lib/approval_status.js';

const of = (item, info = {}) => approvalStatus(item, info);
const words = (item, info) => [of(item, info)?.kind, of(item, info)?.label];

test('an_entry_of_what_triage_approved_says_an_agent_approved_it', () => {
  assert.deepEqual(words({ approval: { ts: 1 }, status: 'held' }, { name: 'you' }), ['agent', 'Approved by agent']);
});

test('a_proposal_a_lake_idea_a_plan_and_a_startable_task_wait_for_you', () => {
  for (const item of [{ proposal: { n: 1 } }, { kind: 'lake' }, { id: 'jb_1', status: 'reported' }, { can_start: true }]) {
    assert.deepEqual(words(item), ['pending', 'Needs your approval']);
  }
  assert.match(of({ proposal: {} }).detail, /This proposal/);
  assert.match(of({ id: 'jb_1', status: 'reported' }).detail, /This plan/);
  assert.match(of({ can_start: true }).detail, /This task/);
});

test('a_run_names_who_approved_its_task_and_says_when_it_is_still_held', () => {
  const run = { id: 'jb_1', status: 'queued' };
  assert.deepEqual(words(run, { name: 'triage' }), ['agent', 'Approved by agent']);
  assert.deepEqual(words(run, { name: 'desk-page' }), ['approved', 'Approved by desk-page']);
  assert.doesNotMatch(of(run, { name: 'triage' }).detail, /still held/);
  assert.match(of({ ...run, status: 'held' }, { name: 'triage' }).detail, /still held/);
  assert.match(of({ ...run, status: 'held' }, { name: 'desk-page' }).detail, /still held/);
});

test('a_held_job_nobody_approved_says_so_and_anything_else_has_no_badge', () => {
  assert.deepEqual(words({ id: 'jb_1', status: 'held' }), ['held', 'No approval recorded']);
  assert.equal(of({ id: 'jb_1', status: 'running' }), null);
  assert.equal(of({ can_start: false }), null);
});
