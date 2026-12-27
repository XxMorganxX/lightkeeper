// A tiny stand-in for the queue service, for the UI server's HTTP tests.
// It records every request (including the Authorization header it received) so a test can
// prove which key went out, and it can be told to misbehave (echo the key back, refuse
// the key) to prove the UI server never lets a key reach the page.
import http from 'node:http';

export const ECHO_JOB_ID = 'jb_00000000ec40';
export const REFUSING_JOB_ID = 'jb_000000000401';

export function startFakeService({ oldEvents = [] } = {}) {
  const requests = [];
  const streams = new Set();

  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const record = {
        method: req.method,
        url: req.url,
        authorization: req.headers.authorization,
        lastEventId: req.headers['last-event-id'],
        cookie: req.headers.cookie,
        body,
      };
      requests.push(record);
      route(req, res, record);
    });
  });

  function json(res, status, payload) {
    res.writeHead(status, { 'content-type': 'application/json' });
    res.end(JSON.stringify(payload));
  }

  function route(req, res, record) {
    const url = new URL(req.url, 'http://fake');
    const p = url.pathname;
    if (req.method === 'GET' && p === '/v1/whoami') return json(res, 200, { name: 'ui-approver', role: 'approver', machine: null });
    if (req.method === 'GET' && p === '/v1/jobs') {
      const wanted = (url.searchParams.get('status') || '').split(',').filter(Boolean);
      const all = [
        { id: 'jb_0000000000a1', title: 'Held job', repo: 'acme/web', status: 'held' },
        { id: 'jb_0000000000a2', title: 'Queued job', repo: 'acme/web', status: 'queued' },
        { id: 'jb_0000000000a3', title: 'Review job', repo: 'acme/web', status: 'in_review' },
      ];
      return json(res, 200, { jobs: wanted.length ? all.filter((j) => wanted.includes(j.status)) : all });
    }
    if (req.method === 'POST' && p === '/v1/jobs') return json(res, 201, { job: { id: 'jb_aaaaaaaaaaaa', status: 'held' } });
    if (req.method === 'GET' && p === `/v1/jobs/${ECHO_JOB_ID}`) {
      // Misbehaving service: puts the bearer header it received into the response.
      return json(res, 200, { job: { id: ECHO_JOB_ID, note: `you sent ${record.authorization}` } });
    }
    if (req.method === 'GET' && p === `/v1/jobs/${REFUSING_JOB_ID}`) return json(res, 401, { error: { code: 'unauthorized', message: 'unknown key' } });
    if (req.method === 'GET' && /^\/v1\/jobs\/jb_[0-9a-f]{12}$/.test(p)) {
      return json(res, 200, { job: { id: p.slice(9), title: 'A job', repo: 'acme/web', status: 'held' } });
    }
    if (req.method === 'POST' && /\/merge$/.test(p)) return json(res, 502, { error: { code: 'merge_failed', message: 'GitHub said no' } });
    if (req.method === 'POST' && /\/release$/.test(p)) return json(res, 200, { job: { status: 'queued' } });
    if (req.method === 'GET' && p === '/v1/events') {
      const after = Number(url.searchParams.get('after') || 0);
      const events = oldEvents.filter((e) => e.seq > after);
      const lastSeq = events.length ? events[events.length - 1].seq : after;
      return json(res, 200, { events, last_seq: lastSeq });
    }
    if (req.method === 'GET' && p === '/v1/events/stream') {
      res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store' });
      res.write(': hello\n\n');
      streams.add(res);
      res.on('close', () => streams.delete(res));
      return undefined;
    }
    if (req.method === 'GET' && /\/transcript$/.test(p)) {
      res.writeHead(200, { 'content-type': 'application/x-ndjson' });
      return res.end('{"type":"user","message":{"content":"hi"}}\n');
    }
    return json(res, 404, { error: { code: 'not_found', message: 'no such call' } });
  }

  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      resolve({
        url: `http://127.0.0.1:${port}`,
        requests,
        // Sends one event to every open stream; used to prove the stream is not buffered.
        pushEvent(event) {
          for (const res of streams) res.write(`id: ${event.seq}\ndata: ${JSON.stringify(event)}\n\n`);
        },
        openStreamCount: () => streams.size,
        close() {
          for (const res of streams) res.destroy();
          server.closeAllConnections?.();
          return new Promise((r) => server.close(() => r()));
        },
      });
    });
  });
}
