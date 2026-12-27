// The one door to the queue service: where it may lead, and that a key goes through it and nowhere else.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { promisify } from 'node:util';
import { createKeyFiles, createServiceClient } from '../server/service_client.js';
import { withPlaces } from '../server/places.js';
import { findHome } from '../../lightkeeper/common/home.js';

const KEY = `lk_${'a1'.repeat(32)}`;
const OTHER = `lk_${'b2'.repeat(32)}`;

function setUp(t) {
  const folder = fs.realpathSync(fs.mkdtempSync('/tmp/lkw.'));
  t.after(() => fs.rmSync(folder, { recursive: true, force: true }));
  const file = path.join(folder, 'page.env');
  fs.writeFileSync(file, `LIGHTKEEPER_KEY=${KEY}\n`, { mode: 0o600 });
  return { folder, file, keys: createKeyFiles({ approverFile: file }) };
}

function serve(t, ...where) {
  const seen = [];
  const server = http.createServer((req, res) => {
    seen.push({ url: req.url, host: req.headers.host, authorization: req.headers.authorization });
    res.setHeader('content-type', 'application/json');
    res.end('{"ok":true}');
  });
  t.after(() => server.close());
  return new Promise((resolve) => server.listen(...where, () => resolve({ seen, port: server.address().port })));
}

test('it calls over a unix socket', async (t) => {
  const { folder, keys } = setUp(t);
  const socket = path.join(folder, 'queue.sock');
  const { seen } = await serve(t, socket);
  const client = createServiceClient({ service: `unix:${socket}`, timeoutMs: 5000, keys });
  assert.deepEqual(await client.requestJson({ path: '/v1/jobs?status=held', role: 'approver' }), { status: 200, payload: { ok: true } });
  assert.deepEqual(seen, [{ url: '/v1/jobs?status=held', host: 'lightkeeper', authorization: `Bearer ${KEY}` }]);
});

test('an address that is not this machine is refused before any call', (t) => {
  const { keys } = setUp(t);
  for (const service of ['http://desk.example.com:8747', 'https://127.0.0.1:8747', 'http://0.0.0.0:8747', undefined]) {
    assert.throws(() => createServiceClient({ service, timeoutMs: 5000, keys }), /only on this machine/, String(service));
  }
});

test('a path cannot take the key to another host', async (t) => {
  const { keys } = setUp(t);
  const { seen, port } = await serve(t, 0, '127.0.0.1');
  const client = createServiceClient({ service: `http://127.0.0.1:${port}`, timeoutMs: 5000, keys });
  await client.requestJson({ path: '//evil.example/v1/jobs', role: 'approver' });
  assert.deepEqual([seen.length, seen[0].url], [1, '/v1/jobs']);
});

test('a key that was replaced is used from the next call on', async (t) => {
  const { file, keys } = setUp(t);
  const { seen, port } = await serve(t, 0, '127.0.0.1');
  const client = createServiceClient({ service: `http://127.0.0.1:${port}`, timeoutMs: 5000, keys });
  await client.requestJson({ path: '/a', role: 'approver' });
  fs.writeFileSync(file, `LIGHTKEEPER_KEY=${OTHER}\n`);
  await client.requestJson({ path: '/b', role: 'approver' });
  assert.deepEqual(seen.map((call) => call.authorization), [`Bearer ${KEY}`, `Bearer ${OTHER}`]);
});

test('a proxy named in the environment never sees the key', async (t) => {
  const { file } = setUp(t);
  const { seen, port } = await serve(t, 0, '127.0.0.1');
  const program = `
    import { createKeyFiles, createServiceClient } from ${JSON.stringify(new URL('../server/service_client.js', import.meta.url).href)};
    const client = createServiceClient({ service: 'http://127.0.0.1:${port}', timeoutMs: 5000, keys: createKeyFiles({ approverFile: ${JSON.stringify(file)} }) });
    console.log((await client.requestJson({ path: '/v1/whoami', role: 'approver' })).status);`;
  const proxy = 'http://127.0.0.1:1'; // nothing listens there: a call through it could not succeed
  const { stdout } = await promisify(execFile)(process.execPath, ['--input-type=module', '-e', program], {
    env: { ...process.env, NODE_USE_ENV_PROXY: '1', http_proxy: proxy, HTTP_PROXY: proxy, no_proxy: '', NO_PROXY: '' },
  });
  assert.deepEqual([stdout.trim(), seen.length], ['200', 1]);
});

test('every path that the config leaves out is found in the home folder', (t) => {
  const { folder } = setUp(t);
  const home = findHome({ LIGHTKEEPER_HOME: folder });
  fs.mkdirSync(path.join(folder, 'state'));
  fs.writeFileSync(home.identity_file, JSON.stringify({ name: 'desk', role: 'host' }));
  const found = withPlaces({ approver_key_file: '/elsewhere/page.env' }, home);
  assert.deepEqual(found, {
    service: `unix:${home.service_socket}`,
    refusal_log_file: home.refusals_file,
    issued_keys: home.issued_keys,
    visual_reports_folder: path.join(folder, 'state/page/visual-reports'),
    this_machine: 'desk',
    joined_host: null,
    approver_key_file: '/elsewhere/page.env',
    sender_key_file: home.key_file('page-add'),
  });
  fs.writeFileSync(home.identity_file, JSON.stringify({ name: 'couch', role: 'joined', host: { ssh: 'desk', lightkeeper_dir: '~/.lightkeeper' } }));
  assert.equal(withPlaces({}, home).joined_host, 'desk');
});

test('a read is asked once more when the service was briefly unable to answer, and a write never is', async (t) => {
  const asked = [];
  const server = http.createServer((req, res) => {
    asked.push(req.method);
    res.statusCode = asked.filter((m) => m === req.method).length === 1 ? 503 : 200;
    res.end('{}');
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const service = `http://127.0.0.1:${server.address().port}`;
  const keys = { keyFor: () => 'lk_' + 'a'.repeat(64) };
  const client = createServiceClient({ service, timeoutMs: 5000, keys, retryReads: true });
  assert.equal((await client.request({ method: 'GET', path: '/v1/jobs', role: 'approver' })).status, 200);
  assert.equal((await client.request({ method: 'POST', path: '/v1/jobs', role: 'approver', body: '{}' })).status, 503);
  assert.deepEqual(asked, ['GET', 'GET', 'POST']);
});
