import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRefusalLog } from '../server/refusal_log.js';

function tempFile() {
  return path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-refusals-')), 'nested', 'refusals.jsonl');
}

test('a refusal is appended as one JSON line in a 0600 file', () => {
  const file = tempFile();
  const log = createRefusalLog({ file, warn: () => {}, now: () => 1700000000.5 });
  log.record({ kind: 'origin_refused', method: 'POST', path: '/api/v1/jobs', host: '127.0.0.1:8788', origin: 'http://evil.example' });
  log.record({ kind: 'session_required', method: 'GET', path: '/', host: '127.0.0.1:8788' });
  const lines = fs.readFileSync(file, 'utf8').trim().split('\n').map((l) => JSON.parse(l));
  assert.deepEqual(lines[0], { ts: 1700000000.5, kind: 'origin_refused', method: 'POST', path: '/api/v1/jobs', host: '127.0.0.1:8788', origin: 'http://evil.example' });
  assert.equal(lines[1].kind, 'session_required');
  assert.equal(lines[1].origin, null);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(fs.statSync(path.dirname(file)).mode & 0o077, 0);
});

test('earlier lines are kept when the log is opened again', () => {
  const file = tempFile();
  createRefusalLog({ file, warn: () => {} }).record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil' });
  createRefusalLog({ file, warn: () => {} }).record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil2' });
  assert.equal(fs.readFileSync(file, 'utf8').trim().split('\n').length, 2);
});

test('an existing log readable by others is tightened to 0600', () => {
  const file = tempFile();
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, '', { mode: 0o644 });
  fs.chmodSync(file, 0o644);
  createRefusalLog({ file, warn: () => {} }).record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil' });
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
});

test('long or odd header values are clipped and stored as plain strings', () => {
  const file = tempFile();
  const log = createRefusalLog({ file, warn: () => {} });
  log.record({ kind: 'host_refused', method: 'GET', path: '/', host: 'h'.repeat(5000), origin: 'line\nbreak' });
  const text = fs.readFileSync(file, 'utf8');
  assert.equal(text.trim().split('\n').length, 1);
  const line = JSON.parse(text);
  assert.ok(line.host.length <= 300);
  assert.equal(line.origin, 'line\nbreak');
});

test('a log that cannot be written warns once and does not throw', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-refusals-'));
  const blocker = path.join(dir, 'not-a-dir');
  fs.writeFileSync(blocker, '');
  const warnings = [];
  const log = createRefusalLog({ file: path.join(blocker, 'refusals.jsonl'), warn: (w) => warnings.push(w) });
  log.record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil' });
  log.record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil' });
  assert.equal(warnings.length, 1);
});

// ---- bounded growth: anything on loopback can trigger refusals, and the disk is not endless ----

function readLines(file) {
  return fs.readFileSync(file, 'utf8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l));
}

function clockAt(start) {
  const clock = { t: start, now: () => clock.t };
  return clock;
}

test('beyond the per-kind limit in one window, refusals are counted, not written one by one', () => {
  const file = tempFile();
  const clock = clockAt(1000);
  const log = createRefusalLog({ file, warn: () => {}, now: clock.now, windowSeconds: 60, linesPerKindPerWindow: 3, maxBytes: 1e9 });
  for (let i = 0; i < 10; i += 1) log.record({ kind: 'host_refused', method: 'GET', path: '/', host: `evil${i}` });
  log.record({ kind: 'origin_refused', method: 'POST', path: '/api/v1/jobs', host: 'h', origin: 'http://evil' });
  let lines = readLines(file);
  assert.equal(lines.length, 4);
  assert.deepEqual(lines.map((l) => l.kind), ['host_refused', 'host_refused', 'host_refused', 'origin_refused']);
  log.flush();
  lines = readLines(file);
  assert.equal(lines.length, 5);
  assert.deepEqual(lines[4], { ts: 1000, kind: 'suppressed', reason: 'rate', counts: { host_refused: 7 }, from: 1000, to: 1060 });
  log.close();
});

test('a new window writes the last window\'s count first, then full lines again', () => {
  const file = tempFile();
  const clock = clockAt(1000);
  const log = createRefusalLog({ file, warn: () => {}, now: clock.now, windowSeconds: 60, linesPerKindPerWindow: 1, maxBytes: 1e9 });
  log.record({ kind: 'session_required', method: 'GET', path: '/a' });
  log.record({ kind: 'session_required', method: 'GET', path: '/b' });
  clock.t = 1075;
  log.record({ kind: 'session_required', method: 'GET', path: '/c' });
  const lines = readLines(file);
  assert.deepEqual(lines.map((l) => l.kind), ['session_required', 'suppressed', 'session_required']);
  assert.deepEqual(lines[1].counts, { session_required: 1 });
  assert.equal(lines[2].path, '/c');
  log.close();
});

test('once the file reaches its size cap only counts are written, and earlier lines are never removed', () => {
  const file = tempFile();
  const clock = clockAt(1000);
  const log = createRefusalLog({ file, warn: () => {}, now: clock.now, windowSeconds: 60, linesPerKindPerWindow: 1000, maxBytes: 300 });
  for (let i = 0; i < 20; i += 1) log.record({ kind: 'host_refused', method: 'GET', path: `/${i}`, host: 'evil' });
  const before = readLines(file);
  assert.ok(before.length >= 1 && before.length < 20, `wrote ${before.length} full lines`);
  assert.equal(before[0].path, '/0');
  log.flush();
  const after = readLines(file);
  const summary = after[after.length - 1];
  assert.equal(summary.kind, 'suppressed');
  assert.equal(summary.reason, 'size');
  assert.equal(summary.counts.host_refused, 20 - before.length);
  assert.deepEqual(after.slice(0, before.length), before);
  log.close();
});

test('flush with nothing suppressed writes nothing', () => {
  const file = tempFile();
  const log = createRefusalLog({ file, warn: () => {}, windowSeconds: 60, linesPerKindPerWindow: 5, maxBytes: 1e9 });
  log.record({ kind: 'host_refused', method: 'GET', path: '/', host: 'evil' });
  log.flush();
  assert.equal(readLines(file).length, 1);
  log.close();
});
