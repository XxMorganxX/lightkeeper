import assert from 'node:assert/strict';
import test from 'node:test';

import { createNews, fold } from '../web/lib/scenery/news.js';

const job = (id, status, more = {}) => ({ id, status, attempt: 1, round: 0, updated_at: 100, ...more });
const told = (news) => news && { colour: news.colour, key: news.key };

test('the_first_read_is_silent', () => {
  const news = createNews();
  assert.equal(news.read([job('a', 'merged'), job('b', 'failed'), job('c', 'reported')]), null);
});

test('a_run_that_merged_failed_or_came_to_wait_is_news', () => {
  for (const [status, colour, word] of [['merged', 'green', 'Merged'], ['delivered', 'green', 'Delivered'], ['failed', 'red', 'Failed'], ['reported', 'amber', 'Needs you']]) {
    const news = createNews();
    news.read([job('a', 'running')]);
    const said = news.read([job('a', status, { updated_at: 200 })]);
    assert.deepEqual([said.colour, said.word, said.key], [colour, word, 'job:a']);
  }
});

test('the_same_board_after_a_reconnect_says_nothing_and_what_changed_meanwhile_is_said', () => {
  const news = createNews();
  news.read([job('a', 'running')]);
  assert.equal(news.read([job('a', 'running')]), null);
  assert.equal(news.read([job('a', 'failed', { updated_at: 500 })]).colour, 'red');
  assert.equal(news.read([job('a', 'failed', { updated_at: 500 })]), null);
});

test('several_at_once_are_one_and_a_failure_outranks_a_wait_which_outranks_a_merge', () => {
  const news = createNews();
  news.read([job('a', 'running'), job('b', 'running'), job('c', 'running')]);
  assert.deepEqual(told(news.read([job('a', 'merged'), job('b', 'reported'), job('c', 'failed')])), { colour: 'red', key: 'job:c' });
  assert.equal(fold({ colour: 'green' }, { colour: 'amber' }).colour, 'amber');
  assert.equal(fold({ colour: 'red' }, { colour: 'green' }).colour, 'red');
});

test('a_run_that_leaves_the_list_and_comes_back_is_not_said_again', () => {
  const news = createNews();
  news.read([job('a', 'running')]);
  news.read([job('a', 'failed')]);
  assert.equal(news.read([]), null);
  assert.equal(news.read([job('a', 'failed')]), null);
});

test('an_old_run_first_seen_later_is_not_news_and_a_new_one_is', () => {
  const news = createNews();
  news.read([job('a', 'running', { updated_at: 300 })]);
  assert.equal(news.read([job('a', 'running', { updated_at: 300 }), job('old', 'failed', { updated_at: 50 })]), null);
  assert.equal(news.read([job('new', 'failed', { updated_at: 400 })]).key, 'job:new');
});

test('a_later_attempt_that_fails_is_news_again', () => {
  const news = createNews();
  news.read([job('a', 'running')]);
  news.read([job('a', 'failed')]);
  news.read([job('a', 'queued')]);
  assert.equal(news.read([job('a', 'failed', { attempt: 2, updated_at: 900 })]).colour, 'red');
});
