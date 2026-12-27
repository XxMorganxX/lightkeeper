import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  parseCookieHeader,
  hasSessionCookie,
  sessionCookieHeader,
  createEntryKeys,
  createStreamTickets,
  safeEqual,
} from '../server/session_cookie.js';

test('parses a cookie header and keeps the first value of a repeated name', () => {
  assert.deepEqual(parseCookieHeader('a=1; b=2; a=3'), { a: '1', b: '2' });
});

test('an absent cookie header parses to no cookies', () => {
  assert.deepEqual(parseCookieHeader(undefined), {});
});

test('accepts the session cookie when it matches the secret', () => {
  assert.equal(hasSessionCookie('other=x; lk_ui_session=s3cret', 'lk_ui_session', 's3cret'), true);
});

test('accepts the session cookie when another cookie of the same name comes first', () => {
  // Another port on 127.0.0.1 can set a same-named cookie with a narrower Path; the browser
  // sends that one first. It must not lock the real page out.
  assert.equal(hasSessionCookie('lk_ui_session=tossed; lk_ui_session=s3cret', 'lk_ui_session', 's3cret'), true);
  assert.equal(hasSessionCookie('lk_ui_session=tossed; lk_ui_session=other', 'lk_ui_session', 's3cret'), false);
});

test('refuses a missing, empty or wrong session cookie', () => {
  assert.equal(hasSessionCookie(undefined, 'lk_ui_session', 's3cret'), false);
  assert.equal(hasSessionCookie('lk_ui_session=', 'lk_ui_session', 's3cret'), false);
  assert.equal(hasSessionCookie('lk_ui_session=s3cre', 'lk_ui_session', 's3cret'), false);
  assert.equal(hasSessionCookie('lk_ui_session=s3cretX', 'lk_ui_session', 's3cret'), false);
});

test('safeEqual compares strings of different lengths without throwing', () => {
  assert.equal(safeEqual('abc', 'abcd'), false);
  assert.equal(safeEqual('abc', 'abc'), true);
});

test('the session cookie is HttpOnly, SameSite=Strict and scoped to the whole site', () => {
  const header = sessionCookieHeader('lk_ui_session', 'v');
  assert.match(header, /^lk_ui_session=v;/);
  assert.match(header, /HttpOnly/);
  assert.match(header, /SameSite=Strict/);
  assert.match(header, /Path=\//);
});

test('an entry key works exactly once', () => {
  const keys = createEntryKeys();
  const key = keys.mint();
  assert.match(key, /^[0-9a-f]{64}$/);
  assert.equal(keys.consume(key), true);
  assert.equal(keys.consume(key), false);
});

test('an unknown or empty entry key is refused', () => {
  const keys = createEntryKeys();
  keys.mint();
  assert.equal(keys.consume('0'.repeat(64)), false);
  assert.equal(keys.consume(''), false);
  assert.equal(keys.consume(undefined), false);
});

test('a stream ticket works exactly once', () => {
  const tickets = createStreamTickets({ ttlMs: 1000, maxOutstanding: 4 });
  const ticket = tickets.mint();
  assert.match(ticket, /^[0-9a-f]{64}$/);
  assert.equal(tickets.consume(ticket), true);
  assert.equal(tickets.consume(ticket), false);
});

test('a stream ticket expires', () => {
  let now = 1000;
  const tickets = createStreamTickets({ ttlMs: 500, maxOutstanding: 4, now: () => now });
  const ticket = tickets.mint();
  now += 501;
  assert.equal(tickets.consume(ticket), false);
});

test('an unknown or empty stream ticket is refused', () => {
  const tickets = createStreamTickets({ ttlMs: 1000, maxOutstanding: 4 });
  tickets.mint();
  assert.equal(tickets.consume('0'.repeat(64)), false);
  assert.equal(tickets.consume(''), false);
  assert.equal(tickets.consume(undefined), false);
});

test('only the newest stream tickets are kept when too many are outstanding', () => {
  const tickets = createStreamTickets({ ttlMs: 1000, maxOutstanding: 2 });
  const first = tickets.mint();
  const second = tickets.mint();
  const third = tickets.mint();
  assert.equal(tickets.consume(first), false);
  assert.equal(tickets.consume(second), true);
  assert.equal(tickets.consume(third), true);
});
