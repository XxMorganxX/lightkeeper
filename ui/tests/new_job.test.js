import test from 'node:test';
import assert from 'node:assert/strict';
import { addedWords, createJob } from '../web/lib/new_job.js';

function fake(job, release) {
  const calls = [];
  return { calls,
    addJob: async (fields) => { calls.push(['add', fields]); return job; },
    act: async (id, what) => { calls.push([what, id]); return release(); } };
}
const held = { id: 'jb_1', status: 'held' };
const fields = { title: 'Fix it', prompt: 'Do it.', repo: 'octo/demo' };

test('create and run adds the job and releases it once', async () => {
  const api = fake(held, () => ({ ...held, status: 'queued' }));
  const made = await createJob(api, fields, true);
  assert.deepEqual(api.calls, [['add', fields], ['release', 'jb_1']]);
  assert.equal(addedWords(made, true), 'Added and queued.');
});

test('save on hold tells the service, and releases nothing', async () => {
  const api = fake(held, () => assert.fail('released'));
  const made = await createJob(api, fields, false);
  assert.deepEqual(api.calls, [['add', { ...fields, manual_release: true }]]);
  assert.match(addedWords(made, false), /on hold/);
});

test('a held check is never released from the form, and an unanswered release is said so, not repeated', async () => {
  const stopped = fake({ ...held, preflight: { held: true } }, () => assert.fail('released'));
  assert.match(addedWords(await createJob(stopped, fields, true), true), /holds it/);
  let releases = 0;
  const lost = fake(held, () => { releases += 1; throw new Error('gone'); });
  assert.match(addedWords(await createJob(lost, fields, true), true), /not confirmed/);
  assert.equal(releases, 1);
});
