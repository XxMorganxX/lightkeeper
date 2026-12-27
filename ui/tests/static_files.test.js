import { test } from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { resolveStaticPath, contentTypeFor } from '../server/static_files.js';

const ROOT = path.resolve('/srv/ui/web');

test('the root path serves index.html', () => {
  assert.equal(resolveStaticPath(ROOT, '/'), path.join(ROOT, 'index.html'));
});

test('a file inside the web root resolves inside it', () => {
  assert.equal(resolveStaticPath(ROOT, '/lib/api.js'), path.join(ROOT, 'lib', 'api.js'));
});

test('parent-directory segments that escape the root are refused', () => {
  assert.equal(resolveStaticPath(ROOT, '/../config.json'), null);
  assert.equal(resolveStaticPath(ROOT, '/lib/../../server.js'), null);
  assert.equal(resolveStaticPath(ROOT, '/%2e%2e/config.json'), null);
  assert.equal(resolveStaticPath(ROOT, '/..%2fconfig.json'), null);
  assert.equal(resolveStaticPath(ROOT, '/lib/..%5c..%5cserver.js'), null);
});

test('a path to a sibling directory with the same prefix is refused', () => {
  assert.equal(resolveStaticPath(ROOT, '/../web-secrets/x'), null);
});

test('null bytes, backslashes and malformed escapes are refused', () => {
  assert.equal(resolveStaticPath(ROOT, '/index.html%00.js'), null);
  assert.equal(resolveStaticPath(ROOT, '/lib\\api.js'), null);
  assert.equal(resolveStaticPath(ROOT, '/%E0%A4%A'), null);
});

test('dotfiles are refused', () => {
  assert.equal(resolveStaticPath(ROOT, '/.env'), null);
  assert.equal(resolveStaticPath(ROOT, '/lib/.hidden'), null);
});

test('content types are set for the files the app uses', () => {
  assert.match(contentTypeFor('x.html'), /^text\/html/);
  assert.match(contentTypeFor('x.js'), /^text\/javascript/);
  assert.match(contentTypeFor('x.css'), /^text\/css/);
  assert.match(contentTypeFor('x.svg'), /^image\/svg\+xml/);
  assert.equal(contentTypeFor('x.unknown'), 'application/octet-stream');
});
