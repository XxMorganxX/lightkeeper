import { test } from 'node:test';
import assert from 'node:assert/strict';
import { shortDuration, whenLabel, repoName, shortCommit, homePath, firstLine, ago, duration } from '../web/lib/format.js';

test('ago keeps minutes within a day and drops them after', () => {
  const now = 1800000000;
  assert.equal(ago(now - (2 * 3600 + 14 * 60), now), '2 h 14 min ago');
  assert.equal(ago(now - (26 * 3600 + 14 * 60), now), '26 h ago');
  assert.equal(ago(now - 3 * 86400, now), '3 d ago');
});

test('a duration keeps its minutes past a day', () => {
  assert.equal(duration(26 * 3600 + 14 * 60), '26 h 14 min');
});

test('short durations read as minutes and seconds, then hours and minutes, then days', () => {
  assert.equal(shortDuration(0), '0m 00s');
  assert.equal(shortDuration(48), '0m 48s');
  assert.equal(shortDuration(252), '4m 12s');
  assert.equal(shortDuration(3600 + 5 * 60 + 9), '1h 05m');
  assert.equal(shortDuration(3 * 86400 + 5), '3d');
});

test('a duration that is missing or not a number shows as nothing', () => {
  assert.equal(shortDuration(null), '');
  assert.equal(shortDuration(NaN), '');
  assert.equal(shortDuration(-5), '0m 00s');
});

test('when: a time today, a weekday this week, a date before that', () => {
  const now = new Date(2026, 10, 28, 15, 30).getTime() / 1000;
  const today = new Date(2026, 10, 28, 3, 52).getTime() / 1000;
  const thursday = new Date(2026, 10, 26, 9, 0).getTime() / 1000;
  const older = new Date(2026, 10, 2, 9, 0).getTime() / 1000;
  assert.match(whenLabel(today, now), /^0?3:52/);
  assert.equal(whenLabel(thursday, now), 'Thu');
  assert.match(whenLabel(older, now), /2/);
  assert.notEqual(whenLabel(older, now), 'Mon');
  assert.equal(whenLabel(undefined, now), '');
});

test('a repo is shown by its name, without the owner', () => {
  assert.equal(repoName('octo/demo-app'), 'demo-app');
  assert.equal(repoName('odd'), 'odd');
  assert.equal(repoName(null), '');
});

test('a commit is shown by its first seven characters', () => {
  assert.equal(shortCommit('a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4'), 'a1b2c3d');
  assert.equal(shortCommit(undefined), '');
});

test('a path under a home folder is shortened to ~', () => {
  assert.equal(homePath('/Users/someone/.zshrc'), '~/.zshrc');
  assert.equal(homePath('/home/someone/x/y'), '~/x/y');
  assert.equal(homePath('/etc/hosts'), '/etc/hosts');
  assert.equal(homePath('cat /Users/someone/a'), 'cat ~/a');
});

test('the first line of a text, cut to a limit', () => {
  assert.equal(firstLine('\n\nAdded the line.\nMore.', 80), 'Added the line.');
  assert.equal(firstLine('abcdef', 3), 'abc…');
  assert.equal(firstLine(null, 10), '');
});

test('a_declined_research_job_is_labelled_kept_separate', async () => {
  const { statusLabel } = await import('../web/lib/format.js');
  assert.equal(statusLabel({ status: 'declined' }), 'Kept separate');
});
