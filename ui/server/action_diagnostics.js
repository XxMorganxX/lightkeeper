// Why a press failed, in plain words (SPEC, The page). Off unless the setting diagnostics.explain_failures is
// on. It only reads: a failed press earns a short-lived ticket, which the page redeems once, and the page can
// put neither a prompt nor a fact before the model. Each call is written down before it is spent.
import fs from 'node:fs/promises';
import path from 'node:path';
import { randomSecret } from './session_cookie.js';
import { expandHome } from './env_file.js';
import { JOB_ID_PATTERN } from './route_allowlist.js';
import { structuredAnswer } from './structured_answer.js';

const schema = {
  type: 'object', additionalProperties: false, required: ['explanation', 'next'],
  properties: { explanation: { type: 'string', minLength: 1, maxLength: 200 },
    next: { type: 'string' } },
};
const serviceErrors = new Set([
  'wrong_state', 'invalid_field', 'missing_field', 'preflight_held', 'stale_preflight', 'merge_failed', 'merge_not_checked',
  'being_fixed', 'review_required', 'review_blocked', 'stale_head_sha', 'stale_review_packet', 'stale_run', 'task_changed',
  'task_already_sent', 'task_held', 'forbidden', 'job_not_found', 'merge_in_progress', 'server_busy',
]);
const states = new Set(['held', 'queued', 'claimed', 'running', 'failed', 'cancelled', 'in_review', 'reported',
  'planned', 'changes_requested', 'merged', 'merging', 'rejected', 'partial', 'parked', 'disposition_pending']);

// Only words that are fixed in the routes are told: never an id, a task's ref or a source's name.
const VERBS = new Set(['actions', 'disposition', 'closure_intents', 'release', 'accept', 'withdraw', 'merge', 'send_back',
  'reject', 'requeue', 'cancel', 'approve', 'decline', 'finish', 'close_done', 'approve_plan', 'fixes', 'pause',
  'resume', 'remove', 'run', 'dismiss', 'update', 'change', 'folder', 'settings', 'mode', 'jobs']);

function actionFor(pathname) {
  const parts = pathname.split('/').slice(1);
  const verb = VERBS.has(parts.at(-1)) ? parts.at(-1).replaceAll('_', ' ') : '';
  if (parts[0] === 'research') return 'start research';
  if (parts[2] === 'jobs') return parts.length === 3 ? 'add job' : `job ${verb}`.trim();
  if (parts[2] === 'sources' && parts.includes('tasks')) return `task ${verb}`.trim();
  return verb || 'press';
}

function fallback({ action, error, status }) {
  if (error === 'merge_failed') return 'pull_request';
  if (error.startsWith('token_') || error.includes('_key') || status === 403) return 'access';
  if (error.startsWith('service_')) return 'connection';
  if (action.endsWith('approve plan')) return 'plan';
  if (action.startsWith('task ')) return 'source';
  if (status === 400 || status === 413) return 'inputs';
  return 'status';
}

function valid(result, nextSteps) {
  return Boolean(result && Object.keys(result).length === 2 && typeof result.next === 'string'
    && Object.hasOwn(nextSteps, result.next) && typeof result.explanation === 'string'
    && result.explanation.trim() && result.explanation.length <= 200
    && !/[<>`\p{Cc}\p{Cf}]|:\/\/|lk_[0-9a-f]/u.test(result.explanation));
}

export function createActionDiagnostics({ config, client, generate, now = Date.now }) {
  const settings = config.action_diagnostics;
  const nextSteps = settings.next_steps;
  const answered = { ...schema, properties: { ...schema.properties, next: { type: 'string', enum: Object.keys(nextSteps) } } };
  const file = expandHome(settings.trace_file);
  const abort = new AbortController();
  const watching = new WeakMap();
  const tickets = new Map();
  const cache = new Map();
  const calls = [];
  let active = 0;
  const run = generate || ((prompt, signal) => structuredAnswer(prompt, signal, settings, answered, { expected: 'a diagnosis', folder: 'lightkeeper-answer-' }));

  async function trace(entry) {
    await fs.mkdir(path.dirname(file), { recursive: true, mode: 0o700 });
    await fs.appendFile(file, JSON.stringify({ ts: now(), ...entry }) + '\n', { mode: 0o600 });
  }

  async function ask(input) {
    const id = randomSecret().slice(0, 16);
    try {
      // Do not spend a model call without a trace. Raw command errors may contain private data.
      await trace({ id, model: settings.model, prompt: settings.system_prompt, input, phase: 'started' });
      const result = await run(JSON.stringify(input), abort.signal);
      if (!valid(result, nextSteps)) throw new Error('Invalid diagnosis');
      await trace({ id, phase: 'answered', result });
      return result;
    } catch {
      await trace({ id, phase: 'unavailable' }).catch(() => {});
      return null;
    } finally {
      active--;
    }
  }

  async function diagnose({ jobId, facts }) {
    // Fresh evidence from one fixed read. No messages, paths, IDs, credentials, titles, task
    // content or service-provided strings outside the status vocabulary reach the agent.
    try {
      const { status, payload } = await client.requestJson({ role: 'approver',
        path: jobId ? '/v1/jobs/' + jobId : '/v1/whoami' });
      facts.queue = status === 200 ? 'available' : 'read refused';
      if (status === 200 && jobId && payload?.job?.id === jobId && states.has(payload.job.status)) {
        facts.job = payload.job.status;
        facts.preflight_hold = Boolean(payload.job.preflight?.held);
        facts.fix_underway = Boolean(payload.job.fix_job);
      }
    } catch { facts.queue = 'unavailable'; }

    const key = JSON.stringify(facts);
    const time = now();
    for (const [k, item] of cache) if (item.until <= time) cache.delete(k);
    while (calls.length && calls[0] <= time - 3600000) calls.shift();
    // A failing batch should neither block the page nor spawn a process per item.
    if (!cache.has(key) && active < 2 && calls.length < 12 && !abort.signal.aborted) {
      calls.push(time);
      active++;
      cache.set(key, { until: time + 120000, answer: ask(facts) });
    }
    const result = await cache.get(key)?.answer;
    return { action: facts.action, explanation: result?.explanation || null,
      next: nextSteps[result?.next || fallback(facts)] };
  }

  return {
    // Call only after session, origin and route checks.
    watch(req, res, url) {
      if (req.method !== 'POST') return;
      const jobId = url.pathname.split('/').find(part => JOB_ID_PATTERN.test(part));
      watching.set(res, { action: actionFor(url.pathname), jobId });
    },
    offer(res, status, payload) {
      if (!watching.has(res)) return;
      const { action, jobId } = watching.get(res);
      let error;
      if (status >= 400) {
        const code = payload?.error?.code;
        error = typeof code === 'string' && (serviceErrors.has(code) || Object.hasOwn(config.messages, code))
          ? code : 'unknown';
      } else if (payload?.closed === false) error = 'close_unconfirmed';
      else if (payload?.released === false && !payload.job?.preflight?.held) error = 'release_unconfirmed';
      else if (payload?.recorded === false) error = 'approval_record_unconfirmed';
      else if (payload?.left_out?.length) error = 'fix_not_started_for_all';
      else return;
      const ticket = randomSecret();
      if (tickets.size >= 64) tickets.delete(tickets.keys().next().value);
      const added = payload?.job?.id;
      tickets.set(ticket, { until: now() + 60000, jobId: jobId || (typeof added === 'string' && JOB_ID_PATTERN.test(added) ? added : null),
        facts: { action, status, error } });
      res.setHeader('x-lightkeeper-diagnostic', ticket);
    },
    async consume(ticket) {
      const pending = tickets.get(ticket);
      tickets.delete(ticket);
      if (!pending || pending.until <= now()) return null;
      return diagnose(pending);
    },
    stop() { abort.abort(); tickets.clear(); cache.clear(); },
  };
}
