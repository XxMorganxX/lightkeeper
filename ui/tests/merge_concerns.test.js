// The page's side of a merge that something is wrong with (SPEC, Results and delivery).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mayMerge, mergeAnyway, needsReason, reasonWords } from '../web/lib/merge_concerns.js';
import { ApiError } from '../web/lib/api.js';
import { runBatch } from '../web/lib/today_selection.js';
import { failedMerges } from '../web/lib/batch_failures.js';

const concerns = [{ key: 'check:CI/lint:failed', kind: 'check', name: 'lint', state: 'failed', text: 'lint failed.' }];
const refused = () => new ApiError(409, 'merge_needs_reason', 'Not merged. 1 check failed: lint. Say why it should merge anyway.');

test('merge_waits_for_the_concerns_and_then_for_a_reason', () => {
  assert.equal(mayMerge(null, 'because'), false);
  assert.equal(mayMerge([], ''), true);
  assert.equal(mayMerge(concerns, '  '), false);
  assert.equal(mayMerge(concerns, 'Broken on main too'), true);
});

test('the_call_names_the_concerns_that_were_on_screen_and_a_one_line_reason', () => {
  assert.deepEqual(mergeAnyway([], 'x'), {});
  assert.deepEqual(mergeAnyway(concerns, ' Broken on\nmain too '), { merge_anyway: { reason: 'Broken on main too', seen: ['check:CI/lint:failed'] } });
});

test('in_a_batch_it_is_left_to_you_and_never_handed_to_a_session', async () => {
  assert.equal(needsReason(refused()), true);
  assert.match(reasonWords(refused()), /Open the job to do that\.$/);
  const row = { key: 'job:a', id: 'a', action: 'merge', head: 'h', body: { head_sha: 'h' } };
  const seen = [];
  const reported = [];
  const result = await runBatch([row], { current: () => row, api: { act: async () => { throw refused(); } },
    reportFailure: (err) => reported.push(err), progress: (_, outcome, message) => seen.push({ outcome, message }) });
  assert.deepEqual([result.done, result.failed, reported.length], [0, 0, 0]);
  assert.equal(seen.at(-1).outcome, 'skip');
  assert.deepEqual(failedMerges([{ outcome: seen.at(-1).outcome, row }]), []);
});
