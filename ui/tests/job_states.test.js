import { test } from 'node:test';
import assert from 'node:assert/strict';
import { actionsFor, placeFor, safePullRequestUrl, hasEarlierResult, waitsFor } from '../web/lib/job_states.js';

function job(status, extra = {}) {
  return { id: 'jb_0123456789ab', status, stalled: false, ...extra };
}

test('a held job can be released or cancelled', () => {
  assert.deepEqual(actionsFor(job('held')), ['release', 'cancel']);
});

test('queued, claimed, running and changes_requested jobs can only be cancelled', () => {
  for (const s of ['queued', 'claimed', 'running', 'changes_requested']) {
    assert.deepEqual(actionsFor(job(s)), ['cancel'], s);
  }
});

test('a result can go the ways it has, back to the agent, or away', () => {
  assert.deepEqual(actionsFor(job('in_review')), ['send_back', 'reject']);
  assert.deepEqual(actionsFor(job('in_review'), ['branch', 'merge']), ['accept_branch', 'accept_merge', 'send_back', 'reject']);
  assert.deepEqual(actionsFor(job('pr_open')), ['merge', 'send_back', 'reject']);
  assert.deepEqual(actionsFor(job('in_review', { fix_job: 'jb_1' }), ['branch']), []);
});

test('accepted work can be taken back only until a machine begins with it', () => {
  assert.deepEqual(actionsFor(job('delivering', { lease_until: null }), [], 100), ['withdraw']);
  assert.deepEqual(actionsFor(job('delivering', { lease_until: 160 }), [], 100), []);
  // It began and went quiet. What it already sent nobody knows, so only a new run is left.
  assert.deepEqual(actionsFor(job('delivering', { lease_until: 60 }), [], 100), ['requeue']);
  assert.deepEqual(actionsFor(job('delivered')), []);
});

test('stopping a later round is told from cancelling the job', () => {
  assert.equal(hasEarlierResult(job('running', { round: 1, head_sha: 'a'.repeat(40) })), true);
  assert.equal(hasEarlierResult(job('running', { round: 0, head_sha: null })), false);
  assert.equal(hasEarlierResult(job('in_review', { round: 1, head_sha: 'a'.repeat(40) })), false);
});

test('a failed job can be requeued or cancelled', () => {
  assert.deepEqual(actionsFor(job('failed')), ['requeue', 'cancel']);
});

test('rejected and cancelled jobs can be requeued', () => {
  assert.deepEqual(actionsFor(job('rejected')), ['requeue']);
  assert.deepEqual(actionsFor(job('cancelled')), ['requeue']);
});

test('a stalled claimed or running job can be requeued or cancelled', () => {
  assert.deepEqual(actionsFor(job('running', { stalled: true })), ['requeue', 'cancel']);
  assert.deepEqual(actionsFor(job('claimed', { stalled: true })), ['requeue', 'cancel']);
});

test('merging and merged jobs have no actions', () => {
  assert.deepEqual(actionsFor(job('merging')), []);
  assert.deepEqual(actionsFor(job('merged')), []);
});

test('an unknown status has no actions', () => {
  assert.deepEqual(actionsFor(job('exploded')), []);
});

test('jobs are placed by what they wait on', () => {
  // Needs you: only what waits on a person.
  assert.equal(placeFor(job('held')), 'needs');
  assert.equal(placeFor(job('in_review')), 'needs');
  assert.equal(placeFor(job('pr_open')), 'needs');
  // At work: a machine has it.
  assert.equal(placeFor(job('claimed')), 'work');
  assert.equal(placeFor(job('running')), 'work');
  assert.equal(placeFor(job('running', { stalled: true })), 'work');
  assert.equal(placeFor(job('merging')), 'work');
  assert.equal(placeFor(job('delivering')), 'work');
  // Queued: waits on a machine.
  assert.equal(placeFor(job('queued')), 'queue');
  assert.equal(placeFor(job('changes_requested')), 'queue');
  for (const s of ['merged', 'delivered', 'rejected', 'failed', 'cancelled']) assert.equal(placeFor(job(s)), 'finished', s);
  assert.equal(placeFor(job('something_new')), 'finished');
});

test('only https://github.com/ pull request URLs are made into links', () => {
  assert.equal(safePullRequestUrl('https://github.com/acme/web/pull/12'), 'https://github.com/acme/web/pull/12');
  assert.equal(safePullRequestUrl('http://github.com/acme/web/pull/12'), null);
  assert.equal(safePullRequestUrl('https://github.com.evil.example/acme/web/pull/12'), null);
  assert.equal(safePullRequestUrl('javascript:alert(1)'), null);
  assert.equal(safePullRequestUrl('https://github.com@evil.example/x'), null);
  assert.equal(safePullRequestUrl(null), null);
  assert.equal(safePullRequestUrl(42), null);
});

test('what_a_job_waits_on_from_a_person', () => {
  assert.equal(waitsFor({ status: 'held' }), 'begin');
  assert.equal(waitsFor({ status: 'in_review' }), 'read');
  assert.equal(waitsFor({ status: 'pr_open' }), 'merge');
  for (const status of ['queued', 'running', 'delivering', 'merging', 'merged', 'delivered', 'failed', 'changes_requested']) assert.equal(waitsFor({ status }), null, status);
});

test('a_declined_research_job_is_finished_and_waits_on_no_one', () => {
  const job = { id: 'jb_000000000001', kind: 'research', status: 'declined' };
  assert.equal(placeFor(job), 'finished');
  assert.equal(waitsFor(job), null);
  assert.deepEqual(actionsFor(job), []);
});
