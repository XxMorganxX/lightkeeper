// The fixed list of queue-service calls the UI forwards (SPEC, The page).
// Anything not listed here is refused before a request is made, so the page can never
// reach a worker call (claims, heartbeat, report, transcript upload) with the UI's keys.
//
// The upstream path is rebuilt from the matched parts, never copied from the request, and
// only known query parameters with well-formed values are passed on.
//
// The routes themselves are in server/routes/, one file for each part of the page.
import jobs from './routes/jobs.js';
import events from './routes/events.js';
import triage from './routes/triage.js';
import machines from './routes/machines.js';
import sources from './routes/sources.js';
import research from './routes/research.js';
import scouts from './routes/scouts.js';
import films from './routes/films.js';
import taskLake from './routes/task_lake.js';
import trash from './routes/trash.js';
import discussions from './routes/discussions.js';
import learnings from './routes/learnings.js';
import { JOB_ID_PATTERN } from './routes/values.js';

export { JOB_ID_PATTERN };

// Each entry: path pattern, the methods it allows, and per method the role of the key, the query
// parameters it accepts, whether a body is forwarded and whether the response is a stream.
const ROUTES = [jobs, events, triage, machines, sources, research, scouts, films, taskLake, trash, discussions, learnings].flat();

function refuse(status, code, extra = {}) {
  return { allowed: false, status, code, ...extra };
}

/**
 * Decide whether a call may be forwarded and with which key.
 * @param {string} method HTTP method.
 * @param {string} apiPath The path after the UI's `/api` prefix, e.g. `/v1/jobs`.
 * @param {URLSearchParams} searchParams The request's query.
 */
export function resolveApiRoute(method, apiPath, searchParams) {
  for (const route of ROUTES) {
    const match = route.pattern.exec(apiPath);
    if (!match) continue;
    const parts = match.slice(1);
    if (route.jobId && !JOB_ID_PATTERN.test(parts[0])) return refuse(404, 'not_found');
    const spec = route.methods[method];
    if (!spec) return refuse(405, 'method_refused');

    const query = new URLSearchParams();
    const seen = new Set();
    for (const [name, value] of searchParams) {
      const valuePattern = spec.query[name];
      if (!valuePattern || seen.has(name) || !valuePattern.test(value)) return refuse(400, 'query_refused', { param: name });
      seen.add(name);
      query.append(name, value);
    }
    const queryText = query.toString();
    return {
      allowed: true,
      method,
      upstreamPath: route.build(...parts) + (queryText ? `?${queryText}` : ''),
      keyRole: spec.role,
      forwardsBody: Boolean(spec.body),
      streaming: Boolean(spec.streaming),
      video: Boolean(spec.video),
    };
  }
  return refuse(404, 'route_refused');
}
