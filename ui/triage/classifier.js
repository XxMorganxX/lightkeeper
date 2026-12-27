// The classifier behind triage. Callers depend on the contract, not on Claude:
//
//   createClassifier(settings, context) -> { model, classify(text) }
//   classify(text) -> Promise<{ok: true, verdict, cost_usd[, model_call]} | {ok: false, reason}>, never throws
//
// With `context.record` (server/model_calls.js), every call is kept in the queue service before
// its verdict is given, and a verdict whose record did not land is a failed call.
//
// `settings.kind` picks the implementation. A Messages API client or a trained model is another
// entry in KINDS and a config change, nothing else.
//
// `claude_cli` runs Claude Code in print mode with no tools, no setting sources, no MCP servers
// and no slash commands, so it can only answer. Its answer is held to a JSON schema. It runs in
// an empty folder with the environment it is handed, and its stdout is capped.
import { spawn } from 'node:child_process';
import { exitReason, stderrTail } from '../server/cli_failure.js';
import fs from 'node:fs';
import { checkVerdict } from './verdict.js';
import { expandHome } from '../server/env_file.js';
import { keepCall } from '../server/model_calls.js';

function claudeCli(settings, { systemPrompt, schema, workDir, env, record }) {
  const args = [
    '-p', '--output-format', 'json',
    '--model', settings.model, '--effort', settings.effort,
    '--tools', '', '--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
    '--no-session-persistence', '--max-budget-usd', String(settings.max_budget_usd),
    '--system-prompt', systemPrompt, '--json-schema', JSON.stringify(schema),
  ];
  const cwd = expandHome(workDir);

  // Runs the CLI once. Resolves the result with what the call left: its output, stderr and exit.
  function runOnce(text) {
    return new Promise((resolve) => {
      let settled = false;
      let exitCode = null;
      let errors = () => '';
      const finish = (result) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve({ result, output: Buffer.concat(chunks).toString('utf8'), stderr: errors() || null, exit_code: exitCode });
      };
      const chunks = [];
      let child;
      try {
        fs.mkdirSync(cwd, { recursive: true, mode: 0o700 });
        child = spawn(settings.claude_bin, args, { cwd, env, stdio: ['pipe', 'pipe', 'pipe'] });
      } catch (err) {
        resolve({ result: { ok: false, reason: `could not start claude: ${err.code || err.message}` }, output: '', stderr: null, exit_code: null });
        return;
      }
      const timer = setTimeout(() => {
        child.kill('SIGKILL');
        finish({ ok: false, reason: `timed out after ${settings.timeout_ms} ms` });
      }, settings.timeout_ms);
      let size = 0;
      child.stdout.on('data', (chunk) => {
        size += chunk.length;
        if (size > settings.max_output_bytes) {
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
        finish(readAnswer(Buffer.concat(chunks).toString('utf8')));
      });
      child.stdin.on('error', () => {});
      child.stdin.end(text);
    });
  }

  async function run(text) {
    const startedAt = Date.now();
    const { result, ...left } = await runOnce(text);
    const call = {
      model: settings.model, effort: settings.effort || null, system_prompt: systemPrompt, input: text, schema: schema || null,
      ...left, ok: result.ok, reason: result.ok ? null : result.reason, cost_usd: result.ok ? result.cost_usd : null,
      started_at: startedAt / 1000, duration_ms: Date.now() - startedAt,
    };
    return keepCall(record, call, result);
  }

  return { model: settings.model, classify: run };
}

function readAnswer(stdout) {
  let answer;
  try {
    answer = JSON.parse(stdout);
  } catch {
    return { ok: false, reason: 'claude did not answer JSON' };
  }
  if (!answer || answer.is_error !== false) return { ok: false, reason: 'claude reported an error' };
  const verdict = checkVerdict(answer.structured_output);
  if (!verdict) return { ok: false, reason: 'claude answered outside the schema' };
  const cost = typeof answer.total_cost_usd === 'number' && Number.isFinite(answer.total_cost_usd) ? answer.total_cost_usd : null;
  return { ok: true, verdict, cost_usd: cost };
}

const KINDS = { claude_cli: claudeCli };

export function createClassifier(settings, context) {
  const make = KINDS[settings.kind];
  if (!make) throw new Error(`unknown classifier kind: ${settings.kind}`);
  return make(settings, context);
}
