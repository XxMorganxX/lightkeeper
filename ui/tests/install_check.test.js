// The installer never takes the place of an app it did not build (ui/app/install_check.js).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loaderLine, whyNotReplace } from '../app/install_check.js';

const CHECK = fileURLToPath(new URL('../app/install_check.js', import.meta.url));
const INSTALL = fs.readFileSync(new URL('../app/install.sh', import.meta.url), 'utf8');

function folder(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-install-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function appAt(dir, main) {
  const target = path.join(dir, 'Lightkeeper.app');
  const resources = path.join(target, 'Contents', 'Resources', 'app');
  fs.mkdirSync(resources, { recursive: true });
  if (main !== null) fs.writeFileSync(path.join(resources, 'main.js'), main);
  return target;
}

test('an_empty_place_and_this_checkouts_own_app_may_be_written', (t) => {
  const dir = folder(t);
  assert.equal(whyNotReplace(path.join(dir, 'Lightkeeper.app'), '/code/one/ui'), null);
  const target = appAt(dir, `// Written by ui/app/install.sh\n${loaderLine('/code/one/ui')}\n`);
  assert.equal(whyNotReplace(target, '/code/one/ui'), null);
});

test('another_checkouts_app_is_named_and_kept', (t) => {
  const target = appAt(folder(t), `${loaderLine('/code/other place/ui')}\n`);
  assert.match(whyNotReplace(target, '/code/one/ui'), /another copy of the code: \/code\/other place\/ui$/);
});

test('any_other_thing_of_that_name_is_kept', (t) => {
  const dir = folder(t);
  assert.match(whyNotReplace(appAt(dir, null), '/code/one/ui'), /another app of the same name/);
  assert.match(whyNotReplace(appAt(dir, 'start();'), '/code/one/ui'), /another app of the same name/);
  const link = path.join(dir, 'Linked.app');
  fs.symlinkSync(dir, link);
  assert.match(whyNotReplace(link, '/code/one/ui'), /not an app this script built/);
});

test('the_command_refuses_unless_told_to_replace', (t) => {
  const target = appAt(folder(t), `${loaderLine('/code/other/ui')}\n`);
  const run = (...flags) => spawnSync(process.execPath, [CHECK, target, '/code/one/ui', ...flags], { encoding: 'utf8' });
  const refused = run();
  assert.equal(refused.status, 1);
  assert.match(refused.stderr, /Nothing was changed/);
  assert.equal(run('--replace').status, 0);
});

test('the_installer_asks_before_it_builds_and_again_right_before_it_removes', () => {
  const asked = [...INSTALL.matchAll(/^\s*may_replace$/gm)].map((match) => match.index);
  assert.equal(asked.length, 2);
  assert.ok(asked[0] < INSTALL.indexOf('ditto "$electron_app" "$app"'));
  const removal = INSTALL.indexOf('rm -rf "$target"');
  assert.ok(asked[1] < removal && removal - asked[1] < 60);
  assert.equal(INSTALL.split('rm -rf "$target"').length, 2);
});
