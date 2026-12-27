// A lasting record of what the UI server refused at its own boundary (a foreign Host or Origin,
// no session, a used entry link, a call it does not forward). Those requests never reach the
// service, so the service writes no access.refused event for them; without this file a
// probe of the UI server could not be audited afterwards, least of all under Electron, where
// nothing captures stderr.
//
// One JSON line per refusal, appended, in a 0600 file under the Lightkeeper state root (which
// runs may not read). Only the method, the path without its query, and the Host and Origin
// values are kept: never a cookie, the session key, an entry key or a ticket.
//
// Growth is bounded, because anything on loopback can cause a refusal and the disk is not
// endless. Lines are never removed or rotated away (the earliest probe is the one worth
// keeping). Instead, within each window only the first few refusals of each kind are written in
// full, and once the file reaches its size cap none are; everything not written is counted and
// written as one `suppressed` line per window, so the record still says how many there were.
import fs from 'node:fs';
import path from 'node:path';
import { expandHome } from './env_file.js';

const MAX_FIELD_CHARS = 300;

function clip(value) {
  if (value === undefined || value === null) return null;
  const text = String(value);
  return text.length > MAX_FIELD_CHARS ? `${text.slice(0, MAX_FIELD_CHARS - 1)}…` : text;
}

export function createRefusalLog({
  file,
  warn,
  now = () => Date.now() / 1000,
  windowSeconds = 60,
  linesPerKindPerWindow = 20,
  maxBytes = 5 * 1024 * 1024,
}) {
  const target = expandHome(file);
  let prepared = false;
  let warned = false;
  let size = null;
  // The current window: when it started, full lines written per kind, and what was only counted.
  let windowStart = null;
  let written = new Map();
  let suppressed = new Map();
  let suppressedReason = null;
  let flushTimer = null;

  function prepare() {
    if (prepared) return;
    fs.mkdirSync(path.dirname(target), { recursive: true, mode: 0o700 });
    const fd = fs.openSync(target, 'a', 0o600);
    try {
      fs.fchmodSync(fd, 0o600);
      size = fs.fstatSync(fd).size;
    } finally {
      fs.closeSync(fd);
    }
    prepared = true;
  }

  function append(entry) {
    const line = `${JSON.stringify(entry)}\n`;
    try {
      prepare();
      fs.appendFileSync(target, line, { mode: 0o600 });
      size += Buffer.byteLength(line);
    } catch (err) {
      if (!warned) {
        warned = true;
        warn(`warning: could not write the UI refusal log ${target} (${err && err.code ? err.code : 'error'}); refusals are not being recorded`);
      }
    }
  }

  function roundTime(t) {
    return Math.round(t * 1000) / 1000;
  }

  /** Write the count of what this window did not write in full, if anything. */
  function flush() {
    if (flushTimer) {
      clearTimeout(flushTimer);
      flushTimer = null;
    }
    if (suppressed.size) {
      append({
        ts: roundTime(now()),
        kind: 'suppressed',
        reason: suppressedReason,
        counts: Object.fromEntries(suppressed),
        from: roundTime(windowStart),
        to: roundTime(windowStart + windowSeconds),
      });
    }
    suppressed = new Map();
    suppressedReason = null;
  }

  function enterWindow(t) {
    if (windowStart !== null && t < windowStart + windowSeconds) return;
    flush();
    windowStart = t;
    written = new Map();
  }

  function count(kind, reason) {
    suppressed.set(kind, (suppressed.get(kind) || 0) + 1);
    // Size outranks rate: it says the file is full, not only that this kind is noisy.
    if (suppressedReason !== 'size') suppressedReason = reason;
    if (!flushTimer) {
      // The count also goes out if no later refusal comes to close the window.
      flushTimer = setTimeout(flush, Math.max(1, (windowStart + windowSeconds - now()) * 1000));
      if (flushTimer.unref) flushTimer.unref();
    }
  }

  return {
    file: target,
    record({ kind, method, path: requestPath, host, origin }) {
      const t = now();
      enterWindow(t);
      try {
        prepare();
      } catch {
        // append() below reports it.
      }
      const kindKey = String(kind);
      if (size !== null && size >= maxBytes) return count(kindKey, 'size');
      if ((written.get(kindKey) || 0) >= linesPerKindPerWindow) return count(kindKey, 'rate');
      written.set(kindKey, (written.get(kindKey) || 0) + 1);
      return append({
        ts: roundTime(t),
        kind,
        method: clip(method),
        path: clip(requestPath),
        host: clip(host),
        origin: clip(origin),
      });
    },
    flush,
    /** Write any pending count and stop its timer. */
    close() {
      flush();
    },
  };
}
