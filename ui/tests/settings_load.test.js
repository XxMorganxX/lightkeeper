// The settings and the shared folders as the page reads them. The cases are the ones that
// tests/settings/test_cases.py and tests/common run, so the two languages cannot drift apart.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { BadAddress, parseAddress, requestOptions } from '../../lightkeeper/common/address.js';
import { findHome } from '../../lightkeeper/common/home.js';
import { applySettings, checkSettings, findFolder, loadSettings, Settings, SettingsError } from '../../lightkeeper/settings/load.js';

const SHARED = new URL('../../lightkeeper/', import.meta.url);
const KEY = `lk_${'0'.repeat(64)}`;
const read = (name) => fs.readFileSync(new URL(name, SHARED), 'utf8');
const PATH_RULE = JSON.parse(read('settings/schema.json')).types.path.must;
const CASES = JSON.parse(read('settings/cases.json').replaceAll('<KEY>', KEY).replaceAll('<PATH>', JSON.stringify(PATH_RULE).slice(1, -1)));
const COMMON = JSON.parse(read('common/cases.json'));

// Objects from the loader have no prototype; only what they hold is compared.
const plain = (value) => JSON.parse(JSON.stringify(value));

function makeRoot(t) {
  const root = fs.realpathSync(fs.mkdtempSync('/tmp/lkw.'));
  t.after(() => fs.rmSync(root, { recursive: true }));
  return root;
}

function write(root, name, content) {
  const file = path.join(root, name);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, content);
  return file;
}

function problemsOf(call) {
  try {
    call();
  } catch (error) {
    assert.ok(error instanceof SettingsError, String(error.stack));
    return error.problems;
  }
  return assert.fail('nothing was refused');
}

for (const shared of CASES.checks) {
  test(`settings: ${shared.name}`, (t) => {
    const root = makeRoot(t);
    write(root, 'settings.json', JSON.stringify(shared.settings));
    for (const [name, text] of Object.entries(shared.files ?? {})) write(root, name, text);
    const load = () => loadSettings(root, {});
    if (shared.problems) assert.deepEqual(problemsOf(load), shared.problems);
    else assert.deepEqual(plain(load().values), shared.values);
  });
}

for (const shared of CASES.applies) {
  test(`settings over a config: ${shared.name}`, () => {
    const settings = new Settings(checkSettings(shared.settings));
    const before = JSON.stringify(shared.shipped);
    const apply = () => applySettings(shared.part, shared.shipped, settings);
    if (shared.problems) assert.deepEqual(problemsOf(apply), shared.problems);
    else assert.deepEqual(plain(apply()), shared.result);
    assert.equal(JSON.stringify(shared.shipped), before);
  });
}

test('limits on agents are never laid on by the page', () => {
  for (const part of ['worker', 'isolation', 'service']) assert.throws(() => applySettings(part, {}, new Settings({})), /Python only/);
});

test('a target the config lacks is a mistake of the app and not of the person', () => {
  assert.throws(() => applySettings('ui', {}, new Settings({ page: { port: 8751 } })), (error) => !(error instanceof SettingsError) && /ui_port/.test(error.message));
});

test('no settings folder is the normal first run', (t) => {
  const settings = loadSettings(null, { LIGHTKEEPER_HOME: makeRoot(t) });
  assert.deepEqual(settings.names(), []);
  assert.equal(settings.get('page.port'), 8748);
});

test('what was set is read by its name, and only names are listed', (t) => {
  const root = makeRoot(t);
  write(root, 'settings/settings.json', '{"page": {"port": 8751}, "projects": {"octo/demo": {"fork": "forker/demo"}}}');
  const settings = loadSettings(null, { LIGHTKEEPER_HOME: root });
  assert.equal(settings.get('page.port'), 8751);
  assert.deepEqual(settings.names(), ['page.port', 'projects.octo/demo.fork']);
});

test('the settings folder is the one given, else the variable, else the remembered one, else the usual one', (t) => {
  const root = makeRoot(t);
  const environment = { LIGHTKEEPER_HOME: root };
  assert.equal(findFolder(null, environment), path.join(root, 'settings'));
  write(root, 'state/settings-folder', `${root}/remembered\n`);
  assert.equal(findFolder(null, environment), path.join(root, 'remembered'));
  assert.equal(findFolder(null, { ...environment, LIGHTKEEPER_SETTINGS: `${root}/named` }), path.join(root, 'named'));
  assert.equal(findFolder(`${root}/given`, { ...environment, LIGHTKEEPER_SETTINGS: `${root}/named` }), path.join(root, 'given'));
});

test('a folder that was named and is not there, or is empty, stops everything', (t) => {
  const root = makeRoot(t);
  const environment = { LIGHTKEEPER_HOME: root, LIGHTKEEPER_SETTINGS: path.join(root, 'mine') };
  assert.match(problemsOf(() => loadSettings(null, environment))[0], /mine is not there\. LIGHTKEEPER_SETTINGS names it/);
  fs.mkdirSync(path.join(root, 'mine'));
  assert.match(problemsOf(() => loadSettings(null, environment))[0], /There is no settings\.json in .*mine/);
  assert.match(problemsOf(() => loadSettings(null, { LIGHTKEEPER_SETTINGS: 'mine' }))[0], /must be a whole path/);
});

test('a file that is no JSON is refused without repeating it', (t) => {
  const root = makeRoot(t);
  write(root, 'settings.json', `{\n  "models": {"coding": "${KEY}"\n  "limits": {}\n}`);
  const [problem, ...more] = problemsOf(() => loadSettings(root, {}));
  assert.match(problem, /^settings\.json( line 3: a comma| is not JSON: a comma)/);
  assert.ok(!problem.includes(KEY));
  assert.deepEqual(more, []);
});

test('files others can change, links out and pipes are refused', (t) => {
  const root = makeRoot(t);
  const file = write(root, 'mine/settings.json', '{"owner": {"about": {"file": "prompts/about.md"}}}');
  const about = write(root, 'mine/prompts/about.md', 'Short.');
  const load = () => loadSettings(path.join(root, 'mine'), {});
  assert.equal(load().get('owner.about'), 'Short.');
  for (const target of [file, about, path.dirname(about)]) {
    const { mode } = fs.statSync(target);
    fs.chmodSync(target, mode | 0o002);
    assert.match(problemsOf(load)[0], /^Others can change .* chmod o-w /);
    fs.chmodSync(target, mode);
  }
  fs.unlinkSync(about);
  fs.symlinkSync(write(root, 'outside.md', 'x'), about);
  assert.match(problemsOf(load)[0], /a link out of your settings folder/);
  fs.unlinkSync(about);
  execFileSync('mkfifo', [about]);
  assert.match(problemsOf(load)[0], /which is not a file/);
  fs.unlinkSync(file);
  fs.symlinkSync(write(root, 'outside.json', '{}'), file);
  assert.match(problemsOf(load)[0], /settings\.json is a link out of/);
});

test('files that are too large or no text are refused', (t) => {
  const root = makeRoot(t);
  write(root, 'settings.json', '{"owner": {"about": {"file": "about.md"}}}');
  write(root, 'about.md', 'a'.repeat(65537));
  assert.match(problemsOf(() => loadSettings(root, {}))[0], /larger than 64 KB/);
  write(root, 'about.md', Buffer.from([0xff, 0xfe]));
  assert.match(problemsOf(() => loadSettings(root, {}))[0], /not plain UTF-8/);
  write(root, 'settings.json', `{"//": "${'a'.repeat(262144)}"}`);
  assert.match(problemsOf(() => loadSettings(root, {}))[0], /settings\.json is larger than 256 KB/);
});

// ---------------------------------------------------------------- lightkeeper/common

test('the service is reached on this machine only', () => {
  for (const [text, { socket_path: socketPath, ...rest }] of COMMON.addresses.good) {
    assert.deepEqual(parseAddress(text), socketPath ? { socketPath } : rest, text);
  }
  for (const text of [...COMMON.addresses.bad, undefined, {}]) assert.throws(() => parseAddress(text), BadAddress, JSON.stringify(text));
});

test('every place the page uses is where the shared list says', (t) => {
  const root = makeRoot(t);
  const { root: found, key_file: keyFile, issued_key_file: issuedKeyFile, ...places } = findHome({ LIGHTKEEPER_HOME: root });
  assert.equal(found, root);
  for (const [name, place] of Object.entries(places)) assert.equal(path.relative(root, place), COMMON.places[name], name);
  assert.equal(keyFile('page'), path.join(root, 'state/keys/page.env'));
  assert.equal(issuedKeyFile('home-tasks'), path.join(root, 'state/keys/issued/home-tasks.env'));
  for (const name of ['../page', '', '.x', 'a/b']) assert.throws(() => keyFile(name));
  assert.throws(() => findHome({ LIGHTKEEPER_HOME: 'here' }), /whole path/);
});

test('a call goes to the socket or the port itself, whatever proxy the environment names', async (t) => {
  const root = makeRoot(t);
  const server = http.createServer((request, response) => response.end(request.headers.host));
  t.after(() => server.close());
  const ask = (address) => new Promise((resolve, reject) => {
    const request = http.request({ ...requestOptions(address), path: '/healthz' }, (response) => {
      let text = '';
      response.on('data', (chunk) => { text += chunk; }).on('end', () => resolve(text));
    });
    request.on('error', reject).end();
  });
  const socketPath = path.join(root, 's.sock');
  await new Promise((resolve) => { server.listen(socketPath, resolve); });
  assert.equal(await ask(`unix:${socketPath}`), 'lightkeeper');

  const onPort = http.createServer((request, response) => response.end(request.url));
  t.after(() => onPort.close());
  await new Promise((resolve) => { onPort.listen(0, '127.0.0.1', resolve); });
  // Node reads these when it starts, so this needs a process of its own. A proxy would be asked for
  // the whole address, and nothing listens on port 1.
  const script = `import http from 'node:http';
    import { requestOptions } from ${JSON.stringify(new URL('common/address.js', SHARED).href)};
    http.get({ ...requestOptions('http://127.0.0.1:${onPort.address().port}'), path: '/healthz' }, (r) => r.on('data', (d) => process.stdout.write(d)));`;
  const env = { ...process.env, NODE_USE_ENV_PROXY: '1', HTTP_PROXY: 'http://127.0.0.1:1', http_proxy: 'http://127.0.0.1:1' };
  const { execFile } = await import('node:child_process');
  const said = await new Promise((resolve, reject) => {
    execFile(process.execPath, ['--input-type=module', '-e', script], { env }, (error, stdout) => (error ? reject(error) : resolve(stdout)));
  });
  assert.equal(said, '/healthz');
});
