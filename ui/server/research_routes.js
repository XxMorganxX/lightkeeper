// The research calls this server answers itself (SPEC, Research, plans and checks). As under /api, the path is
// matched against a fixed list and its parts checked before anything is done with them.
//
//   POST /research                      Research now: body {repo, topic}
//   GET  /research/{job}/visual/{sha}   the drawings made for one report, kept on this machine

const JOB_ID = /^jb_[0-9a-f]{12}$/;

function refuse(status, code) {
  return { allowed: false, status, code };
}

/**
 * @param {string} method
 * @param {string} pathname
 * @param {URLSearchParams} searchParams
 */
export function resolveResearchRoute(method, pathname, searchParams) {
  if ([...searchParams.keys()].length) return refuse(400, 'query_refused');
  const parts = pathname.split('/').slice(1);
  if (parts[0] !== 'research') return refuse(404, 'route_refused');
  if (parts.length === 1) return method === 'POST' ? { allowed: true, action: 'start' } : refuse(405, 'method_refused');
  if (parts.length === 4 && parts[2] === 'visual' && JOB_ID.test(parts[1]) && /^[a-f0-9]{64}$/.test(parts[3])) {
    return method === 'GET' ? { allowed: true, action: 'visual', jobId: parts[1], sha: parts[3] } : refuse(405, 'method_refused');
  }
  return refuse(404, 'route_refused');
}
