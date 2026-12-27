// The UI server's only door to the queue service. It is the one place that reads a key and sets the
// Authorization header. Callers pass a role ('approver', 'sender', 'triager' or 'researcher'), never a key,
// and errors carry a code and the role, never the key or the file's content.
//
// The service is only ever on this machine: `parseAddress` refuses any other address, and each call gets a
// connection of its own, so no proxy named in the environment is handed the key.
import http from 'node:http';

import { setTimeout as delay } from 'node:timers/promises';

import { requestOptions } from '../../lightkeeper/common/address.js';
import { readKeyFile } from './env_file.js';

export class ServiceError extends Error {
  constructor(code, details = {}) {
    super(code);
    this.code = code;
    this.details = details;
  }
}

/** Reads the key for a role from its file on every call, so a key that was replaced is picked up. */
export function createKeyFiles({ approverFile, senderFile, triagerFile, researcherFile }) {
  // Triage holds a triager key and none that decides. The research
  // proposer holds a researcher key and nothing else.
  const files = { approver: approverFile, sender: senderFile, triager: triagerFile, researcher: researcherFile };
  return {
    fileFor(role) {
      return files[role];
    },
    keyFor(role) {
      const file = files[role];
      if (!file) throw new ServiceError('key_missing', { role, file: '(not configured)' });
      const result = readKeyFile(file);
      if (!result.ok) throw new ServiceError(`key_${result.reason}`, { role, file });
      return result.key;
    },
  };
}

export function createServiceClient({ service, timeoutMs, keys, retryReads = false }) {
  requestOptions(service); // a bad address is said at start, not at the first call

  function send({ method, path, role, body, headers = {}, streaming = false }) {
    const { headers: named, ...where } = requestOptions(service);
    // Taken apart and put together again, so a path can never name another host.
    const target = new URL(path, 'http://lightkeeper');
    const outgoing = { ...named, accept: streaming ? 'text/event-stream' : 'application/json', ...headers, authorization: `Bearer ${keys.keyFor(role)}` };
    if (body !== undefined) {
      outgoing['content-type'] = 'application/json';
      outgoing['content-length'] = Buffer.byteLength(body);
    }
    return new Promise((resolve, reject) => {
      const req = http.request({ ...where, path: target.pathname + target.search, method, headers: outgoing }, (res) => resolve({ req, res }));
      // For a stream this only times the wait for its headers: openStream clears it once the
      // stream is open, because a stream stays quiet between events for as long as it is watched.
      req.setTimeout(timeoutMs, () => req.destroy(new ServiceError('service_timeout')));
      req.on('error', (err) => reject(err instanceof ServiceError ? err : new ServiceError('service_unreachable')));
      if (body !== undefined) req.write(body);
      req.end();
    });
  }

  async function buffered({ method, path, role, body }) {
    const { req, res } = await send({ method, path, role, body });
    return new Promise((resolve, reject) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({ status: res.statusCode, contentType: String(res.headers['content-type'] || ''), body: Buffer.concat(chunks) }));
      res.on('error', () => reject(new ServiceError('service_unreachable')));
      req.on('error', () => reject(new ServiceError('service_unreachable')));
    });
  }

  return {
    /** A buffered call. Resolves {status, contentType, body: Buffer}. A read that the service could not answer
     * just then is asked once more (`retryReads`). A write is never sent twice. */
    async request(options) {
      if (!retryReads || (options.method || 'GET') !== 'GET') return buffered(options);
      try {
        const result = await buffered(options);
        if (![502, 503, 504].includes(result.status)) return result;
      } catch (error) {
        if (!['service_unreachable', 'service_timeout'].includes(error.code)) throw error;
      }
      await delay(200);
      return buffered(options);
    },

    async requestJson({ method = 'GET', path, role }) {
      const result = await this.request({ method, path, role });
      if (result.status === 401) throw new ServiceError('key_refused', { role });
      let payload = null;
      try {
        payload = JSON.parse(result.body.toString('utf8'));
      } catch {
        payload = null;
      }
      return { status: result.status, payload };
    },

    /** An event stream. Resolves {req, res}; the caller pipes res and destroys req when done. */
    async openStream({ path, role, lastEventId }) {
      const headers = lastEventId ? { 'last-event-id': lastEventId } : {};
      const opened = await send({ method: 'GET', path, role, headers, streaming: true });
      opened.req.setTimeout(0);
      return opened;
    },
  };
}
