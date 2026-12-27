// What may become of a result, and what a press on it sends (SPEC, Results and delivery).
import test from 'node:test';
import assert from 'node:assert/strict';
import { branchCommands, decisionBody, finishable, lastTrouble, leftInPart, leftOpen, mergeNeedsLook, offersFor, standingWords, tickedAtFirst } from '../web/lib/accepting.js';

const sha = 'a'.repeat(40);
const ref = 'home-tasks:demo-1';
const packet = { job_id: 'jb_1', attempt: 1, round: 0, head_sha: sha, packet_digest: 'p', accept_blockers: [], merge_blockers: [], changed_tasks: {},
  eligible_refs_after_merge: [ref], authorized_refs: [], lifted_by_reading: [], actions: [] };
const job = { id: 'jb_1', status: 'in_review', repo: 'octo/demo', machine: 'buildbox', attempt: 1, round: 0, head_sha: sha, pr_url: null, task_ref: ref, graph_version: 2, packet };
const way = (how, reason = null) => ({ how, ok: !reason, reason });
const stored = (...ways) => ({ result: { head_sha: sha }, current: true, ways, default_how: null });
const CHANGED = 'The task changed.';

test('the ways a repo has are offered, and one line says why the others are missing', () => {
  const reason = 'This repo is not on GitHub.';
  assert.deepEqual(offersFor(job, stored(way('branch'), way('pull_request', reason), way('merge', reason))),
    { ways: ['branch'], missing: [{ what: 'a pull request or a merge', reason }] });
  assert.deepEqual(offersFor(job, stored(way('branch'), way('pull_request'), way('merge'))).ways, ['pull_request', 'merge', 'branch']);
  assert.deepEqual(offersFor(job, { ...stored(way('branch'), way('pull_request')), default_how: 'branch' }).ways, ['branch', 'pull_request']);
});

test('nothing is offered for a result that is not on screen, or not the one the job has', () => {
  assert.deepEqual(offersFor(job, null).ways, []);
  assert.deepEqual(offersFor(job, { ...stored(way('branch')), current: false }).ways, []);
  assert.deepEqual(offersFor({ ...job, head_sha: 'b'.repeat(40) }, stored(way('branch'))).ways, []);
  assert.deepEqual(offersFor({ ...job, fix_job: 'jb_2' }, stored(way('branch'))).ways, []);
  assert.deepEqual(offersFor({ ...job, status: 'delivering' }, stored(way('branch'))).ways, []);
});

test('what the checks hold against a merge leaves the other ways, and what they hold against the work leaves none', () => {
  const all = stored(way('branch'), way('pull_request'), way('merge'));
  const merge = offersFor({ ...job, packet: { ...packet, merge_blockers: ['Turn on the check.'] } }, all);
  assert.deepEqual(merge, { ways: ['pull_request', 'branch'], missing: [{ what: 'a merge', reason: 'Turn on the check.' }] });
  assert.deepEqual(offersFor({ ...job, packet: { ...packet, accept_blockers: ['No verified result.'], merge_blockers: ['No verified result.'] } }, all).ways, []);
  assert.deepEqual(offersFor({ ...job, packet: null }, all).ways, []);
  // The owner can answer this one, by saying they have read the task as it is now.
  assert.deepEqual(offersFor({ ...job, packet: { ...packet, merge_blockers: [CHANGED], lifted_by_reading: [CHANGED] } }, all).ways, ['pull_request', 'merge', 'branch']);
});

test('merged work ticks its tasks, a pull request none, a branch only when a branch is all there can be', () => {
  assert.deepEqual(tickedAtFirst(job, 'merge'), [ref]);
  assert.deepEqual(tickedAtFirst(job, 'pull_request'), []);
  assert.deepEqual(tickedAtFirst(job, 'branch', ['pull_request', 'branch']), []);
  assert.deepEqual(tickedAtFirst(job, 'branch', ['branch']), [ref]);
  assert.deepEqual(tickedAtFirst({ ...job, finishes: [] }, 'merge'), []);
  // It asks for something else now, so finishing it is yours to say.
  const changed = { ...job, graph_version: null, packet: null, changed_tasks: { [ref]: 'r2' } };
  assert.deepEqual(tickedAtFirst(changed, 'merge'), []);
  assert.deepEqual(tickedAtFirst({ ...changed, finishes: [ref] }, 'merge'), []);
  assert.deepEqual(finishable({ task_ref: 'typed by hand' }), []);
});

test('a press names the commit and the packet it was opened for, or is refused here', () => {
  assert.deepEqual(decisionBody(job, { how: 'branch', headSha: sha, refs: [ref] }), { head_sha: sha, refs: [ref], packet_digest: 'p' });
  assert.throws(() => decisionBody(job, { how: 'branch', headSha: 'b'.repeat(40) }), /changed while you were reading/);
  assert.throws(() => decisionBody(job, { how: 'branch', packet: { ...packet, packet_digest: 'old' } }), /changed while/);
  assert.throws(() => decisionBody({ ...job, head_sha: null }, { how: 'branch' }));
  assert.throws(() => decisionBody(job, { refs: ['home-tasks:other'] }));
  const changed = { ...packet, merge_blockers: [CHANGED], lifted_by_reading: [CHANGED], changed_tasks: { [ref]: 'r2' }, eligible_refs_after_merge: [] };
  assert.deepEqual(decisionBody({ ...job, packet: changed }, { how: 'merge', refs: [], seen: changed.changed_tasks }).changed_tasks_seen, { [ref]: 'r2' });
  assert.deepEqual(decisionBody({ id: 'jb_1', head_sha: sha }, { how: 'merge' }), { head_sha: sha });
});

test('a pull request is merged from a list only when nothing about it has to be read first', () => {
  const open = { ...job, status: 'pr_open' };
  assert.equal(mergeNeedsLook(open), null);
  assert.equal(mergeNeedsLook({ ...open, packet: { ...packet, merge_blockers: [CHANGED], lifted_by_reading: [CHANGED] } }), CHANGED);
  assert.match(mergeNeedsLook({ ...open, packet: null }), /could not be read/);
  assert.ok(mergeNeedsLook(job));
});

test('the page says that nothing is published before you accept, and where the commit is', () => {
  assert.match(standingWords(job), /^Nothing is published yet: the commit is only on buildbox\./);
  assert.match(standingWords({ ...job, pr_url: 'https://github.com/octo/demo/pull/7', delivered_sha: 'b'.repeat(40) }), /newer than pull request #7, which still shows commit bbbbbbbbbb/);
  const going = { ...job, status: 'delivering', how: 'pull_request', lease_until: null };
  assert.match(standingWords(going, { online: false }), /waits for buildbox, which is off/);
  assert.match(standingWords(going, { online: true }), /in a moment/);
  assert.match(standingWords({ ...going, lease_until: 200 }, { now: 100 }), /opening the pull request now/);
  assert.match(standingWords({ ...going, lease_until: 50 }, { now: 100 }), /stopped answering/);
  assert.match(standingWords({ ...job, status: 'pr_open', fix_job: 'jb_2' }), /A session is putting its refused merge right/);
  assert.match(standingWords({ ...job, status: 'delivered' }), /The branch is in octo\/demo on buildbox, and nowhere else/);
});

test('a delivery that failed halfway is never told as nothing being published', () => {
  const at = (kind, detail, attempt = 1) => [{ kind, attempt, detail }];
  assert.equal(leftInPart(job, at('job.delivery_failed', { problem: 'no_gh' })), null);
  assert.equal(leftInPart(job, at('worker.pushed', {})), 'branch');
  assert.equal(leftInPart(job, at('worker.pushed', {}, 0)), null);
  assert.equal(leftInPart(job, at('job.delivery_failed', { problem: 'internal_error' })), 'unknown');
  for (const left of ['branch', 'unknown']) assert.doesNotMatch(standingWords(job, { left }), /Nothing is published/);
});

test('only the newest thing that went wrong with a result is told', () => {
  const event = (seq, kind, detail = {}) => ({ seq, kind, detail });
  const failed = event(5, 'job.delivery_failed', { reason: 'gh: not signed in' });
  assert.deepEqual(lastTrouble(job, [event(4, 'run.ready'), failed]), { tone: 'bad', text: 'buildbox could not deliver it: gh: not signed in' });
  assert.equal(lastTrouble(job, [failed, event(6, 'job.accepted'), event(7, 'job.delivery_withdrawn')]), null);
  assert.equal(lastTrouble({ ...job, status: 'pr_open' }, [event(8, 'job.merge_failed', { problem: 'checks_running' })]).tone, 'wait');
  assert.equal(lastTrouble({ ...job, status: 'merged' }, [failed]), null);
});

test('tasks nobody called done are open only once the work has landed', () => {
  assert.deepEqual(leftOpen({ ...job, status: 'delivered' }), [ref]);
  assert.deepEqual(leftOpen({ ...job, status: 'delivered', packet: { ...packet, authorized_refs: [ref] } }), []);
  assert.deepEqual(leftOpen(job), []);
});

test('a command is safe to paste whatever the folder and the branches are called', () => {
  assert.deepEqual(branchCommands({ branch: 'lightkeeper/jb_1-1', base: 'main', folder: '/home/you/code/demo' }).map((one) => one.command),
    ['cd /home/you/code/demo', 'git diff main...lightkeeper/jb_1-1', 'git switch main && git merge lightkeeper/jb_1-1']);
  assert.equal(branchCommands({ branch: 'b', base: null, folder: "/my code/it's $(here)" })[0].command, "cd '/my code/it'\\''s $(here)'");
  assert.deepEqual(branchCommands({ branch: 'b', base: null, folder: null }).map((one) => one.command), ['git show b', 'git merge b']);
});
