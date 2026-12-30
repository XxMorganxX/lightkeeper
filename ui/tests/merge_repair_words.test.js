// How a merge that a session is putting right shows (SPEC, Results and delivery).
import test from 'node:test';
import assert from 'node:assert/strict';
import { fixFacts } from '../web/lib/fix_view.js';
import { actionsFor, placeFor, waitsFor } from '../web/lib/job_states.js';
import { jobPhrase, jobMeta } from '../web/lib/job_words.js';
import { decision } from '../web/lib/today_selection.js';
import { describeEvent } from '../web/lib/trace_words.js';
import { notificationFor, waitingSummary } from '../web/lib/notification_rule.js';
import { resolveApiRoute } from '../server/route_allowlist.js';

const open = { id: 'jb_b', title: 'B', status: 'pr_open', head_sha: 'a'.repeat(40), pr_url: 'https://github.com/o/r/pull/2' };
const fixing = { ...open, fix_job: 'jb_f' };

test('a job a session is fixing waits on no one and offers no decision', () => {
  assert.equal(waitsFor(fixing), null);
  assert.equal(placeFor(fixing), 'work');
  assert.deepEqual(actionsFor(fixing), []);
  assert.ok(decision(fixing).skip);
  assert.match(jobPhrase(fixing), /a session is fixing it/);
  assert.equal(jobMeta(fixing).word, 'being fixed');
  assert.equal(waitsFor(open), 'merge');
});

test('a fix can be cancelled and not requeued', () => {
  assert.deepEqual(actionsFor({ kind: 'fix', status: 'running' }), ['cancel']);
  assert.deepEqual(actionsFor({ kind: 'fix', status: 'failed' }), ['cancel']);
  assert.equal(placeFor({ kind: 'fix', status: 'handled' }), 'finished');
});

test('the fix names its pull requests with what is left, and a job names its session or its note', () => {
  const fix = { id: 'jb_f', kind: 'fix', status: 'handled', targets: [{ job: 'jb_b', title: 'B', repo: 'o/r', pr_url: open.pr_url, reason: 'Refused.' }] };
  assert.equal(fixFacts(fix, [{ ...open, note: 'Robin must look.' }]).items[0].after, 'Robin must look.');
  assert.equal(fixFacts({ ...fix, status: 'running' }, [fixing]).items[0].after, '');
  assert.equal(fixFacts(fixing, []).jobId, 'jb_f');
  assert.equal(fixFacts({ ...open, note: 'It now targets stage.' }, []).text, 'It now targets stage.');
  assert.equal(fixFacts(open, []), null);
});

test('the trace says it in words, and a failure a session has does not notify', () => {
  assert.equal(describeEvent({ kind: 'run.fixed', detail: { updated: 1, count: 2 } }).detail, '1 new result for 2 pull requests');
  assert.equal(describeEvent({ kind: 'job.fix_ended', detail: { result: 'unchanged', note: 'Robin must look.' } }).quote, 'Robin must look.');
  const failed = { kind: 'job.merge_failed', job_id: 'jb_b' };
  assert.equal(notificationFor(failed, fixing, { result_body: '{title}' }), null);
  assert.ok(notificationFor(failed, open, { result_body: '{title}' }));
  assert.equal(waitingSummary([fixing], {}), null);
});

test('the trace says when the service did it by itself', () => {
  assert.equal(describeEvent({ kind: 'job.fix_started', detail: { fix_job: 'jb_f', automatic: true, cause: ['conflicts'] } }).label, 'Handed to a session by Lightkeeper');
  assert.equal(describeEvent({ kind: 'job.requeued', attempt: 2, detail: { automatic: true, cause: ['base_moved'] } }).label, 'Started over to get it merged');
});

test('the call goes out with the approver token', () => {
  const route = resolveApiRoute('POST', '/v1/fixes', new URLSearchParams());
  assert.deepEqual([route.keyRole, route.upstreamPath, route.forwardsBody], ['approver', '/v1/fixes', true]);
  assert.equal(resolveApiRoute('GET', '/v1/fixes', new URLSearchParams()).allowed, false);
});
