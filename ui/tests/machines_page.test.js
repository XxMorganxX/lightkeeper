// The Machines page: why no agent runs, what code was found, and commands instead of presses.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { loadConfig } from '../server.js';
import { createCommands } from '../web/lib/commands.js';

const { addMachineDialog, machineCards, machinesWords } = await import('../web/lib/machines_page.js');
const command = createCommands(loadConfig().commands);
const here = { machine: 'desk', joined: null };
const now = Date.now() / 1000;
const worker = (machine, fields) => ({ machine, last_seen: now, online: true, state: 'ready', reason: null, has_room: true, waiting_for: null, sessions_at_once: 2, repos: ['octo/demo'], about: null, about_at: null, ...fields });
const cards = (workers, at = here) => machineCards(workers, [], true, { here: at, command }).map((card) => card.textContent);

test('one_machine_reads_as_enough', () => {
  assert.match(machinesWords([worker('desk')]), /One is enough/);
  const [card] = cards([worker('desk')]);
  assert.match(card, /This machineHost/);
  assert.match(card, /Repositories \(1\)octo\/demo/);
});

test('a_blocked_machine_says_why_first_and_how_to_test_again', () => {
  const blocked = { state: 'blocked', reason: 'bubblewrap (bwrap) is not installed.' };
  const [mine, other] = cards([worker('buildbox', blocked), worker('desk', blocked)]);
  assert.match(mine, /^desk.*No agent may run here yetbubblewrap \(bwrap\) is not installed\..*lightkeeper check\nlightkeeper check --isolation/s);
  assert.match(other, /on the host.*lightkeeper check buildbox/s);
});

test('a_machine_without_room_or_answer_says_so', () => {
  assert.match(cards([worker('desk', { has_room: false, waiting_for: '8% of memory is free' })])[0], /takes nothing new now8% of memory is free/);
  assert.match(cards([worker('desk', { online: false })])[0], /does not answer.*lightkeeper status/);
  assert.match(cards([worker('buildbox', { online: false })])[0], /goes on by itself/);
});

test('without_code_it_says_how_to_name_the_folder', () => {
  assert.match(cards([worker('desk', { repos: [] })])[0], /No repositories yet.*lightkeeper init ~\/code/s);
  assert.doesNotMatch(cards([worker('buildbox', { repos: [] })])[0], /lightkeeper init/);
});

test('each_repository_says_where_it_is_and_what_stands_in_the_way', () => {
  const [card] = cards([worker('desk', { repos: ['octo/demo', 'local.desk/scratch'], about: { repo_facts: [
    { repo: 'octo/demo', path: '~/code/demo', ways: ['branch', 'pull_request'], problem: null }, { repo: 'local.desk/scratch', path: '~/code/scratch', ways: ['branch'], problem: null },
    { repo: 'octo/big', path: '~/code/big', ways: [], problem: 'It is a shallow clone.' }] } })]);
  assert.match(card, /Repositories \(3\)/);
  assert.match(card, /scratchBranches only~\/code\/scratch/);
  assert.match(card, /octo\/big~\/code\/bigIt is a shallow clone\./);
  assert.match(card, /octo\/demo~\/code\/demo/);
});

test('a_joined_machine_is_not_called_the_host_and_adding_one_names_the_host', () => {
  const joined = { machine: 'couch', joined: 'desk' };
  assert.doesNotMatch(cards([worker('couch')], joined)[0], /Host/);
  const words = addMachineDialog({ here: joined, command, machines: ['couch', 'desk'] }).textContent;
  assert.match(words, /lightkeeper join desk --dir ~\/code/);
  assert.match(words, /lightkeeper machine add buildbox --ssh buildbox/);
  assert.match(words, /lightkeeper machine remove couch/);
  assert.doesNotMatch(words, /machine remove desk/);
});
