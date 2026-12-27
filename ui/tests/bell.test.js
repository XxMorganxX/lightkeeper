// The bell (SPEC, Trash, bell and what needs you): what is open, what happened, and presses that failed.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { ApiError, api as pageApi, setActionFailureHandler } from '../web/lib/api.js';
import { atWork, entryPlace, withNewest } from '../web/lib/bell_words.js';
import { emptyTabs, syncTabs, closeTab, openRun, tabKey } from '../web/lib/terminal_tabs.js';
import { createBell } from '../web/lib/bell.js';

const JOB = 'jb_0123456789ab';
const FIX = 'jb_ffffffffffff';
globalThis.window = { innerWidth: 1000, innerHeight: 800 };
globalThis.location = { hash: '#today' };
const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };
const settle = () => new Promise((done) => setTimeout(done, 5));
const entry = (seq, fields = {}) => ({ seq, at: seq, kind: 'merged', tone: 'good', title: `Job ${seq}`, repo: 'octo/app', machine: 'buildbox', job: JOB, session: null,
  what: 'Merged.', why: '', next: null, ...fields });

function box() {
  const node = new Node('div');
  Object.assign(node, { style: {}, open: false, matches() { return this.open; }, getBoundingClientRect: () => ({ left: 10, bottom: 40, width: 400, height: 300 }), hidePopover() { this.open = false; } });
  return node;
}

function setup({ service = {}, jobs = [], needs = [] } = {}) {
  const [button, badge, panel] = [box(), box(), box()];
  const calls = { seen: [], told: [], read: [] };
  const held = { items: [], seen: 0, down: null, refuse: null, pages: {}, ...service };
  const unread = () => held.items.filter((item) => item.seq > held.seen).length;
  const api = {
    notifications: async (before) => {
      calls.read.push(before);
      if (held.down) throw held.down;
      return before ? held.pages[before] : { items: held.items, next: held.next ?? null, seen: held.seen, unread: unread() };
    },
    notificationsSeen: async (seq) => { calls.seen.push(seq); held.seen = seq; return { seen: seq, unread: unread() }; },
    reportFailedAction: async (body) => {
      if (held.down) throw held.down;
      if (held.refuse) throw held.refuse;
      calls.told.push(body);
      held.items = [entry(100 + calls.told.length, { kind: 'action_failed', tone: 'bad', what: body.message, why: body.explanation || '' }), ...held.items];
      return { recorded: true };
    },
  };
  const bell = createBell({ button, badge, panel, api, jobs: () => jobs, onError() {}, onSamePlace: () => { calls.same = true; },
    attention: { items: () => needs, quick: (item) => (item.quick ? Object.assign(new Node('button'), { textContent: item.quick }) : null) } });
  const open = async () => { panel.open = true; panel.listeners.toggle[0]({ newState: 'open' }); await settle(); };
  const close = () => { panel.open = false; panel.listeners.toggle[0]({ newState: 'closed' }); };
  return { bell, badge, button, panel, calls, held, open, close };
}

test('the number says how many are new, and opening the bell clears the number and not the list', async () => {
  const { bell, badge, panel, calls, open } = setup({ service: { items: [entry(9), entry(8), entry(3)], seen: 3 } });
  await bell.load();
  assert.equal(badge.textContent, '2');
  assert.equal(panel.textContent, '');
  await open();
  assert.equal(badge.textContent, '');
  assert.deepEqual(calls.seen, [9]);
  const rows = all(panel).filter((node) => node.getAttribute?.('class') === 'bell-row');
  assert.deepEqual(rows.map((row) => row.getAttribute('data-new')), ['true', 'true', null]);
});

test('what happens while the bell is open is read as it comes, and a second opening tells the service nothing', async () => {
  const { bell, calls, held, open, close, badge } = setup({ service: { items: [entry(1)] } });
  await bell.load();
  await open();
  held.items = [entry(2), ...held.items];
  await bell.load();
  assert.deepEqual([calls.seen, badge.textContent], [[1, 2], '']);
  close();
  await open();
  assert.deepEqual(calls.seen, [1, 2]);
});

test('needs you comes first with its press, then agents at work, then the history, and no text is markup', async () => {
  const need = { key: 'k', kind: 'run_failed', job: JOB, title: 'Broken <b>x</b>', what: 'The run failed.', at: 1, repo: 'octo/app', machine: 'buildbox', quick: 'Run again', actions: [] };
  const { bell, panel, button, open } = setup({ needs: [need], service: { items: [entry(5)] },
    jobs: [{ id: FIX, kind: 'fix', status: 'running', targets: [{}], title: 'Fix it', repo: 'octo/app', started_at: 4 }] });
  await bell.load();
  await open();
  const text = panel.textContent;
  assert.match(text, /Needs you.*Broken <b>x<\/b>.*The run failed\..*Run again.*Agents at work.*Fix it.*A session is fixing a merge that failed\..*History.*Job 5.*Merged\./);
  assert.equal(button.getAttribute('data-needs'), 'true');
  assert.match(button.getAttribute('aria-label'), /1 need you/);
  assert.ok(all(panel).some((node) => node.getAttribute?.('href') === `#terminals=${FIX}`));
});

test('several failed presses are all kept, each with its own diagnosis', async () => {
  const { bell, panel, calls, open } = setup();
  await open();
  let answer;
  const first = bell.raise({ path: `/api/v1/jobs/${JOB}/release`, code: 'wrong_state', message: 'It was refused.', answer: new Promise((done) => { answer = done; }) });
  const second = bell.raise({ path: '/research', code: 'x', message: 'No repo.' });
  await second;
  assert.match(panel.textContent, /It was refused\. An agent is checking what happened\./);
  answer({ explanation: 'It already ran.', next: 'Open the job.' });
  await first;
  assert.deepEqual(calls.told.map(({ press, ...rest }) => rest), [{ message: 'No repo.' },
    { message: 'It was refused.', explanation: 'It already ran.', next: 'Open the job.', job_id: JOB }]);
  assert.equal(all(panel).filter((node) => node.nodeName === 'LI').length, 2);
});

test('a press that failed while the service was away is kept, and told once when it is back', async () => {
  const { bell, panel, calls, held, open, badge } = setup({ service: { down: new ApiError(502, 'service_unreachable', 'Not reachable') } });
  await bell.raise({ path: '/research', code: 'service_unreachable', message: 'The host did not answer.' });
  assert.equal(badge.textContent, '1');
  await open();
  assert.match(panel.textContent, /The host did not answer\..*could not be refreshed/);
  held.down = null;
  await bell.load();
  await bell.load();
  assert.equal(calls.told.length, 1);
  assert.equal(panel.textContent.split('The host did not answer.').length, 2);
  assert.equal(badge.textContent, '');
});

test('a notice the service refuses stays in the panel and is not sent again', async () => {
  const { bell, calls, held, open, panel } = setup({ service: { refuse: new ApiError(404, 'job_not_found', 'No such job') } });
  await bell.raise({ path: `/api/v1/jobs/${JOB}/release`, code: 'job_not_found', message: 'No such job.' });
  held.refuse = null;
  await bell.load();
  await open();
  assert.equal(calls.told.length, 0);
  assert.match(panel.textContent, /No such job\./);
});

test('a refused merge is told only when there is a diagnosis to add', async () => {
  const { bell, calls } = setup();
  const failure = { path: `/api/v1/jobs/${JOB}/merge`, code: 'merge_failed', message: 'Merge failed.' };
  await bell.raise(failure);
  await bell.raise({ ...failure, answer: Promise.resolve(null) });
  assert.equal(calls.told.length, 0);
  await bell.raise({ ...failure, answer: Promise.resolve({ explanation: 'Behind its base.' }) });
  assert.equal(calls.told.length, 1);
});

test('older entries are added below, and stay when new ones arrive', async () => {
  const { bell, panel, held, open } = setup({ service: { items: [entry(9), entry(8)], next: 8, pages: { 8: { items: [entry(7)], next: null } } } });
  await bell.load();
  await open();
  all(panel).find((node) => node.textContent === 'Show older' && node.nodeName === 'BUTTON').listeners.click[0]();
  await settle();
  assert.match(panel.textContent, /Job 9.*Job 8.*Job 7/);
  assert.doesNotMatch(panel.textContent, /Show older/);
  held.items = [entry(10), entry(9)];
  held.next = 9;
  await bell.load();
  assert.match(panel.textContent, /Job 10.*Job 9.*Job 8.*Job 7/);
});

test('an older service is named, and does not hide what needs you', async () => {
  const { bell, panel, open } = setup({ service: { down: new ApiError(404, 'not_found', '') }, needs: [{ key: 'k', kind: 'run_failed', title: 'T', what: 'W', at: 1, actions: [] }] });
  await bell.load();
  await open();
  assert.match(panel.textContent, /Needs you.*older than this page/);
});

test('a link closes the panel, and one to the open address goes there again', async () => {
  const { panel, calls, open } = setup();
  await open();
  const link = Object.assign(new Node('a'), { closest() { return this; } });
  link.setAttribute('href', '#today');
  panel.listeners.click[0]({ target: link });
  assert.deepEqual([panel.open, calls.same], [false, true]);
});

test('newer entries with a gap below them do not pretend to join the old ones', () => {
  const held = { items: [entry(5), entry(4)], next: 4 };
  assert.deepEqual(withNewest(held, { items: [entry(20), entry(19)], next: 19 }), { items: [entry(20), entry(19)], next: 19 });
  assert.deepEqual(withNewest(held, { items: [entry(6), entry(5)], next: 5 }), { items: [entry(6), entry(5), entry(4)], next: 4 });
});

test('retries, fix sessions and merges on their way are at work; finished and ordinary jobs are not', () => {
  const recovery = { retry: 1, limit: 3 };
  const rows = atWork([
    { id: 'a', status: 'running', recovery, started_at: 5 }, { id: 'b', status: 'queued', recovery, updated_at: 4 },
    { id: 'c', status: 'merging', updated_at: 3 }, { id: 'd', kind: 'fix', status: 'held', targets: [{}, {}], updated_at: 2 },
    { id: 'e', status: 'running' }, { id: 'f', status: 'merged', recovery }, { id: 'g', kind: 'fix', status: 'handled' }]);
  assert.deepEqual(rows.map((row) => [row.what, row.place]), [
    ['Automatic retry 1 of 3 is running.', '#terminals=a'], ['Automatic retry 1 of 3 starts when a machine is free.', '#job=b'],
    ['Merging on GitHub. It is tried again if GitHub does not answer.', '#job=c'], ['A session to fix 2 merges that failed waits for your release.', '#job=d']]);
});

test('an entry leads to its session while that is at work, and to what it is about otherwise', () => {
  const live = [{ id: FIX, status: 'running' }];
  const started = entry(1, { kind: 'fix_started', tone: 'work', session: FIX });
  assert.equal(entryPlace(started, live), `#terminals=${FIX}`);
  assert.equal(entryPlace(started, []), `#job=${FIX}`);
  assert.equal(entryPlace(entry(1), []), `#job=${JOB}`);
  assert.equal(entryPlace(entry(1, { job: null, kind: 'machine_waiting' }), []), '#machine=buildbox');
  assert.equal(entryPlace(entry(1, { job: null, kind: 'machine_waiting', machine: 'x y' }), []), null);
});

test('a run asked for by name gets its tab back after it was closed by hand', () => {
  const options = { closeAfterSeconds: 600, maxTabs: 4, watching: true };
  const jobs = [JOB, FIX].map((id, at) => ({ id, status: 'running', attempt: 1, round: 0, started_at: at }));
  const closed = syncTabs(closeTab(syncTabs(emptyTabs(), jobs, 10, options), tabKey(jobs[0])), jobs, 11, options);
  assert.equal(closed.tabs.length, 1);
  assert.equal(openRun(closed, JOB, jobs, 12, options).selected, tabKey(jobs[0]));
  assert.equal(openRun(closed, 'jb_000000000000', jobs, 12, options), null);
});

test('a failed press is raised, and a failed read or a call of the bell itself is not', async (t) => {
  const original = globalThis.fetch;
  const raised = [];
  t.after(() => { globalThis.fetch = original; setActionFailureHandler(null); });
  globalThis.fetch = async () => Response.json({ error: { code: 'wrong_state', message: 'Not now' } }, { status: 409 });
  setActionFailureHandler((failure) => raised.push(failure));
  for (const call of [pageApi.jobs, () => pageApi.notificationsSeen(1), () => pageApi.reportFailedAction({}), pageApi.streamTicket]) await assert.rejects(call());
  assert.equal(raised.length, 0);
  await assert.rejects(pageApi.act(JOB, 'release'), { code: 'wrong_state' });
  assert.deepEqual(raised.map(({ path, code }) => [path, code]), [[`/api/v1/jobs/${JOB}/release`, 'wrong_state']]);
});

test('the page may read the history, mark it read and tell of a failed press, and nothing beside them', () => {
  const route = resolveApiRoute('GET', '/v1/notifications', new URLSearchParams('before=12'));
  assert.deepEqual([route.allowed, route.keyRole, route.upstreamPath], [true, 'approver', '/v1/notifications?before=12']);
  for (const path of ['/v1/notifications', '/v1/notifications/seen']) assert.equal(resolveApiRoute('POST', path, new URLSearchParams()).keyRole, 'approver');
  assert.equal(resolveApiRoute('GET', '/v1/notifications/seen', new URLSearchParams()).allowed, false);
});
