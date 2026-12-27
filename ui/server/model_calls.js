// Model calls (SPEC, The trace): what triage's classifier and the proposer send to keep each
// call they make. Shared by both; neither owns it.
//
//   createCallRecorder({client, role, checkout}) -> { record(call) }
//   record(call) -> Promise<{ok: true, n} | {ok: false, reason}>, never throws
//
// The service takes the purpose from the key's role, so `role` is the only say a caller has in
// it. `checkout` is the UI checkout's commit, read once when the process starts: that is when its
// code and settings were read.
import { execFileSync } from 'node:child_process';

const COMMIT = /^[0-9a-f]{40}$/;
// Only tracked changes under ui/ count: that is where the prompts, the rubric and these calls live.
const UI_PATHS = ['ui'];

function git(repoRoot, args) {
  return execFileSync('git', ['-C', repoRoot, ...args], {
    encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'], timeout: 10000,
    env: { PATH: process.env.PATH, HOME: process.env.HOME, GIT_TERMINAL_PROMPT: '0', GIT_OPTIONAL_LOCKS: '0' },
  });
}

/** {commit, dirty} of the checkout at `repoRoot`, or both null when it is not one. */
export function checkoutState(repoRoot) {
  try {
    const commit = git(repoRoot, ['rev-parse', '--verify', 'HEAD']).trim();
    if (!COMMIT.test(commit)) return { commit: null, dirty: null };
    let dirty = null;
    try {
      dirty = git(repoRoot, ['status', '--porcelain', '--untracked-files=no', '--', ...UI_PATHS]).trim() !== '';
    } catch { /* the commit is still worth keeping */ }
    return { commit, dirty };
  } catch {
    return { commit: null, dirty: null };
  }
}

export function createCallRecorder({ client, role, checkout }) {
  return {
    async record(call) {
      const body = { ...call, client_commit: checkout.commit, client_dirty: checkout.dirty };
      let result;
      try {
        result = await client.request({ method: 'POST', path: '/v1/model_calls', role, body: JSON.stringify(body) });
      } catch (err) {
        return { ok: false, reason: err.code || err.message || 'service_unreachable' };
      }
      let payload = null;
      try {
        payload = JSON.parse(result.body.toString('utf8'));
      } catch { /* answered below by status */ }
      if (result.status === 201 && payload && payload.call && Number.isInteger(payload.call.n)) return { ok: true, n: payload.call.n };
      const code = payload && payload.error ? payload.error.code : 'no answer';
      return { ok: false, reason: `the service answered ${result.status} (${code})` };
    },
  };
}

/**
 * The result a caller may act on. With no recorder (a preview, a test) it is the call's own.
 * With one, a call whose record did not land gives no answer: nothing acts on a judgment that
 * was not kept. A failed call stays failed, with its own reason.
 */
export async function keepCall(record, call, result) {
  if (!record) return result;
  let kept;
  try {
    kept = await record(call);
  } catch (err) {
    kept = { ok: false, reason: err.message };
  }
  if (!result.ok) return result;
  if (!kept || !kept.ok) return { ok: false, reason: `the call could not be recorded: ${(kept && kept.reason) || 'no answer'}` };
  return { ...result, model_call: kept.n };
}
