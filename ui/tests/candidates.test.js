import { test } from 'node:test';
import assert from 'node:assert/strict';
import { candidateRows, proposalRows, researchPools, researchRows } from '../web/lib/research_view.js';
import { pageTask } from './service_tasks.js';

const tasks = [1, 2, 3].map(n => pageTask({ ref: 'ITEM-' + n, title: 'Change ' + n, repo: 'org/web' }, 'dev', 'Dev'));
const refs = tasks.slice(0, 2).map(t => t.ref);
const job = { id: 'research', kind: 'research', title: 'Research org/web: sync', repo: 'org/web', ticket_refs: refs, status: 'declined' };
const event = (seq, fields) => ({ kind: 'research.proposed', seq, ts: seq, detail: {
  repo: job.repo, ticket_refs: refs, key: 'same', outcome: 'skipped', skip_reason: 'already_evaluated', ...fields,
} });
const candidates = (jobs, events = []) => candidateRows(researchRows(jobs), proposalRows(events, tasks), tasks);

test('a group kept separate is visible once even after a repeated proposal', () => {
  const rows = candidates([job], [event(1, { outcome: 'added', job_id: job.id }), event(2)]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].words, 'Kept separate');
  assert.deepEqual(rows[0].tickets.map(t => t.title), ['Change 1', 'Change 2']);
  assert.equal(rows[0].jobId, job.id);
});

test('active research appears before older outcomes even without proposal events', () => {
  const rows = candidates([job, { ...job, id: 'live', status: 'running', ticket_refs: [refs[1], 'dev:ITEM-3'] }]);
  assert.deepEqual(rows.map(r => r.words), ['Researching', 'Kept separate']);
});

test('plans move out of candidates even if their only recent proposal was a skip', () => {
  for (const status of ['reported', 'planned']) {
    assert.deepEqual(candidates([{ ...job, status, input_key: 'same' }], [event(1)]), []);
  }
});

test('a skipped candidate has a reason, with no implied job or approval', () => {
  const rows = candidates([], [event(1), event(2, { skip_reason: 'cap_reached' })]);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].words, 'Daily limit reached');
  assert.equal(rows[0].jobId, null);
});

test('eligible tasks come from every source, are distinct from proposals and exclude closed or held work', () => {
  const other = pageTask({ ref: 'ITEM-1', repo: 'Org/Web' }, 'github', 'GitHub issues');
  const pool = researchPools([...tasks, pageTask({ ref: 'ITEM-4', repo: 'org/web', state: 'closed' }, 'dev'), pageTask({ ref: 'ITEM-5', repo: null, why_not: 'It names no repository.' }), other],
    [{ task_ref: 'dev:ITEM-3', status: 'running' }]);
  assert.deepEqual(pool, [{ repo: 'org/web', tasks: [...tasks.slice(0, 2), other] }]);
  assert.deepEqual(candidates([]), []);
});

test('a later review replaces a capped suggestion only when it covers the entire group', () => {
  const skipped = event(2, { skip_reason: 'cap_reached' });
  const review = { ...job, status: 'running', created_at: 3, ticket_refs: [...refs, 'dev:ITEM-3'] };
  assert.deepEqual(candidates([review], [skipped]).map(r => r.jobId), [review.id]);
  for (const change of [{ created_at: 1 }, { ticket_refs: [refs[0], 'dev:ITEM-3'] }, { status: 'failed' }]) {
    assert.ok(candidates([{ ...review, ...change }], [skipped]).some(r => r.words === 'Daily limit reached'));
  }
});
