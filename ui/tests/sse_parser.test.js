import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createSseParser } from '../server/sse_parser.js';

function collect() {
  const messages = [];
  const parser = createSseParser((m) => messages.push(m));
  return { messages, parser };
}

test('a message with id and data is delivered once its blank line arrives', () => {
  const { messages, parser } = collect();
  parser.push('id: 3\ndata: {"seq":3}\n');
  assert.equal(messages.length, 0);
  parser.push('\n');
  assert.deepEqual(messages, [{ id: '3', data: '{"seq":3}' }]);
});

test('messages split across chunks are reassembled', () => {
  const { messages, parser } = collect();
  parser.push('id: 1\nda');
  parser.push('ta: {"a":');
  parser.push('1}\n\nid: 2\ndata: x\n\n');
  assert.deepEqual(messages, [{ id: '1', data: '{"a":1}' }, { id: '2', data: 'x' }]);
});

test('comment lines are ignored', () => {
  const { messages, parser } = collect();
  parser.push(': keepalive\n\n');
  assert.deepEqual(messages, []);
});

test('multiple data lines join with a newline and CRLF endings work', () => {
  const { messages, parser } = collect();
  parser.push('data: a\r\ndata: b\r\n\r\n');
  assert.deepEqual(messages, [{ id: null, data: 'a\nb' }]);
});
