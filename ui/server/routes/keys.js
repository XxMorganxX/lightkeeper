// The page's calls about API keys (SPEC, API keys). Unlike the other files here this is no list of calls that are
// forwarded: the service's answer to two of them holds a new key, and that must never reach the browser. It is
// written to a private file on this machine, and the page is told where.
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';

import { KEY_VARIABLE, isWellFormedKey } from '../env_file.js';

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/**
 * @param {object} deps.client The service client; every call here is made with the approver key.
 * @param {string} deps.folder Where a new key's file goes.
 * @param {string|null} deps.thisMachine What setup called this machine: the one the file is on.
 */
export function createKeyCalls({ client, folder, thisMachine, log }) {
  async function call(method, route, body) {
    const result = await client.request({ method, path: route, role: 'approver', body: body === undefined ? undefined : JSON.stringify(body) });
    let payload = null;
    try {
      payload = JSON.parse(result.body.toString('utf8'));
    } catch { /* no JSON is no answer, below */ }
    // The page's own 401 means that its session ended; a refused key of the UI's is a different problem.
    if (result.status === 401) return { status: 502, error: 'key_refused', values: { role: 'approver' } };
    return payload ? { status: result.status, payload } : { status: 502, error: 'service_unreachable' };
  }

  const revoke = (name) => call('POST', `/v1/keys/${encodeURIComponent(name)}/revoke`, {});

  /**
   * Makes or replaces a key. The file is opened before the service is asked, so a full disk or a folder that
   * cannot be written costs no key.
   */
  async function intoFile(name, replace, ask) {
    const file = path.join(folder, `${name}.env`);
    const waiting = path.join(folder, `.${name}.${crypto.randomBytes(6).toString('hex')}.new`);
    let descriptor;
    try {
      fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
      if (!replace && fs.existsSync(file)) return { status: 409, error: 'key_file_exists', values: { file } };
      descriptor = fs.openSync(waiting, 'wx', 0o600);
    } catch (err) {
      log(`no file for a key could be made in ${folder}: ${err.code}`);
      return { status: 500, error: 'key_file_failed', values: { file } };
    }
    try {
      const answer = await ask();
      if (answer.error || answer.status >= 300) return answer;
      const { key, secret, old_ends_at: oldEndsAt } = answer.payload;
      try {
        if (!isWellFormedKey(secret)) throw Object.assign(new Error('no key in the answer'), { code: 'no_key' });
        fs.writeSync(descriptor, `${KEY_VARIABLE}=${secret}\n`);
        fs.fsyncSync(descriptor);
        if (replace) fs.renameSync(waiting, file);
        else fs.linkSync(waiting, file); // fails when another file came there meanwhile, which a rename would not
      } catch (err) {
        log(`the new key of ${name} could not be written: ${err.code}`);
        if (!replace) await revoke(name);
        return { status: 500, error: replace ? 'key_file_lost_old' : 'key_file_lost', values: { file, name } };
      }
      return { status: answer.status, payload: { key, file, ...(replace ? { old_ends_at: oldEndsAt } : {}) } };
    } finally {
      fs.closeSync(descriptor);
      fs.rmSync(waiting, { force: true });
    }
  }

  async function list() {
    const listed = await call('GET', '/v1/keys');
    if (listed.error || listed.status !== 200) return listed;
    const usedHere = [];
    for (const role of ['approver', 'sender']) {
      const me = await client.requestJson({ path: '/v1/whoami', role }).catch(() => null);
      if (me?.status === 200 && me.payload?.name) usedHere.push(me.payload.name);
    }
    return { status: 200, payload: { ...listed.payload, used_here: usedHere, this_machine: thisMachine } };
  }

  async function create(body) {
    const name = body.key?.name;
    // The service has the rules for a key; this is only what makes it safe as the name of a file.
    if (typeof name !== 'string' || !NAME.test(name)) return { status: 400, error: 'key_name_bad' };
    return intoFile(name, false, () => call('POST', '/v1/keys', body));
  }

  async function takeAway(name) {
    const answer = await revoke(name);
    if (!answer.error && answer.status === 200) fs.rmSync(path.join(folder, `${name}.env`), { force: true });
    return answer;
  }

  /** What answers this call, or null. It takes the parsed body and answers {status, payload} or {status, error, values}. */
  function find(method, pathname) {
    if (pathname === '/keys' && method === 'GET') return list;
    if (method !== 'POST') return null;
    if (pathname === '/keys') return create;
    if (pathname === '/keys/confirmations') return (body) => call('POST', '/v1/keys/confirmations', body);
    const match = /^\/keys\/([^/]+)\/(rotate|revoke)$/.exec(pathname);
    if (!match || !NAME.test(match[1])) return null;
    const [, name, action] = match;
    if (action === 'revoke') return () => takeAway(name);
    return (body) => intoFile(name, true, () => call('POST', `/v1/keys/${encodeURIComponent(name)}/rotate`, body));
  }

  return { find };
}
