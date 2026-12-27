import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveApiRoute } from '../server/route_allowlist.js';

const JOB = 'jb_0123456789ab';
const query = (text) => new URLSearchParams(text);

test('forwards_a_read_of_live_output_with_its_offsets', () => {
  const route = resolveApiRoute('GET', `/v1/jobs/${JOB}/live`, query('attempt=1&round=0&after=120'));
  assert.equal(route.allowed, true);
  assert.equal(route.upstreamPath, `/v1/jobs/${JOB}/live?attempt=1&round=0&after=120`);
  assert.equal(route.forwardsBody, false);
});

test('never_forwards_a_post_of_live_output', () => {
  // Posting is the worker's call; the page must not reach it with the UI's tokens.
  const route = resolveApiRoute('POST', `/v1/jobs/${JOB}/live`, query('round=0&offset=0'));
  assert.deepEqual([route.allowed, route.status], [false, 405]);
});

test('refuses_a_malformed_offset_or_job', () => {
  assert.equal(resolveApiRoute('GET', `/v1/jobs/${JOB}/live`, query('after=-1')).allowed, false);
  assert.equal(resolveApiRoute('GET', `/v1/jobs/${JOB}/live`, query('offset=3')).allowed, false);
  assert.equal(resolveApiRoute('GET', '/v1/jobs/..%2Fx/live', query('')).allowed, false);
});
