import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { start } from '../server.js';
import { startFakeService, ECHO_JOB_ID, REFUSING_JOB_ID } from './fake_service.js';

const APPROVER_KEY = 'lk_' + 'a1'.repeat(32);
const SENDER_KEY = 'lk_' + 'b2'.repeat(32);
const JOB = 'jb_0123456789ab';
const baseConfig = JSON.parse(fs.readFileSync(new URL('../config.json', import.meta.url), 'utf8'));

let fake;
let ui;
let cookie;
let enteredKey;
let sessionKey;
let refusalLog;
const logLines = [];
const SESSION_HEADER = 'x-lightkeeper-session';

function tempKeys() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-keys-'));
  const approver = path.join(dir, 'ui-approver.env');
  const sender = path.join(dir, 'ui-sender.env');
  fs.writeFileSync(approver, `LIGHTKEEPER_KEY=${APPROVER_KEY}\n`, { mode: 0o600 });
  fs.writeFileSync(sender, `LIGHTKEEPER_KEY=${SENDER_KEY}\n`, { mode: 0o600 });
  return { dir, approver, sender };
}

function configFor(serviceUrl, keys) {
  return {
    ...baseConfig,
    service: serviceUrl,
    ui_port: 0,
    approver_key_file: keys.approver,
    sender_key_file: keys.sender,
    refusal_log_file: path.join(keys.dir, 'ui', 'refusals.jsonl'),
  };
}

function refusalLines() {
  if (!fs.existsSync(refusalLog)) return [];
  return fs.readFileSync(refusalLog, 'utf8').split('\n').filter(Boolean).map((line) => JSON.parse(line));
}

// Raw request so the test controls Host, Origin and the exact path bytes.
function request(port, { method = 'GET', path: p = '/', headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, method, path: p, headers: { host: `127.0.0.1:${port}`, ...headers } }, (res) => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { data += c; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data }));
    });
    req.on('error', reject);
    if (body !== undefined) req.write(body);
    req.end();
  });
}

// What the real page sends: the cookie, the session key header, and (as browsers do on every
// state-changing request) its own Origin.
function authed(opts) {
  const ownOrigin = ['GET', 'HEAD'].includes(opts.method || 'GET') ? {} : { origin: `http://127.0.0.1:${ui.port}` };
  return request(ui.port, { ...opts, headers: { cookie, [SESSION_HEADER]: sessionKey, ...ownOrigin, ...(opts.headers || {}) } });
}

function lastFakeRequest() {
  return fake.requests[fake.requests.length - 1];
}

function assertNoSecrets(text) {
  assert.equal(text.includes(APPROVER_KEY), false, 'approver key leaked');
  assert.equal(text.includes(SENDER_KEY), false, 'sender key leaked');
}

before(async () => {
  fake = await startFakeService({ oldEvents: [{ seq: 1, kind: 'job.enqueued', job_id: JOB }, { seq: 2, kind: 'job.released', job_id: JOB }] });
  const config = configFor(fake.url, tempKeys());
  refusalLog = config.refusal_log_file;
  ui = await start({ config, log: (line) => logLines.push(line) });
  const entry = new URL(ui.entryUrl);
  enteredKey = entry.searchParams.get('key');
  sessionKey = new URLSearchParams(entry.hash.slice(1)).get('s');
  const res = await request(ui.port, { path: `${entry.pathname}${entry.search}` });
  assert.equal(res.status, 303);
  cookie = res.headers['set-cookie'][0].split(';')[0];
});

after(async () => {
  await ui.close();
  await fake.close();
});

test('the server binds to loopback only', () => {
  assert.equal(ui.host, '127.0.0.1');
});

test('a request without the session cookie gets 401', async () => {
  assert.equal((await request(ui.port, { path: '/' })).status, 401);
  assert.equal((await request(ui.port, { path: '/api/v1/whoami' })).status, 401);
  assert.equal((await request(ui.port, { path: '/api/v1/whoami', headers: { cookie: 'lk_ui_session=wrong' } })).status, 401);
});

test('the entry link sets an HttpOnly SameSite=Strict cookie and redirects to the app', async () => {
  const fresh = new URL(ui.mintEntryUrl());
  const res = await request(ui.port, { path: `${fresh.pathname}${fresh.search}` });
  assert.equal(res.status, 303);
  assert.equal(res.headers.location, '/');
  assert.match(res.headers['set-cookie'][0], /HttpOnly/);
  assert.match(res.headers['set-cookie'][0], /SameSite=Strict/);
});

test('an entry link works only once', async () => {
  const res = await request(ui.port, { path: `/enter?key=${enteredKey}` });
  assert.equal(res.status, 401);
  assert.equal(res.headers['set-cookie'], undefined);
});

test('the entry link carries the session key in its fragment, which never reaches a server', () => {
  const entry = new URL(ui.entryUrl);
  assert.match(sessionKey, /^[0-9a-f]{64}$/);
  assert.notEqual(sessionKey, enteredKey);
  assert.equal(cookie.includes(sessionKey), false, 'the session key must not be the cookie value');
  assert.equal(entry.search.includes(sessionKey), false);
});

test('an entry link minted for a job carries the job in its fragment next to the session key', () => {
  const fragment = new URLSearchParams(new URL(ui.mintEntryUrl({ jobId: JOB })).hash.slice(1));
  assert.equal(fragment.get('s'), sessionKey);
  assert.equal(fragment.get('job'), JOB);
  assert.equal(new URLSearchParams(new URL(ui.mintEntryUrl({ jobId: 'jb_nope' })).hash.slice(1)).get('job'), null);
});

test('an /api call with the cookie but without the session key header gets 401 and is not forwarded', async () => {
  const before = fake.requests.length;
  // A stolen cookie alone (browsers send it to every port on 127.0.0.1) must not be enough.
  const read = await request(ui.port, { path: '/api/v1/whoami', headers: { cookie } });
  assert.equal(read.status, 401);
  const add = await request(ui.port, { method: 'POST', path: '/api/v1/jobs', headers: { cookie, origin: `http://127.0.0.1:${ui.port}`, 'content-type': 'application/json' }, body: JSON.stringify({ title: 't', prompt: 'p', repo: 'acme/web' }) });
  assert.equal(add.status, 401);
  const release = await request(ui.port, { method: 'POST', path: `/api/v1/jobs/${JOB}/release`, headers: { cookie, origin: `http://127.0.0.1:${ui.port}` }, body: '{}' });
  assert.equal(release.status, 401);
  assert.equal(fake.requests.length, before);
});

test('an /api call with a wrong session key header gets 401', async () => {
  const res = await request(ui.port, { path: '/api/v1/whoami', headers: { cookie, [SESSION_HEADER]: '0'.repeat(64) } });
  assert.equal(res.status, 401);
});

test('the session key header without the cookie gets 401', async () => {
  const res = await request(ui.port, { path: '/api/v1/whoami', headers: { [SESSION_HEADER]: sessionKey } });
  assert.equal(res.status, 401);
});

test('a state-changing request with no Origin is refused even with the cookie and the key', async () => {
  const before = fake.requests.length;
  const res = await request(ui.port, { method: 'POST', path: `/api/v1/jobs/${JOB}/release`, headers: { cookie, [SESSION_HEADER]: sessionKey }, body: '{}' });
  assert.equal(res.status, 403);
  assert.equal(fake.requests.length, before);
});

test('a session cookie tossed in by another port with a narrower path does not lock the page out', async () => {
  const res = await request(ui.port, { path: '/api/v1/whoami', headers: { cookie: `lk_ui_session=${'f'.repeat(64)}; ${cookie}`, [SESSION_HEADER]: sessionKey } });
  assert.equal(res.status, 200);
});

test('a stream ticket needs the session key header', async () => {
  const res = await request(ui.port, { method: 'POST', path: '/session/stream-ticket', headers: { cookie, origin: `http://127.0.0.1:${ui.port}` } });
  assert.equal(res.status, 401);
});

test('a stream ticket opens the event stream once, and is not forwarded upstream', async () => {
  const minted = await authed({ method: 'POST', path: '/session/stream-ticket' });
  assert.equal(minted.status, 200);
  assert.equal(minted.headers['cache-control'], 'no-store');
  const { ticket } = JSON.parse(minted.body);
  assert.match(ticket, /^[0-9a-f]{64}$/);
  const openWith = (t) => new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: ui.port, path: `/api/v1/events/stream?after=2&ticket=${t}`, headers: { host: `127.0.0.1:${ui.port}`, cookie } }, (res) => {
      resolve(res.statusCode);
      req.destroy();
    });
    req.on('error', (e) => { if (e.code !== 'ECONNRESET') reject(e); });
    req.end();
  });
  const streamsBefore = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream')).length;
  assert.equal(await openWith(ticket), 200);
  const upstream = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream'));
  assert.equal(upstream.length, streamsBefore + 1);
  assert.equal(upstream[upstream.length - 1].url, '/v1/events/stream?after=2');
  assert.equal(await openWith(ticket), 401, 'a ticket works once');
  assert.equal(await openWith('0'.repeat(64)), 401);
});

test('a ticket does not open any call other than the event stream', async () => {
  const { ticket } = JSON.parse((await authed({ method: 'POST', path: '/session/stream-ticket' })).body);
  const res = await request(ui.port, { path: `/api/v1/whoami?ticket=${ticket}`, headers: { cookie } });
  assert.equal(res.status, 401);
});

test('refusals at the UI boundary are written to the refusal log without secrets', async () => {
  await request(ui.port, { path: '/api/v1/whoami?probe=1' });
  await request(ui.port, { path: `/enter?key=${enteredKey}` });
  await request(ui.port, { path: '/api/v1/whoami', headers: { host: 'evil.example:80' } });
  await request(ui.port, { path: '/api/v1/whoami', headers: { cookie } });
  await authed({ method: 'POST', path: `/api/v1/jobs/${JOB}/release`, headers: { origin: 'http://evil.example' }, body: '{}' });
  await authed({ method: 'POST', path: '/api/v1/claims', body: '{}' });
  const lines = refusalLines();
  const kinds = lines.map((l) => l.kind);
  for (const kind of ['session_required', 'entry_link_invalid', 'host_refused', 'session_key_refused', 'origin_refused', 'route_refused']) {
    assert.ok(kinds.includes(kind), `no ${kind} line in ${JSON.stringify(kinds)}`);
  }
  const probe = lines.find((l) => l.kind === 'session_required' && l.path === '/api/v1/whoami');
  assert.ok(probe, 'the probe without a cookie was not recorded with its path');
  assert.equal(probe.method, 'GET');
  assert.equal(lines.some((l) => String(l.path).includes('?')), false, 'a query reached the refusal log');
  assert.equal(typeof probe.ts, 'number');
  assert.ok(lines.some((l) => l.kind === 'host_refused' && l.host === 'evil.example:80'), 'the foreign Host was not recorded');
  assert.ok(lines.some((l) => l.kind === 'origin_refused' && l.origin === 'http://evil.example'), 'the foreign Origin was not recorded');
  const text = fs.readFileSync(refusalLog, 'utf8');
  assertNoSecrets(text);
  for (const secret of [enteredKey, sessionKey, cookie.split('=')[1]]) assert.equal(text.includes(secret), false, 'a session secret reached the refusal log');
  assert.equal(fs.statSync(refusalLog).mode & 0o777, 0o600);
});

test('with the cookie the app page is served with a strict content security policy', async () => {
  const res = await authed({ path: '/' });
  assert.equal(res.status, 200);
  assert.match(res.headers['content-type'], /text\/html/);
  assert.match(res.headers['content-security-policy'], /default-src 'self'/);
  assert.doesNotMatch(res.headers['content-security-policy'], /unsafe-inline/);
  assert.equal(res.headers['x-content-type-options'], 'nosniff');
});

test('a wrong Host header is refused even with the cookie', async () => {
  const res = await authed({ path: '/api/v1/whoami', headers: { host: 'evil.example:80' } });
  assert.equal(res.status, 403);
  const before = fake.requests.length;
  await authed({ path: '/api/v1/whoami', headers: { host: `attacker.example:${ui.port}` } });
  assert.equal(fake.requests.length, before);
});

test('a state-changing request from another origin is refused and not forwarded', async () => {
  const before = fake.requests.length;
  const res = await authed({ method: 'POST', path: `/api/v1/jobs/${JOB}/release`, headers: { origin: 'http://evil.example', 'content-type': 'application/json' }, body: '{}' });
  assert.equal(res.status, 403);
  assert.equal(fake.requests.length, before);
});

test('reads go out with the approver key, and the key is not returned', async () => {
  const res = await authed({ path: '/api/v1/whoami' });
  assert.equal(res.status, 200);
  assert.equal(JSON.parse(res.body).role, 'approver');
  assert.equal(lastFakeRequest().authorization, `Bearer ${APPROVER_KEY}`);
  assert.equal(lastFakeRequest().cookie, undefined, 'the UI session cookie must not be forwarded');
  assertNoSecrets(res.body + JSON.stringify(res.headers));
  assert.equal(res.headers['cache-control'], 'no-store');
});

test('adding a job goes out with the sender key', async () => {
  const res = await authed({ method: 'POST', path: '/api/v1/jobs', headers: { 'content-type': 'application/json', origin: `http://127.0.0.1:${ui.port}` }, body: JSON.stringify({ title: 't', prompt: 'p', repo: 'acme/web' }) });
  assert.equal(res.status, 201);
  assert.equal(lastFakeRequest().authorization, `Bearer ${SENDER_KEY}`);
  assert.deepEqual(JSON.parse(lastFakeRequest().body), { title: 't', prompt: 'p', repo: 'acme/web' });
  assertNoSecrets(res.body);
});

test('merge goes out with the approver key and a merge failure comes back as 502 merge_failed', async () => {
  const res = await authed({ method: 'POST', path: `/api/v1/jobs/${JOB}/merge`, headers: { 'content-type': 'application/json' }, body: JSON.stringify({ head_sha: 'a'.repeat(40) }) });
  assert.equal(lastFakeRequest().authorization, `Bearer ${APPROVER_KEY}`);
  assert.equal(lastFakeRequest().url, `/v1/jobs/${JOB}/merge`);
  assert.equal(res.status, 502);
  assert.equal(JSON.parse(res.body).error.code, 'merge_failed');
});

test('an action with no body is forwarded as an empty JSON object', async () => {
  const res = await authed({ method: 'POST', path: `/api/v1/jobs/${JOB}/release` });
  assert.equal(res.status, 200);
  assert.equal(lastFakeRequest().body, '{}');
});

test('a body that is not a JSON object is refused with 400 and not forwarded', async () => {
  const before = fake.requests.length;
  const res = await authed({ method: 'POST', path: `/api/v1/jobs/${JOB}/release`, headers: { 'content-type': 'application/json' }, body: '[1]' });
  assert.equal(res.status, 400);
  assert.equal(fake.requests.length, before);
});

test('a body over the limit is refused with 413', async () => {
  const res = await authed({ method: 'POST', path: '/api/v1/jobs', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ prompt: 'x'.repeat(baseConfig.max_request_body_bytes) }) });
  assert.equal(res.status, 413);
});

test('a non-allowlisted path is refused and nothing reaches the service', async () => {
  const before = fake.requests.length;
  for (const [method, p] of [['POST', '/api/v1/claims'], ['POST', '/api/v1/workers/heartbeat'], ['GET', '/api/healthz'], ['POST', `/api/v1/jobs/${JOB}/report`], ['PUT', `/api/v1/jobs/${JOB}/transcript`], ['GET', '/api/v1/jobs/jb_nope/transcripts'], ['POST', '/api/v1/jobs/..%2fclaims'], ['GET', '/api/v1/jobs/jb_0123456789ab%2f..%2f..%2fworkers']]) {
    const res = await authed({ method, path: p, headers: { 'content-type': 'application/json' }, body: method === 'GET' ? undefined : '{}' });
    assert.ok([400, 404, 405].includes(res.status), `${method} ${p} gave ${res.status}`);
  }
  assert.equal(fake.requests.length, before);
});

test('a response that contains a key is redacted before it reaches the page', async () => {
  const res = await authed({ path: `/api/v1/jobs/${ECHO_JOB_ID}` });
  assert.equal(res.status, 200);
  assertNoSecrets(res.body);
  assert.match(res.body, /redacted/);
});

test('the service refusing the UI key becomes a plain 502 that does not look like a lost session', async () => {
  const res = await authed({ path: `/api/v1/jobs/${REFUSING_JOB_ID}` });
  assert.equal(res.status, 502);
  assert.equal(JSON.parse(res.body).error.code, 'key_refused');
});

test('transcripts pass through as raw text', async () => {
  const res = await authed({ path: `/api/v1/jobs/${JOB}/transcript?attempt=1&round=0` });
  assert.equal(res.status, 200);
  assert.equal(lastFakeRequest().url, `/v1/jobs/${JOB}/transcript?attempt=1&round=0`);
  assert.match(res.body, /"type":"user"/);
});

test('static files outside the web folder are not served', async () => {
  for (const p of ['/..%2fconfig.json', '/%2e%2e/config.json', '/../server.js', '/lib/..%2f..%2fserver.js', '/.%2e/package.json']) {
    const res = await authed({ path: p });
    assert.equal(res.status, 404, p);
    assert.equal(res.body.includes(fake.url), false, p);
  }
});

test('the page config holds texts and intervals but no key paths', async () => {
  const res = await authed({ path: '/ui-config.json' });
  assert.equal(res.status, 200);
  const page = JSON.parse(res.body);
  assert.ok(page.notifications.release_title);
  assert.ok(page.page.jobs_refresh_seconds);
  assert.equal(res.body.includes('key_file'), false);
});

test('the event stream passes through without buffering and forwards Last-Event-ID', async () => {
  const received = await new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: ui.port, path: '/api/v1/events/stream?after=2', headers: { host: `127.0.0.1:${ui.port}`, cookie, [SESSION_HEADER]: sessionKey, 'last-event-id': '2' } }, (res) => {
      assert.equal(res.statusCode, 200);
      assert.match(res.headers['content-type'], /text\/event-stream/);
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => {
        data += c;
        if (data.includes('"seq":3')) { req.destroy(); resolve(data); }
      });
      // Push only after the stream is open end to end: if the UI buffered, this would never arrive.
      const waitForUpstream = setInterval(() => {
        if (fake.openStreamCount() > 0) { clearInterval(waitForUpstream); fake.pushEvent({ seq: 3, kind: 'job.claimed', job_id: JOB }); }
      }, 10);
    });
    req.on('error', (e) => { if (e.code !== 'ECONNRESET') reject(e); });
    req.end();
    setTimeout(() => reject(new Error('no event within 3 s')), 3000).unref();
  });
  assert.match(received, /id: 3/);
  const streamRequest = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream')).pop();
  assert.equal(streamRequest.url, '/v1/events/stream?after=2');
  assert.equal(streamRequest.lastEventId, '2');
  assert.equal(streamRequest.authorization, `Bearer ${APPROVER_KEY}`);
});

test('a key in the event stream is redacted before it reaches the page', async () => {
  const received = await new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: ui.port, path: '/api/v1/events/stream?after=2', headers: { host: `127.0.0.1:${ui.port}`, cookie, [SESSION_HEADER]: sessionKey } }, (res) => {
      assert.equal(res.statusCode, 200);
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => {
        data += c;
        if (data.includes('"seq":9')) { req.destroy(); resolve(data); }
      });
      // Pushed until it arrives, so a stream left over from an earlier test cannot swallow it.
      const pusher = setInterval(() => {
        if (fake.openStreamCount() > 0) fake.pushEvent({ seq: 9, kind: 'worker.error', job_id: JOB, summary: `leaked ${APPROVER_KEY}`, detail: { sender: SENDER_KEY } });
      }, 20);
      res.on('close', () => clearInterval(pusher));
    });
    req.on('error', (e) => { if (e.code !== 'ECONNRESET') reject(e); });
    req.end();
    setTimeout(() => reject(new Error('no event within 3 s')), 3000).unref();
  });
  assertNoSecrets(received);
  assert.match(received, /redacted/);
});

test('the in-process event follower starts after the latest event and delivers new ones', async () => {
  const seen = [];
  const streamRequestsBefore = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream')).length;
  const stop = ui.followEvents((event) => seen.push(event.seq));
  try {
    await new Promise((resolve, reject) => {
      const waitForStream = setInterval(() => {
        const streamRequestsNow = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream')).length;
        if (streamRequestsNow > streamRequestsBefore) {
          clearInterval(waitForStream);
          fake.pushEvent({ seq: 4, kind: 'run.ready', job_id: JOB });
        }
      }, 10);
      const waitForEvent = setInterval(() => { if (seen.length) { clearInterval(waitForEvent); resolve(); } }, 10);
      setTimeout(() => reject(new Error('follower saw nothing')), 3000).unref();
    });
  } finally {
    stop();
  }
  assert.deepEqual(seen, [4]);
  const followerStream = fake.requests.filter((r) => r.url.startsWith('/v1/events/stream')).pop();
  assert.equal(followerStream.url, '/v1/events/stream?after=2');
});

test('getJob reads one job through the approver key', async () => {
  const job = await ui.getJob(JOB);
  assert.equal(job.id, JOB);
  assert.equal(lastFakeRequest().authorization, `Bearer ${APPROVER_KEY}`);
});

test('listJobs reads the jobs in the given statuses through the approver key', async () => {
  const jobs = await ui.listJobs(['held', 'in_review']);
  assert.deepEqual(jobs.map((j) => j.status), ['held', 'in_review']);
  assert.equal(lastFakeRequest().url, '/v1/jobs?status=held%2Cin_review');
  assert.equal(lastFakeRequest().authorization, `Bearer ${APPROVER_KEY}`);
});

test('no log line contains a key or the entry key', () => {
  assert.ok(logLines.length > 0);
  for (const line of logLines) {
    assertNoSecrets(line);
    assert.equal(line.includes(enteredKey), false, `entry key in log: ${line}`);
  }
});

test('a missing key file gives a plain 503 and the service is not called', async () => {
  const keys = tempKeys();
  fs.unlinkSync(keys.sender);
  const other = await start({ config: configFor(fake.url, keys), log: () => {} });
  try {
    const entry = new URL(other.entryUrl);
    const enter = await request(other.port, { path: `${entry.pathname}${entry.search}` });
    const otherCookie = enter.headers['set-cookie'][0].split(';')[0];
    const otherKey = new URLSearchParams(entry.hash.slice(1)).get('s');
    const before = fake.requests.length;
    const res = await request(other.port, { method: 'POST', path: '/api/v1/jobs', headers: { cookie: otherCookie, [SESSION_HEADER]: otherKey, origin: `http://127.0.0.1:${other.port}`, 'content-type': 'application/json' }, body: '{"title":"t"}' });
    assert.equal(res.status, 503);
    assert.equal(JSON.parse(res.body).error.code, 'key_missing');
    assert.equal(fake.requests.length, before);
  } finally {
    await other.close();
  }
});

test('an unreachable service gives a plain 502 service_unreachable', async () => {
  const other = await start({ config: configFor('http://127.0.0.1:1', tempKeys()), log: () => {} });
  try {
    const entry = new URL(other.entryUrl);
    const enter = await request(other.port, { path: `${entry.pathname}${entry.search}` });
    const otherCookie = enter.headers['set-cookie'][0].split(';')[0];
    const otherKey = new URLSearchParams(entry.hash.slice(1)).get('s');
    const res = await request(other.port, { path: '/api/v1/whoami', headers: { cookie: otherCookie, [SESSION_HEADER]: otherKey } });
    assert.equal(res.status, 502);
    assert.equal(JSON.parse(res.body).error.code, 'service_unreachable');
  } finally {
    await other.close();
  }
});
