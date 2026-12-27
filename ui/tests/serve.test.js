import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { optionsWithSettings, openEntrySocket } from '../serve.js';

const SERVE = fileURLToPath(new URL('../serve.js', import.meta.url));
let root;

before(() => { root = fs.realpathSync(fs.mkdtempSync('/tmp/lkw.')); });
after(() => fs.rmSync(root, { recursive: true, force: true }));

/** A home of its own, with a free port for the page in its settings. */
async function home(name) {
  const folder = path.join(root, name);
  const port = await new Promise((resolve) => {
    const probe = net.createServer().listen(0, '127.0.0.1', () => {
      const found = probe.address().port;
      probe.close(() => resolve(found));
    });
  });
  fs.mkdirSync(path.join(folder, 'settings'), { recursive: true });
  fs.writeFileSync(path.join(folder, 'settings/settings.json'), JSON.stringify({ page: { port } }), { mode: 0o600 });
  return { folder, port, socket: path.join(folder, 'state/page/page.sock') };
}

function ask(options) {
  return new Promise((resolve, reject) => {
    const req = http.request(options, (res) => {
      let text = '';
      res.on('data', (chunk) => { text += chunk; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, text }));
    });
    req.on('error', reject);
    req.end();
  });
}

/** The program itself. Resolves once it says that it is there, or has ended. */
function run(t, folder) {
  const child = spawn(process.execPath, [SERVE], { env: { PATH: process.env.PATH, HOME: folder, LIGHTKEEPER_HOME: folder } });
  t.after(() => child.kill('SIGKILL'));
  let said = '';
  return new Promise((resolve) => {
    const ended = new Promise((done) => { child.on('exit', (code) => done(code)); });
    for (const stream of [child.stdout, child.stderr]) {
      stream.on('data', (chunk) => {
        said += chunk;
        if (said.includes('lightkeeper open')) resolve({ child, ended, said: () => said });
      });
    }
    ended.then(() => resolve({ child, ended, said: () => said }));
  });
}

test('it_is_at_the_port_of_your_settings_and_gives_a_link_that_works_once', async (t) => {
  const { folder, port, socket } = await home('one');
  const page = await run(t, folder);
  assert.match(page.said(), new RegExp(`http://127\\.0\\.0\\.1:${port}\\.`));
  assert.equal(fs.statSync(socket).mode & 0o777, 0o600);
  const answer = await ask({ socketPath: socket, path: '/entry', method: 'POST' });
  const link = new URL(JSON.parse(answer.text).url);
  assert.equal(link.host, `127.0.0.1:${port}`);
  // The link opens the page, and is in no output.
  const entered = await ask({ host: '127.0.0.1', port, path: link.pathname + link.search });
  assert.equal(entered.status, 303);
  assert.match(entered.headers['set-cookie'][0], new RegExp(`^lk_ui_session_${port}=`));
  assert.equal(page.said().includes(link.searchParams.get('key')), false);
  const again = await ask({ host: '127.0.0.1', port, path: link.pathname + link.search });
  assert.notEqual(again.status, 303);
  // What it refused is written down in this installation's own folder, and nowhere else.
  assert.match(fs.readFileSync(path.join(folder, 'state/page/refusals.jsonl'), 'utf8'), /entry_link_invalid/);
  assert.deepEqual(fs.readdirSync(folder).sort(), ['settings', 'state']);
  // Only that one question is answered there.
  assert.equal((await ask({ socketPath: socket, path: '/entry', method: 'GET' })).status, 405);
  assert.equal((await ask({ socketPath: socket, path: '/', method: 'POST' })).status, 404);
  page.child.kill('SIGTERM');
  assert.equal(await page.ended, 0);
});

test('a_socket_that_a_killed_page_left_is_replaced_and_a_live_one_is_not', async (t) => {
  const { folder, socket } = await home('two');
  const first = await run(t, folder);
  first.child.kill('SIGKILL');
  await first.ended;
  assert.equal(fs.existsSync(socket), true);
  await run(t, folder);
  assert.equal((await ask({ socketPath: socket, path: '/entry', method: 'POST' })).status, 200);
  await assert.rejects(openEntrySocket(socket, () => 'x'), /already runs/);
});

test('settings_that_are_wrong_stop_it_with_every_reason', async (t) => {
  const { folder } = await home('three');
  fs.writeFileSync(path.join(folder, 'settings/settings.json'), JSON.stringify({ page: { prt: 1 }, x: 1 }));
  const page = await run(t, folder);
  assert.equal(await page.ended, 1);
  assert.match(page.said(), /page\.prt/);
  assert.throws(() => optionsWithSettings({ LIGHTKEEPER_HOME: folder }), /page\.prt/);
});
