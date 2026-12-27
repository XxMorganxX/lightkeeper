// The page's calls stand in one file for each part (web/lib/calls/); together they are one list.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

test('no_two_parts_name_a_call_alike', async () => {
  const folder = new URL('../web/lib/calls/', import.meta.url);
  const { api } = await import('../web/lib/api.js');
  const names = [];
  for (const file of fs.readdirSync(folder)) names.push(...Object.keys((await import(new URL(file, folder))).default));
  assert.equal(new Set(names).size, names.length);
  assert.deepEqual(Object.keys(api).sort(), names.sort());
});
