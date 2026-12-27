import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createLineRedactor } from '../server/line_redactor.js';

const KEY = 'lk_' + 'a1'.repeat(32);

function run(chunks) {
  const redactor = createLineRedactor((text) => text.split(KEY).join('[redacted]'));
  const out = [];
  redactor.on('data', (c) => out.push(c.toString('utf8')));
  return new Promise((resolve) => {
    redactor.on('end', () => resolve(out));
    for (const c of chunks) redactor.write(Buffer.from(c, 'utf8'));
    redactor.end();
  });
}

test('a key inside a line is redacted', async () => {
  const out = await run([`id: 1\ndata: {"summary":"${KEY}"}\n\n`]);
  assert.equal(out.join(''), 'id: 1\ndata: {"summary":"[redacted]"}\n\n');
});

test('a key split across two chunks is still redacted', async () => {
  const half = KEY.length / 2;
  const out = await run([`data: ${KEY.slice(0, half)}`, `${KEY.slice(half)}\n\n`]);
  assert.equal(out.join('').includes(KEY), false);
  assert.equal(out.join(''), 'data: [redacted]\n\n');
});

test('complete lines are passed on at once, not held back', async () => {
  const redactor = createLineRedactor((text) => text);
  const first = new Promise((resolve) => redactor.once('data', (c) => resolve(c.toString('utf8'))));
  redactor.write('id: 1\ndata: {}\n\npartial');
  assert.equal(await first, 'id: 1\ndata: {}\n\n');
  redactor.destroy();
});

test('a character split across chunks is not mangled', async () => {
  const bytes = Buffer.from('data: é\n\n', 'utf8');
  const redactor = createLineRedactor((text) => text);
  const out = [];
  redactor.on('data', (c) => out.push(c));
  const done = new Promise((resolve) => redactor.on('end', resolve));
  redactor.write(bytes.subarray(0, 7));
  redactor.write(bytes.subarray(7));
  redactor.end();
  await done;
  assert.equal(Buffer.concat(out).toString('utf8'), 'data: é\n\n');
});
