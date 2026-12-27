// The classifier adapter (SPEC, Triage): `claude -p` with no tools, no settings, no MCP and
// a schema for its answer, given the item on stdin in an empty folder with a short environment.
// A fake `claude` stands in, so these tests spend nothing.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createClassifier } from '../triage/classifier.js';

const FAKE = fileURLToPath(new URL('./fixtures/fake_claude.js', import.meta.url));
const settings = JSON.parse(fs.readFileSync(new URL('../triage/config.json', import.meta.url), 'utf8'));

let dir;
let record;

function classifier(mode, overrides = {}) {
  return createClassifier({ ...settings.classifier, claude_bin: FAKE, ...overrides }, {
    systemPrompt: settings.system_prompt.join('\n'),
    schema: settings.verdict_schema,
    workDir: path.join(dir, 'work'),
    env: { PATH: process.env.PATH, HOME: dir, FAKE_CLAUDE_RECORD: record, FAKE_CLAUDE_MODE: mode },
  });
}

beforeEach(() => {
  dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-triage-'));
  record = path.join(dir, 'record.json');
});

test('answers_the_verdict_and_its_cost', async () => {
  const result = await classifier('ok').classify('Repository: acme/admin');
  assert.deepEqual(result, { ok: true, verdict: { decision: 'run', confidence: 0.9, size: 'small', outside_effects: false, reason: 'A clear small fix.' }, cost_usd: 0.011 });
});

test('runs_claude_with_no_tools_no_settings_no_mcp_and_the_schema', async () => {
  await classifier('ok').classify('Repository: acme/admin');
  const seen = JSON.parse(fs.readFileSync(record, 'utf8'));
  const after = (flag) => seen.argv[seen.argv.indexOf(flag) + 1];
  assert.ok(seen.argv.includes('-p'));
  assert.equal(after('--tools'), '');
  assert.equal(after('--setting-sources'), '');
  for (const flag of ['--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence']) assert.ok(seen.argv.includes(flag), flag);
  assert.equal(after('--output-format'), 'json');
  assert.equal(after('--model'), settings.classifier.model);
  assert.equal(after('--effort'), settings.classifier.effort);
  assert.equal(after('--max-budget-usd'), String(settings.classifier.max_budget_usd));
  assert.deepEqual(JSON.parse(after('--json-schema')), settings.verdict_schema);
  assert.equal(after('--system-prompt'), settings.system_prompt.join('\n'));
  assert.equal(seen.stdin, 'Repository: acme/admin');
  assert.equal(fs.realpathSync(seen.cwd), fs.realpathSync(path.join(dir, 'work')));
});

test('gives_claude_only_the_environment_it_was_handed', async () => {
  process.env.LIGHTKEEPER_KEY_SHOULD_NOT_LEAK = 'x';
  try {
    await classifier('ok').classify('item');
  } finally {
    delete process.env.LIGHTKEEPER_KEY_SHOULD_NOT_LEAK;
  }
  const seen = JSON.parse(fs.readFileSync(record, 'utf8'));
  assert.ok(!seen.env.includes('LIGHTKEEPER_KEY_SHOULD_NOT_LEAK'));
});

test('fails_without_throwing_when_claude_exits_errs_or_answers_badly', async () => {
  for (const mode of ['exit', 'garbage', 'error', 'bad_verdict']) {
    const result = await classifier(mode).classify('item');
    assert.equal(result.ok, false, mode);
    assert.equal(typeof result.reason, 'string', mode);
  }
});

test('fails_when_claude_takes_too_long', async () => {
  const result = await classifier('hang', { timeout_ms: 300 }).classify('item');
  assert.deepEqual(result, { ok: false, reason: 'timed out after 300 ms' });
});

test('fails_when_claude_cannot_be_started', async () => {
  const result = await classifier('ok', { claude_bin: path.join(dir, 'no-such-claude') }).classify('item');
  assert.equal(result.ok, false);
});

test('refuses_an_unknown_kind', () => {
  assert.throws(() => classifier('ok', { kind: 'magic' }), /unknown classifier kind/);
});
