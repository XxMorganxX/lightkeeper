// The Activity page as it is used: rows that open, a project's own page, and a scout run's transcript.
import test from 'node:test';
import assert from 'node:assert/strict';
import './tiny_dom.js';
import { byId } from '../web/lib/dom.js';
import { createActivityPage } from '../web/lib/activity_page.js';

const now = Math.floor(Date.now() / 1000);
const job = (id, status, extra = {}) => ({ id, title: id, status, updated_at: now - 60, repo: 'octo/web', ...extra });
const session = { n: 1, project: 'web', accepted: ['SC-1'], refused: [{ title: 'Rewrite it', reason: 'too large' }], summary: 'Looked.', transcript_bytes: 10 };
const scout = { id: 'sr_0123456789ab', agent_name: 'Project scout', machine: 'buildbox', status: 'done', project: 'octo/web', intentions: ['security'], requested_at: now - 90, started_at: now - 90, ended_at: now - 30, note: null, sessions: [session] };
const all = node => [node, ...node.childNodes.flatMap(all)];
const list = byId('activity-list');
const find = match => all(list).filter(match);
const click = node => { for (const listener of node.listeners.click) listener(); };
const settle = () => new Promise(resolve => setTimeout(resolve, 5));

function setUp(extra = {}) {
  list.replaceChildren();
  const asked = [];
  const input = { tasks: [], jobs: [job('jb_1', 'merged'), job('jb_2', 'failed', { updated_at: now - 14 * 86400 })], eventsByJob: new Map(), now, watches: [], researchEvents: [], proposalsShown: 20, ready: true,
    registry: [{ repo: 'octo/web', name: 'Web', folder: 'web', next_look_at: null }], intentionName: () => 'Security', ...extra };
  const page = createActivityPage({ defaultDays: 7, onError: err => { throw err; }, read: () => input,
    api: { scoutRuns: async of => { asked.push(of?.project); return [structuredClone(scout)]; },
      scoutTranscript: async () => '{"type":"user","message":{"content":"Look."}}\n{"type":"assistant","message":{"content":[{"type":"tool_use","id":"t","name":"Read","input":{"file_path":"a.js"}}]}}\n{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"t","content":"the file"}]}}' } });
  return { page, asked, input };
}

test('a row opens to its tasks and runs, and stays open when the page is drawn again', async () => {
  const { page } = setUp();
  page.route({});
  await page.load();
  assert.doesNotMatch(list.textContent, /jb_1/);
  const row = () => find(node => node.nodeName === 'BUTTON')[0];
  click(row());
  assert.match(list.textContent, /Nothing open.*Security scout.*jb_1/);
  assert.doesNotMatch(list.textContent, /jb_2/);
  const before = row();
  page.draw();
  assert.equal(row(), before);
  assert.equal(row().getAttribute('aria-expanded'), 'true');
  assert.ok(find(node => node.nodeName === 'A').some(node => node.getAttribute('href') === '#activity=Web'));
});

test('nothing on the page starts, stops or approves anything', async () => {
  const { page } = setUp({ jobs: [job('jb_1', 'held'), job('jb_2', 'running'), job('jb_3', 'reported', { kind: 'research' })] });
  page.route({ project: 'Web' });
  await page.load();
  assert.deepEqual(find(node => node.nodeName === 'BUTTON').map(node => node.textContent), ['Transcript']);
});

test('a project page reads that project runs and shows its whole range', async () => {
  const { page, asked } = setUp();
  page.route({ project: 'octo/web', days: 'all' });
  await page.load();
  assert.deepEqual(asked, [undefined, 'octo/web']);
  assert.equal(byId('activity-title').textContent, 'Web');
  assert.match(list.textContent, /How often it runs/);
  assert.match(list.textContent, /jb_2/);
  assert.equal(byId('activity-settings').getAttribute('href'), '#scouts?project=octo%2Fweb');
});

test('a link to one scout run opens it, with what was refused and its transcript', async () => {
  const { page } = setUp();
  page.route({ project: 'octo/web', run: scout.id });
  await page.load();
  const run = find(node => node.nodeName === 'DETAILS')[0];
  assert.equal(run.getAttribute('open'), '');
  assert.match(run.textContent, /Refused "Rewrite it": too large\./);
  click(find(node => node.nodeName === 'BUTTON' && node.textContent === 'Transcript')[0]);
  await settle();
  assert.match(list.textContent, /Read \{"file_path":"a\.js"\}/);
  assert.match(list.textContent, /Got the file/);
  click(find(node => node.nodeName === 'BUTTON' && node.textContent === 'Hide transcript')[0]);
  assert.doesNotMatch(list.textContent, /Got the file/);
});

test('research suggestions stand on their own project only', async () => {
  const suggestion = (seq, repo) => ({ kind: 'research.proposed', seq, ts: now, detail: { repo, ticket_refs: ['dev:ITEM-1', 'dev:ITEM-2'], outcome: 'skipped', skip_reason: 'cap_reached', reason: `Group for ${repo}` } });
  const { page } = setUp({ researchEvents: [suggestion(1, 'octo/web'), suggestion(2, 'octo/other')] });
  page.route({ project: 'Web' });
  await page.load();
  assert.match(list.textContent, /Group for octo\/web/);
  assert.doesNotMatch(list.textContent, /octo\/other/);
});

test('an older service without scouts still shows the jobs, and says why there are no scout runs', async () => {
  const { input } = setUp();
  const older = createActivityPage({ defaultDays: 7, onError: () => {}, read: () => input, api: { scoutRuns: async () => { throw Object.assign(new Error('404'), { status: 404 }); } } });
  older.route({});
  await older.load();
  assert.match(byId('activity-note').textContent, /older than this page/);
  assert.match(list.textContent, /Web/);
});

const scenery = (value) => { if (value) document.documentElement = { dataset: { scenery: value } }; else delete document.documentElement; };
const chart = () => all(byId('activity-chart')).find(node => node.nodeName === 'SVG' && node.getAttribute('role') === 'img');
const cuts = () => all(byId('activity-chart')).filter(node => node.getAttribute?.('class') === 'project-cut').map(node => node.getAttribute('data-key'));

test('with scenery off the chart is the plain one: no water, no strokes', async () => {
  scenery('off');
  const { page } = setUp();
  page.route({});
  await page.load();
  assert.equal(chart().getAttribute('viewBox'), '0 0 350 80');
  assert.deepEqual(cuts(), []);
  assert.equal(all(byId('activity-chart')).some(node => node.nodeName === 'CANVAS'), false);
  assert.equal(byId('activity').getAttribute('data-water'), null);
  scenery();
});

test('with scenery on each project leaves a stroke per day it ran, and the chart reads as before', async () => {
  const plain = setUp();
  plain.page.route({});
  await plain.page.load();
  const words = chart().textContent;
  const said = chart().getAttribute('aria-label');
  scenery('full');
  const { page } = setUp({ jobs: [job('jb_1', 'merged'), job('jb_2', 'merged', { repo: 'octo/cli' }), job('jb_3', 'merged')] });
  page.route({});
  await page.load();
  assert.equal(byId('activity').getAttribute('data-water'), '');
  // The scout ran for Web too, and one project has one stroke a day.
  assert.deepEqual(cuts().sort(), ['Web', 'octo/cli']);
  assert.equal(chart().getAttribute('aria-label'), said);
  assert.ok(words.includes('accepted'));
  // A row and its strokes are shown together.
  for (const listener of find(node => node.nodeName === 'BUTTON')[0].listeners.focus) listener();
  assert.equal(all(byId('activity-chart')).filter(node => node.getAttribute?.('data-traced') !== null && node.getAttribute?.('class') === 'project-cut').length, 1);
  assert.match(byId('activity-chart').textContent, /(Web|octo\/cli)/);
  scenery();
});
