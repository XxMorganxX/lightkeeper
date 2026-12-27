import { test } from 'node:test';
import assert from 'node:assert/strict';
import { latestCheck, checkView, checkWords } from '../web/lib/plan_check.js';
import { planView } from '../web/lib/plan_view.js';

const view = planView({ blocks: [
  { title: 'Fix sync', tickets: ['dev:ITEM-1'], done_when: ['Tests pass', 'Empty rows are skipped'] },
  { title: 'Show state', tickets: ['dev:ITEM-2'], done_when: ['The page shows the time'] },
] });
const check = (fields) => ({ id: 'jb_c', kind: 'check', parent_job: 'parent', status: 'checked', created_at: 2,
  targets: [{ block: 1, job: 'one', head_sha: 'a' }, { block: 2, job: 'two', head_sha: 'b' }], ...fields });
const stored = (verdict, first = 'met') => ({ verdict, report: {
  summary: 'Ran both.',
  runs: [
    { block: 1, criteria: [{ criterion: 2, result: first, evidence: 'Saw an empty row kept.' }, { criterion: 1, result: 'met', evidence: 'ok' }],
      alerts: [{ level: 'high', what: 'Touches the exporter.' }] },
    { block: 2, criteria: [{ criterion: 1, result: 'unverified', evidence: 'No display.' }], alerts: [] },
  ],
  conflicts: [{ blocks: [1, 2], what: 'Both rename the column.' }],
  merge_conflicts: [{ block: 2, files: ['a.js'] }],
} });

test('only the newest check job of this plan speaks for it', () => {
  const jobs = [check({ id: 'old', created_at: 1 }), check({ id: 'new', created_at: 3 }),
    check({ id: 'other', parent_job: 'elsewhere', created_at: 9 }), { id: 'run', kind: 'code', parent_job: 'parent', created_at: 10 }];
  assert.equal(latestCheck(jobs, 'parent').id, 'new');
  assert.equal(latestCheck(jobs, 'nobody'), null);
  assert.equal(checkView(null, null, view), null);
});

test('each answer is shown against the plan’s own criterion, in the plan’s order', () => {
  const shown = checkView(check(), stored('fail', 'unmet'), view, []);
  assert.equal(shown.state, 'failed');
  assert.deepEqual(shown.runs[0].criteria.map((one) => [one.text, one.result]), [['Tests pass', 'met'], ['Empty rows are skipped', 'unmet']]);
  assert.deepEqual(shown.runs[0].alerts, [{ high: true, what: 'Touches the exporter.' }]);
  assert.deepEqual(shown.runs[1].mergeFiles, ['a.js']);
  assert.equal(shown.runs[0].mergeFiles, null);
  assert.deepEqual(shown.conflicts, [{ blocks: [1, 2], what: 'Both rename the column.' }]);
});

test('the verdict is the service’s: the page never derives pass or fail from the answers', () => {
  assert.equal(checkView(check(), stored('pass', 'unmet'), view).state, 'passed');
  assert.equal(checkView(check(), { verdict: 'fail', report: { runs: [] } }, view).state, 'failed');
});

test('it says whether work was sent back, and when a run has moved past the checked commit', () => {
  const jobs = [{ id: 'one', head_sha: 'a', feedback: 'From the automatic check (jb_c), not from the owner.' }, { id: 'two', head_sha: 'newer', feedback: null }];
  const shown = checkView(check(), stored('fail', 'unmet'), view, jobs);
  assert.deepEqual(shown.sentBack, [1]);
  assert.deepEqual(shown.runs.map((run) => run.moved), [false, true]);
  assert.match(checkWords(shown), /Sent back automatically, once: run 1/);
  assert.match(checkWords(checkView(check(), stored('fail', 'unmet'), view, [])), /Flagged only/);
});

test('a check that is waiting, running, unread or failed to run says so and shows no answers', () => {
  assert.equal(checkView(check({ status: 'queued' }), null, view).word, 'Waiting for a machine');
  assert.equal(checkView(check({ status: 'running' }), null, view).state, 'live');
  assert.equal(checkView(check(), null, view).state, 'loading');
  const broken = checkView(check({ status: 'failed', note: 'the commit of run 2 could not be fetched' }), null, view);
  assert.equal(broken.state, 'broken');
  assert.equal(checkWords(broken), 'the commit of run 2 could not be fetched');
});
