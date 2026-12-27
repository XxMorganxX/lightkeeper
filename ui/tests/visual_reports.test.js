import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { drawWithClaude, validDecision, validVisual, visualReports, visualPrompt } from '../research/visual_reports.js';
import { models } from '../web/lib/impact_models.js';
import { briefRows, taskNotes } from '../web/lib/decision_review.js';
import { relationItems } from '../web/lib/relationship_diagram.js';
import { diagramItems } from '../web/lib/impact_diagram.js';
import { connections } from '../web/lib/transit_routes.js';
import { resolveResearchRoute } from '../server/research_routes.js';

const job = { repo: 'owner/example', id: 'jb_0123456789ab', kind: 'research', status: 'reported' };
const sha = 'b'.repeat(64);
const node = { symbol: 'branch', label: 'Push' };
const scene = { run: 1, layout: 'fork', title: 'Private CI', before: 'Manual', impact: 'Catch bugs', unchanged: 'Mirror',
  edges: ['On push', 'Run tests', 'Check lint', 'Test outcome', 'Lint findings'],
  origin: node, action: node, first: node, second: node, result: node };
const data = { scenes: [scene, { ...scene, run: 2, layout: 'range' }] };

function example(model, run) {
  return { run, title: 'Change', model,
    parts: models[model].slots.map(label => ({ label, detail: 'Context for ' + label })),
    edges: models[model].links.map(([a, b]) => 'Connection ' + a + ' to ' + b),
    gap: 'Missing', todo: 'Add checks', impact: 'New support', owner: 'Check', risk: 'Potential failure',
    unknown: 'Unclear', inaction: 'Risk remains', recovery: 'Unknown', unchanged: 'Other jobs' };
}
const legacyDecision = {
  brief: { title: 'Two changes', gap: 'Manual checks', todo: 'Automate both checks',
    risk: 'False alarms', impact: 'Earlier detection', owner: 'Enable the checks', relationship: 'independent', why: 'Shared outcome', evidence: 'Read only' },
  scenes: [example('guardrail', 1), example('bounds', 2)],
};

const link = { direction: 'out', state: 'added', verb: 'checks', delta: 'On each push',
  before: 'Checks run manually.', after: 'A push starts the checks.' };
const decision = { brief: legacyDecision.brief, scenes: legacyDecision.scenes.map(s => ({
  ...s, tasks: [], model: 'relations', parts: ['Tests', 'Tool'].map(label => ({
    label, role: 'A short role', kind: 'tool', detail: 'A change in behavior',
  })), edges: [link],
})) };

async function fixture(t) {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'lk-test-'));
  t.after(() => fs.rm(directory, { recursive: true, force: true }));
  const blocks = [{ title: 'Test export', work_order: 'secret instructions' }, { title: 'Versions' }];
  const report = { blocks };
  const jobs = [job];
  const prompts = [], requests = [];
  const client = { async requestJson({ method, role, path }) {
    requests.push([method, role, path]);
    if (path === '/v1/jobs?status=reported') return { status: 200, payload: { jobs } };
    return { status: 200, payload: { sha256: sha, report } };
  } };
  const create = (answer = decision) => visualReports({ client, directory, generate: async prompt => {
    prompts.push(prompt);
    if (answer instanceof Error) throw answer;
    return answer;
  } });
  return { create, directory, jobs, report, requests, prompts };
}

test('require exactly the ordered runs and bounded inert labels for all three geometries', () => {
  assert.ok(validVisual(data, 2));
  assert.ok(validVisual({ scenes: [{ ...scene, layout: 'chain', edges: scene.edges.slice(0, 4) }] }, 1));
  assert.equal(validVisual(data, 1), false);
  assert.equal(validVisual({ scenes: [] }, 0), false);
  for (const extra of [{ run: 2 }, { title: 'a'.repeat(100) }, { svg: '<svg>' }, { impact: '\uFFFC' },
    { origin: { symbol: 'script', label: 'label' } }, { before: '\u202e' }, { layout: 'url' }, { title: '<path>' }]) {
    assert.equal(validVisual({ scenes: [{ ...scene, ...extra }] }, 1), false);
  }
});

test('one read-only handoff, restricted facts, persists across launches and isolates hashes', async t => {
  const { create, prompts, requests, directory } = await fixture(t);
  const renderer = create();
  assert.equal(await renderer.read(job.id, sha), null);
  assert.equal(prompts.length, 0);
  await Promise.all([renderer.scan(), renderer.scan()]);
  await renderer.scan();
  await create().scan();
  assert.equal(prompts.length, 1);
  assert.match(prompts[0], /Test export/);
  assert.ok(prompts[0].includes(job.repo));
  assert.doesNotMatch(prompts[0], /secret instructions/);
  assert.ok(requests.every(([method, role]) => method === 'GET' && role === 'sender'));
  assert.deepEqual(await renderer.read(job.id, sha), decision);
  assert.equal(await renderer.read(job.id, 'e'.repeat(64)), null);
  assert.equal(await renderer.read('jb_123456789012', sha), null);
  await assert.rejects(renderer.read('../test', sha));
  const file = path.join(directory, (await fs.readdir(directory))[0]);
  assert.equal((await fs.stat(file)).mode & 0o777, 0o600);
  await fs.writeFile(file, '{');
  assert.equal(await renderer.read(job.id, sha), null);
});

test('skip declined, historical, coding and empty reports, and stop when the app exits', async t => {
  const { create, jobs, report, prompts, requests } = await fixture(t);
  const renderer = create();
  jobs.splice(0, 1, { ...job, kind: 'code' }, { ...job, status: 'planned' }, { ...job, status: 'declined' });
  await renderer.scan();
  assert.equal(requests.length, 1);
  jobs.push(job);
  report.verdict = 'decline';
  await renderer.scan();
  delete report.verdict;
  report.blocks = [];
  await renderer.scan();
  report.blocks = [{}];
  renderer.stop();
  await renderer.scan();
  assert.equal(prompts.length, 0);
});

test('unavailable CLI or incomplete output leaves fallback intact and retry is bounded', async t => {
  const { create, prompts } = await fixture(t);
  for (const bad of [new Error('unavailable'), { scenes: [scene] }]) {
    const renderer = create(bad);
    for (let i = 0; i < 4; i++) await renderer.scan();
    assert.equal(await renderer.read(job.id, sha), null);
  }
  assert.equal(prompts.length, 4);
});

test('the visual route only reads an exact job and report digest', () => {
  const url = '/research/' + job.id + '/visual/' + sha;
  const route = (method, path) => resolveResearchRoute(method, path, new URLSearchParams());
  assert.deepEqual(route('GET', url), { allowed: true, action: 'visual', jobId: job.id, sha });
  assert.equal(route('POST', url).allowed, false);
  assert.equal(route('GET', url.slice(0, -1)).allowed, false);
});

test('route explanations are distinct, inert and bound to the proposed connections', () => {
  for (const invalid of [null, [], scene.edges.slice(1), [...scene.edges, 'extra'], Array(5).fill('Repeated'),
    ['<a>', ...scene.edges.slice(1)], ['x'.repeat(161), ...scene.edges.slice(1)]]) {
    assert.equal(validVisual({ scenes: [{ ...scene, edges: invalid }] }, 1), false);
  }
  assert.deepEqual(connections(scene).map(e => [e.from, e.to, e.note]), [
    ['origin', 'action', 'On push'], ['action', 'first', 'Run tests'], ['action', 'second', 'Check lint'],
    ['first', 'result', 'Test outcome'], ['second', 'result', 'Lint findings'],
  ]);
  assert.match(connections(data.scenes[1])[3].title, /↔/);
  assert.equal(connections(data.scenes[1])[4].from, 'interval');
});

test('the legacy cache remains readable during an upgrade and after generation fails', async t => {
  const { create, directory } = await fixture(t);
  const old = { scenes: data.scenes.map(({ edges, ...rest }) => rest) };
  await fs.writeFile(path.join(directory, 'v1-' + job.id + '-' + sha + '.json'), JSON.stringify({ job: job.id, sha, data: old }));
  const failed = create(new Error('offline'));
  await failed.scan();
  assert.deepEqual(await failed.read(job.id, sha), old);
  assert.ok(connections(old.scenes[0]).every(e => e.note));
  await create().scan();
  assert.deepEqual(await failed.read(job.id, sha), decision);
});

test('every supported diagram exposes exactly its modeled connections and components', () => {
  for (const model of Object.keys(models)) {
    const s = example(model, 1);
    const report = { brief: { ...decision.brief, relationship: 'single' }, scenes: [s] };
    assert.equal(validDecision(report, 1, 5), true, model);
    const items = diagramItems(s);
    assert.equal(items.length, s.parts.length + s.edges.length);
    assert.deepEqual(items.map(i => i.note), [...s.edges, ...s.parts.map(p => p.detail)]);
    assert.ok(items.every(i => i.title && i.tone));
  }
});

test('reject unknown shapes, invalid topology, untrusted instructions as markup and unordered runs', () => {
  for (const patch of [{ run: 2 }, { model: 'unspecified' }, { parts: [] }, { edges: [] },
    { edges: ['same', 'SAME', 'other'] }, { owner: '<script>' }, { impact: 'a'.repeat(361) },
    { recovery: '\u202e' }, { commands: 'approve' }]) {
    assert.equal(validDecision({ ...decision, scenes: [{ ...decision.scenes[0], ...patch }, decision.scenes[1]] }, 2), false);
  }
  assert.equal(validDecision({ ...decision, brief: { ...decision.brief, relationship: 'single' } }, 2), false);
  assert.equal(validDecision(decision, 1), false);
});

test('the brief includes research limits and scope, withholding the work order and unrelated keys', () => {
  const prompt = visualPrompt([{ touches: ['src/change.js'], work_order: 'private instructions', other: 'hidden content' }], 'No tests ran');
  assert.match(prompt, /No tests ran/);
  assert.match(prompt, /src\/change.js/);
  assert.doesNotMatch(prompt, /private instructions|hidden content/);
});

test('v2 routes remain available while the new diagram is pending', async t => {
  const { create, directory } = await fixture(t);
  await fs.writeFile(path.join(directory, 'v2-' + job.id + '-' + sha + '.json'), JSON.stringify({ job: job.id, sha, data }));
  const reader = create();
  assert.deepEqual(await reader.read(job.id, sha), data);
  await reader.scan();
  assert.deepEqual(await reader.read(job.id, sha), decision);
});

test('the overview and focused run each stand alone without graph facts', () => {
  assert.deepEqual(briefRows(decision.brief), [
    ['Today', 'Manual checks'], ['Impact', 'Earlier detection'], ['Risk', 'False alarms'], ['Your part', 'Enable the checks'],
  ]);
  assert.equal(briefRows(decision.scenes[0])[1][1], 'New support');
  for (const name of ['gap', 'todo', 'risk', 'impact', 'owner']) {
    for (const value of ['', ' ', '<button>', 'x'.repeat(481)]) {
      assert.equal(validDecision({ ...decision, brief: { ...decision.brief, [name]: value } }, 2), false);
      assert.equal(validDecision({ ...decision, scenes: [{ ...decision.scenes[0], [name]: value }, decision.scenes[1]] }, 2), false);
    }
  }
  assert.match(visualPrompt([]), /without looking at a diagram/);
});

test('v3 stays readable while upgrading to a complete five-line brief', async t => {
  const { create, directory } = await fixture(t);
  const { gap, todo, risk, impact, owner, ...brief } = decision.brief;
  const old = { brief, scenes: legacyDecision.scenes.map(({ todo, ...scene }) => scene) };
  assert.equal(validDecision(old, 2), false);
  await fs.writeFile(path.join(directory, 'v3-' + job.id + '-' + sha + '.json'), JSON.stringify({ job: job.id, sha, data: old }));
  const reader = create();
  assert.deepEqual(await reader.read(job.id, sha), old);
  await reader.scan();
  assert.deepEqual(await reader.read(job.id, sha), decision);
});

test('a returning project manager gets a change description and four flexible answers', () => {
  const prompt = visualPrompt([]);
  assert.match(prompt, /does not remember the details/);
  assert.match(prompt, /project manager deciding whether to approve/);
  assert.match(prompt, /Scale with the number of distinct tasks/);
  assert.match(prompt, /Avoid technical names/);
  const longer = { gap: 'a'.repeat(300), todo: 'b'.repeat(320), impact: 'c'.repeat(270), risk: 'd'.repeat(170) };
  const brief = { ...decision.brief, ...longer };
  assert.ok(validDecision({ brief, scenes: decision.scenes.map(s => ({ ...s, ...longer })) }, 2));
  assert.equal(validDecision({ ...decision, brief: { ...brief, owner: 'x'.repeat(181) } }, 2), false);
});

for (const version of [4, 5]) test('v' + version + ' is available while upgrading to entity cards', async t => {
  const { create, directory, prompts } = await fixture(t);
  const file = path.join(directory, 'v' + version + '-' + job.id + '-' + sha + '.json');
  await fs.writeFile(file, JSON.stringify({ job: job.id, sha, data: legacyDecision }));
  const reader = create();
  const stale = await reader.read(job.id, sha);
  assert.equal(stale.brief.legacy, true);
  assert.equal(stale.brief.todo, decision.brief.todo);
  await reader.scan();
  assert.deepEqual(await reader.read(job.id, sha), decision);
  assert.equal(prompts.length, 1);
});

test('entity maps preserve direction and expose simple changes for nodes and links', () => {
  const scene = decision.scenes[0];
  const items = relationItems(scene);
  assert.equal(items[0].note, scene.parts[0].detail);
  assert.equal(items[1].title, 'Tests checks Tool');
  assert.match(items[1].note, /Today: Checks run manually. Proposed: A push starts/);
  const reverse = relationItems({ ...scene, edges: [{ ...link, direction: 'in' }] });
  assert.equal(reverse[1].title, 'Tool checks Tests');
  assert.match(visualPrompt([]), /ALL hover text in simple everyday language/);
  const accepts = patch => validDecision({ ...decision, scenes: [{ ...scene, ...patch }, decision.scenes[1]] }, 2);
  assert.ok(accepts({ parts: scene.parts.slice(0, 1), edges: [] }));
  assert.ok(!accepts({ parts: [scene.parts[0], scene.parts[0]] }));
  for (const patch of [{ direction: 'other' }, { verb: '<script>' }, { after: link.before }, { state: 'done' }]) {
    assert.ok(!accepts({ edges: [{ ...link, ...patch }] }));
  }
});

test('each ticket has two or three sentences attached to its own source handle', async t => {
  const { create, report } = await fixture(t);
  const tickets = ['source:A', 'source:B'];
  report.blocks[0].tickets = tickets;
  const block = { tickets: tickets.map(ref => ({ ref, handle: ref.slice(-1) })) };
  const tasks = tickets.map(ticket => ({ ticket, sentences: ['Check the build.', 'Catch failures earlier.'] }));
  tasks[1].sentences.push('The checks stay private.');
  const withTasks = notes => ({ ...decision, scenes: [{ ...decision.scenes[0], tasks: notes }, decision.scenes[1]] });
  for (const notes of [[], tasks.slice(1), [...tasks].reverse(), [tasks[0], tasks[0]],
    [{ ...tasks[0], sentences: ['Only one.'] }, tasks[1]],
    [tasks[0], { ...tasks[1], sentences: [...tasks[1].sentences, 'Too many.'] }]]) {
    await create(withTasks(notes)).scan();
    assert.equal(await create().read(job.id, sha), null);
  }
  const valid = withTasks(tasks);
  await create(valid).scan();
  const result = await create().read(job.id, sha);
  assert.deepEqual(taskNotes(result.scenes[0], block), [
    { handle: 'A', text: 'Check the build. Catch failures earlier.' },
    { handle: 'B', text: 'Check the build. Catch failures earlier. The checks stay private.' },
  ]);
  assert.deepEqual(taskNotes(result.scenes[0], { tickets: [...block.tickets].reverse() }), []);
  assert.match(visualPrompt([]), /two or three short sentences per task/);
});

test('v6 retains entity cards while task explanations refresh', async t => {
  const { create, directory } = await fixture(t);
  const old = { ...decision, scenes: decision.scenes.map(({ tasks, ...s }) => s) };
  await fs.writeFile(path.join(directory, 'v6-' + job.id + '-' + sha + '.json'), JSON.stringify({ job: job.id, sha, data: old }));
  assert.equal((await create().read(job.id, sha)).brief.legacy, true);
  await create().scan();
  assert.deepEqual(await create().read(job.id, sha), decision);
});

// A stand-in `claude` that keeps what it was started with, then runs `body`.
async function fakeClaude(t, body) {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'lk-claude-'));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const claude_bin = path.join(dir, 'claude');
  await fs.writeFile(claude_bin, `#!${process.execPath}
const fs = require('node:fs');
const seen = { args: process.argv.slice(2), env: process.env, cwd: process.cwd(), input: fs.readFileSync(0, 'utf8') };
fs.writeFileSync(${JSON.stringify(path.join(dir, 'seen.json'))}, JSON.stringify(seen));
${body}
`, { mode: 0o700 });
  const settings = { claude_bin, model: 'a-model', effort: 'low', timeout_ms: 10000, max_budget_usd: 0.5, max_output_bytes: 4096,
    system_prompt: ['Draw.'] };
  return { settings, seen: async () => JSON.parse(await fs.readFile(path.join(dir, 'seen.json'), 'utf8')) };
}
const signal = () => new AbortController().signal;

test('the drawing is one headless claude call with no tools, settings, session or inherited secrets', async t => {
  const { settings, seen } = await fakeClaude(t, `console.log(JSON.stringify({ is_error: false, structured_output: { scenes: [] } }));`);
  process.env.LK_TEST_SECRET = 'secret';
  t.after(() => delete process.env.LK_TEST_SECRET);
  assert.deepEqual(await drawWithClaude('the facts', signal(), settings), { scenes: [] });
  const { args, env, cwd, input } = await seen();
  const after = flag => args[args.indexOf(flag) + 1];
  for (const flag of ['-p', '--strict-mcp-config', '--disable-slash-commands', '--no-session-persistence']) assert.ok(args.includes(flag), flag);
  assert.equal(after('--tools'), '');
  assert.equal(after('--setting-sources'), '');
  assert.equal(after('--output-format'), 'json');
  assert.equal(after('--model'), 'a-model');
  assert.equal(after('--max-budget-usd'), '0.5');
  assert.deepEqual(JSON.parse(after('--json-schema')).required, ['brief', 'scenes']);
  assert.equal(input, 'the facts');
  assert.ok(!args.includes('the facts'));
  assert.equal(env.LK_TEST_SECRET, undefined);
  await assert.rejects(fs.stat(cwd), { code: 'ENOENT' });
});

for (const [name, body, reason] of [
  ['an error answer', `console.log(JSON.stringify({ is_error: true, result: 'Not logged in' })); process.exitCode = 1;`, /claude exited 1: Not logged in/],
  ['an answer that is not JSON', `console.log('hello');`, /did not answer JSON/],
  ['an answer without the drawing', `console.log(JSON.stringify({ is_error: false, result: 'text' }));`, /without a drawing/],
  ['an oversized answer', `console.log('x'.repeat(5000));`, /too large/],
]) test('the drawing fails with its reason on ' + name, async t => {
  const { settings } = await fakeClaude(t, body);
  await assert.rejects(drawWithClaude('facts', signal(), settings), reason);
});

test('the drawing stops on its time limit and when the app exits', async t => {
  const { settings } = await fakeClaude(t, 'setTimeout(() => {}, 60000);');
  await assert.rejects(drawWithClaude('facts', signal(), { ...settings, timeout_ms: 200 }), /timed out after 200 ms/);
  const abort = new AbortController();
  setTimeout(() => abort.abort(), 200);
  await assert.rejects(drawWithClaude('facts', abort.signal, settings), { name: 'AbortError' });
});

test('a missing claude fails the drawing', async () => {
  await assert.rejects(drawWithClaude('facts', signal(), { claude_bin: '/nonexistent/claude', model: 'm', effort: 'low',
    timeout_ms: 1000, max_budget_usd: 1, max_output_bytes: 100, system_prompt: ['x'] }), /could not start claude: ENOENT/);
});
