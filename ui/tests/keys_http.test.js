// The page's calls about API keys: a new key goes to a private file on this machine, and never to the page.
import { test, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { start, loadConfig } from '../server.js';

const APPROVER_KEY = `lk_${'a1'.repeat(32)}`;
const SENDER_KEY = `lk_${'b2'.repeat(32)}`;
const NEW_KEY = `lk_${'c3'.repeat(32)}`;
const SPEC = { name: 'home-tasks', role: 'source', source: 'home-tasks' };

let folder;
let issued;
let ui;
let session;
let service;
let calls;
let answers;
const logged = [];

before(async () => {
  folder = fs.realpathSync(fs.mkdtempSync('/tmp/lkw.'));
  issued = path.join(folder, 'keys', 'issued');
  const keyFile = (name, key) => {
    const file = path.join(folder, `${name}.env`);
    fs.writeFileSync(file, `LIGHTKEEPER_KEY=${key}\n`, { mode: 0o600 });
    return file;
  };
  service = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', (chunk) => chunks.push(chunk));
    req.on('end', () => {
      const text = Buffer.concat(chunks).toString();
      calls.push({ call: `${req.method} ${req.url}`, key: req.headers.authorization.slice(7), body: text ? JSON.parse(text) : null });
      const [status, payload] = req.url === '/v1/whoami'
        ? [200, { name: req.headers.authorization.endsWith(APPROVER_KEY) ? 'desk-page' : 'desk-page-add' }]
        : answers[`${req.method} ${req.url}`] || [404, { error: { code: 'not_found', message: 'No.' } }];
      res.writeHead(status, { 'content-type': 'application/json' });
      res.end(JSON.stringify(payload));
    });
  });
  await new Promise((resolve) => service.listen(0, '127.0.0.1', resolve));
  ui = await start({
    config: {
      ...loadConfig(), service: `http://127.0.0.1:${service.address().port}`, ui_port: 0, this_machine: 'desk', issued_keys: issued,
      approver_key_file: keyFile('page', APPROVER_KEY), sender_key_file: keyFile('page-add', SENDER_KEY), refusal_log_file: path.join(folder, 'refusals.jsonl'),
    },
    log: (line) => logged.push(line),
  });
  const entry = new URL(ui.entryUrl);
  const entered = await fetch(entry.href.split('#')[0], { redirect: 'manual' });
  session = {
    cookie: entered.headers.get('set-cookie').split(';')[0],
    'x-lightkeeper-session': new URLSearchParams(entry.hash.slice(1)).get('s'),
    origin: ui.origin,
  };
});

after(async () => {
  await ui.close();
  service.close();
  fs.rmSync(folder, { recursive: true, force: true });
});

beforeEach(() => {
  calls = [];
  answers = {};
  fs.rmSync(issued, { recursive: true, force: true });
});

async function call(method, route, body, headers = session) {
  const res = await fetch(ui.origin + route, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await res.text();
  for (const key of [APPROVER_KEY, SENDER_KEY, NEW_KEY]) assert.equal(text.includes(key.slice(3)), false, 'a key reached the page');
  assert.equal(text.includes('"secret"'), false);
  return { status: res.status, body: JSON.parse(text) };
}

const files = () => (fs.existsSync(issued) ? fs.readdirSync(issued) : []);
const read = (name) => fs.readFileSync(path.join(issued, name), 'utf8');

test('a new key is written to a private file and the page is told where', async () => {
  answers['POST /v1/keys'] = [201, { key: { ...SPEC, state: 'active' }, secret: NEW_KEY }];
  const made = await call('POST', '/keys', { key: SPEC, confirmation: 'kc_x' });
  assert.deepEqual(made, { status: 201, body: { key: { ...SPEC, state: 'active' }, file: path.join(issued, 'home-tasks.env') } });
  assert.deepEqual(files(), ['home-tasks.env']);
  assert.equal(read('home-tasks.env'), `LIGHTKEEPER_KEY=${NEW_KEY}\n`);
  assert.equal(fs.statSync(made.body.file).mode & 0o777, 0o600);
  assert.equal(fs.statSync(issued).mode & 0o777, 0o700);
  assert.deepEqual(calls, [{ call: 'POST /v1/keys', key: APPROVER_KEY, body: { key: SPEC, confirmation: 'kc_x' } }]);
});

test('a refusal of the service comes back as it is and leaves no file', async () => {
  answers['POST /v1/keys'] = [409, { error: { code: 'key_not_confirmed', message: 'Confirm it.' } }];
  const refused = await call('POST', '/keys', { key: SPEC });
  assert.deepEqual([refused.status, refused.body.error.code, files()], [409, 'key_not_confirmed', []]);
});

test('no key is asked for when its file could not be written, or is there already', async () => {
  fs.mkdirSync(issued, { recursive: true });
  fs.writeFileSync(path.join(issued, 'home-tasks.env'), 'mine');
  assert.deepEqual((await call('POST', '/keys', { key: SPEC })).body.error.code, 'key_file_exists');
  assert.equal(read('home-tasks.env'), 'mine');
  fs.rmSync(issued, { recursive: true });
  fs.writeFileSync(issued, 'a file where the folder should be');
  const failed = await call('POST', '/keys', { key: SPEC });
  assert.deepEqual([failed.status, failed.body.error.code], [500, 'key_file_failed']);
  assert.deepEqual(calls, []);
  fs.rmSync(issued);
});

test('an answer without a key takes the new key away again', async () => {
  answers['POST /v1/keys'] = [201, { key: SPEC, secret: 'nonsense' }];
  answers['POST /v1/keys/home-tasks/revoke'] = [200, { key: SPEC }];
  const failed = await call('POST', '/keys', { key: SPEC });
  assert.deepEqual([failed.status, failed.body.error.code, files()], [500, 'key_file_lost', []]);
  assert.deepEqual(calls.map((one) => one.call), ['POST /v1/keys', 'POST /v1/keys/home-tasks/revoke']);
});

test('a replaced key replaces its file, and one that is taken away takes its file with it', async () => {
  fs.mkdirSync(issued, { recursive: true });
  fs.writeFileSync(path.join(issued, 'home-tasks.env'), `LIGHTKEEPER_KEY=${SENDER_KEY}\n`, { mode: 0o600 });
  answers['POST /v1/keys/home-tasks/rotate'] = [200, { key: SPEC, secret: NEW_KEY, old_ends_at: 5 }];
  const replaced = await call('POST', '/keys/home-tasks/rotate', { overlap_seconds: 60, confirmation: 'kc_x' });
  assert.deepEqual([replaced.status, replaced.body.old_ends_at, files()], [200, 5, ['home-tasks.env']]);
  assert.equal(read('home-tasks.env'), `LIGHTKEEPER_KEY=${NEW_KEY}\n`);
  answers['POST /v1/keys/home-tasks/revoke'] = [200, { key: { ...SPEC, state: 'revoked' } }];
  assert.equal((await call('POST', '/keys/home-tasks/revoke')).status, 200);
  assert.deepEqual(files(), []);
});

test('the list says which keys this page uses and which machine it is on', async () => {
  answers['GET /v1/keys'] = [200, { keys: [SPEC], roles: [], expiring_days: 7 }];
  assert.deepEqual((await call('GET', '/keys')).body, {
    keys: [SPEC], roles: [], expiring_days: 7, used_here: ['desk-page', 'desk-page-add'], this_machine: 'desk',
  });
});

test('a confirmation is passed on', async () => {
  answers['POST /v1/keys/confirmations'] = [201, { confirmation: 'kc_1', expires_at: 9, says: ['It can.'] }];
  assert.deepEqual(await call('POST', '/keys/confirmations', { do: 'create', key: SPEC }), { status: 201, body: { confirmation: 'kc_1', expires_at: 9, says: ['It can.'] } });
});

test('a name that is no name of a file, and a call that is not one of these, never reach the service', async () => {
  for (const name of ['../page', 'a/b', '', '.x', 5, undefined]) {
    assert.equal((await call('POST', '/keys', { key: { ...SPEC, name } })).status, 400, String(name));
  }
  for (const [method, route] of [['GET', '/keys/home-tasks'], ['DELETE', '/keys/home-tasks'], ['POST', '/keys/%2e%2e%2fpage/revoke'], ['GET', '/keys?x=1'], ['POST', '/keys/a/approve']]) {
    assert.equal((await call(method, route)).status, 404, route);
  }
  assert.deepEqual(calls, []);
});

test('without the session key, or from another site, nothing is done', async () => {
  const { 'x-lightkeeper-session': _, ...noKey } = session;
  assert.equal((await call('GET', '/keys', undefined, noKey)).status, 401);
  assert.equal((await call('POST', '/keys', { key: SPEC }, { ...session, origin: 'http://evil.example' })).status, 403);
  assert.deepEqual(calls, []);
});

test('no log line holds a key', () => {
  for (const line of logged) assert.equal(/lk_[0-9a-f]{8}/.test(line), false, line);
});
