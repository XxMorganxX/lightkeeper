import test from 'node:test';
import assert from 'node:assert/strict';
import { runFailure } from '../web/lib/terminal_ending.js';

const ID = 'jb_aaaaaaaaaaaa';
const job = (fields = {}) => ({ id: ID, status: 'failed', attempt: 1, round: 0, note: null, ...fields });
const tab = (attempt = 1, round = 0) => ({ key: `${ID}:${attempt}:${round}`, jobId: ID, attempt, round });
const failed = (fields = {}, detail = {}) => ({
  seq: 10, ts: 500, job_id: ID, kind: 'run.failed', attempt: 1, round: 0,
  detail: { outcome: 'failed', note: 'the run made no new commit', run_status: 'failed', failure_mode: 'no_new_commit', kept_in_review: false, ...detail },
  ...fields,
});

test('reads_why_from_the_run_failed_event_of_the_tabs_own_round', () => {
  assert.deepEqual(runFailure(job(), [failed()], tab()), {
    word: 'Failed', status: 'failed', mode: 'no_new_commit', note: 'the run made no new commit', at: 500, keptInReview: false,
  });
});

test('the_word_follows_the_outcomes_status', () => {
  const blocked = failed({}, { run_status: 'blocked', failure_mode: 'ci_config_changed', note: 'the run changed CI configuration (.github/workflows/deploy.yml).' });
  assert.equal(runFailure(job(), [blocked], tab()).word, 'Blocked');
  assert.equal(runFailure(job(), [failed({}, { run_status: 'paused', failure_mode: 'paused' })], tab()).word, 'Paused');
  // A worker built before run outcomes sends no status: it failed all the same.
  assert.deepEqual(runFailure(job(), [failed({}, { run_status: undefined, failure_mode: undefined })], tab()),
    { word: 'Failed', status: 'failed', mode: '', note: 'the run made no new commit', at: 500, keptInReview: false });
  assert.equal(runFailure(job(), [failed({}, { run_status: 'completed' })], tab()).word, 'Failed');
});

test('another_rounds_failure_is_not_this_tabs', () => {
  const events = [failed({ attempt: 1, round: 0 })];
  assert.equal(runFailure(job({ status: 'running', attempt: 2 }), events, tab(2, 0)), null);
  assert.equal(runFailure(job({ status: 'running', round: 1 }), events, tab(1, 1)), null);
  // The earlier attempt's tab still says why it failed, whatever the job is doing now.
  assert.equal(runFailure(job({ status: 'running', attempt: 2 }), events, tab(1, 0)).mode, 'no_new_commit');
});

test('a_failed_feedback_round_is_a_failure_though_the_job_stays_in_review', () => {
  const event = failed({ round: 1 }, { kept_in_review: true, failure_mode: 'timed_out', note: 'the turn ran past 3600 seconds and was killed' });
  const failure = runFailure(job({ status: 'in_review', round: 1 }), [event], tab(1, 1));
  assert.equal(failure.word, 'Failed');
  assert.equal(failure.keptInReview, true);
});

test('the_newest_report_of_the_round_wins_and_other_kinds_are_ignored', () => {
  const events = [
    { seq: 3, kind: 'session.StopFailure', attempt: 1, round: 0, detail: { note: 'not this' } },
    failed({ seq: 12, ts: 700 }, { note: 'second' }),
    failed({ seq: 11, ts: 600 }, { note: 'first' }),
    { seq: 13, kind: 'job.cancelled', attempt: 1, round: 0, detail: { note: 'not this either' } },
  ];
  assert.equal(runFailure(job(), events, tab()).note, 'second');
});

test('before_the_event_arrives_the_jobs_own_note_is_the_reason', () => {
  assert.deepEqual(runFailure(job({ note: 'worker restarted while the job was running', updated_at: 900 }), [], tab()),
    { word: 'Failed', status: 'failed', mode: '', note: 'worker restarted while the job was running', at: 900, keptInReview: false });
  assert.deepEqual(runFailure(job({ note: 'the run made no new commit' }), undefined, tab()).note, 'the run made no new commit');
  // Only for the round the note is about, and only when the job is failed.
  assert.equal(runFailure(job({ note: 'old reason', attempt: 2 }), [], tab(1, 0)), null);
  assert.equal(runFailure(job({ status: 'cancelled', note: 'Not now.' }), [], tab()), null);
  assert.equal(runFailure(job({ status: 'rejected', note: 'Too broad.' }), [], tab()), null);
});

test('a_run_that_did_not_fail_has_no_failure', () => {
  const opened = { seq: 9, kind: 'run.ready', attempt: 1, round: 0, detail: { run_status: 'completed' } };
  assert.equal(runFailure(job({ status: 'in_review' }), [opened], tab()), null);
  assert.equal(runFailure(job({ status: 'failed' }), [], tab()), null);
  assert.equal(runFailure(null, [], tab()), null);
  assert.equal(runFailure(job(), [failed()], null), null);
});

test('what_the_service_sends_is_never_trusted_to_be_text', () => {
  const odd = failed({ ts: 'soon' }, { note: { a: 1 }, failure_mode: 7, kept_in_review: 'yes' });
  assert.deepEqual(runFailure(job(), [odd, null, 'x', { kind: 'run.failed' }], tab()),
    { word: 'Failed', status: 'failed', mode: '', note: '', at: null, keptInReview: false });
});
