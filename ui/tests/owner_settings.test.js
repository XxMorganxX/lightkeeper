// Your settings reach the page and both passes, and every file they write is in Lightkeeper's own folder.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';

import { findHome } from '../../lightkeeper/common/home.js';
import { readConfigs } from '../server/owner_settings.js';
import { withPlaces } from '../server/places.js';
import { rubricText } from '../triage/verdict.js';

const shipped = (file) => JSON.parse(fs.readFileSync(new URL(`../${file}`, import.meta.url), 'utf8'));

/** The environment of a home folder of its own, with these settings. */
function home(t, settings, name = null) {
  const root = fs.mkdtempSync('/tmp/lkw.');
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  if (settings) {
    fs.mkdirSync(path.join(root, 'settings'), { recursive: true });
    fs.writeFileSync(path.join(root, 'settings/settings.json'), JSON.stringify(settings));
  }
  if (name) {
    fs.mkdirSync(path.join(root, 'state'));
    fs.writeFileSync(path.join(root, 'state/identity.json'), JSON.stringify({ name, role: 'host' }));
  }
  return { LIGHTKEEPER_HOME: root };
}

test('without a settings folder every config is the shipped one', (t) => {
  assert.deepEqual(readConfigs(home(t, null)),
    { ui: shipped('config.json'), triage: shipped('triage/config.json'), research: shipped('research/config.json') });
});

test('each setting reaches the program that goes by it', (t) => {
  const configs = readConfigs(home(t, {
    page: { port: 8751 }, models: { triage: 'sonnet', proposer: 'opus', plan_page: 'haiku' },
    triage: { min_confidence: 0.95, sizes: ['small'], rules: ['Ask when it sends a message.'] },
    scouts: { presets: [{ name: 'Docs keeper', request: 'Which docs are stale?', system_prompt: 'You look.' }] },
  }));
  assert.equal(configs.ui.ui_port, 8751);
  assert.equal(configs.ui.page.scout_presets.at(-1).name, 'Docs keeper');
  assert.equal(configs.triage.classifier.model, 'sonnet');
  assert.deepEqual([configs.triage.min_confidence, configs.triage.run_sizes], [0.95, ['small']]);
  assert.equal(configs.research.proposer.model.model, 'opus');
  assert.equal(configs.research.visual_reports.model, 'haiku');
  const rubric = rubricText(configs.triage);
  assert.match(rubric, /The owner's own rules/);
  assert.match(rubric, /Ask when it sends a message\./);
  // The bar is held by code (above) and never told to the model, so that no answer aims at it.
  assert.doesNotMatch(rubric, /0\.95/);
});

test('claude is where this machine\'s settings say, and another machine\'s say nothing here', (t) => {
  const machines = { desk: { programs: { claude: '/opt/tools/claude' } }, buildbox: { programs: { claude: '/srv/claude' } } };
  const { triage, research } = readConfigs(home(t, { machines }, 'desk'));
  assert.deepEqual([triage.classifier.claude_bin, research.proposer.model.claude_bin, research.visual_reports.claude_bin, research.learning_groups.model.claude_bin],
    Array(4).fill('/opt/tools/claude'));
  assert.equal(readConfigs(home(t, { machines }, 'other')).triage.classifier.claude_bin, 'claude');
  assert.equal(readConfigs(home(t, { machines })).triage.classifier.claude_bin, 'claude');
});

test('a mistake is refused with every reason', (t) => {
  assert.throws(() => readConfigs(home(t, { models: { triag: 'x' }, triage: { mode: 'act' } })),
    (error) => error.problems.length === 2 && /models\.triage\?/.test(error.message));
});

test('every file the page writes is in the folder of this installation', (t) => {
  const environment = home(t, null);
  const places = findHome(environment);
  const config = withPlaces(shipped('config.json'), places);
  for (const name of ['refusal_log_file', 'issued_keys', 'visual_reports_folder', 'approver_key_file', 'sender_key_file']) {
    assert.ok(config[name].startsWith(`${places.root}/state/`), name);
  }
});

test('no shipped file of the page names a folder of the person who runs it', () => {
  const found = [];
  const look = (folder) => {
    for (const entry of fs.readdirSync(folder, { withFileTypes: true })) {
      const file = path.join(folder, entry.name);
      if (entry.isDirectory()) {
        if (!['node_modules', 'dist', 'tests', 'design'].includes(entry.name)) look(file);
      } else if (/\.(js|cjs|json)$/.test(entry.name) && /['"`/]\.lightkeeper\//.test(fs.readFileSync(file, 'utf8'))) found.push(file);
    }
  };
  look(new URL('..', import.meta.url).pathname);
  assert.deepEqual(found, []);
});
