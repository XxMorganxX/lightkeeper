import { test } from 'node:test';
import assert from 'node:assert/strict';
import { visibleText } from '../web/lib/visible_text.js';

test('bidirectional overrides and isolates are shown as visible escapes', () => {
  // U+202E would make "fdp.exe" read as "exe.pdf"; U+2066..2069 isolate and reorder runs.
  assert.equal(visibleText('Release ‮fdp.exe'), 'Release \\u202e' + 'fdp.exe');
  assert.equal(visibleText('a⁦b⁩c'), 'a\\u2066b\\u2069c');
  for (const code of [0x200e, 0x200f, 0x061c, 0x202a, 0x202b, 0x202c, 0x202d, 0x2067, 0x2068]) {
    const out = visibleText(`x${String.fromCharCode(code)}y`);
    assert.equal(out, `x\\u${code.toString(16).padStart(4, '0')}y`, code.toString(16));
  }
});

test('C1 and C0 controls are escaped, but newlines and tabs are kept for multi-line text', () => {
  assert.equal(visibleText('a\u0085b\u009bc'), 'a\\x85b\\x9bc');
  assert.equal(visibleText('a\u0000b\u001bc\u007f'), 'a\\x00b\\x1bc\\x7f');
  assert.equal(visibleText('line one\n\tline two\r\n'), 'line one\n\tline two\r\n');
});

test('ordinary text, including right-to-left letters, is left as it is', () => {
  const text = 'Fix the login bug (acme/web) — שלום مرحبا 🚢';
  assert.equal(visibleText(text), text);
});

test('non-strings become strings; null and undefined become empty', () => {
  assert.equal(visibleText(42), '42');
  assert.equal(visibleText(null), '');
  assert.equal(visibleText(undefined), '');
});
