import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseTranscript } from '../web/lib/transcript.js';

function lines(...entries) {
  return entries.map((e) => (typeof e === 'string' ? e : JSON.stringify(e))).join('\n');
}

test('a user entry with string content becomes one text block', () => {
  const { turns } = parseTranscript(lines({ type: 'user', message: { role: 'user', content: 'Do the thing' } }));
  assert.deepEqual(turns, [{ role: 'user', blocks: [{ type: 'text', text: 'Do the thing' }] }]);
});

test('assistant text and tool_use blocks are kept in order', () => {
  const { turns } = parseTranscript(lines({
    type: 'assistant',
    message: { content: [
      { type: 'text', text: 'Looking.' },
      { type: 'tool_use', id: 't1', name: 'Read', input: { file_path: 'a.py' } },
    ] },
  }));
  assert.deepEqual(turns, [{ role: 'assistant', blocks: [
    { type: 'text', text: 'Looking.' },
    { type: 'tool_use', name: 'Read', input: { file_path: 'a.py' } },
  ] }]);
});

test('tool_result content is flattened to text whether it is a string or a list of text blocks', () => {
  const { turns } = parseTranscript(lines(
    { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't1', content: 'plain output' }] } },
    { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't2', is_error: true, content: [{ type: 'text', text: 'a' }, { type: 'text', text: 'b' }] }] } },
  ));
  assert.deepEqual(turns, [{ role: 'user', blocks: [
    { type: 'tool_result', content: 'plain output', isError: false },
    { type: 'tool_result', content: 'a\nb', isError: true },
  ] }]);
});

test('thinking blocks are skipped', () => {
  const { turns } = parseTranscript(lines({
    type: 'assistant',
    message: { content: [{ type: 'thinking', thinking: 'secret plan' }, { type: 'text', text: 'Done.' }] },
  }));
  assert.deepEqual(turns, [{ role: 'assistant', blocks: [{ type: 'text', text: 'Done.' }] }]);
});

test('meta and sidechain entries are skipped', () => {
  const { turns } = parseTranscript(lines(
    { type: 'user', isMeta: true, message: { content: 'meta' } },
    { type: 'assistant', isSidechain: true, message: { content: [{ type: 'text', text: 'side' }] } },
    { type: 'assistant', message: { content: [{ type: 'text', text: 'main' }] } },
  ));
  assert.deepEqual(turns, [{ role: 'assistant', blocks: [{ type: 'text', text: 'main' }] }]);
});

test('entries that are not user or assistant are skipped', () => {
  const { turns } = parseTranscript(lines(
    { type: 'summary', summary: 'x' },
    { type: 'system', content: 'y' },
    { type: 'user', message: { content: 'hello' } },
  ));
  assert.equal(turns.length, 1);
});

test('consecutive pieces from the same role merge into one turn', () => {
  const { turns } = parseTranscript(lines(
    { type: 'assistant', message: { content: [{ type: 'text', text: 'one' }] } },
    { type: 'assistant', message: { content: [{ type: 'tool_use', name: 'Bash', input: { command: 'ls' } }] } },
    { type: 'user', message: { content: 'next' } },
    { type: 'assistant', message: { content: [{ type: 'text', text: 'two' }] } },
  ));
  assert.deepEqual(turns.map((t) => [t.role, t.blocks.length]), [['assistant', 2], ['user', 1], ['assistant', 1]]);
});

test('tool results join the agent turn whose calls they answer', () => {
  const { turns } = parseTranscript(lines(
    { type: 'assistant', message: { content: [{ type: 'tool_use', name: 'Bash', input: { command: 'ls' } }] } },
    { type: 'user', message: { content: [{ type: 'tool_result', content: 'a.py' }] } },
    { type: 'assistant', message: { content: [{ type: 'text', text: 'two' }] } },
  ));
  assert.deepEqual(turns.map((t) => [t.role, t.blocks.map((b) => b.type)]), [['assistant', ['tool_use', 'tool_result', 'text']]]);
});

test('a user entry with words of its own stays a user turn even beside a tool result', () => {
  const { turns } = parseTranscript(lines(
    { type: 'assistant', message: { content: [{ type: 'tool_use', name: 'Bash', input: { command: 'ls' } }] } },
    { type: 'user', message: { content: [{ type: 'tool_result', content: 'a.py' }, { type: 'text', text: 'Stop there.' }] } },
  ));
  assert.deepEqual(turns.map((t) => t.role), ['assistant', 'user']);
});

test('an entry left empty after skipping does not split a turn', () => {
  const { turns } = parseTranscript(lines(
    { type: 'assistant', message: { content: [{ type: 'text', text: 'one' }] } },
    { type: 'user', message: { content: [{ type: 'thinking', thinking: 'x' }] } },
    { type: 'assistant', message: { content: [{ type: 'text', text: 'two' }] } },
  ));
  assert.deepEqual(turns.map((t) => [t.role, t.blocks.length]), [['assistant', 2]]);
});

test('blank and unparseable lines are skipped and counted', () => {
  const result = parseTranscript(lines('', 'not json', '{"type":"user","message":{"content":"ok"}}', '[1,2]', '   '));
  assert.equal(result.turns.length, 1);
  assert.equal(result.skippedLines, 2);
});

test('empty text blocks are dropped', () => {
  const { turns } = parseTranscript(lines({ type: 'assistant', message: { content: [{ type: 'text', text: '' }] } }));
  assert.deepEqual(turns, []);
});
