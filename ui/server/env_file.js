// Reads an API key from its file (`LIGHTKEEPER_KEY=lk_...`; SPEC, API keys); `lightkeeper/common/key_file.py`
// reads the same form. Results never carry file content except a well-formed key, so an error built from a
// result cannot leak a half-written or mistyped secret.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const KEY_PATTERN = /^lk_[0-9a-f]{64}$/;
const ANY_KEY = /lk_[0-9a-f]{64}/g;
export const KEY_VARIABLE = 'LIGHTKEEPER_KEY';

export function parseEnvFile(text) {
  const values = {};
  for (const rawLine of String(text).split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) continue;
    const withoutExport = line.startsWith('export ') ? line.slice(7).trim() : line;
    const equals = withoutExport.indexOf('=');
    if (equals <= 0) continue;
    const key = withoutExport.slice(0, equals).trim();
    let value = withoutExport.slice(equals + 1).trim();
    if (value.length >= 2 && (value[0] === '"' || value[0] === "'") && value[value.length - 1] === value[0]) {
      value = value.slice(1, -1);
    }
    values[key] = value;
  }
  return values;
}

export function expandHome(filePath, homeDir = os.homedir()) {
  if (filePath === '~') return homeDir;
  if (filePath.startsWith('~/')) return path.join(homeDir, filePath.slice(2));
  return filePath;
}

export function isWellFormedKey(value) {
  return typeof value === 'string' && KEY_PATTERN.test(value);
}

/** The text without anything that looks like a key, whoever it belongs to. */
export function hideKeys(text, instead) {
  return text.replace(ANY_KEY, () => instead);
}

/** @returns {{ok: true, key: string} | {ok: false, reason: 'missing' | 'open' | 'malformed'}} */
export function readKeyFile(filePath) {
  let descriptor;
  try {
    descriptor = fs.openSync(expandHome(filePath), 'r');
  } catch {
    return { ok: false, reason: 'missing' };
  }
  try {
    const found = fs.fstatSync(descriptor);
    if (!found.isFile()) return { ok: false, reason: 'missing' };
    if ((found.mode & 0o077) !== 0) return { ok: false, reason: 'open' };
    const key = parseEnvFile(fs.readFileSync(descriptor, 'utf8'))[KEY_VARIABLE];
    return isWellFormedKey(key) ? { ok: true, key } : { ok: false, reason: 'malformed' };
  } catch {
    return { ok: false, reason: 'missing' };
  } finally {
    fs.closeSync(descriptor);
  }
}
