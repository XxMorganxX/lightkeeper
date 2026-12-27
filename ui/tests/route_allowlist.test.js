import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resolveApiRoute } from '../server/route_allowlist.js';

const JOB = 'jb_0123456789ab';
const none = new URLSearchParams();

function allowed(method, path, query = none) {
  const route = resolveApiRoute(method, path, query);
  assert.equal(route.allowed, true, `${method} ${path} should be allowed, got ${JSON.stringify(route)}`);
  return route;
}

function refused(method, path, query = none) {
  const route = resolveApiRoute(method, path, query);
  assert.equal(route.allowed, false, `${method} ${path} should be refused`);
  return route;
}

test('whoami goes out with the approver key', () => {
  const route = allowed('GET', '/v1/whoami');
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, '/v1/whoami');
});

test('listing jobs goes out with the approver key and keeps status and machine filters', () => {
  const route = allowed('GET', '/v1/jobs', new URLSearchParams('status=held,queued&machine=buildbox'));
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, '/v1/jobs?status=held%2Cqueued&machine=buildbox');
});

test('reading one job goes out with the approver key', () => {
  const route = allowed('GET', `/v1/jobs/${JOB}`);
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, `/v1/jobs/${JOB}`);
});

test('adding a job goes out with the sender key and forwards the body', () => {
  const route = allowed('POST', '/v1/jobs');
  assert.equal(route.keyRole, 'sender');
  assert.equal(route.forwardsBody, true);
  assert.equal(route.upstreamPath, '/v1/jobs');
});

for (const action of ['release', 'accept', 'withdraw', 'merge', 'send_back', 'reject', 'requeue', 'cancel']) {
  test(`${action} goes out with the approver key and forwards the body`, () => {
    const route = allowed('POST', `/v1/jobs/${JOB}/${action}`);
    assert.equal(route.keyRole, 'approver');
    assert.equal(route.forwardsBody, true);
    assert.equal(route.upstreamPath, `/v1/jobs/${JOB}/${action}`);
  });
}

test('the owners calls on sources go out with the approver key, whatever a source calls its tasks', () => {
  assert.equal(allowed('GET', '/v1/sources').upstreamPath, '/v1/sources');
  assert.equal(allowed('GET', '/v1/sources/tasks', new URLSearchParams('closed=1')).upstreamPath, '/v1/sources/tasks?closed=1');
  assert.equal(allowed('GET', '/v1/sources/github/tasks/octo.demo-12').upstreamPath, '/v1/sources/github/tasks/octo.demo-12');
  for (const path of ['/v1/sources/github/settings', '/v1/sources/github/remove', '/v1/sources/github/tasks/fix_the-login.md/approve',
    '/v1/sources/github/tasks/demo-1/decline', '/v1/sources/github/tasks/demo-1/finish']) {
    const route = allowed('POST', path);
    assert.deepEqual([route.keyRole, route.forwardsBody, route.upstreamPath], ['approver', true, path]);
  }
});

test('what a connector does with its own key is not forwarded, nor a ref of another shape', () => {
  for (const [method, path] of [['POST', '/v1/sources/github/sync'], ['GET', '/v1/sources/github/news'], ['POST', '/v1/sources/github/status'], ['GET', '/v1/sources/github/tasks'],
    ['POST', '/v1/sources/github/tasks/demo-1/withdraw'], ['POST', '/v1/sources/GitHub/settings'], ['POST', '/v1/sources/github/tasks/../approve'],
    ['POST', '/v1/sources/github/tasks/a%2Fb/approve']]) refused(method, path);
  assert.equal(refused('GET', '/v1/sources/tasks', new URLSearchParams('orders=1')).code, 'query_refused');
});

test('a result is read at the commit that is named, and never written', () => {
  const at = new URLSearchParams({ head_sha: 'a'.repeat(40) });
  const route = allowed('GET', `/v1/jobs/${JOB}/result`, at);
  assert.deepEqual([route.keyRole, route.upstreamPath], ['approver', `/v1/jobs/${JOB}/result?head_sha=${'a'.repeat(40)}`]);
  assert.equal(refused('GET', `/v1/jobs/${JOB}/result`, new URLSearchParams({ head_sha: 'abc' })).status, 400);
  assert.equal(refused('PUT', `/v1/jobs/${JOB}/result`).status, 405);
  for (const path of ['delivery/report', 'delivery/renew', 'report']) refused('POST', `/v1/jobs/${JOB}/${path}`);
  refused('POST', '/v1/deliveries');
});

test('choosing a machine for a repo goes out with the approver key', () => {
  const route = allowed('POST', '/v1/workers/preferred');
  assert.deepEqual([route.keyRole, route.forwardsBody, route.upstreamPath], ['approver', true, '/v1/workers/preferred']);
});

test('listing workers goes out with the approver key', () => {
  assert.equal(allowed('GET', '/v1/workers').keyRole, 'approver');
});

test('listing events keeps after, job and limit', () => {
  const route = allowed('GET', '/v1/events', new URLSearchParams(`after=12&job=${JOB}&limit=50`));
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, `/v1/events?after=12&job=${JOB}&limit=50`);
  assert.equal(route.streaming, false);
});

test('the event stream is marked as streaming and keeps after and job', () => {
  const route = allowed('GET', '/v1/events/stream', new URLSearchParams(`after=7&job=${JOB}`));
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.streaming, true);
  assert.equal(route.upstreamPath, `/v1/events/stream?after=7&job=${JOB}`);
});

test('transcript list and transcript go out with the approver key', () => {
  assert.equal(allowed('GET', `/v1/jobs/${JOB}/transcripts`).keyRole, 'approver');
  const route = allowed('GET', `/v1/jobs/${JOB}/transcript`, new URLSearchParams('attempt=2&round=1'));
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, `/v1/jobs/${JOB}/transcript?attempt=2&round=1`);
});

test('worker calls are refused', () => {
  refused('POST', '/v1/claims');
  refused('POST', '/v1/workers/heartbeat');
  refused('POST', '/v1/workers/about');
  refused('POST', `/v1/jobs/${JOB}/renew`);
  refused('POST', `/v1/jobs/${JOB}/start`);
  refused('POST', `/v1/jobs/${JOB}/report`);
  refused('PUT', `/v1/jobs/${JOB}/transcript`);
  refused('POST', '/v1/events');
});

test('healthz and unknown paths are refused', () => {
  refused('GET', '/healthz');
  // Keys have their own door (server/routes/keys.js): forwarded here, a new key would reach the browser.
  for (const path of ['/v1/keys', '/v1/keys/confirmations', '/v1/keys/home-tasks/rotate', '/v1/keys/home-tasks/revoke']) {
    refused('GET', path);
    refused('POST', path);
  }
  refused('GET', '/v2/jobs');
  refused('GET', '/');
});

test('a known path with the wrong method is refused with 405', () => {
  assert.equal(refused('DELETE', '/v1/jobs').status, 405);
  assert.equal(refused('GET', `/v1/jobs/${JOB}/accept`).status, 405);
  assert.equal(refused('POST', '/v1/workers').status, 405);
});

test('job ids that are not jb_ plus 12 hex are refused before anything is forwarded', () => {
  for (const id of ['jb_0123456789a', 'jb_0123456789abc', 'jb_0123456789AB', 'jb_zzzzzzzzzzzz', 'xx_0123456789ab', '..', 'jb_0123456789ab%2F..']) {
    const route = refused('GET', `/v1/jobs/${id}`);
    assert.equal(route.status, 404, id);
    refused('POST', `/v1/jobs/${id}/accept`);
  }
});

test('trailing slashes and extra segments are refused', () => {
  refused('GET', '/v1/jobs/');
  refused('GET', `/v1/jobs/${JOB}/accept/extra`);
  refused('POST', `/v1/jobs/${JOB}/approve`);
  refused('POST', `/v1/jobs/${JOB}/review`);
});

test('unknown or malformed query parameters are refused with 400', () => {
  assert.equal(refused('GET', '/v1/jobs', new URLSearchParams('token=x')).status, 400);
  assert.equal(refused('GET', '/v1/events', new URLSearchParams('after=abc')).status, 400);
  assert.equal(refused('GET', '/v1/events', new URLSearchParams('job=jb_nothex')).status, 400);
  assert.equal(refused('GET', '/v1/whoami', new URLSearchParams('x=1')).status, 400);
  assert.equal(refused('POST', `/v1/jobs/${JOB}/accept`, new URLSearchParams('head_sha=1')).status, 400);
  assert.equal(refused('GET', '/v1/jobs', new URLSearchParams('status=held&status=queued')).status, 400);
});

test('the_triage_mode_is_read_and_set_with_the_approver_key', () => {
  const read = allowed('GET', '/v1/triage/mode');
  assert.equal(read.keyRole, 'approver');
  assert.equal(read.upstreamPath, '/v1/triage/mode');
  const set = allowed('POST', '/v1/triage/mode');
  assert.equal(set.keyRole, 'approver');
  assert.equal(set.forwardsBody, true);
  refused('POST', '/v1/triage_reports');
});

test('pre-flight audit is read-only and restricted to the approver route', () => {
  const path = `/v1/jobs/${JOB}/preflight`;
  assert.equal(allowed('GET', path).keyRole, 'approver');
  assert.equal(allowed('GET', path).upstreamPath, path);
  refused('POST', path);
  refused('GET', path, new URLSearchParams('all=1'));
});


test('the review summaries of Today are a fixed view, for reading only', () => {
  const route = resolveApiRoute('GET', '/v1/jobs', new URLSearchParams('view=today'));
  assert.equal(route.keyRole, 'approver');
  assert.equal(route.upstreamPath, '/v1/jobs?view=today');
  assert.equal(resolveApiRoute('GET', '/v1/jobs', new URLSearchParams('view=all')).allowed, false);
  assert.equal(resolveApiRoute('POST', '/v1/jobs', new URLSearchParams('view=today')).allowed, false);
});

test('merge concerns are read, a task found done is closed by a press, and runs are listed by project', () => {
  const read = resolveApiRoute('GET', '/v1/jobs/jb_0123456789ab/merge_concerns', new URLSearchParams());
  assert.equal(read.keyRole, 'approver');
  assert.equal(read.upstreamPath, '/v1/jobs/jb_0123456789ab/merge_concerns');
  assert.equal(resolveApiRoute('POST', '/v1/jobs/jb_0123456789ab/merge_concerns', new URLSearchParams()).allowed, false);
  const close = resolveApiRoute('POST', '/v1/sources/tracker/tasks/ITEM-4/close_done', new URLSearchParams());
  assert.equal(close.keyRole, 'approver');
  assert.equal(close.upstreamPath, '/v1/sources/tracker/tasks/ITEM-4/close_done');
  assert.equal(close.forwardsBody, true);
  assert.equal(resolveApiRoute('GET', '/v1/sources/tracker/tasks/ITEM-4/close_done', new URLSearchParams()).allowed, false);
  const runs = resolveApiRoute('GET', '/v1/scout_runs', new URLSearchParams('project=octo%2Fdemo'));
  assert.equal(runs.upstreamPath, '/v1/scout_runs?project=octo%2Fdemo');
  for (const project of ['octo', 'octo/..', '../demo', 'octo/demo/x']) {
    assert.equal(resolveApiRoute('GET', '/v1/scout_runs', new URLSearchParams({ project })).allowed, false, project);
  }
});
