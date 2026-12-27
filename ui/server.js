// Lightkeeper's UI server (SPEC, The page).
//
// Serves the web app from ui/web/ and forwards a fixed list of queue-service calls under /api,
// adding the API key itself so the page never holds one. It listens on this machine only, and every
// request must carry this launch's session cookie, set by a one-time entry link. Every /api call
// must also carry the session key header (or, for the event stream, a single-use ticket bought
// with it), because browsers send the cookie to every port on 127.0.0.1 (server/session_cookie.js).
// Host and Origin are checked so another site in the same browser cannot drive it. Everything
// refused here is written to the refusal log (server/refusal_log.js).
//
// What it does beside forwarding: it builds the order of a research job from the tasks the service
// holds (/research), writes down what a discussion is about (/discussions), and keeps a new API key
// in a file so that the page never sees it (/keys).
//
// `npm run web` runs this file and prints the entry link. Electron imports `start` and runs it
// in-process (electron/main.js).
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

import { resolveApiRoute, JOB_ID_PATTERN } from './server/route_allowlist.js';
import { isAllowedHost, isAllowedOrigin, isStateChanging } from './server/request_guard.js';
import { createEntryKeys, createStreamTickets, hasSessionCookie, hasSessionKey, randomSecret, sessionCookieHeader } from './server/session_cookie.js';
import { createLineRedactor } from './server/line_redactor.js';
import { createRefusalLog } from './server/refusal_log.js';
import { resolveStaticPath, contentTypeFor, isInside } from './server/static_files.js';
import { createServiceClient, createKeyFiles, ServiceError } from './server/service_client.js';
import { hideKeys } from './server/env_file.js';
import { withPlaces } from './server/places.js';
import { readConfigs } from './server/owner_settings.js';
import { createKeyCalls } from './server/routes/keys.js';
import { followEvents as followServiceEvents } from './server/event_follower.js';
import { resolveResearchRoute } from './server/research_routes.js';
import { createActionDiagnostics } from './server/action_diagnostics.js';
import { visualReports } from './research/visual_reports.js';
import { buildResearchOrder, isRepoSlug, isTopic } from './research/order.js';
import { readSourceTasks } from './server/source_tasks.js';
import { projectText } from './server/discussions.js';

const UI_DIR = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_CONFIG_PATH = path.join(UI_DIR, 'config.json');
const DEFAULT_WEB_ROOT = path.join(UI_DIR, 'web');
const DEFAULT_RESEARCH_CONFIG_PATH = path.join(UI_DIR, 'research', 'config.json');

// Pages may load only their own scripts and styles; nothing inline, nothing remote.
const PAGE_CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self'",
  // A film is fetched with the page's session and played from memory (SPEC, Films).
  "media-src 'self' blob:",
  "font-src 'self'",
  "connect-src 'self'",
  "object-src 'none'",
  "base-uri 'none'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join('; ');
// API responses are data. If one is ever opened as a document it can run nothing.
const API_CSP = "default-src 'none'; frame-ancestors 'none'; sandbox";

const REDACTED = '[redacted]';
// A constant and not a setting: the page is only ever on this machine. Another one reaches it over ssh.
const LOOPBACK = '127.0.0.1';
// The page sends the session key in this header (web/lib/api.js uses the same name).
const SESSION_KEY_HEADER = 'x-lightkeeper-session';
const STREAM_TICKET_PATH = '/session/stream-ticket';
const EVENT_STREAM_API_PATH = '/api/v1/events/stream';
const DIAGNOSTIC_PATH = '/session/action-diagnostic';

export function loadConfig(configPath = DEFAULT_CONFIG_PATH) {
  return JSON.parse(fs.readFileSync(configPath, 'utf8'));
}

function fillMessage(template, values = {}) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

/** The part of the config the page may see: texts, intervals and which machine this is. No paths. */
function pageConfig(config) {
  const here = { machine: config.this_machine, joined: config.joined_host, port: config.service_port, keys_folder: config.issued_keys };
  return { notifications: config.notifications, page: config.page, messages: config.page_messages, commands: config.commands, here };
}

/**
 * Start the UI server.
 * @param {object} [options]
 * @param {object} [options.config] Parsed config; ui/config.json as it is shipped when absent.
 * @param {object} [options.researchSettings] The same for ui/research/config.json.
 * @param {number} [options.port] Overrides config.ui_port (0 picks a free port).
 * @param {(line: string) => void} [options.log]
 * @param {(prompt: string) => Promise<object>} [options.diagnose] Stands in for the model in a test.
 */
export async function start(options = {}) {
  const config = withPlaces(options.config || loadConfig(options.configPath));
  const webRoot = options.webRoot || DEFAULT_WEB_ROOT;
  const realWebRoot = fs.realpathSync(webRoot);
  const log = options.log || ((line) => process.stderr.write(`${line}\n`));
  const messages = config.messages;
  const researchSettings = options.researchSettings || loadConfig(DEFAULT_RESEARCH_CONFIG_PATH);

  const keys = createKeyFiles({ approverFile: config.approver_key_file, senderFile: config.sender_key_file });
  const client = createServiceClient({ service: config.service, timeoutMs: config.upstream_timeout_ms, keys, retryReads: true });
  // Nothing is spent unless the setting is on.
  const diagnostics = config.action_diagnostics?.enabled
    ? createActionDiagnostics({ config, client: createServiceClient({ service: config.service, timeoutMs: 3000, keys }), generate: options.diagnose })
    : null;
  const keyCalls = createKeyCalls({ client, folder: config.issued_keys, thisMachine: config.this_machine, log });
  // Research being started per repo, so a double press makes one.
  const researching = new Set();
  const sessionSecret = randomSecret();
  // A second per-launch secret, never in a cookie: see server/session_cookie.js.
  const sessionKey = randomSecret();
  const entryKeys = createEntryKeys();
  const streamTickets = createStreamTickets({ ttlMs: config.stream_ticket_ttl_ms, maxOutstanding: config.stream_ticket_max_outstanding });
  const refusals = createRefusalLog({
    file: config.refusal_log_file,
    warn: log,
    maxBytes: config.refusal_log_max_bytes,
    windowSeconds: config.refusal_log_window_seconds,
    linesPerKindPerWindow: config.refusal_log_lines_per_kind_per_window,
  });
  const cookieName = config.session_cookie_name;
  let port = 0;

  function securityHeaders(res, csp) {
    res.setHeader('Content-Security-Policy', csp);
    res.setHeader('X-Content-Type-Options', 'nosniff');
    res.setHeader('X-Frame-Options', 'DENY');
    res.setHeader('Referrer-Policy', 'no-referrer');
    res.setHeader('Cross-Origin-Opener-Policy', 'same-origin');
    res.setHeader('Cross-Origin-Resource-Policy', 'same-origin');
  }

  function sendJson(res, status, payload) {
    diagnostics?.offer(res, status, payload);
    const body = JSON.stringify(payload);
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'content-length': Buffer.byteLength(body) });
    res.end(body);
  }

  function sendError(res, status, code, values) {
    sendJson(res, status, { error: { code, message: fillMessage(messages[code] || messages.not_found, values) } });
  }

  function serviceErrorResponse(res, err) {
    const code = err instanceof ServiceError ? err.code : 'service_unreachable';
    const details = (err && err.details) || {};
    const status = ['key_missing', 'key_malformed', 'key_open'].includes(code) ? 503 : code === 'service_timeout' ? 504 : 502;
    sendError(res, status, code, { role: details.role, file: details.file, service: config.service });
    return { status, code };
  }

  // Never let a key through, whoever it belongs to: a run may have printed one, or been told one.
  const redactText = (text) => hideKeys(text, REDACTED);

  function redactKeys(buffer) {
    const text = buffer.toString('utf8');
    const redacted = redactText(text);
    return redacted === text ? buffer : Buffer.from(redacted, 'utf8');
  }

  /** The service's answer, redacted, after a failed press was given its ticket. */
  function forwardedBody(res, result) {
    const body = redactKeys(result.body);
    if (diagnostics) {
      let payload;
      try { payload = JSON.parse(body.toString('utf8')); } catch { /* The status alone. */ }
      diagnostics.offer(res, result.status, payload);
    }
    return body;
  }

  /** Answer a refusal and keep a lasting record of it. */
  function refuse(req, res, status, kind, code = kind, values) {
    refusals.record({ kind, method: req.method, path: String(req.url).split('?')[0], host: req.headers.host, origin: req.headers.origin });
    sendError(res, status, code, values);
    return status;
  }

  function readJsonBody(req) {
    return new Promise((resolve) => {
      const chunks = [];
      let size = 0;
      let tooLarge = false;
      req.on('data', (chunk) => {
        size += chunk.length;
        if (size > config.max_request_body_bytes) tooLarge = true;
        else chunks.push(chunk);
      });
      req.on('end', () => {
        if (tooLarge) return resolve({ error: 'body_too_large' });
        const text = Buffer.concat(chunks).toString('utf8').trim();
        if (text === '') return resolve({ body: '{}' });
        try {
          const parsed = JSON.parse(text);
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return resolve({ error: 'body_invalid' });
          // Re-serialised so only plain JSON goes upstream.
          return resolve({ body: JSON.stringify(parsed) });
        } catch {
          return resolve({ error: 'body_invalid' });
        }
      });
      req.on('error', () => resolve({ error: 'body_invalid' }));
    });
  }

  async function forwardStream(req, res, route) {
    const lastEventId = /^[0-9]{1,15}$/.test(String(req.headers['last-event-id'] || '')) ? req.headers['last-event-id'] : undefined;
    let opened;
    try {
      opened = await client.openStream({ path: route.upstreamPath, role: route.keyRole, lastEventId });
    } catch (err) {
      return serviceErrorResponse(res, err).status;
    }
    const { req: upstreamReq, res: upstreamRes } = opened;
    if (upstreamRes.statusCode !== 200) {
      const chunks = [];
      upstreamRes.on('data', (c) => chunks.push(c));
      await new Promise((r) => upstreamRes.on('end', r));
      if (upstreamRes.statusCode === 401) {
        sendError(res, 502, 'key_refused', { role: route.keyRole });
        return 502;
      }
      res.writeHead(upstreamRes.statusCode, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' });
      res.end(redactKeys(Buffer.concat(chunks)));
      return upstreamRes.statusCode;
    }
    res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8', 'cache-control': 'no-store', connection: 'keep-alive', 'x-accel-buffering': 'no' });
    res.flushHeaders();
    req.socket.setTimeout(0);
    req.socket.setNoDelay(true);
    // The same redaction as buffered responses, one complete line at a time.
    upstreamRes.pipe(createLineRedactor(redactText)).pipe(res);
    const closeBoth = () => {
      upstreamReq.destroy();
      if (!res.writableEnded) res.end();
    };
    res.on('close', closeBoth);
    upstreamRes.on('error', closeBoth);
    upstreamReq.on('error', closeBoth);
    return 200;
  }

  function addsResearch(body) {
    try {
      const parsed = JSON.parse(body);
      return !!parsed && typeof parsed === 'object' && parsed.kind === 'research';
    } catch {
      return false;
    }
  }

  async function forwardApi(req, res, url) {
    const route = resolveApiRoute(req.method, url.pathname.slice('/api'.length), url.searchParams);
    if (!route.allowed) return refuse(req, res, route.status, route.code, route.code, { name: route.param });
    if (!url.pathname.startsWith('/api/v1/notifications')) diagnostics?.watch(req, res, url);
    let body;
    if (route.forwardsBody) {
      const read = await readJsonBody(req);
      if (read.error) {
        sendError(res, read.error === 'body_too_large' ? 413 : 400, read.error);
        return read.error === 'body_too_large' ? 413 : 400;
      }
      body = read.body;
    }
    // Research jobs start only through POST /research, which builds ticket_refs from tasks a press
    // can start (SPEC, Research, plans and checks); a hand-made one could cite any task.
    if (route.method === 'POST' && route.upstreamPath === '/v1/jobs' && addsResearch(body)) {
      sendError(res, 403, 'research_through_api_refused');
      return 403;
    }
    if (route.streaming) return forwardStream(req, res, route);

    let result;
    try {
      result = await client.request({ method: route.method, path: route.upstreamPath, role: route.keyRole, body });
    } catch (err) {
      const released = route.method === 'POST' && /^\/v1\/jobs\/[^/]+\/release$/.test(route.upstreamPath)
        && ['service_unreachable', 'service_timeout'].includes(err.code);
      const job = released ? await readReleasedJob(route.upstreamPath.split('/')[3]) : null;
      if (job) return sendRedactedJson(res, 200, { job });
      return serviceErrorResponse(res, err).status;
    }
    if (result.status === 401) {
      // The page's own 401 means "session ended"; a refused key of the UI's is a different problem.
      sendError(res, 502, 'key_refused', { role: route.keyRole });
      return 502;
    }
    const payload = forwardedBody(res, result);
    // The content type is chosen here, not copied: JSON stays JSON, anything else (transcripts)
    // is plain text, so nothing from the service can be served as a page or a script.
    const contentType = route.video && result.contentType === 'video/mp4' ? 'video/mp4' : result.contentType.includes('json') ? 'application/json; charset=utf-8' : 'text/plain; charset=utf-8';
    res.writeHead(result.status, { 'content-type': contentType, 'cache-control': 'no-store', 'content-length': payload.length });
    res.end(payload);
    return result.status;
  }

  /** Data that others wrote, as JSON, redacted like any answer. */
  function sendRedactedJson(res, status, payload) {
    diagnostics?.offer(res, status, payload);
    const body = redactText(JSON.stringify(payload));
    res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'content-length': Buffer.byteLength(body) });
    res.end(body);
    return status;
  }

  /** A lost answer can follow a release that was done. The job says which it was; the write is never repeated. */
  async function readReleasedJob(id) {
    if (!JOB_ID_PATTERN.test(String(id))) return null;
    try {
      const read = await client.requestJson({ path: `/v1/jobs/${id}`, role: 'approver' });
      const job = read.payload?.job;
      if (read.status === 200 && job?.id === id && ['queued', 'changes_requested', 'claimed', 'running'].includes(job.status)) return job;
    } catch { /* It stays unconfirmed. */ }
    return null;
  }

  // A job added by the owner's press here is released at once: the press is the
  // go-ahead, so the job goes to a machine. If the service refuses, the job stays held and is
  // returned as it is; the page then says to release it from Today.
  async function releaseAdded(ref, added) {
    if (added.preflight?.held) return added;
    try {
      const released = await client.request({ method: 'POST', path: `/v1/jobs/${added.id}/release`, role: 'approver', body: '{}' });
      if (released.status === 200) {
        const job = JSON.parse(released.body.toString('utf8')).job;
        if (job && typeof job.id === 'string') return job;
      } else if (released.status < 500) {
        log(`${ref} was added as ${added.id}, but its release was refused`);
        return added;
      }
    } catch { /* Read below what became of it. */ }
    const job = await readReleasedJob(added.id);
    if (job) return job;
    log(`${ref} was added as ${added.id}, but its release could not be confirmed`);
    return added;
  }

  /** Opens the discussion about a task, a proposal, a plan, a held job or a project (SPEC, Discussions). The page
   * names it. What Claude is given is never the page's text: the service has it for a task, a plan and a job,
   * and it is read here for a proposal and a project. */
  async function openDiscussion(req, res) {
    const read = await readJsonBody(req);
    if (read.error) {
      sendError(res, 400, read.error);
      return 400;
    }
    const asked = JSON.parse(read.body);
    let about;
    try {
      if (JOB_ID_PATTERN.test(String(asked.job))) about = { job_id: asked.job };
      else if (typeof asked.task === 'string') about = { task_ref: asked.task };
      else if (Number.isSafeInteger(asked.proposal) && asked.proposal > 0) {
        const order = await client.request({ method: 'GET', path: `/v1/scout_tasks/${asked.proposal}/order`, role: 'approver' });
        if (order.status !== 200) return passOn(res, order, 'approver');
        const { task_ref, repo, title, prompt } = JSON.parse(order.body.toString('utf8'));
        about = { task_ref, repo, title, text: prompt };
      } else if (typeof asked.repo === 'string') {
        const held = await readSourceTasks(client, 'approver');
        about = { repo: asked.repo, text: projectText(held.ok ? held.tasks : [], asked.repo, config.discussion_project_tasks_max) };
      } else {
        sendError(res, 404, 'not_found');
        return 404;
      }
      return passOn(res, await client.request({ method: 'POST', path: '/v1/discussions', role: 'approver', body: JSON.stringify(about) }), 'approver');
    } catch (err) {
      return serviceErrorResponse(res, err).status;
    }
  }

  /** The service's jobs, or null after answering with why they could not be read. */
  async function readJobs(res) {
    let listed;
    try {
      listed = await client.requestJson({ path: '/v1/jobs', role: 'approver' });
    } catch (err) {
      serviceErrorResponse(res, err);
      return null;
    }
    if (listed.status !== 200 || !listed.payload || !Array.isArray(listed.payload.jobs)) {
      sendError(res, 502, 'service_unreachable', { service: config.service });
      return null;
    }
    return listed.payload.jobs;
  }

  /** Passes the service's answer on as it is (redacted), turning a refused key into 502. */
  function passOn(res, result, role) {
    if (result.status === 401) {
      sendError(res, 502, 'key_refused', { role });
      return 502;
    }
    const payload = forwardedBody(res, result);
    res.writeHead(result.status, { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store', 'content-length': payload.length });
    res.end(payload);
    return result.status;
  }

  // Research now: the page names a repo and a topic; the order is built here from the
  // tasks that your sources hold for it now, added with the sender key and released with the
  // approver key, as Run is.
  async function startResearch(req, res) {
    const read = await readJsonBody(req);
    if (read.error) {
      sendError(res, read.error === 'body_too_large' ? 413 : 400, read.error);
      return read.error === 'body_too_large' ? 413 : 400;
    }
    const { repo, topic } = JSON.parse(read.body);
    if (!isRepoSlug(repo)) {
      sendError(res, 400, 'bad_repo');
      return 400;
    }
    if (!isTopic(topic, researchSettings)) {
      sendError(res, 400, 'bad_topic');
      return 400;
    }
    const key = repo.toLowerCase();
    if (researching.has(key)) {
      sendError(res, 409, 'research_in_progress', { repo });
      return 409;
    }
    researching.add(key);
    try {
      let held;
      try {
        held = await readSourceTasks(client, 'approver');
      } catch (err) {
        return serviceErrorResponse(res, err).status;
      }
      if (!held.ok) {
        sendError(res, 502, 'service_unreachable', { service: config.service });
        return 502;
      }
      const jobs = await readJobs(res);
      if (!jobs) return res.statusCode;
      const order = buildResearchOrder({ tasks: held.tasks, jobs, repo, topic, settings: researchSettings });
      if (!order.ok) {
        const status = order.reason === 'no_plannable_tasks' ? 409 : 400;
        sendError(res, status, order.reason, { repo });
        return status;
      }
      let result;
      try {
        result = await client.request({ method: 'POST', path: '/v1/jobs', role: 'sender', body: JSON.stringify(order.job) });
      } catch (err) {
        return serviceErrorResponse(res, err).status;
      }
      let added = null;
      if (result.status === 201) {
        try {
          added = JSON.parse(result.body.toString('utf8')).job || null;
        } catch {
          added = null;
        }
      }
      if (!added || typeof added.id !== 'string') return passOn(res, result, 'sender');
      if (order.over_limit.length) log(`research of ${repo} as ${added.id}: ${order.over_limit.length} plannable tasks did not fit and were given as context`);
      const current = await releaseAdded(`research of ${repo}`, added);
      return sendRedactedJson(res, 201, { job: current, released: current.status !== 'held', over_limit: order.over_limit });
    } finally {
      researching.delete(key);
    }
  }

  // Read only: research.js draws them.
  const visuals = visualReports({ client, settings: researchSettings.visual_reports, directory: config.visual_reports_folder, log });
  async function handleResearch(req, res, url) {
    const route = resolveResearchRoute(req.method, url.pathname, url.searchParams);
    if (!route.allowed) return refuse(req, res, route.status, route.code, route.code, { name: '' });
    diagnostics?.watch(req, res, url);
    if (route.action === 'visual') {
      const data = await visuals.read(route.jobId, route.sha);
      return sendRedactedJson(res, 200, { scenes: data?.scenes || null, brief: data?.brief });
    }
    return startResearch(req, res);
  }

  // API keys: `GET /keys`, `POST /keys`, `/keys/confirmations`, `/keys/{name}/rotate` and `/revoke`. Apart from
  // /api, because the service's answer to two of them holds a new key, which goes to a file and never to the page.
  async function handleKeys(req, res, url) {
    const call = [...url.searchParams.keys()].length ? null : keyCalls.find(req.method, url.pathname);
    if (!call) return refuse(req, res, 404, 'route_refused', 'route_refused', { name: '' });
    const read = await readJsonBody(req);
    if (read.error) {
      const status = read.error === 'body_too_large' ? 413 : 400;
      sendError(res, status, read.error);
      return status;
    }
    let answer;
    try {
      answer = await call(JSON.parse(read.body));
    } catch (err) {
      return serviceErrorResponse(res, err).status;
    }
    if (answer.error) sendError(res, answer.status, answer.error, { service: config.service, ...answer.values });
    else sendRedactedJson(res, answer.status, answer.payload);
    return answer.status;
  }

  function serveStatic(req, res, url) {
    const resolved = resolveStaticPath(webRoot, url.pathname);
    if (!resolved) {
      sendError(res, 404, 'not_found');
      return 404;
    }
    let real;
    try {
      real = fs.realpathSync(resolved);
      if (!isInside(realWebRoot, real) || !fs.statSync(real).isFile()) throw new Error('outside');
    } catch {
      sendError(res, 404, 'not_found');
      return 404;
    }
    const content = fs.readFileSync(real);
    res.writeHead(200, { 'content-type': contentTypeFor(real), 'cache-control': 'no-cache', 'content-length': content.length });
    res.end(req.method === 'HEAD' ? undefined : content);
    return 200;
  }

  async function handle(req, res) {
    let url;
    try {
      url = new URL(req.url, 'http://ui.invalid');
    } catch {
      sendError(res, 400, 'not_found');
      return 400;
    }
    const isApi = url.pathname.startsWith('/api/');
    const isResearch = url.pathname === '/research' || url.pathname.startsWith('/research/');
    const isDiscussions = url.pathname === '/discussions';
    const isKeys = url.pathname === '/keys' || url.pathname.startsWith('/keys/');
    securityHeaders(res, isApi || isResearch || isDiscussions || isKeys || url.pathname === DIAGNOSTIC_PATH ? API_CSP : PAGE_CSP);

    if (!isAllowedHost(req.headers.host, port)) return refuse(req, res, 403, 'host_refused');

    if (url.pathname === '/enter') {
      if (req.method !== 'GET' || !entryKeys.consume(url.searchParams.get('key') || '')) return refuse(req, res, 401, 'entry_link_invalid');
      res.writeHead(303, { location: '/', 'set-cookie': sessionCookieHeader(cookieName, sessionSecret), 'cache-control': 'no-store' });
      res.end();
      return 303;
    }

    if (!hasSessionCookie(req.headers.cookie, cookieName, sessionSecret)) return refuse(req, res, 401, 'session_required');

    const fetchSite = req.headers['sec-fetch-site'];
    if (!isAllowedOrigin(req.method, req.headers.origin, port) || (isStateChanging(req.method) && fetchSite === 'cross-site')) {
      return refuse(req, res, 403, 'origin_refused');
    }

    const keyHeader = req.headers[SESSION_KEY_HEADER];
    if (url.pathname === DIAGNOSTIC_PATH) {
      if (req.method !== 'POST') return refuse(req, res, 405, 'method_refused');
      if (!hasSessionKey(keyHeader, sessionKey)) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      const read = await readJsonBody(req);
      if (read.error) return refuse(req, res, read.error === 'body_too_large' ? 413 : 400, read.error);
      const answer = await diagnostics?.consume(JSON.parse(read.body).ticket);
      if (!answer) return refuse(req, res, 404, 'not_found');
      return sendRedactedJson(res, 200, answer);
    }
    if (url.pathname === STREAM_TICKET_PATH) {
      if (req.method !== 'POST') return refuse(req, res, 405, 'method_refused');
      if (!hasSessionKey(keyHeader, sessionKey)) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      req.resume();
      sendJson(res, 200, { ticket: streamTickets.mint() });
      return 200;
    }

    if (isApi) {
      // The event stream may show a ticket instead of the header; it is used up either way and
      // never forwarded. No other call takes one.
      if (url.pathname === EVENT_STREAM_API_PATH && url.searchParams.has('ticket')) {
        const ticket = url.searchParams.get('ticket');
        url.searchParams.delete('ticket');
        if (!streamTickets.consume(ticket || '')) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      } else if (!hasSessionKey(keyHeader, sessionKey)) {
        return refuse(req, res, 401, 'session_key_refused', 'session_required');
      }
      return forwardApi(req, res, url);
    }

    if (isResearch) {
      if (!hasSessionKey(keyHeader, sessionKey)) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      return handleResearch(req, res, url);
    }

    if (isKeys) {
      if (!hasSessionKey(keyHeader, sessionKey)) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      return handleKeys(req, res, url);
    }

    if (isDiscussions) {
      if (!hasSessionKey(keyHeader, sessionKey)) return refuse(req, res, 401, 'session_key_refused', 'session_required');
      if (req.method !== 'POST') return refuse(req, res, 405, 'method_refused');
      return openDiscussion(req, res);
    }

    if (req.method !== 'GET' && req.method !== 'HEAD') return refuse(req, res, 405, 'method_refused');
    if (url.pathname === '/ui-config.json') {
      sendJson(res, 200, pageConfig(config));
      return 200;
    }
    return serveStatic(req, res, url);
  }

  const server = http.createServer((req, res) => {
    const startedAt = Date.now();
    // Only the path is logged: the entry link's query holds a secret.
    const loggedPath = String(req.url).split('?')[0];
    handle(req, res)
      .then((status) => log(`${req.method} ${loggedPath} ${status} ${Date.now() - startedAt}ms`))
      .catch((err) => {
        log(`${req.method} ${loggedPath} 500 (${err && err.code ? err.code : 'internal error'})`);
        if (!res.headersSent) sendError(res, 500, 'internal_error');
        else res.destroy();
      });
  });

  const listenPort = options.port !== undefined ? options.port : config.ui_port;
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(listenPort, LOOPBACK, () => {
      server.off('error', reject);
      resolve();
    });
  });
  port = server.address().port;
  const origin = `http://${LOOPBACK}:${port}`;
  // The session key goes in the fragment, which the browser keeps across the redirect to "/"
  // and never sends to a server. A job to open first may ride along.
  const mintEntryUrl = ({ jobId } = {}) => {
    const fragment = new URLSearchParams({ s: sessionKey });
    if (jobId && JOB_ID_PATTERN.test(String(jobId))) fragment.set('job', String(jobId));
    return `${origin}/enter?key=${entryKeys.mint()}#${fragment}`;
  };

  return {
    host: LOOPBACK,
    port,
    origin,
    entryUrl: mintEntryUrl(),
    mintEntryUrl,
    /** Follow the event stream with the approver key (Electron's native notifications). */
    followEvents(onEvent, { onStatus } = {}) {
      return followServiceEvents({
        client,
        onEvent,
        onStatus,
        pageLimit: config.events_page_limit,
        retryInitialMs: config.stream_retry_initial_ms,
        retryMaxMs: config.stream_retry_max_ms,
      });
    },
    /** One job, or null when it cannot be read. */
    async getJob(jobId) {
      if (!JOB_ID_PATTERN.test(String(jobId))) return null;
      try {
        const { status, payload } = await client.requestJson({ path: `/v1/jobs/${jobId}`, role: 'approver' });
        return status === 200 && payload ? payload.job || null : null;
      } catch {
        return null;
      }
    },
    /** What failed and waits on someone, or null when it cannot be read. */
    async attention() {
      try {
        const { status, payload } = await client.requestJson({ path: '/v1/attention', role: 'approver' });
        return status === 200 && Array.isArray(payload?.items) ? payload.items : null;
      } catch {
        return null;
      }
    },
    /** Jobs in the given statuses, or [] when they cannot be read (Electron's start summary). */
    async listJobs(statuses) {
      const wanted = (Array.isArray(statuses) ? statuses : []).filter((s) => /^[a-z_]{1,32}$/.test(String(s)));
      const query = wanted.length ? `?${new URLSearchParams({ status: wanted.join(',') })}` : '';
      try {
        const { status, payload } = await client.requestJson({ path: `/v1/jobs${query}`, role: 'approver' });
        return status === 200 && payload && Array.isArray(payload.jobs) ? payload.jobs : [];
      } catch {
        return [];
      }
    },
    close() {
      diagnostics?.stop();
      refusals.close();
      return new Promise((resolve) => {
        server.close(() => resolve());
        server.closeAllConnections();
      });
    },
  };
}

const isMain = process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href;
if (isMain) {
  // In `then`, so that settings with a mistake in them are said like any other reason not to start.
  let config;
  Promise.resolve().then(() => {
    const configs = readConfigs();
    config = configs.ui;
    return start({ config, researchSettings: configs.research });
  }).then((ui) => {
    process.stdout.write(`${config.messages.web_ready}\n${ui.entryUrl}\n`);
    const shutdown = () => ui.close().then(() => process.exit(0));
    process.on('SIGINT', shutdown);
    process.on('SIGTERM', shutdown);
  }, (err) => {
    process.stderr.write(`Lightkeeper UI could not start: ${err.message}\n`);
    process.exit(1);
  });
}
