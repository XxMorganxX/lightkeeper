// The one address of the service, and the only two forms it may have. The same rule as `address.py`,
// which says why; `cases.json` holds both to it.
import http from 'node:http';
import path from 'node:path';

const LOOPBACK = /^http:\/\/(127\.0\.0\.1|localhost|\[::1\]):([1-9][0-9]{0,4})\/?$/;
// `localhost` is never looked up: a changed hosts file must not decide where a key is sent.
const HOSTS = { '127.0.0.1': '127.0.0.1', localhost: '127.0.0.1', '[::1]': '::1' };
export const SOCKET_PATH_MAX = 103;

export class BadAddress extends Error {}

/** @returns {{socketPath: string} | {host: string, port: number}} */
export function parseAddress(text) {
  if (typeof text === 'string') {
    if (text.startsWith('unix:')) {
      const socketPath = text.slice('unix:'.length);
      if (socketPath.startsWith('/') && socketPath !== '/' && isPlain(socketPath) && !/[\x00-\x1f\x7f]/.test(socketPath)) {
        if (Buffer.byteLength(socketPath) > SOCKET_PATH_MAX) {
          throw new BadAddress(`The socket's path is too long for this system: at most ${SOCKET_PATH_MAX} bytes.`);
        }
        return { socketPath };
      }
    }
    const match = LOOPBACK.exec(text);
    if (match && Number(match[2]) <= 65535) return { host: HOSTS[match[1]], port: Number(match[2]) };
  }
  throw new BadAddress('Lightkeeper is reached only on this machine: unix:/a/whole/path or http://127.0.0.1:PORT. Other machines reach it over ssh.');
}

function isPlain(socketPath) {
  return path.posix.normalize(socketPath) === socketPath && !socketPath.endsWith('/');
}

/**
 * What `http.request` needs to call that address. The agent is a new one on purpose: Node's shared
 * agent can be told by variables in the environment to send everything, the key too, through a proxy.
 */
export function requestOptions(text) {
  const address = parseAddress(text);
  const agent = new http.Agent({ keepAlive: false });
  return address.socketPath ? { ...address, agent, headers: { host: 'lightkeeper' } } : { ...address, agent };
}
