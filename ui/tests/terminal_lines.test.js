import test from 'node:test';
import assert from 'node:assert/strict';
import { createTerminalFeed, foldOutput } from '../web/lib/terminal_lines.js';

const line = (entry) => `${JSON.stringify(entry)}\n`;
const assistant = (...content) => line({ type: 'assistant', message: { content } });
const results = (...content) => line({ type: 'user', message: { content } });
const use = (id, name, input) => ({ type: 'tool_use', id, name, input });
const result = (id, content, isError = false) => ({ type: 'tool_result', tool_use_id: id, content, is_error: isError });

test('shows_a_command_then_its_output', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(assistant(use('t1', 'Bash', { command: 'npm test' })) + results(result('t1', '12 passing')));
  assert.deepEqual(lines, [
    { kind: 'command', text: 'npm test' },
    { kind: 'output', text: '12 passing', error: false, quiet: false },
  ]);
});

test('shows_the_agents_words_and_the_work_order', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(line({ type: 'user', message: { content: 'Fix the race.' } }) + assistant({ type: 'text', text: 'Looking at the test.' }));
  assert.deepEqual(lines, [{ kind: 'order', text: 'Fix the race.' }, { kind: 'say', text: 'Looking at the test.' }]);
});

test('names_a_file_tool_by_its_path_and_marks_its_output_quiet', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(
    assistant(use('r1', 'Read', { file_path: '/w/src/cart.js' }), use('g1', 'Grep', { pattern: 'retry', path: 'src' }))
    + results(result('r1', 'const a = 1;\nconst b = 2;'), result('g1', [{ type: 'text', text: 'src/cart.js:4' }])),
  );
  assert.deepEqual(lines, [
    { kind: 'tool', name: 'Read', text: '/w/src/cart.js' },
    { kind: 'tool', name: 'Grep', text: 'retry in src' },
    { kind: 'output', text: 'const a = 1;\nconst b = 2;', error: false, quiet: true },
    { kind: 'output', text: 'src/cart.js:4', error: false, quiet: true },
  ]);
});

test('marks_a_refused_or_failed_call', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(assistant(use('t1', 'Bash', { command: 'git push' })) + results(result('t1', 'Refused: git push', true)));
  assert.deepEqual(lines[1], { kind: 'output', text: 'Refused: git push', error: true, quiet: false });
});

test('keeps_half_a_line_until_the_rest_arrives', () => {
  const feed = createTerminalFeed();
  const whole = assistant({ type: 'text', text: 'One.' });
  assert.deepEqual(feed.push(whole.slice(0, 20)), []);
  assert.deepEqual(feed.push(whole.slice(20)), [{ kind: 'say', text: 'One.' }]);
});

test('skips_meta_sidechain_thinking_and_empty_output_and_counts_lines_it_cannot_read', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(
    line({ type: 'summary', summary: 'x' })
    + line({ type: 'user', isMeta: true, message: { content: 'meta' } })
    + line({ type: 'assistant', isSidechain: true, message: { content: [{ type: 'text', text: 'side' }] } })
    + assistant({ type: 'thinking', thinking: 'hm' }, use('t1', 'Bash', { command: 'true' }))
    + results(result('t1', ''))
    + 'not json\n',
  );
  assert.deepEqual(lines, [{ kind: 'command', text: 'true' }]);
  assert.equal(feed.skippedLines, 1);
});

test('an_unknown_tool_shows_its_name_and_input', () => {
  const feed = createTerminalFeed();
  const lines = feed.push(assistant(use('s1', 'StructuredOutput', { verdict: 'decline' })));
  assert.deepEqual(lines, [{ kind: 'tool', name: 'StructuredOutput', text: '{"verdict":"decline"}' }]);
});

test('folds_long_output_without_dropping_any', () => {
  const text = Array.from({ length: 10 }, (_, i) => `line ${i + 1}`).join('\n');
  assert.deepEqual(foldOutput(text, 3), { shown: 'line 1\nline 2\nline 3', hidden: 'line 4\nline 5\nline 6\nline 7\nline 8\nline 9\nline 10', hiddenLines: 7 });
  assert.deepEqual(foldOutput('a\nb', 3), { shown: 'a\nb', hidden: '', hiddenLines: 0 });
  assert.deepEqual(foldOutput(text, 0), { shown: '', hidden: text, hiddenLines: 10 });
});

test('tracks the latest main-session input and timestamp, including cached tokens, across chunks', () => {
  const feed = createTerminalFeed();
  const first = line({ type: 'assistant', timestamp: '2026-01-01T12:00:00Z', message: {
    model: 'claude-sonnet-4-6', usage: { input_tokens: 20, cache_creation_input_tokens: 200, cache_read_input_tokens: 3000, output_tokens: 54 },
    content: 'Hello',
  } });
  feed.push(first.slice(0, 35));
  const [row] = feed.push(first.slice(35));
  assert.equal(row.time, Date.parse('2026-01-01T12:00:00Z') / 1000);
  assert.equal(feed.lastActivity, row.time);
  assert.deepEqual(feed.context, { used: 3220, limit: 200000, estimated: true });
  feed.push(line({ type: 'assistant', isSidechain: true, message: { usage: { input_tokens: 7 } } }));
  assert.equal(feed.context.used, 3220);
  feed.push(line({ type: 'assistant', message: { usage: { input_tokens: 101 }, context_window_size: 500000 } }));
  assert.deepEqual(feed.context, { used: 101, limit: 500000, estimated: false });
  feed.push(line({ type: 'system', subtype: 'compact_boundary' }));
  assert.equal(feed.context.used, null);
});

test('reports unknown limits honestly and distinguishes explicit and inferred windows', () => {
  const feed = createTerminalFeed();
  for (const [model, expected] of [['custom', null], ['claude-sonnet-4-6[1m]', 1000000], ['claude-opus-4-7', 1000000], ['claude-sonnet-5', 1000000]]) {
    feed.push(line({ type: 'assistant', message: { model, usage: { input_tokens: 42 } } }));
    assert.equal(feed.context.limit, expected);
  }
  feed.push(line({ type: 'assistant', message: { model: 'claude-sonnet-4-6', usage: { input_tokens: 210000 } } }));
  assert.equal(feed.context.limit, null);
  feed.push(line({ type: 'assistant', message: { model: 'unknown', usage: { input_tokens: -5 } } }));
  assert.equal(feed.context.used, null);
});

test('keeps observed connections and distinct agent calls, including failures and background launches', () => {
  const feed = createTerminalFeed();
  const call = use('a', 'Agent', { description: 'Review changes' });
  feed.push(assistant(call, use('b', 'Task', { subagent_type: 'Explore', run_in_background: true }),
    use('c', 'mcp__docs__search', {}), use('d', 'mcp__docs__fetch', {})));
  feed.push(assistant(call));
  assert.deepEqual([...feed.servers], ['docs']);
  assert.equal(feed.agents.size, 2);
  assert.equal(feed.agents.get('a').name, 'Review changes');
  assert.equal(feed.agents.get('a').state, 'Requested');
  feed.push(results(result('b', 'launched'), result('a', '', true)));
  assert.equal(feed.agents.get('a').state, 'Failed');
  assert.equal(feed.agents.get('b').state, 'Launched');
});
