import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readEntryFragment, fragmentWithoutKey } from '../web/lib/session_key.js';

const KEY = 'ab'.repeat(32);

test('reads the session key and the job from an entry fragment', () => {
  assert.deepEqual(readEntryFragment(`#s=${KEY}&job=jb_0123456789ab`), { key: KEY, jobId: 'jb_0123456789ab' });
  assert.deepEqual(readEntryFragment(`#s=${KEY}`), { key: KEY, jobId: null });
});

test('a plain job fragment carries no key', () => {
  assert.deepEqual(readEntryFragment('#job=jb_0123456789ab'), { key: null, jobId: 'jb_0123456789ab' });
});

test('malformed keys and job ids are ignored', () => {
  assert.deepEqual(readEntryFragment('#s=short&job=jb_nope'), { key: null, jobId: null });
  assert.deepEqual(readEntryFragment(''), { key: null, jobId: null });
  assert.deepEqual(readEntryFragment(undefined), { key: null, jobId: null });
});

test('the fragment left behind keeps the job and drops the key', () => {
  assert.equal(fragmentWithoutKey({ key: KEY, jobId: 'jb_0123456789ab' }), '#job=jb_0123456789ab');
  assert.equal(fragmentWithoutKey({ key: KEY, jobId: null }), '');
});
