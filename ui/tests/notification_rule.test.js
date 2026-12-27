import { test } from 'node:test';
import assert from 'node:assert/strict';
import { needsJobLookup, notificationFor, formatTemplate, waitingSummary } from '../web/lib/notification_rule.js';

const TEXTS = {
  release_title: 'A job is waiting for release',
  release_body: '{title} ({repo})',
  result_ready_title: 'A result is ready to read',
  delivery_failed_title: 'You accepted it, but it could not go out',
  merge_failed_title: 'A merge did not happen',
  result_body: '{title} ({repo})',
};

const JOB_ID = 'jb_0123456789ab';
function event(kind, extra = {}) {
  return { seq: 5, id: 'ev1', kind, job_id: JOB_ID, summary: 'summary text', detail: {}, ...extra };
}
function job(status) {
  return { id: JOB_ID, title: 'Fix the login bug', repo: 'acme/web', status };
}

test('a job.enqueued event whose job is held notifies for release', () => {
  const n = notificationFor(event('job.enqueued'), job('held'), TEXTS);
  assert.deepEqual(n, {
    jobId: JOB_ID,
    kind: 'release',
    title: 'A job is waiting for release',
    body: 'Fix the login bug (acme/web)',
  });
});

test('a job.enqueued event whose job is already queued does not notify', () => {
  assert.equal(notificationFor(event('job.enqueued'), job('queued'), TEXTS), null);
});

test('a job.enqueued event without a job falls back to the status in its detail', () => {
  const held = notificationFor(event('job.enqueued', { detail: { status: 'held' } }), null, TEXTS);
  assert.equal(held.kind, 'release');
  assert.equal(held.body, 'summary text');
  assert.equal(notificationFor(event('job.enqueued', { detail: { status: 'queued' } }), null, TEXTS), null);
  assert.equal(notificationFor(event('job.enqueued'), null, TEXTS), null);
});

test('a result that is ready notifies while it waits to be read', () => {
  const n = notificationFor(event('run.ready'), job('in_review'), TEXTS);
  assert.deepEqual(n, { jobId: JOB_ID, kind: 'result', title: 'A result is ready to read', body: 'Fix the login bug (acme/web)' });
  assert.equal(notificationFor(event('run.ready'), job('delivering'), TEXTS), null);
});

test('accepted work that could not go out notifies, unless it was dealt with since', () => {
  assert.equal(notificationFor(event('job.delivery_failed'), job('in_review'), TEXTS).title, 'You accepted it, but it could not go out');
  assert.equal(notificationFor(event('job.delivery_failed'), job('delivered'), TEXTS), null);
});

test('other events do not notify', () => {
  for (const kind of ['job.released', 'job.claimed', 'run.started', 'run.failed', 'job.merged', 'session.Stop', 'tool.denied', 'access.refused', 'transcript.stored']) {
    assert.equal(notificationFor(event(kind), job('held'), TEXTS), null, kind);
    assert.equal(needsJobLookup(event(kind)), false, kind);
  }
});

test('only the notifying kinds need the job looked up', () => {
  assert.equal(needsJobLookup(event('job.enqueued')), true);
  for (const kind of ['run.ready', 'job.delivery_failed', 'job.merge_failed']) assert.equal(needsJobLookup(event(kind)), true, kind);
});

test('an event without a job id does not notify', () => {
  assert.equal(notificationFor(event('run.ready', { job_id: null }), null, TEXTS), null);
  assert.equal(needsJobLookup(event('run.ready', { job_id: null })), false);
});

test('templates fill known fields and leave missing ones empty', () => {
  assert.equal(formatTemplate('{title} on {machine}', { title: 'T' }), 'T on ');
  assert.equal(formatTemplate('{title}', { title: '{repo}', repo: 'x' }), '{repo}');
});

// ---- a job comes back to wait on the owner by other routes (merge failure, app start) ----

const MORE_TEXTS = {
  ...TEXTS,
  waiting_summary_title: 'Jobs are waiting for you',
  waiting_summary_body: '{held} waiting for release, {results} to read',
  waiting_summary_open: '{open} open to merge',
};

test('a job.requeued event that sends the job back to held notifies for release', () => {
  const n = notificationFor(event('job.requeued', { detail: { to_status: 'held' } }), job('held'), MORE_TEXTS);
  assert.deepEqual(n, { jobId: JOB_ID, kind: 'release', title: 'A job is waiting for release', body: 'Fix the login bug (acme/web)' });
  assert.equal(needsJobLookup(event('job.requeued', { detail: { to_status: 'held' } })), true);
});

test('a job.requeued event to queued does not notify (it does not wait on the owner)', () => {
  assert.equal(notificationFor(event('job.requeued', { detail: { to_status: 'queued' } }), job('queued'), MORE_TEXTS), null);
  assert.equal(needsJobLookup(event('job.requeued', { detail: { to_status: 'queued' } })), false);
});

test('a job.requeued to held whose job was released since does not notify', () => {
  assert.equal(notificationFor(event('job.requeued', { detail: { to_status: 'held' } }), job('queued'), MORE_TEXTS), null);
});

test('a job.requeued to held without a job falls back to the event detail', () => {
  const n = notificationFor(event('job.requeued', { detail: { to_status: 'held' } }), null, MORE_TEXTS);
  assert.equal(n.kind, 'release');
  assert.equal(n.body, 'summary text');
});

test('a merge that failed notifies, and one that waits for the checks of GitHub does not', () => {
  const n = notificationFor(event('job.merge_failed'), job('pr_open'), MORE_TEXTS);
  assert.equal(n.kind, 'result');
  assert.equal(n.title, 'A merge did not happen');
  assert.equal(n.body, 'Fix the login bug (acme/web)');
  assert.equal(notificationFor(event('job.merge_failed', { detail: { problem: 'checks_running' } }), job('pr_open'), MORE_TEXTS), null);
});

test('job.merge_failed whose job has moved on since does not notify', () => {
  assert.equal(notificationFor(event('job.merge_failed'), job('merged'), MORE_TEXTS), null);
});

test('notification bodies show bidirectional controls in job text as visible escapes', () => {
  const tricky = { ...job('held'), title: 'Bump deps ‮txt.exe' };
  const n = notificationFor(event('job.enqueued'), tricky, TEXTS);
  assert.equal(n.body, 'Bump deps \\u202etxt.exe (acme/web)');
  const fallback = notificationFor(event('job.enqueued', { summary: 'Job added: ⁧x', detail: { status: 'held' } }), null, TEXTS);
  assert.equal(fallback.body, 'Job added: \\u2067x');
});

test('the summary at start counts jobs to release, results to read and pull requests to merge', () => {
  const jobs = [job('held'), job('held'), job('in_review'), job('pr_open'), job('queued'), job('merged')];
  assert.deepEqual(waitingSummary(jobs, MORE_TEXTS), {
    kind: 'summary',
    title: 'Jobs are waiting for you',
    body: '2 waiting for release, 1 to read, 1 open to merge',
    jobId: null,
  });
});

test('the summary at start names the one job when only one waits', () => {
  const summary = waitingSummary([job('in_review')], MORE_TEXTS);
  assert.equal(summary.jobId, JOB_ID);
  assert.equal(summary.body, '0 waiting for release, 1 to read');
});

test('no summary at start when nothing waits', () => {
  assert.equal(waitingSummary([job('queued'), job('merged')], MORE_TEXTS), null);
  assert.equal(waitingSummary([], MORE_TEXTS), null);
  assert.equal(waitingSummary(null, MORE_TEXTS), null);
});

test('interrupted graph jobs notify only when a current attempt needs attention', () => {
  const failed = { ...job('failed'), graph_version: 2, attempt: 1 };
  assert.equal(needsJobLookup(event('run.failed', { detail: { outcome: 'failed' } })), false); // Needs attention says it
  assert.equal(notificationFor(event('graph.settled'), { ...failed, status: 'parked' }, TEXTS).kind, 'attention');
  assert.equal(notificationFor(event('graph.settled'), { ...failed, status: 'queued' }, TEXTS), null);
  assert.equal(notificationFor(event('run.pr_opened'), job('merged'), TEXTS), null);
});
