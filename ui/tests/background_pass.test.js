// Triage and the proposer say how each pass went, and saying it never breaks a pass.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { tellPass } from '../server/background_pass.js';
import { createServiceClient } from '../server/service_client.js';

async function tell(answer, problem) {
  const calls = [];
  const lines = [];
  const client = { request: async (call) => { calls.push(call); if (answer instanceof Error) throw answer; return { status: answer }; } };
  await tellPass({ client, role: 'triager', everySeconds: 60, problem, log: (line) => lines.push(line) });
  return { body: JSON.parse(calls[0].body), role: calls[0].role, lines };
}

test('a pass that worked says so and one that did not says why', async () => {
  assert.deepEqual(await tell(200), { body: { every_seconds: 60 }, role: 'triager', lines: [] });
  assert.deepEqual((await tell(200, 'could not list jobs')).body, { every_seconds: 60, problem: 'could not list jobs' });
});

test('an older service is no trouble and no answer is only logged', async () => {
  assert.deepEqual((await tell(404)).lines, []);
  assert.match((await tell(503)).lines[0], /status 503/);
  assert.match((await tell(new Error('refused'))).lines[0], /refused/);
});

test('the real client sends what was said', async () => {
  const seen = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.on('data', (part) => { body += part; }).on('end', () => { seen.push([req.method, req.url, body]); res.end('{}'); });
  });
  await new Promise((ready) => server.listen(0, '127.0.0.1', ready));
  const client = createServiceClient({ service: `http://127.0.0.1:${server.address().port}`, timeoutMs: 2000, keys: { keyFor: () => 'a'.repeat(40) } });
  const lines = [];
  await tellPass({ client, role: 'triager', everySeconds: 60, problem: 'x', log: (line) => lines.push(line) });
  server.closeAllConnections();
  server.close();
  assert.deepEqual([lines, seen], [[], [['POST', '/v1/background_passes', '{"every_seconds":60,"problem":"x"}']]]);
});
