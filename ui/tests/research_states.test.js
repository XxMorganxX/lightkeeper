// Research jobs (SPEC, Research, plans and checks) in the page's states, words and counts.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { actionsFor, placeFor, waitsFor } from '../web/lib/job_states.js';
import { jobPhrase, jobDot } from '../web/lib/job_words.js';
import { statusLabel, statusTone } from '../web/lib/format.js';
import { describeEvent } from '../web/lib/trace_words.js';
import { notificationFor, needsJobLookup, waitingSummary } from '../web/lib/notification_rule.js';

const research = (status, extra = {}) => ({ id: 'jb_0123456789ab', kind: 'research', status, title: 'Research: login', repo: 'acme/web', stalled: false, ...extra });

test('a reported research job waits on the owner for the plan decision', () => {
  assert.equal(placeFor(research('reported')), 'needs');
  assert.equal(waitsFor(research('reported')), 'plan');
});

test('a planned research job is finished and waits on no one', () => {
  assert.equal(placeFor(research('planned')), 'finished');
  assert.equal(waitsFor(research('planned')), null);
});

test('a reported plan can only be dismissed from the job page', () => {
  assert.deepEqual(actionsFor(research('reported')), ['reject']);
  assert.deepEqual(actionsFor(research('planned')), []);
});

test('a rejected research job reads as dismissed, not as a failure', () => {
  assert.equal(statusLabel(research('rejected')), 'Dismissed');
  assert.equal(statusTone(research('rejected')), null);
  assert.equal(jobDot(research('rejected')), 'off');
  assert.equal(statusLabel({ status: 'rejected' }), 'Rejected');
});

test('research states read in plain words', () => {
  assert.equal(statusLabel(research('reported')), 'Plan waiting');
  assert.equal(statusTone(research('reported')), 'wait');
  assert.equal(statusLabel(research('planned')), 'Plan approved');
  assert.equal(jobPhrase(research('reported')), 'Plan ready for your approval');
  assert.equal(jobPhrase(research('planned')), 'Plan approved, its blocks are queued');
  assert.equal(jobPhrase(research('running', { machine: 'buildbox' })), 'Researching on buildbox');
  assert.equal(jobDot(research('reported')), 'lamp');
});

test('research trace events read in short words', () => {
  const cases = [
    [{ kind: 'research.report_stored', detail: { blocks: 3, tickets: 7 } }, 'Report stored', '3 blocks, 7 tasks'],
    [{ kind: 'run.reported', machine: 'buildbox' }, 'Plan reported', ''],
    [{ kind: 'job.plan_approved', actor: 'owner', detail: { jobs: ['jb_1', 'jb_2'] } }, 'Plan approved', '2 blocks queued by owner'],
    [{ kind: 'research.watch_added', actor: 'owner', detail: { repo: 'acme/web', topic: 'login' } }, 'Watch added', 'acme/web: login'],
    [{ kind: 'research.watch_removed', detail: { repo: 'acme/web', topic: 'login' } }, 'Watch stopped', 'acme/web: login'],
    [{ kind: 'worker.reading_prepared', detail: { repos: 2, notes: 3 } }, 'Reading ready', '2 repos, 3 notes'],
    [{ kind: 'worker.note_refused', detail: { path: 'x.md', reason: 'outside the notes root' } }, 'Note refused', 'x.md: outside the notes root'],
    [{ kind: 'worker.report_uploaded' }, 'Report uploaded', ''],
  ];
  for (const [event, label, detail] of cases) {
    const words = describeEvent(event);
    assert.equal(words.label, label, event.kind);
    assert.equal(words.detail, detail, event.kind);
  }
  assert.equal(describeEvent({ kind: 'worker.note_refused', detail: {} }).tone, 'bad');
  assert.equal(describeEvent({ kind: 'worker.report_uploaded' }).story, false);
});

test('an added block job says which block of which plan', () => {
  const words = describeEvent({ kind: 'job.enqueued', actor: 'owner', detail: { parent_job: 'jb_aaaaaaaaaaaa', block: 2 } });
  assert.equal(words.label, 'Added');
  assert.equal(words.detail, 'as block 2 of the plan of jb_aaaaaaaaaaaa');
});

const TEXTS = { plan_title: 'A plan waits for your approval', plan_body: '{title} ({repo})' };

test('a reported run notifies while its plan still waits', () => {
  const event = { kind: 'run.reported', job_id: 'jb_0123456789ab', summary: 's', detail: {} };
  assert.equal(needsJobLookup(event), true);
  assert.deepEqual(notificationFor(event, research('reported'), TEXTS), { jobId: 'jb_0123456789ab', kind: 'plan', title: 'A plan waits for your approval', body: 'Research: login (acme/web)' });
  assert.equal(notificationFor(event, research('planned'), TEXTS), null);
});

test('a plan notification has words even when the config has none for it', () => {
  const event = { kind: 'run.reported', job_id: 'jb_0123456789ab', summary: 's', detail: {} };
  const note = notificationFor(event, research('reported'), {});
  assert.equal(note.title, 'A plan waits for your approval');
});

test('the start summary counts waiting plans', () => {
  const texts = { waiting_summary_title: 'T', waiting_summary_body: '{held} held, {results} results' };
  const summary = waitingSummary([research('reported')], texts);
  assert.ok(summary);
  assert.equal(summary.jobId, 'jb_0123456789ab');
});
