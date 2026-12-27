// What triage makes of a classifier's answer.
//
// The model's answer can only be narrowed here, never widened: `run` survives only when the model
// says run, says nothing reaches outside the repo, is sure enough, and sizes the work as one of
// the allowed sizes. The decision key is a hash of everything that could change a decision, so a
// key is judged once and a changed job, rubric, model or mode is judged again.
import crypto from 'node:crypto';
import { workCategory } from '../web/lib/work_category.js';

const DECISIONS = new Set(['run', 'ask']);
const SIZES = new Set(['small', 'medium', 'large']);
const FIELDS = ['decision', 'confidence', 'size', 'outside_effects', 'reason'];
const REASON_MAX = 500;

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

/** A missing or invalid optional display label has no effect on a verdict. */
export function checkVerdict(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const keys = Object.keys(value).filter(key => key !== 'work_category');
  if (keys.length !== FIELDS.length || !FIELDS.every((field) => keys.includes(field))) return null;
  const { decision, confidence, size, outside_effects: outsideEffects, reason } = value;
  if (!DECISIONS.has(decision) || !SIZES.has(size) || typeof outsideEffects !== 'boolean') return null;
  if (typeof confidence !== 'number' || !Number.isFinite(confidence) || confidence < 0 || confidence > 1) return null;
  if (typeof reason !== 'string' || !reason.trim()) return null;
  // One line for the trace (the service refuses line breaks).
  const category = workCategory(value.work_category);
  return { decision, confidence, size, outside_effects: outsideEffects,
    reason: reason.replace(/\s+/g, ' ').trim().slice(0, REASON_MAX),
    ...(category ? { work_category: category } : {}) };
}

/** `{decision: 'run' | 'ask', note}`: the note says why code held back a run, else null. */
export function narrowVerdict(verdict, settings) {
  if (verdict.decision !== 'run') return { decision: 'ask', note: null };
  const messages = settings.messages;
  if (verdict.outside_effects) return { decision: 'ask', note: messages.narrowed_effects };
  if (verdict.confidence < settings.min_confidence) return { decision: 'ask', note: fill(messages.narrowed_confidence, { confidence: verdict.confidence }) };
  if (!settings.run_sizes.includes(verdict.size)) return { decision: 'ask', note: fill(messages.narrowed_size, { size: verdict.size }) };
  return { decision: 'run', note: null };
}

/** The rubric as one text. It does not name the bar the code holds an answer to, so none can aim at it. */
export function rubricText(settings) {
  return settings.system_prompt.join('\n');
}

/** What the classifier is given: the job's repo, title and work order, and nothing else. */
export function classifierInput(job, template) {
  return fill(template, { repo: job.repo, title: job.title, prompt: job.prompt });
}

/** The key of what a check against the code says about an item, beside the item's own. */
export function checkedKey(key, check) {
  return crypto.createHash('sha256').update(`${key}:${check.decision}`).digest('hex');
}

export function decisionKey(job, settings) {
  // Display annotations must not send previously decided work back through triage.
  const schema = structuredClone(settings.verdict_schema);
  delete schema.properties.work_category;
  const judged = {
    job: { repo: job.repo, title: job.title, prompt: job.prompt },
    mode: settings.mode,
    classifier: { kind: settings.classifier.kind, model: settings.classifier.model, effort: settings.classifier.effort },
    rubric: settings.system_prompt,
    schema,
    input: settings.input_template,
    bars: { min_confidence: settings.min_confidence, run_sizes: settings.run_sizes },
  };
  return crypto.createHash('sha256').update(JSON.stringify(judged)).digest('hex');
}
