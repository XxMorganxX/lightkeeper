// What triage makes of a classifier's answer: code may only narrow it, and a
// decision is keyed by everything that could change it.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { checkVerdict, narrowVerdict, decisionKey, classifierInput, rubricText } from '../triage/verdict.js';

const settings = { ...JSON.parse(fs.readFileSync(new URL('../triage/config.json', import.meta.url), 'utf8')), mode: 'shadow' };
const job = { repo: 'acme/admin', title: 'Fix the typo', prompt: '# Fix the typo\n\n## Outcome\nIt is spelt right.' };
const runVerdict = { decision: 'run', confidence: 0.9, size: 'small', outside_effects: false, reason: 'A clear small fix.' };

test('the_rubric_asks_for_the_doubt_and_never_names_the_bar_the_code_applies', () => {
  const rubric = rubricText(settings);
  assert.match(rubric, /If you answer ask, or run with any doubt, name the specific doubt/);
  assert.equal(rubric.includes(String(settings.min_confidence)), false);
});

test('accepts_a_well_formed_verdict', () => {
  assert.deepEqual(checkVerdict(runVerdict), runVerdict);
});

test('refuses_a_verdict_with_a_missing_wrong_or_extra_field', () => {
  const bad = [
    null, 'run', { ...runVerdict, decision: 'merge' }, { ...runVerdict, confidence: 2 },
    { ...runVerdict, confidence: '0.9' }, { ...runVerdict, size: 'huge' }, { ...runVerdict, outside_effects: 'no' },
    { ...runVerdict, reason: '' }, { ...runVerdict, extra: 1 },
    Object.fromEntries(Object.entries(runVerdict).filter(([k]) => k !== 'size')),
  ];
  for (const value of bad) assert.equal(checkVerdict(value), null, JSON.stringify(value));
});

test('a_run_that_passes_every_bar_stays_run', () => {
  assert.deepEqual(narrowVerdict(runVerdict, settings), { decision: 'run', note: null });
});

test('ask_stays_ask', () => {
  assert.equal(narrowVerdict({ ...runVerdict, decision: 'ask' }, settings).decision, 'ask');
});

test('code_narrows_run_to_ask_on_outside_effects_low_confidence_or_size', () => {
  const cases = [
    [{ outside_effects: true }, /outside the repo/],
    [{ confidence: 0.79 }, /0\.79 sure/],
    [{ size: 'large' }, /sized it large/],
  ];
  for (const [change, note] of cases) {
    const narrowed = narrowVerdict({ ...runVerdict, ...change }, settings);
    assert.equal(narrowed.decision, 'ask', JSON.stringify(change));
    assert.match(narrowed.note, note);
  }
});

test('the_input_frames_the_work_order_as_data', () => {
  const text = classifierInput(job, settings.input_template);
  assert.match(text, /^Repository: acme\/admin\nTitle: Fix the typo\n/);
  assert.match(text, /<work_order>\n# Fix the typo[\s\S]*<\/work_order>$/);
});

test('the_key_is_stable_and_changes_with_the_job_the_rubric_the_model_or_the_mode', () => {
  const key = decisionKey(job, settings);
  assert.match(key, /^[0-9a-f]{64}$/);
  assert.equal(decisionKey({ ...job }, settings), key);
  const changed = [
    decisionKey({ ...job, prompt: job.prompt + '!' }, settings),
    decisionKey({ ...job, repo: 'acme/other' }, settings),
    decisionKey(job, { ...settings, system_prompt: [...settings.system_prompt, 'More.'] }),
    decisionKey(job, { ...settings, classifier: { ...settings.classifier, model: 'sonnet' } }),
    decisionKey(job, { ...settings, mode: 'act' }),
  ];
  for (const other of changed) assert.notEqual(other, key);
});

test('fields_the_key_ignores_do_not_change_it', () => {
  // Where a job came from and its id are not part of what is judged.
  assert.equal(decisionKey({ ...job, id: 'jb_000000000001', task_ref: 'task-tracker:ITEM-1', source: 'cli-sender' }, settings), decisionKey(job, settings));
});

test('a category is optional display metadata and leaves the prior decision key intact', () => {
  const prior = structuredClone(settings);
  assert.equal(prior.verdict_schema.properties.work_category.type, 'string');
  delete prior.verdict_schema.properties.work_category;
  assert.equal(decisionKey(job, settings), decisionKey(job, prior));
  assert.deepEqual(checkVerdict({ ...runVerdict, work_category: 'Data analysis' }), { ...runVerdict, work_category: 'Data analysis' });
  assert.deepEqual(checkVerdict({ ...runVerdict, work_category: 'Coding / project' }), runVerdict);
});
