import { test } from 'node:test';
import assert from 'node:assert/strict';
import { jobPhrase, jobDot, machineState, noMachineHas, roundWords, jobMeta, prLabel } from '../web/lib/job_words.js';

test('roundWords_counts_rounds_from_one_as_the_log_does', () => {
  assert.equal(roundWords(0), 'Round 1');
  assert.equal(roundWords(2), 'Round 3');
});

test('roundWords_names_the_attempt_only_when_asked', () => {
  assert.equal(roundWords(0, 2), 'Round 1');
  assert.equal(roundWords(1, 2, { withAttempt: true }), 'Round 2, attempt 2');
});

test('roundWords_says_unknown_for_a_missing_round', () => {
  assert.equal(roundWords(undefined), 'Round ?');
  assert.equal(roundWords(null, null, { withAttempt: true }), 'Round ?, attempt ?');
});

const job = (fields) => ({ id: 'jb_000000000001', status: 'held', stalled: false, machine: null, pin_machine: null, pr_url: null, ...fields });

test('a_job_is_described_by_what_it_waits_on', () => {
  assert.equal(jobPhrase(job({ status: 'held' })), 'Waiting for release');
  assert.equal(jobPhrase(job({ status: 'in_review' })), 'Result ready to read');
  assert.equal(jobPhrase(job({ status: 'in_review', pr_url: 'https://github.com/acme/web/pull/48' })), 'A newer result than pull request #48, ready to read');
  assert.equal(jobPhrase(job({ status: 'in_review', pr_url: 'javascript:alert(1)' })), 'Result ready to read');
  assert.equal(jobPhrase(job({ status: 'pr_open', pr_url: 'https://github.com/acme/web/pull/48' })), 'Pull request #48 is open, not merged');
  assert.equal(jobPhrase(job({ status: 'delivering', how: 'branch', machine: 'buildbox', lease_until: null })), 'Accepted, waits for buildbox');
  assert.equal(jobPhrase(job({ status: 'delivering', how: 'branch', machine: 'buildbox', lease_until: Date.now() })), 'Accepted, buildbox is making its branch');
  assert.equal(jobPhrase(job({ status: 'delivered', machine: 'buildbox' })), 'Accepted, its branch is on buildbox');
  assert.equal(jobPhrase(job({ status: 'running', machine: 'buildbox' })), 'At work on buildbox');
  assert.equal(jobPhrase(job({ status: 'claimed', machine: 'desk' })), 'At work on desk');
  assert.equal(jobPhrase(job({ status: 'running', machine: 'buildbox', stalled: true })), 'Stalled on buildbox');
  assert.equal(jobPhrase(job({ status: 'merging' })), 'Merging');
  assert.equal(jobPhrase(job({ status: 'queued' })), 'Queued, waits for a machine');
  assert.equal(jobPhrase(job({ status: 'queued', pin_machine: 'desk' })), 'Queued, waits for desk');
  assert.equal(jobPhrase(job({ status: 'changes_requested', machine: 'buildbox' })), 'Sent back, waits for buildbox');
  assert.equal(jobPhrase(job({ status: 'merged' })), 'Merged');
  assert.equal(jobPhrase(job({ status: 'cancelled' })), 'Cancelled');
});

test('a_job_that_waits_says_when_no_machine_has_its_repo', () => {
  const workers = [{ machine: 'buildbox', repos: ['octo/Demo'] }, { machine: 'desk', repos: [] }];
  const waits = (fields) => noMachineHas(job({ repo: 'octo/demo', ...fields }), workers);
  assert.equal(waits({}), '');
  assert.match(waits({ repo: 'octo/tools' }), /^No machine of yours has octo\/tools\./);
  assert.match(waits({ pin_machine: 'desk' }), /^It is for desk, which does not have octo\/demo\./);
  assert.equal(waits({ repo: 'octo/tools', status: 'in_review' }), '');
  assert.equal(noMachineHas({ title: 'a task, not a job', repo: 'octo/tools' }, workers), '');
});

test('the_dot_follows_the_colour_rule', () => {
  assert.equal(jobDot(job({ status: 'held' })), 'lamp');
  assert.equal(jobDot(job({ status: 'in_review' })), 'lamp');
  assert.equal(jobDot(job({ status: 'running' })), 'work');
  assert.equal(jobDot(job({ status: 'running', stalled: true })), 'bad');
  assert.equal(jobDot(job({ status: 'queued' })), 'wait');
  assert.equal(jobDot(job({ status: 'merged' })), 'on');
  assert.equal(jobDot(job({ status: 'delivered' })), 'on');
  assert.equal(jobDot(job({ status: 'failed' })), 'bad');
  assert.equal(jobDot(job({ status: 'rejected' })), 'bad');
  assert.equal(jobDot(job({ status: 'cancelled' })), 'off');
});

test('a_machine_is_at_work_idle_or_off', () => {
  const jobs = [job({ status: 'running', machine: 'buildbox' }), job({ status: 'running', machine: 'desk', stalled: true }), job({ status: 'in_review', machine: 'attic' }), job({ status: 'delivering', machine: 'attic' })];
  assert.deepEqual(machineState({ machine: 'buildbox', online: true }, jobs), { words: 'at work', dot: 'lamp' });
  assert.deepEqual(machineState({ machine: 'desk', online: false }, jobs), { words: 'off', dot: 'off' });
  assert.deepEqual(machineState({ machine: 'attic', online: true }, jobs), { words: 'idle', dot: 'on' });
});

test('a_machine_that_takes_no_work_is_not_called_idle', () => {
  assert.deepEqual(machineState({ machine: 'buildbox', online: true, has_room: false }, []), { words: 'no room for work', dot: 'wait' });
  assert.equal(machineState({ machine: 'buildbox', online: false, has_room: false }, []).words, 'off');
  assert.deepEqual(machineState({ machine: 'buildbox', online: true, has_room: true, state: 'blocked' }, []), { words: 'blocked', dot: 'wait' });
});

test('a_machine_with_several_jobs_says_how_many_are_going', () => {
  const jobs = [job({ status: 'running', machine: 'buildbox' }), job({ status: 'claimed', machine: 'buildbox' }), job({ status: 'running', machine: 'buildbox', stalled: true })];
  assert.deepEqual(machineState({ machine: 'buildbox', online: true }, jobs), { words: '2 at work', dot: 'lamp' });
});

test('a_declined_research_job_reads_kept_separate_with_a_quiet_lamp', () => {
  const job = { id: 'jb_000000000001', kind: 'research', status: 'declined' };
  assert.equal(jobPhrase(job), 'Kept separate: research found no plan worth making');
  assert.equal(jobDot(job), 'off');
});

// The short end of a Running row on Today: where, and either a clock or one word.
test('jobMeta_gives_the_machine_and_a_clock_for_a_job_at_work', () => {
  assert.deepEqual(jobMeta(job({ status: 'running', machine: 'buildbox', started_at: 100 })), { machine: 'buildbox', word: null, clock: true });
});

test('jobMeta_says_starting_before_a_job_at_work_has_a_start_time', () => {
  assert.deepEqual(jobMeta(job({ status: 'claimed', machine: 'buildbox' })), { machine: 'buildbox', word: 'starting', clock: false });
});

test('jobMeta_says_stalled_with_the_machine', () => {
  assert.deepEqual(jobMeta(job({ status: 'running', machine: 'desk', stalled: true, started_at: 100 })), { machine: 'desk', word: 'stalled', clock: false });
});

test('jobMeta_names_a_queued_jobs_pin_when_it_has_one', () => {
  assert.deepEqual(jobMeta(job({ status: 'queued' })), { machine: null, word: 'queued', clock: false });
  assert.deepEqual(jobMeta(job({ status: 'queued', pin_machine: 'desk' })), { machine: 'desk', word: 'queued', clock: false });
});

test('jobMeta_says_sent_back_and_merging_in_one_word', () => {
  assert.deepEqual(jobMeta(job({ status: 'changes_requested', machine: 'buildbox' })), { machine: 'buildbox', word: 'sent back', clock: false });
  assert.deepEqual(jobMeta(job({ status: 'merging', machine: 'buildbox' })), { machine: null, word: 'merging', clock: false });
});

test('prLabel_gives_a_github_pull_request_number_and_nothing_else', () => {
  assert.equal(prLabel(job({ status: 'in_review', pr_url: 'https://github.com/acme/web/pull/48' })), '#48');
  assert.equal(prLabel(job({ status: 'in_review', pr_url: 'javascript:alert(1)' })), '');
  assert.equal(prLabel(job({ status: 'in_review' })), '');
});
