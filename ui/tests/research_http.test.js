// What the real UI server does with tasks (SPEC, Research, plans and checks; Discussions; Sources and
// connectors), with a stand-in queue service:
// Research now, opening a discussion, and the presses on tasks and plans that go on under /api as they are.
import { test, before, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { start } from '../server.js';
import { trackerTasks } from './service_tasks.js';

const APPROVER_KEY = 'lk_' + 'a1'.repeat(32);
const SENDER_KEY = 'lk_' + 'b2'.repeat(32);
const SESSION_HEADER = 'x-lightkeeper-session';
const SHA = 'c'.repeat(64);
const baseConfig = JSON.parse(fs.readFileSync(new URL('../config.json', import.meta.url), 'utf8'));

let service;
let ui;
let cookie;
let sessionKey;
let jobs = [];
let report = null;
const serviceRequests = [];
let nextId = 0;
let dropRelease = false;

function listen(handler) {
  return new Promise((resolve) => {
    const server = http.createServer(handler);
    server.listen(0, '127.0.0.1', () => resolve({ server, url: `http://127.0.0.1:${server.address().port}` }));
  });
}

function request({ method = 'GET', path: p, headers = {}, body }) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port: ui.port, method, path: p, headers: { host: `127.0.0.1:${ui.port}`, ...headers } }, (res) => {
      let data = '';
      res.setEncoding('utf8');
      res.on('data', (c) => { data += c; });
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: data, json: () => JSON.parse(data) }));
    });
    req.on('error', reject);
    if (body !== undefined) req.write(body);
    req.end();
  });
}

function authed(opts) {
  const ownOrigin = ['GET', 'HEAD'].includes(opts.method || 'GET') ? {} : { origin: `http://127.0.0.1:${ui.port}` };
  return request({ ...opts, headers: { cookie, [SESSION_HEADER]: sessionKey, ...ownOrigin, ...(opts.headers || {}) } });
}

const post = (p, body) => authed({ method: 'POST', path: p, headers: { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) });
const researchNow = (body) => post('/research', body);
const serviceCalls = (pattern) => serviceRequests.filter((r) => pattern.test(`${r.method} ${r.url}`));

before(async () => {
  service = await listen((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      serviceRequests.push({ method: req.method, url: req.url, authorization: req.headers.authorization, body });
      res.setHeader('content-type', 'application/json');
      const send = (status, payload) => { res.statusCode = status; res.end(JSON.stringify(payload)); };
      const { method, url } = req;
      if (method === 'GET' && url === '/v1/jobs') return send(200, { jobs });
      if (method === 'GET' && url === '/v1/sources/tasks') return send(200, { tasks: trackerTasks() });
      if (method === 'POST' && url === '/v1/jobs') {
        const job = { id: `jb_${String(++nextId).padStart(12, '0')}`, status: 'held', ...JSON.parse(body) };
        jobs.unshift(job);
        return send(201, { job });
      }
      if (method === 'GET' && url === '/v1/scout_tasks/2/order') return send(200, { task_ref: 'scouts:SC-2', repo: 'acme/admin', title: 'Fix it', prompt: '# Fix it' });
      if (method === 'POST' && url === '/v1/discussions') return send(201, { discussion: { n: 3 } });
      if (method === 'POST' && url === '/v1/sources/task-tracker/tasks/ITEM-70/approve') return send(409, { error: { code: 'task_changed', message: 'The task ITEM-70 changed since you read it. Read it again, then decide.' } });
      if (method === 'GET' && url.startsWith('/v1/events?')) return send(200, { events: [] });
      if (method === 'GET' && url === '/v1/research/watches') return send(200, { watches: [{ id: 1, repo: 'acme/admin', topic: 'The admin page', added_by: 'ui-approver', added_at: 1 }], auto_daily_max: 3 });
      if (method === 'POST' && url === '/v1/research/watches') return send(201, { watch: { id: 2, ...JSON.parse(body) } });
      if (method === 'POST' && url === '/v1/research/watches/2/remove') return send(200, { watch: { id: 2 } });
      const m = /^\/v1\/jobs\/(jb_[0-9a-f]{12})(\/[a-z_]+)?(\?.*)?$/.exec(url);
      const job = m && jobs.find((j) => j.id === m[1]);
      if (!job) return send(404, { error: { code: 'not_found', message: 'no' } });
      const action = m[2] || '';
      if (method === 'GET' && action === '') return send(200, { job });
      if (method === 'POST' && action === '/release') {
        job.status = 'queued';
        if (dropRelease) return res.socket.destroy(); // Done, and the answer is lost.
        return send(200, { job });
      }
      if (method === 'GET' && action === '/research_report') return report ? send(200, { report, attempt: 1, sha256: SHA, stored_at: 1 }) : send(404, { error: { code: 'report_not_found', message: 'none' } });
      if (method === 'POST' && action === '/approve_plan') {
        job.status = 'planned';
        return send(200, { job, jobs: report.blocks.map((b, i) => ({ id: `jb_00000000b00${i + 1}`, status: 'queued', ticket_refs: b.tickets })) });
      }
      return send(404, { error: { code: 'not_found', message: 'no such call' } });
    });
  });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-research-'));
  const keyFile = (name, variable, value) => {
    const file = path.join(dir, `${name}.env`);
    fs.writeFileSync(file, `${variable}=${value}\n`, { mode: 0o600 });
    return file;
  };
  const config = {
    ...baseConfig,
    service: service.url,
    ui_port: 0,
    approver_key_file: keyFile('ui-approver', 'LIGHTKEEPER_KEY', APPROVER_KEY),
    sender_key_file: keyFile('ui-sender', 'LIGHTKEEPER_KEY', SENDER_KEY),
    refusal_log_file: path.join(dir, 'ui', 'refusals.jsonl'),
  };
  ui = await start({ config, log: () => {} });
  const entry = new URL(ui.entryUrl);
  sessionKey = new URLSearchParams(entry.hash.slice(1)).get('s');
  const res = await request({ path: `${entry.pathname}${entry.search}` });
  cookie = res.headers['set-cookie'][0].split(';')[0];
});

after(async () => {
  await ui.close();
  service.server.close();
});

beforeEach(() => {
  jobs = [];
  report = null;
  serviceRequests.length = 0;
});

// ---- Research now

test('research_now_builds_the_order_adds_it_as_sender_and_releases_it_as_approver', async () => {
  const res = await researchNow({ repo: 'acme/admin', topic: 'The admin page' });
  assert.equal(res.status, 201);
  const answer = res.json();
  assert.equal(answer.released, true);
  assert.equal(answer.job.status, 'queued');
  const [added] = serviceCalls(/^POST \/v1\/jobs$/);
  assert.equal(added.authorization, `Bearer ${SENDER_KEY}`);
  const job = JSON.parse(added.body);
  assert.equal(job.kind, 'research');
  assert.deepEqual(job.ticket_refs, ['task-tracker:ITEM-38', 'task-tracker:ITEM-55', 'task-tracker:ITEM-63', 'task-tracker:ITEM-70']);
  const [released] = serviceCalls(/\/release$/);
  assert.equal(released.authorization, `Bearer ${APPROVER_KEY}`);
});

test('research_now_for_a_repo_with_nothing_plannable_adds_nothing', async () => {
  const res = await researchNow({ repo: 'client/portal', topic: 'Portal' });
  assert.equal(res.status, 409);
  assert.equal(res.json().error.code, 'no_plannable_tasks');
  assert.equal(serviceCalls(/^POST/).length, 0);
});

test('research_now_refuses_a_bad_repo_topic_or_body', async () => {
  assert.equal((await researchNow({ repo: 'not a slug', topic: 'x' })).json().error.code, 'bad_repo');
  assert.equal((await researchNow({ repo: 'acme/admin', topic: '' })).json().error.code, 'bad_topic');
  assert.equal((await authed({ method: 'POST', path: '/research', body: '[1]' })).status, 400);
  assert.equal(serviceCalls(/^POST/).length, 0);
});

test('research_calls_need_the_session_key_and_own_origin', async () => {
  assert.equal((await request({ method: 'POST', path: '/research', headers: { origin: `http://127.0.0.1:${ui.port}` } })).status, 401);
  const res = await authed({ method: 'POST', path: '/research', headers: { origin: 'http://evil.example' }, body: '{}' });
  assert.equal(res.status, 403);
  assert.equal((await authed({ path: '/research' })).status, 405);
  assert.equal(serviceRequests.length, 0);
});

test('a_topic_that_is_being_researched_is_not_started_twice', async () => {
  const answers = await Promise.all([1, 2].map(() => researchNow({ repo: 'acme/admin', topic: 'The admin page' })));
  assert.deepEqual(answers.map((res) => res.status).sort(), [201, 409]);
  assert.equal(serviceCalls(/^POST \/v1\/jobs$/).length, 1);
});

test('a_research_job_cannot_be_added_through_api', async () => {
  const res = await authed({ method: 'POST', path: '/api/v1/jobs', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ kind: 'research', repo: 'acme/admin', ticket_refs: ['task-tracker:ITEM-70'] }) });
  assert.equal(res.status, 403);
  assert.equal(res.json().error.code, 'research_through_api_refused');
  assert.equal(serviceCalls(/^POST \/v1\/jobs$/).length, 0);
});

// ---- Decisions, passed on as they are: the service does each in one act

const RESEARCH = () => ({ id: 'jb_00000000e0a1', kind: 'research', status: 'reported', repo: 'acme/admin', ticket_refs: ['task-tracker:ITEM-55', 'task-tracker:ITEM-70'], attempt: 1 });
const PLAN = { summary: 'Two blocks.', left_out: [], blocks: [
  { title: 'Panel light', tickets: ['task-tracker:ITEM-55'] },
  { title: 'Sync time', tickets: ['task-tracker:ITEM-70'] },
] };

test('approve_plan_sends_the_report_that_was_read_and_the_picked_details_and_nothing_else_is_called', async () => {
  jobs = [RESEARCH()];
  report = PLAN;
  const res = await post(`/api/v1/jobs/${jobs[0].id}/approve_plan`, { sha256: SHA, details: [4] });
  assert.equal(res.status, 200);
  assert.equal(res.json().jobs.length, 2);
  assert.deepEqual(serviceRequests.map(({ method, url, authorization, body }) => [method, url, authorization, JSON.parse(body)]),
    [['POST', '/v1/jobs/jb_00000000e0a1/approve_plan', `Bearer ${APPROVER_KEY}`, { sha256: SHA, details: [4] }]]);
});

test('a_task_that_changed_since_it_was_read_is_refused_in_the_services_own_words', async () => {
  const res = await post('/api/v1/sources/task-tracker/tasks/ITEM-70/approve', { revision: 'a'.repeat(64) });
  assert.equal(res.status, 409);
  assert.deepEqual(res.json().error, { code: 'task_changed', message: 'The task ITEM-70 changed since you read it. Read it again, then decide.' });
  assert.equal(serviceRequests[0].authorization, `Bearer ${APPROVER_KEY}`);
  assert.deepEqual(JSON.parse(serviceRequests[0].body), { revision: 'a'.repeat(64) });
});

test('the_old_calls_that_acted_in_a_source_are_gone', async () => {
  for (const path of ['/sources', '/sources/task-tracker/tasks', '/trash']) assert.equal((await authed({ path })).status, 404, path);
  assert.equal((await post(`/research/${RESEARCH().id}/approve`, { sha256: SHA })).status, 404);
  assert.equal(serviceRequests.length, 0);
});

// ---- Discussions (SPEC, Discussions)

test('a_discussion_is_about_what_the_page_names_and_never_about_text_of_its_own', async () => {
  const about = async (asked) => {
    serviceRequests.length = 0;
    assert.equal((await post('/discussions', { title: 'x', text: 'mine', ...asked })).status, 201, JSON.stringify(asked));
    return JSON.parse(serviceCalls(/^POST \/v1\/discussions$/)[0].body);
  };
  assert.deepEqual(await about({ task: 'task-tracker:ITEM-70' }), { task_ref: 'task-tracker:ITEM-70' });
  assert.deepEqual(await about({ job: 'jb_00000000e0a1' }), { job_id: 'jb_00000000e0a1' });
  assert.deepEqual(await about({ proposal: 2 }), { task_ref: 'scouts:SC-2', repo: 'acme/admin', title: 'Fix it', text: '# Fix it' });
  const project = await about({ repo: 'acme/api' });
  assert.deepEqual(project, { repo: 'acme/api', text: '- task-tracker:ITEM-58 (can start): Cache the price list behind the product page' });
  serviceRequests.length = 0;
  for (const asked of [{}, { proposal: '2' }, { proposal: 0 }, { job: 'nothing' }]) assert.equal((await post('/discussions', asked)).status, 404, JSON.stringify(asked));
  assert.equal(serviceRequests.length, 0);
});

// ---- Reports and watches, forwarded

test('the_report_and_watches_are_read_and_kept_with_the_approver_key', async () => {
  jobs = [RESEARCH()];
  report = PLAN;
  const read = await authed({ path: `/api/v1/jobs/${jobs[0].id}/research_report?attempt=1` });
  assert.equal(read.status, 200);
  assert.equal(read.json().sha256, SHA);
  assert.equal((await authed({ path: '/api/v1/research/watches' })).json().auto_daily_max, 3);
  const added = await authed({ method: 'POST', path: '/api/v1/research/watches', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ repo: 'acme/admin', topic: 'Panel' }) });
  assert.equal(added.status, 201);
  assert.equal((await authed({ method: 'POST', path: '/api/v1/research/watches/2/remove', body: '{}' })).status, 200);
  for (const call of serviceRequests) assert.equal(call.authorization, `Bearer ${APPROVER_KEY}`);
});

test('local visuals need both session credentials and do not forward to the service', async () => {
  const path = '/research/jb_0123456789ab/visual/' + SHA;
  assert.equal((await request({ path, headers: { cookie } })).status, 401);
  assert.equal((await request({ path, headers: { [SESSION_HEADER]: sessionKey } })).status, 401);
  const result = await authed({ path });
  assert.equal(result.status, 200);
  assert.deepEqual(result.json(), { scenes: null });
  assert.equal(serviceRequests.length, 0);
});

test('a release whose answer was lost is read from the job, and never sent twice', async () => {
  dropRelease = true;
  try {
    const res = await researchNow({ repo: 'acme/admin', topic: 'The admin page' });
    assert.equal(res.status, 201, res.body);
    assert.equal(res.json().released, true);
    assert.equal(res.json().job.status, 'queued');
    assert.equal(serviceCalls(/^POST \/v1\/jobs\/jb_\d+\/release$/).length, 1);
  } finally {
    dropRelease = false;
  }
});
