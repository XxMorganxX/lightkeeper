import test from 'node:test';
import assert from 'node:assert/strict';
import { planPress, groupJobs } from '../web/lib/plan_press.js';

const job = { id: 7, status: 'reported', kind: 'research' };
const known = { state: 'ok', sha256: 'aaa' };

test('the first press on a waiting plan arms it for that report', () => {
  assert.deepEqual(planPress({ job, known, armed: null, busy: false }), { action: 'arm', armed: { id: 7, sha256: 'aaa' } });
});

test('the second press on the same report approves', () => {
  assert.deepEqual(planPress({ job, known, armed: { id: 7, sha256: 'aaa' }, busy: false }), { action: 'approve' });
});

test('a press armed for an older report only arms again', () => {
  assert.equal(planPress({ job, known: { state: 'ok', sha256: 'bbb' }, armed: { id: 7, sha256: 'aaa' }, busy: false }).action, 'arm');
});

test('a press armed for another plan only arms this one', () => {
  assert.equal(planPress({ job, known, armed: { id: 8, sha256: 'aaa' }, busy: false }).action, 'arm');
});

test('presses while an approve is in flight are ignored', () => {
  assert.equal(planPress({ job, known, armed: { id: 7, sha256: 'aaa' }, busy: true }).action, 'ignore');
});

test('a plan not waiting, or whose report is not loaded, cannot be pressed', () => {
  assert.equal(planPress({ job: { ...job, status: 'planned' }, known, armed: null, busy: false }).action, 'ignore');
  assert.equal(planPress({ job, known: { state: 'loading' }, armed: null, busy: false }).action, 'ignore');
  assert.equal(planPress({ job: null, known, armed: null, busy: false }).action, 'ignore');
});

test('a waiting plan is grouped under the plan decision and counted as waiting', () => {
  const jobs = [
    { id: 3, status: 'planned', kind: 'research' },
    { id: 2, status: 'reported', kind: 'research' },
    { id: 1, status: 'in_review', pr_url: 'https://x' },
  ];
  const groups = groupJobs(jobs);
  assert.deepEqual(groups.plan.map((j) => j.id), [2]);
  assert.ok(groups.needs.some((j) => j.id === 2));
  assert.ok(groups.finished.some((j) => j.id === 3));
});

test('a plan of one task in one run goes on one press; a checked one only with a sound challenge of this attempt', () => {
  const one = { ...known, report: { blocks: [{ tickets: ['item-1'] }] } };
  assert.equal(planPress({ job, known: one, armed: null, busy: false }).action, 'approve');
  const checked = { ...job, graph_version: 2, attempt: 2 };
  const sound = { ...one, attempt: 2, challenge: { verdict: 'sound' } };
  assert.equal(planPress({ job: checked, known: sound, armed: null, busy: false }).action, 'approve');
  for (const patch of [{ attempt: 1 }, { challenge: null }, { challenge: { verdict: 'unsound' } }]) {
    assert.equal(planPress({ job: checked, known: { ...sound, ...patch }, armed: null, busy: false }).action, 'ignore');
  }
});
