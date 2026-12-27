import test from 'node:test';
import assert from 'node:assert/strict';
import { activity } from '../web/lib/terminal_status.js';

const live = { state: 'live', word: 'Running' };
const screen = { next: 128, size: 128, source: 'live', feed: { lastActivity: 1000 } };

test('only recent, caught-up activity counts as working', () => {
  assert.equal(activity(live, screen, 1030).word, 'Working');
  assert.equal(activity(live, screen, 1060).word, 'Quiet · 1m 00s');
  assert.equal(activity(live, { ...screen, feed: { lastActivity: null } }, 1060).word, 'Running');
  assert.equal(activity(live, { ...screen, next: 0 }, 1030).word, 'Waiting');
  assert.equal(activity(live, { ...screen, next: 40 }, 1030).word, 'Loading');
});

test('a stale feed never supersedes worker, error, or lifecycle status', () => {
  assert.equal(activity(live, screen, 1030, { online: false }).word, 'Worker offline');
  assert.equal(activity(live, { ...screen, error: 'Timeout' }, 1030).word, 'Feed unavailable');
  assert.equal(activity(live, { ...screen, source: 'transcript' }, 1030).word, 'Finishing');
  for (const words of [{ state: 'bad', word: 'Stalled' }, { state: 'done', word: 'Cancelled' }, { state: 'wait', word: 'Starting' }]) {
    assert.deepEqual(activity(words, screen, 1030, { online: false }), words);
  }
});
