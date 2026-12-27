// A batch's failed merges go to one session by themselves (SPEC, Results and delivery).
import test from 'node:test';
import assert from 'node:assert/strict';
import { failedMerges, handOver } from '../web/lib/batch_failures.js';
import { fixFacts } from '../web/lib/fix_view.js';
import { actionsFor, placeFor, waitsFor } from '../web/lib/job_states.js';
import { jobPhrase, jobMeta } from '../web/lib/job_words.js';
import { decision } from '../web/lib/today_selection.js';
import { describeEvent } from '../web/lib/trace_words.js';
import { notificationFor, waitingSummary } from '../web/lib/notification_rule.js';
import { resolveApiRoute } from '../server/route_allowlist.js';

const entry = (id, outcome, action = 'merge') => ({ row: { id, action, key: 'job:' + id }, outcome, message: 'Refused.' });
const batch = () => [entry('jb_a', 'done'), entry('jb_b', 'error'), entry('jb_c', 'error'), entry('jb_d', 'error', 'release'), entry('jb_e', 'skip')];
const open = { id: 'jb_b', title: 'B', status: 'pr_open', head_sha: 'a'.repeat(40), pr_url: 'https://github.com/o/r/pull/2' };
const fixing = { ...open, fix_job: 'jb_f' };

function calls(answer) {
  const asked = [];
  const failures = [];
  return { asked, failures, reportFailure: (error) => failures.push(error),
    api: { startFix: async (ids) => { asked.push(ids); if (answer instanceof Error) throw answer; return answer; } } };
}

test('every failed merge goes in one call, and nothing else does', async () => {
  assert.deepEqual(failedMerges(batch()), ['jb_b', 'jb_c']);
  const deps = calls({ jobs: [{ id: 'jb_f', status: 'queued' }], handed: ['jb_b', 'jb_c'], left_out: [] });
  const entries = batch();
  assert.equal(await handOver(entries, deps), '2 failures handed to one session.');
  assert.deepEqual(deps.asked, [['jb_b', 'jb_c']]);
  assert.match(entries[1].message, /^Refused\. Handed to a session\.$/);
  assert.equal(entries[3].message, 'Refused.');
  assert.deepEqual(entries.map((one) => Boolean(one.handed)), [false, true, true, false, false]);
});

test('work on two machines goes to a session on each', async () => {
  const deps = calls({ jobs: [{ status: 'queued' }, { status: 'queued' }], handed: ['jb_b', 'jb_c'], left_out: [] });
  assert.equal(await handOver(batch(), deps), '2 failures handed to 2 sessions.');
});

test('a batch with no failed merge asks for nothing', async () => {
  const deps = calls(null);
  assert.equal(await handOver([entry('jb_a', 'done'), entry('jb_d', 'error', 'release')], deps), '');
  assert.deepEqual(deps.asked, []);
});

test('what was left out, and a session that waits for release, are said', async () => {
  const entries = batch();
  const words = await handOver(entries, calls({ jobs: [{ status: 'held' }], handed: ['jb_b'], left_out: [{ job: 'jb_c', reason: 'Tried before.' }] }));
  assert.match(words, /1 failure handed to one session, which waits for your release/);
  assert.match(entries[2].message, /Not handed to a session: Tried before\./);
});

test('a hand over that fails is said on each failure and never thrown', async () => {
  const deps = calls(new Error('down'));
  const entries = batch();
  assert.match(await handOver(entries, deps), /were not handed/);
  assert.match(entries[1].message, /not handed to a session: .*down/);
  assert.equal(deps.failures.length, 1);
});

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

test('the call goes out with the approver token', () => {
  const route = resolveApiRoute('POST', '/v1/fixes', new URLSearchParams());
  assert.deepEqual([route.keyRole, route.upstreamPath, route.forwardsBody], ['approver', '/v1/fixes', true]);
  assert.equal(resolveApiRoute('GET', '/v1/fixes', new URLSearchParams()).allowed, false);
});
