// The commands to copy: each once in config.json, and safe to paste whatever is put into them.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { loadConfig } from '../server.js';
import { createCommands, shellWord } from '../web/lib/commands.js';

const { commands } = loadConfig();

test('a_value_is_one_word_of_the_command_whatever_is_in_it', () => {
  assert.equal(shellWord('/home/you/.lightkeeper/state/keys/issued/folder.env'), '/home/you/.lightkeeper/state/keys/issued/folder.env');
  assert.equal(shellWord("/my files/it's; rm -rf ~"), "'/my files/it'\\''s; rm -rf ~'");
  assert.deepEqual(['-rf', '=ls', '~/tasks'].map(shellWord), ["'-rf'", "'=ls'", '~/tasks']);
  assert.equal(createCommands({ check: 'lightkeeper check {name}' })('check', { name: '$(x)' }), "lightkeeper check '$(x)'");
});

test('a_command_that_is_not_in_the_config_is_an_error_and_not_an_empty_box', () => {
  assert.throws(() => createCommands(commands)('no-such'), /no command named/);
});

test('every_place_in_the_shipped_commands_is_one_the_pages_fill_in', () => {
  const known = new Set(['name', 'host', 'port', 'file', 'address', 'source', 'repo', 'elsewhere']);
  for (const [name, text] of Object.entries(commands)) for (const [, place] of text.matchAll(/\{([a-z_]+)\}/g)) assert.ok(known.has(place), `${name}: ${place}`);
});

test('a_connector_is_told_the_address_only_when_it_is_not_the_usual_one', () => {
  const at = (elsewhere) => createCommands(commands, { elsewhere })('folder_connector', { file: 'k.env' });
  assert.match(at(''), /^LIGHTKEEPER_KEY_FILE=k\.env python3/m);
  assert.match(at('LIGHTKEEPER_URL=http://127.0.0.1:9000 '), /^LIGHTKEEPER_URL=http:\/\/127\.0\.0\.1:9000 LIGHTKEEPER_KEY_FILE=k\.env python3/m);
});
