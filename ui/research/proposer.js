// The proposer: a cheaper model suggests which plannable tasks of a watched repo
// might be researched together. Callers depend on the contract, not on Claude:
//
//   createProposer(settings, context, [{ask}]) -> { model, propose({repo, topic, tasks, prerequisites, evaluated}) }
//   propose(...) -> Promise<{ok: true, candidates: [{tasks, prerequisites, reason}], dropped, cost_usd} | {ok: false, reason}>,
//   never throws. With `context.record` (server/model_calls.js) every model call is kept in the
//   queue service before its answer is used, and the result carries its `model_call`.
//
// The model only suggests. Its answer is held here, in code, to the refs it was given, two or
// more distinct refs (one or more of them a plannable task, the rest the owner's own tasks named as
// prerequisites), the set size cap, the per-pass cap and a single-line clipped reason;
// anything else is dropped. Whether a candidate is researched is decided by the pass (watch.js),
// not by the model.
//
// `settings.model.kind` picks how the model is asked. `claude_cli` runs Claude Code in print mode
// on the owner's subscription with no tools, no setting sources, no MCP servers and no slash
// commands, held to a JSON schema, in an empty folder with the environment it is handed (as the
// triage classifier). `fixture` reads the answer from a file, for end-to-end proofs only.
// Another provider is another entry in KINDS.
import { spawn } from 'node:child_process';
import { exitReason, stderrTail } from '../server/cli_failure.js';
import fs from 'node:fs';
import { expandHome } from '../server/env_file.js';
import { keepCall } from '../server/model_calls.js';

const CONTROL = /[\u0000-\u001f\u007f]/g;

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function oneLine(text) {
  return String(text == null ? '' : text).replace(CONTROL, ' ').replace(/\s+/g, ' ').trim();
}

function clip(text, max, marker) {
  if (text.length <= max) return text;
  const room = Math.max(0, max - marker.length - 1);
  return `${text.slice(0, room)} ${marker}`.slice(0, max);
}

/** The system prompt, with the set sizes and cap filled in. */
export function proposerSystemPrompt(settings) {
  return fill(settings.system_prompt.join('\n'), {
    min: settings.min_set_size, min_plannable: settings.min_plannable, max: settings.max_set_size, cap: settings.max_candidates_per_pass,
  });
}

/**
 * What the model is given: the repo, the watch's topic, the plannable tasks (ref, title, short
 * clipped text, each one JSON line so its words stay inside a string), the owner's own tasks that
 * may be named as prerequisites, in the same shape under their own heading, and the sets
 * already evaluated with how each ended.
 * @param {{repo: string, topic: string, tasks: object[], prerequisites?: object[], evaluated: {tasks: string[], prerequisites?: string[], end: string, reason?: string}[]}} input
 */
export function proposerInput({ repo, topic, tasks, prerequisites = [], evaluated }, settings) {
  const { words } = settings;
  const line = (task) => JSON.stringify({
    ref: task.ref,
    title: clip(oneLine(task.title), settings.task_text_max, words.cut_marker),
    text: clip(oneLine([task.outcome, task.why].filter(Boolean).join(' ')), settings.task_text_max, words.cut_marker),
  });
  const taskLines = tasks.slice(0, settings.max_tasks_in_prompt).map(line);
  const prerequisiteLines = prerequisites.slice(0, settings.max_prerequisites_in_prompt).map(line);
  const evaluatedLines = evaluated.slice(0, settings.max_evaluated_in_prompt).map((set) => {
    const entry = { tasks: set.tasks, ended: words.ends[set.end] || set.end };
    if (set.prerequisites && set.prerequisites.length) entry.prerequisites = set.prerequisites;
    if (set.reason) entry.why = clip(oneLine(set.reason), settings.reason_max, words.cut_marker);
    return JSON.stringify(entry);
  });
  return fill(settings.input_template.join('\n'), {
    repo,
    topic: oneLine(topic) ? clip(oneLine(topic), settings.reason_max, words.cut_marker) : words.no_topic,
    tasks: taskLines.join('\n'),
    prerequisites: prerequisiteLines.length ? prerequisiteLines.join('\n') : words.no_prerequisites,
    evaluated: evaluatedLines.length ? evaluatedLines.join('\n') : words.no_evaluated,
  });
}

/**
 * Holds the model's answer to what it may say. `given` is the refs of the plannable tasks it was
 * shown and `givenPrerequisites` those of the owner's own tasks. A candidate keeps one or
 * more plannable tasks, any prerequisites it names from that second list, and two or more refs
 * in all; anything else is dropped whole, never trimmed into a set the model did not suggest.
 * @returns {{candidates: {tasks: string[], prerequisites: string[], reason: string}[], dropped: number}}
 */
export function checkCandidates(answer, given, settings, givenPrerequisites = []) {
  const allowed = new Set(given);
  const allowedPrerequisites = new Set(givenPrerequisites);
  const list = answer && typeof answer === 'object' && Array.isArray(answer.candidates) ? answer.candidates : [];
  const candidates = [];
  const seen = new Set();
  let dropped = 0;
  for (const entry of list) {
    const named = entry && typeof entry === 'object' && entry.prerequisites !== undefined ? entry.prerequisites : [];
    const ok = entry && typeof entry === 'object' && Array.isArray(entry.tasks) && typeof entry.reason === 'string'
      && entry.tasks.every((ref) => typeof ref === 'string' && allowed.has(ref))
      && Array.isArray(named) && named.every((ref) => typeof ref === 'string' && allowedPrerequisites.has(ref) && !allowed.has(ref));
    const tasks = ok ? [...new Set(entry.tasks)].sort(byRef) : [];
    const prerequisites = ok ? [...new Set(named)].sort(byRef) : [];
    const reason = ok ? clip(oneLine(entry.reason), settings.reason_max, settings.words.cut_marker) : '';
    const key = `${tasks.join(',')}|${prerequisites.join(',')}`;
    const size = tasks.length + prerequisites.length;
    if (!ok || !reason || tasks.length < settings.min_plannable || size < settings.min_set_size || size > settings.max_set_size
      || seen.has(key) || candidates.length >= settings.max_candidates_per_pass) {
      dropped += 1;
      continue;
    }
    seen.add(key);
    candidates.push({ tasks, prerequisites, reason });
  }
  return { candidates, dropped };
}

// ITEM-9 before ITEM-10.
function byRef(a, b) {
  return String(a).localeCompare(String(b), 'en', { numeric: true });
}

function claudeCli(model, { systemPrompt, schema, workDir, env, record }) {
  const args = [
    '-p', '--output-format', 'json',
    '--model', model.model, ...(model.effort ? ['--effort', model.effort] : []),
    '--tools', '', '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
    '--no-session-persistence', '--max-budget-usd', String(model.max_budget_usd),
    '--system-prompt', systemPrompt, '--json-schema', JSON.stringify(schema),
  ];
  const cwd = expandHome(workDir);

  // Runs the CLI once. Resolves the result with what the call left: its output, stderr and exit.
  const runOnce = (text) => new Promise((resolve) => {
    let settled = false;
    let timer = null;
    let exitCode = null;
    let errors = () => '';
    const chunks = [];
    const finish = (result) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve({ result, output: Buffer.concat(chunks).toString('utf8'), stderr: errors() || null, exit_code: exitCode });
    };
    let child;
    try {
      fs.mkdirSync(cwd, { recursive: true, mode: 0o700 });
      child = spawn(model.claude_bin, args, { cwd, env, stdio: ['pipe', 'pipe', 'pipe'] });
    } catch (err) {
      finish({ ok: false, reason: `could not start claude: ${err.code || err.message}` });
      return;
    }
    timer = setTimeout(() => {
      child.kill('SIGKILL');
      finish({ ok: false, reason: `timed out after ${model.timeout_ms} ms` });
    }, model.timeout_ms);
    let size = 0;
    child.stdout.on('data', (chunk) => {
      size += chunk.length;
      if (size > model.max_output_bytes) {
        child.kill('SIGKILL');
        finish({ ok: false, reason: 'answer too large' });
        return;
      }
      chunks.push(chunk);
    });
    errors = stderrTail(child);
    child.on('error', (err) => finish({ ok: false, reason: `could not start claude: ${err.code || err.message}` }));
    child.on('close', (code) => {
      exitCode = code;
      if (code !== 0) return finish({ ok: false, reason: exitReason(code, Buffer.concat(chunks).toString('utf8'), errors()) });
      let answer;
      try {
        answer = JSON.parse(Buffer.concat(chunks).toString('utf8'));
      } catch {
        return finish({ ok: false, reason: 'claude did not answer JSON' });
      }
      if (!answer || answer.is_error !== false) return finish({ ok: false, reason: 'claude reported an error' });
      const cost = typeof answer.total_cost_usd === 'number' && Number.isFinite(answer.total_cost_usd) ? answer.total_cost_usd : null;
      finish({ ok: true, answer: answer.structured_output, cost_usd: cost });
    });
    child.stdin.on('error', () => {});
    child.stdin.end(text);
  });

  return async (text) => {
    const startedAt = Date.now();
    const { result, ...left } = await runOnce(text);
    const call = {
      model: model.model, effort: model.effort || null, system_prompt: systemPrompt, input: text, schema: schema || null,
      ...left, ok: result.ok, reason: result.ok ? null : result.reason, cost_usd: result.ok ? result.cost_usd : null,
      started_at: startedAt / 1000, duration_ms: Date.now() - startedAt,
    };
    return keepCall(record, call, result);
  };
}

// A stand-in model for end-to-end proofs: the answer is read from `model.fixture_file` on each
// ask. Used only when the config names it; the answer is checked like the real model's.
function fixtureFile(model) {
  return async () => {
    try {
      return { ok: true, answer: JSON.parse(fs.readFileSync(expandHome(model.fixture_file), 'utf8')), cost_usd: null };
    } catch (err) {
      return { ok: false, reason: `could not read the fixture answer: ${err.code || err.message}` };
    }
  };
}

const KINDS = { claude_cli: claudeCli, fixture: fixtureFile };

/** The way a model is asked, by `model.kind`. Shared with the group reviewer. */
export function createAsk(model, context) {
  const make = KINDS[model.kind];
  if (!make) throw new Error(`unknown proposer kind: ${model.kind}`);
  return make(model, context);
}

/**
 * @param {object} settings research/config.json `proposer`.
 * @param {{workDir?: string, env?: object}} context Where and with what environment the CLI runs.
 * @param {{ask?: (text: string) => Promise<{ok: true, answer: any, cost_usd: number|null} | {ok: false, reason: string}>}} [override]
 *   A stand-in for the model, for tests.
 */
export function createProposer(settings, context, { ask } = {}) {
  let askModel = ask;
  if (!askModel) {
    const make = KINDS[settings.model.kind];
    if (!make) throw new Error(`unknown proposer kind: ${settings.model.kind}`);
    askModel = make(settings.model, {
      systemPrompt: proposerSystemPrompt(settings),
      schema: settings.answer_schema,
      workDir: context.workDir,
      env: context.env || {},
      // With a recorder, every call is kept before its answer is used.
      record: context.record,
    });
  }
  return {
    model: settings.model.model,
    async propose({ repo, topic, tasks, prerequisites = [], evaluated }) {
      const shown = tasks.slice(0, settings.max_tasks_in_prompt);
      const shownPrerequisites = prerequisites.slice(0, settings.max_prerequisites_in_prompt);
      let result;
      try {
        result = await askModel(proposerInput({ repo, topic, tasks: shown, prerequisites: shownPrerequisites, evaluated }, settings));
      } catch (err) {
        return { ok: false, reason: err.message };
      }
      if (!result || !result.ok) return { ok: false, reason: (result && result.reason) || 'no answer' };
      const { candidates, dropped } = checkCandidates(result.answer, shown.map((task) => task.ref), settings, shownPrerequisites.map((task) => task.ref));
      const kept = { ok: true, candidates, dropped, cost_usd: result.cost_usd == null ? null : result.cost_usd };
      return result.model_call === undefined ? kept : { ...kept, model_call: result.model_call };
    },
  };
}
