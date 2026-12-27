import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isAllowedHost, isAllowedOrigin, isStateChanging } from '../server/request_guard.js';

test('accepts 127.0.0.1 and localhost on its own port', () => {
  assert.equal(isAllowedHost('127.0.0.1:8788', 8788), true);
  assert.equal(isAllowedHost('localhost:8788', 8788), true);
});

test('refuses another port, another host, a missing host and a host without a port', () => {
  assert.equal(isAllowedHost('127.0.0.1:9999', 8788), false);
  assert.equal(isAllowedHost('evil.example:8788', 8788), false);
  assert.equal(isAllowedHost('127.0.0.1', 8788), false);
  assert.equal(isAllowedHost(undefined, 8788), false);
  assert.equal(isAllowedHost('', 8788), false);
  assert.equal(isAllowedHost('localhost.evil.example:8788', 8788), false);
  assert.equal(isAllowedHost('[::1]:8788', 8788), false);
});

test('POST, PUT, PATCH and DELETE are state changing; GET and HEAD are not', () => {
  for (const m of ['POST', 'PUT', 'PATCH', 'DELETE']) assert.equal(isStateChanging(m), true, m);
  for (const m of ['GET', 'HEAD']) assert.equal(isStateChanging(m), false, m);
});

test('a state-changing request with no Origin is refused', () => {
  // Browsers send Origin on every state-changing request; a missing one is not the page.
  assert.equal(isAllowedOrigin('POST', undefined, 8788), false);
  assert.equal(isAllowedOrigin('POST', '', 8788), false);
});

test('a read with no Origin is allowed', () => {
  assert.equal(isAllowedOrigin('GET', undefined, 8788), true);
});

test('a state-changing request from its own origin is allowed', () => {
  assert.equal(isAllowedOrigin('POST', 'http://127.0.0.1:8788', 8788), true);
  assert.equal(isAllowedOrigin('POST', 'http://localhost:8788', 8788), true);
});

test('a state-changing request from another origin is refused', () => {
  assert.equal(isAllowedOrigin('POST', 'http://evil.example', 8788), false);
  assert.equal(isAllowedOrigin('POST', 'http://127.0.0.1:9999', 8788), false);
  assert.equal(isAllowedOrigin('POST', 'https://127.0.0.1:8788', 8788), false);
  assert.equal(isAllowedOrigin('POST', 'null', 8788), false);
  assert.equal(isAllowedOrigin('DELETE', 'http://evil.example', 8788), false);
});

test('a read with a foreign Origin is not refused by the origin rule', () => {
  assert.equal(isAllowedOrigin('GET', 'http://evil.example', 8788), true);
});
