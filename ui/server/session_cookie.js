// The per-launch session (SPEC, The page). Anything on loopback can reach the UI server, so every
// request must carry a cookie only this launch's one-time link could have set.
//
// The entry key (in the link) and the session secret (in the cookie) are different values:
// the link works once, so a copy of it found later in browser history is worthless.
//
// The cookie alone is not enough for /api. Browsers do not keep cookies apart by port
// (RFC 6265 8.5), so any page the browser loads from another 127.0.0.1 port is sent it. Every
// /api call must also carry the session key, a second per-launch secret delivered in the entry
// link's fragment (never sent to any server) and sent by the page as a header. The browser's
// EventSource cannot set headers, so the page trades the key for a single-use, short-lived
// stream ticket and passes that in the stream's URL.
import crypto from 'node:crypto';

const KEY_BYTES = 32;

export function randomSecret() {
  return crypto.randomBytes(KEY_BYTES).toString('hex');
}

/** Constant-time string comparison. Hashing first makes the lengths equal. */
export function safeEqual(a, b) {
  const left = crypto.createHash('sha256').update(String(a)).digest();
  const right = crypto.createHash('sha256').update(String(b)).digest();
  return crypto.timingSafeEqual(left, right);
}

export function parseCookieHeader(header) {
  const cookies = {};
  if (typeof header !== 'string') return cookies;
  for (const part of header.split(';')) {
    const equals = part.indexOf('=');
    if (equals <= 0) continue;
    const name = part.slice(0, equals).trim();
    if (!(name in cookies)) cookies[name] = part.slice(equals + 1).trim();
  }
  return cookies;
}

/** Every value sent for one cookie name, in the order the browser sent them. */
function cookieValues(header, cookieName) {
  const values = [];
  if (typeof header !== 'string') return values;
  for (const part of header.split(';')) {
    const equals = part.indexOf('=');
    if (equals <= 0) continue;
    if (part.slice(0, equals).trim() === cookieName) values.push(part.slice(equals + 1).trim());
  }
  return values;
}

// Any matching value counts: another port can plant a same-named cookie with a narrower Path,
// which the browser sends first, and that must not lock the real page out.
export function hasSessionCookie(cookieHeader, cookieName, sessionSecret) {
  let found = false;
  for (const value of cookieValues(cookieHeader, cookieName)) {
    if (value && safeEqual(value, sessionSecret)) found = true;
  }
  return found;
}

/** The session key header: present and equal to this launch's key. */
export function hasSessionKey(headerValue, sessionKey) {
  return typeof headerValue === 'string' && headerValue.length > 0 && safeEqual(headerValue, sessionKey);
}

export function sessionCookieHeader(cookieName, value) {
  return `${cookieName}=${value}; HttpOnly; SameSite=Strict; Path=/`;
}

/** One-time entry keys. Only their hashes are kept. */
export function createEntryKeys() {
  const unusedKeyHashes = new Set();
  const hash = (key) => crypto.createHash('sha256').update(key).digest('hex');
  return {
    mint() {
      const key = randomSecret();
      unusedKeyHashes.add(hash(key));
      return key;
    },
    consume(key) {
      if (typeof key !== 'string' || key.length === 0) return false;
      const candidate = hash(key);
      // Compare against every stored hash in constant time; do not short-circuit on a Set lookup.
      let found = null;
      for (const stored of unusedKeyHashes) {
        if (safeEqual(stored, candidate)) found = stored;
      }
      if (found === null) return false;
      unusedKeyHashes.delete(found);
      return true;
    },
  };
}

/**
 * Single-use, short-lived tickets that open the event stream (EventSource cannot send the
 * session key header). Only their hashes are kept, and only the newest `maxOutstanding`.
 */
export function createStreamTickets({ ttlMs, maxOutstanding, now = Date.now }) {
  const expiryByHash = new Map();
  const hash = (ticket) => crypto.createHash('sha256').update(ticket).digest('hex');
  function prune() {
    const time = now();
    for (const [stored, expiresAt] of expiryByHash) if (expiresAt <= time) expiryByHash.delete(stored);
    while (expiryByHash.size > maxOutstanding) expiryByHash.delete(expiryByHash.keys().next().value);
  }
  return {
    mint() {
      const ticket = randomSecret();
      expiryByHash.set(hash(ticket), now() + ttlMs);
      prune();
      return ticket;
    },
    consume(ticket) {
      if (typeof ticket !== 'string' || ticket.length === 0) return false;
      prune();
      const candidate = hash(ticket);
      let found = null;
      for (const stored of expiryByHash.keys()) {
        if (safeEqual(stored, candidate)) found = stored;
      }
      if (found === null) return false;
      expiryByHash.delete(found);
      return true;
    },
  };
}
