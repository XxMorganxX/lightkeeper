import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseEnvFile, readKeyFile, expandHome, hideKeys } from '../server/env_file.js';

const GOOD_KEY = 'lk_' + 'ab'.repeat(32);

test('parses KEY=VALUE lines', () => {
  assert.deepEqual(parseEnvFile('LIGHTKEEPER_KEY=abc\nOTHER=1\n'), { LIGHTKEEPER_KEY: 'abc', OTHER: '1' });
});

test('ignores blank lines and comments', () => {
  assert.deepEqual(parseEnvFile('\n# a comment\n   \nA=1\n'), { A: '1' });
});

test('strips export, surrounding whitespace and matching quotes', () => {
  assert.deepEqual(parseEnvFile('export A = "x y"\nB=\'z\'\r\n'), { A: 'x y', B: 'z' });
});

test('keeps an equals sign inside the value', () => {
  assert.deepEqual(parseEnvFile('A=b=c'), { A: 'b=c' });
});

test('skips lines without an equals sign', () => {
  assert.deepEqual(parseEnvFile('garbage\nA=1'), { A: '1' });
});

test('expands a leading tilde to the home directory', () => {
  assert.equal(expandHome('~/x/y', '/home/me'), '/home/me/x/y');
  assert.equal(expandHome('/abs/x', '/home/me'), '/abs/x');
});

function tempFile(content) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-env-'));
  const file = path.join(dir, 'key.env');
  if (content !== null) fs.writeFileSync(file, content, { mode: 0o600 });
  return file;
}

test('reads a well-formed key', () => {
  assert.deepEqual(readKeyFile(tempFile(`LIGHTKEEPER_KEY=${GOOD_KEY}\n`)), { ok: true, key: GOOD_KEY });
});

test('reports a missing file as missing', () => {
  assert.deepEqual(readKeyFile(tempFile(null)), { ok: false, reason: 'missing' });
});

test('reports a file without a well-formed key as malformed and does not echo its content', () => {
  const result = readKeyFile(tempFile('LIGHTKEEPER_KEY=secret-but-wrong-shape\n'));
  assert.deepEqual(result, { ok: false, reason: 'malformed' });
  assert.equal(JSON.stringify(result).includes('secret-but-wrong-shape'), false);
});

test('a key file that others can read is refused, not warned about', () => {
  const file = tempFile(`LIGHTKEEPER_KEY=${GOOD_KEY}\n`);
  fs.chmodSync(file, 0o640);
  assert.deepEqual(readKeyFile(file), { ok: false, reason: 'open' });
});

test('anything like a key is hidden, whoever it belongs to', () => {
  assert.equal(hideKeys(`a ${GOOD_KEY} b lk_${'0'.repeat(64)}`, '$&'), 'a $& b $&');
});
