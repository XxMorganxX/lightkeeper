import { test } from 'node:test';
import assert from 'node:assert/strict';
import { summariseLog, runSpans, median } from '../web/lib/log_stats.js';

// Noon local time on a fixed day, so day buckets do not depend on the test machine's time zone.
const NOON = new Date(2026, 10, 28, 12, 0, 0).getTime() / 1000;
const DAY = 86400;

function job(id, status, fields = {}) {
  return { id, title: `Job ${id}`, repo: 'owner/repo', machine: 'buildbox', status, attempt: 1, round: 0, updated_at: NOON, released_at: NOON - 600, ...fields };
}

function ev(seq, kind, ts, fields = {}) {
  return { seq, kind, ts, attempt: 1, round: 0, detail: {}, ...fields };
}

test('median of an odd and an even list, and of nothing', () => {
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([4, 1, 3, 2]), 2.5);
  assert.equal(median([]), null);
});

test('run spans pair each start or resume with the report that ended it', () => {
  const spans = runSpans([
    ev(1, 'job.released', 100),
    ev(2, 'run.started', 110),
    ev(3, 'run.ready', 150),
    ev(4, 'job.sent_back', 300),
    ev(5, 'run.resumed', 310),
    ev(6, 'run.ready', 330),
  ]);
  assert.deepEqual(spans, [{ start: 110, end: 150 }, { start: 310, end: 330 }]);
});

test('a run that has not reported yet is not a finished span', () => {
  assert.deepEqual(runSpans([ev(1, 'run.started', 110)]), []);
});

test('figures count accepted, rejected and failed jobs finished inside the range', () => {
  const jobs = [
    job('a', 'merged'),
    job('b', 'delivered', { updated_at: NOON - 2 * DAY }),
    job('c', 'rejected'),
    job('d', 'failed', { updated_at: NOON - 3 * DAY }),
    job('e', 'merged', { updated_at: NOON - 20 * DAY }),
    job('f', 'running'),
    job('g', 'cancelled'),
  ];
  const week = summariseLog({ jobs, eventsByJob: new Map(), now: NOON, days: 7 });
  assert.deepEqual({ accepted: week.figures.accepted, rejected: week.figures.rejected, failed: week.figures.failed }, { accepted: 2, rejected: 1, failed: 1 });
  const all = summariseLog({ jobs, eventsByJob: new Map(), now: NOON, days: null });
  assert.equal(all.figures.accepted, 3);
});

test('rows are the finished jobs in range, newest first, and never the unfinished ones', () => {
  const jobs = [job('old', 'merged', { updated_at: NOON - DAY }), job('new', 'rejected'), job('live', 'running'), job('held', 'held')];
  const { rows } = summariseLog({ jobs, eventsByJob: new Map(), now: NOON, days: 7 });
  assert.deepEqual(rows.map((r) => [r.id, r.result]), [['new', 'rejected'], ['old', 'merged']]);
});

test('a cancelled job is listed but is not one of the figures', () => {
  const { rows, figures } = summariseLog({ jobs: [job('x', 'cancelled')], eventsByJob: new Map(), now: NOON, days: 7 });
  assert.equal(rows.length, 1);
  assert.deepEqual([figures.accepted, figures.rejected, figures.failed], [0, 0, 0]);
});

test('a row says how many rounds ran and how long they took in all', () => {
  const eventsByJob = new Map([['a', [
    ev(1, 'job.released', NOON - 500),
    ev(2, 'run.started', NOON - 490),
    ev(3, 'run.ready', NOON - 450),
    ev(4, 'run.resumed', NOON - 300),
    ev(5, 'run.ready', NOON - 280),
  ]]]);
  const { rows } = summariseLog({ jobs: [job('a', 'merged', { round: 1 })], eventsByJob, now: NOON, days: 7 });
  assert.equal(rows[0].rounds, 2);
  assert.equal(rows[0].took, 60);
});

test('a row with no events falls back to the job for rounds and has no duration', () => {
  const { rows } = summariseLog({ jobs: [job('a', 'merged', { round: 2 })], eventsByJob: new Map(), now: NOON, days: 7 });
  assert.equal(rows[0].rounds, 3);
  assert.equal(rows[0].took, null);
});

test('the median runs from the release (or requeue) to the first result after it', () => {
  const eventsByJob = new Map([
    ['a', [ev(1, 'job.released', 1000), ev(2, 'run.started', 1010), ev(3, 'run.ready', 1100)]],
    ['b', [ev(4, 'job.released', 2000), ev(5, 'run.started', 2010), ev(6, 'run.failed', 2020), ev(7, 'job.requeued', 3000), ev(8, 'run.started', 3010), ev(9, 'run.ready', 3300)]],
    ['c', [ev(10, 'job.released', 5000)]],
  ]);
  const jobs = [job('a', 'merged'), job('b', 'merged'), job('c', 'failed')];
  const { figures } = summariseLog({ jobs, eventsByJob, now: NOON, days: 7 });
  // a: 100 s, b: 300 s from the requeue, c: no result.
  assert.equal(figures.medianToResult, 200);
});

test('with no result in range there is no median', () => {
  const { figures } = summariseLog({ jobs: [job('a', 'failed')], eventsByJob: new Map(), now: NOON, days: 7 });
  assert.equal(figures.medianToResult, null);
});

test('days are one bucket per calendar day, oldest first, ending today', () => {
  const jobs = [job('a', 'merged'), job('b', 'rejected'), job('c', 'failed', { updated_at: NOON - 6 * DAY }), job('d', 'merged', { updated_at: NOON - DAY })];
  const { days } = summariseLog({ jobs, eventsByJob: new Map(), now: NOON, days: 7 });
  assert.equal(days.length, 7);
  assert.deepEqual(days[6], { start: days[6].start, accepted: 1, rejected: 1, failed: 0 });
  assert.deepEqual([days[5].accepted, days[0].failed], [1, 1]);
  assert.ok(days[0].start < days[6].start);
});

test('the range "all" has no day buckets', () => {
  assert.equal(summariseLog({ jobs: [job('a', 'merged')], eventsByJob: new Map(), now: NOON, days: null }).days, null);
});
