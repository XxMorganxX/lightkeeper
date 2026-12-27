import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkFound, premisePlaces, premiseState } from '../web/lib/premise_words.js';

test('says_what_changed_and_nothing_before_a_check', () => {
  assert.match(premiseState({ preflight: { premise: 'changed' } }), /may already be done/);
  for (const job of [null, {}, { preflight: null }, { preflight: { premise: 'toString' } }]) assert.equal(premiseState(job), null);
});

test('lists_each_place_and_none_for_a_job_without_a_premise', () => {
  const premise = { checked_sha: 'a'.repeat(40), seen: [{ path: 'loop.py', line: 12, quote: 'x', shows: 'The timer.' }] };
  assert.deepEqual(premisePlaces({ premise }), [{ where: 'loop.py:12', shows: 'The timer.' }]);
  assert.deepEqual(premisePlaces({ premise: null }), []);
});

test('says_what_the_check_before_the_run_found', () => {
  assert.deepEqual(checkFound('sound'), { text: 'The problem is there and an agent can fix it', bad: false });
  assert.equal(checkFound('already_done').bad, true);
  assert.deepEqual(checkFound('some_new_one'), { text: 'some new one', bad: false });
});

// The same decision holds a job whose text names nothing that shows it is done, so the words may not say more.
test('a_hold_for_want_of_a_check_does_not_claim_an_agent_would_be_stopped', () => {
  assert.deepEqual(checkFound('blocked'),
    { text: 'An agent could not finish this, or could not show that it had', bad: true });
});
