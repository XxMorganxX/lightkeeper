// Calls to the UI server's /api forwarder. The page holds no API key: the server adds it.
// Every failure becomes an ApiError whose `plain` text can be shown to the user as is.
import { fill } from './format.js';

let pageMessages = {};
// The UI server needs this launch's session key on every /api call, not only the cookie
// (server/session_cookie.js explains why). server.js reads the same header name.
const SESSION_KEY_HEADER = 'X-Lightkeeper-Session';
let sessionKey = null;
let actionDiagnostic = null;

export function setActionDiagnosticHandler(handler) {
  actionDiagnostic = handler;
}

// Told of each press that failed. Never of the bell's own calls, or one failure would make the next, nor of a
// merge that only asks for a reason.
let actionFailed = null;
const NOT_A_PRESS = /^\/(session|keys|api\/v1\/notifications)(\/|$)/;

export function setActionFailureHandler(handler) {
  actionFailed = handler;
}

export function setSessionKey(key) {
  sessionKey = key || null;
}

export function setPageMessages(messages) {
  pageMessages = messages || {};
}

/**
 * Why a page of its own could not be read. A service from before that page answers 404: one
 * sentence says so for all of them. `otherwise` is the page's own way to say any other failure.
 */
export function whyNotRead(err, otherwise = (plain) => plain) {
  if (err.status === 404) return pageMessages.service_older || 'The service is older than this page.';
  return otherwise(err.plain || err.message || String(err));
}

export class ApiError extends Error {
  constructor(status, code, serviceMessage) {
    super(serviceMessage || code || `HTTP ${status}`);
    this.status = status;
    this.code = code;
    this.serviceMessage = serviceMessage || '';
  }

  get sessionEnded() {
    return this.status === 401;
  }

  get serviceUnreachable() {
    return this.status === 0 || this.code === 'service_unreachable' || this.code === 'service_timeout';
  }

  get plain() {
    const message = this.serviceMessage;
    if (this.status === 0) return pageMessages.ui_unreachable || 'The UI server did not answer.';
    if (this.status === 401) return pageMessages.session_ended;
    if (this.code === 'merge_needs_reason') return message;
    if (this.code === 'merge_failed') return fill(pageMessages.merge_failed, { message });
    // What is said about sources, tasks, plans and keys is already whole sentences.
    if (message && /^(source_|task_|plan_|triage_|too_many_|no_plannable_tasks$|research_|discussion_|detail|key_|last_approver_key$)/.test(this.code || '')) return message;
    const byStatus = pageMessages[`status_${this.status}`];
    if (byStatus) return fill(byStatus, { message, status: this.status });
    // 502/503/504 from the UI server already carry plain words.
    if (message && this.status >= 500) return message;
    return fill(pageMessages.generic, { message, status: this.status });
  }
}

async function errorFrom(response) {
  let code = null;
  let message = '';
  try {
    const payload = await response.json();
    if (payload && payload.error) {
      code = String(payload.error.code || '');
      message = String(payload.error.message || '');
    }
  } catch {
    // A body that is not the error shape: keep the status alone.
  }
  return new ApiError(response.status, code, message);
}

function actionMessage(error, result) {
  if (error) return error.plain;
  if (result?.released === false && !result.job?.preflight?.held) return 'The job was added. Its start is unconfirmed.';
  if (result?.left_out?.length) return 'Some merge failures could not be given to an agent.';
  return '';
}

/** One failed press, shown at once by the notice and kept by the bell. */
function tellFailed(path, failure) {
  if (failure.code === 'merge_needs_reason') return;
  actionDiagnostic?.(path, failure);
  actionFailed?.({ path, ...failure });
}

export async function call(path, { method = 'GET', body, as = 'json' } = {}) {
  const press = method === 'POST' && !NOT_A_PRESS.test(path);
  const init = { method, credentials: 'same-origin', cache: 'no-store', headers: {} };
  if (sessionKey) init.headers[SESSION_KEY_HEADER] = sessionKey;
  if (body !== undefined) {
    init.headers['content-type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  const read = (response) => (as === 'text' ? response.text() : as === 'blob' ? response.blob() : response.json());
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    if (press) tellFailed(path, { code: 'ui_unreachable', message: 'The app lost contact before it could confirm the result.' });
    throw new ApiError(0, 'ui_unreachable', '');
  }
  const error = response.ok ? null : await errorFrom(response);
  if (!press) {
    if (error) throw error;
    return read(response);
  }
  let result;
  if (!error) {
    try {
      result = await read(response);
    } catch {
      const message = 'The app could not confirm the result of this action.';
      tellFailed(path, { code: 'action_unconfirmed', message });
      throw new ApiError(502, 'action_unconfirmed', message);
    }
  }
  const message = actionMessage(error, result);
  if ((error || message) && !error?.sessionEnded && (actionDiagnostic || actionFailed)) {
    // The error reaches its caller at once. A failed diagnosis starts no other one, and replays nothing.
    const ticket = response.headers.get('x-lightkeeper-diagnostic');
    const answer = ticket && call('/session/action-diagnostic', { method: 'POST', body: { ticket } }).catch(() => null);
    if (error && answer) error.diagnosis = answer;
    tellFailed(path, { code: error?.code, message, ...(answer && { answer }) });
  } else if (!error) actionDiagnostic?.(path, null);
  if (error) throw error;
  return result;
}

export function getPageConfig() {
  return call('/ui-config.json');
}

export const jobPath = (id) => `/api/v1/jobs/${encodeURIComponent(id)}`;
