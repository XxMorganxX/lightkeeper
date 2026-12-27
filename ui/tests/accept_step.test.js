// The presses on a job's page that let work out: what they show first, what they send, and what closes them.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';

const { createActions } = await import('../web/lib/lantern/actions.js');
const { resultView } = await import('../web/lib/result_view.js');

const sha = 'a'.repeat(40);
const newer = 'b'.repeat(40);
const ref = 'home-tasks:demo-1';
const packet = { job_id: 'jb_1', attempt: 1, round: 0, head_sha: sha, report_digest: 'd1', packet_digest: 'p1', accept_blockers: [], merge_blockers: [], changed_tasks: {},
  eligible_refs_after_merge: [ref], authorized_refs: [], lifted_by_reading: [], actions: [] };
const job = { id: 'jb_1', status: 'in_review', repo: 'octo/demo', machine: 'buildbox', branch: 'lightkeeper/jb_1-1', attempt: 1, round: 0, head_sha: sha, pr_url: null, task_ref: ref, graph_version: 2, packet };
const stored = { result: { head_sha: sha, base_sha: 'c'.repeat(40), base_branch: 'main', title: 'Say why', message: 'Say why', summary: 'It says why.', remaining: [], files: [{ path: 'a.js', added: 1, removed: 0 }],
  sensitive_paths: ['package.json'], diff: '', diff_truncated: true }, branch: 'lightkeeper/jb_1-1', current: true, default_how: null,
ways: [{ how: 'branch', ok: true, reason: null }, { how: 'pull_request', ok: true, reason: null }, { how: 'merge', ok: false, reason: 'The host has no gh that is signed in, so it cannot merge.' }] };

const all = (node, found = []) => { for (const child of node.childNodes) { found.push(child); all(child, found); } return found; };

function page({ online = true, act, ...view } = {}) {
  const actionsNode = Object.assign(new Node('div'), { contains: () => false, querySelector: () => null });
  const sent = [];
  const room = {
    view: { jobId: 'jb_1', job, result: { stored }, events: new Map(), pending: null, drafts: {}, message: null, busy: false, parts: { actions: actionsNode, reports: { dataset: { shown: 'd1' } } }, ...view },
    machineOnline: () => online, taskNow: () => ({ title: 'Say why a sign-in failed' }), handleError: (err) => err.plain || String(err), changed() {}, afterRefusedMerge: async () => '',
    act: act || (async (...given) => { sent.push(given); return { ...job, status: 'delivering', lease_until: null }; }),
  };
  const actions = createActions(room);
  actions.render();
  const buttons = () => all(actionsNode).filter((node) => node.nodeName === 'BUTTON').map((node) => node.textContent);
  const press = async (label) => {
    const button = all(actionsNode).find((node) => node.nodeName === 'BUTTON' && node.textContent === label);
    assert.ok(button, `${label} is not among ${buttons().join(', ')}`);
    button.listeners.click[0]();
    await new Promise((done) => setTimeout(done, 5));
  };
  return { room, actions, sent, buttons, press, words: () => actionsNode.textContent, node: actionsNode };
}

test('the ways out are buttons, and the one that is missing says why', () => {
  const { buttons, words } = page();
  assert.deepEqual(buttons(), ['Open a pull request', 'Make a branch', 'Send back', 'Reject']);
  assert.match(words(), /Nothing is published yet: the commit is only on buildbox\./);
  assert.match(words(), /Not possible: a merge\. The host has no gh/);
});

test('without the result on screen nothing can be accepted', () => {
  assert.deepEqual(page({ result: null }).buttons(), ['Send back', 'Reject']);
});

test('an accept names the commit, where it goes, what was not seen and what it finishes before it is sent', async () => {
  const one = page({ online: false });
  await one.press('Open a pull request');
  assert.deepEqual(one.sent, []);
  for (const part of [sha.slice(0, 10), 'goes to GitHub as the branch lightkeeper/jb_1-1 of octo/demo', 'a pull request into main is opened. Nothing is merged.', '1 file can run by itself: package.json.',
    'You have not seen all of it here', 'buildbox is off', 'One without a tick is finished when it is merged, here or on GitHub.', 'Say why a sign-in failed']) assert.ok(one.words().includes(part), part);
  await one.press('Open the pull request');
  assert.deepEqual(one.sent, [['jb_1', 'accept', { head_sha: sha, refs: [], packet_digest: 'p1', how: 'pull_request' }]]);
});

test('a branch says it stays on its machine, and finishes nothing by itself', async () => {
  const one = page();
  await one.press('Make a branch');
  assert.match(one.words(), /becomes the branch lightkeeper\/jb_1-1 in octo\/demo on buildbox\. Nothing is sent anywhere else\./);
  await one.press('Make the branch');
  assert.deepEqual(one.sent[0][2].refs, []);
});

test('a step closes when the commit or what the checks say moves on, and says so', async () => {
  for (const [change, words] of [[{ head_sha: newer }, /newer commit/], [{ packet: { ...packet, packet_digest: 'p2' } }, /What the checks say/]]) {
    const one = page();
    await one.press('Open a pull request');
    const now = { ...job, ...change };
    one.actions.dropStaleStep(now);
    one.room.view.job = now;
    one.actions.render();
    assert.equal(one.room.view.pending, null);
    assert.match(one.words(), words);
    assert.deepEqual(one.sent, []);
  }
});

test('another round\'s report on screen lets nothing out', async () => {
  const one = page();
  one.room.view.parts.reports.dataset.shown = 'd0';
  await one.press('Open a pull request');
  assert.match(one.words(), /Open the report of this round first/);
  assert.equal(one.room.view.pending, null);
});

test('a note that was typed is there again after the step was closed', async () => {
  const one = page();
  await one.press('Send back');
  const box = all(one.node).find((node) => node.nodeName === 'TEXTAREA');
  box.value = 'Also test it.';
  box.listeners.input[0]();
  await one.press('Go back');
  await one.press('Send back');
  assert.equal(all(one.node).find((node) => node.nodeName === 'TEXTAREA').value, 'Also test it.');
});

test('accepted work that waits can be taken back at once', async () => {
  const one = page({ online: false, job: { ...job, status: 'delivering', how: 'branch', lease_until: null } });
  assert.match(one.words(), /waits for buildbox, which is off/);
  await one.press('Take it back');
  assert.deepEqual(one.sent, [['jb_1', 'withdraw', {}]]);
});

test('a merge says what changed in the task since, and answers with the version it showed', async () => {
  const changed = { ...packet, merge_blockers: ['The task changed.'], lifted_by_reading: ['The task changed.'], changed_tasks: { [ref]: 'r2' }, eligible_refs_after_merge: [] };
  const one = page({ job: { ...job, status: 'pr_open', pr_url: 'https://github.com/octo/demo/pull/7', packet: changed } });
  await one.press('Merge');
  assert.match(one.words(), /Its task changed, or was taken back, after you approved it\./);
  assert.match(one.words(), /Merge pull request #7 at commit aaaaaaaaaa into main/);
  await one.press('Merge it');
  assert.deepEqual(one.sent, [['jb_1', 'merge', { head_sha: sha, refs: [], packet_digest: 'p1', changed_tasks_seen: { [ref]: 'r2' } }]]);
});

test('unchecked work says that its task changed, leaves it unticked, and a tick answers with the version it showed', async () => {
  const unchecked = { ...job, graph_version: null, packet: null, status: 'pr_open', pr_url: 'https://github.com/octo/demo/pull/7', changed_tasks: { [ref]: 'r2' } };
  const one = page({ job: unchecked });
  await one.press('Merge');
  assert.match(one.words(), /Its task changed.*it finishes no task, unless you tick it below/);
  const box = all(one.node).find((node) => node.nodeName === 'INPUT');
  assert.ok(!one.room.view.pending.refs.has(ref));
  box.checked = true;
  box.listeners.change[0]();
  await one.press('Merge it');
  assert.deepEqual(one.sent, [['jb_1', 'merge', { head_sha: sha, refs: [ref], changed_tasks_seen: { [ref]: 'r2' } }]]);
});

test('starting over says first that the task changed and that the new attempt has the old text', async () => {
  const failed = { ...job, graph_version: null, packet: null, status: 'failed', head_sha: null };
  const as = page({ job: { ...failed, changed_tasks: {} } });
  await as.press('Start over');
  assert.equal(as.sent.length, 1);
  const one = page({ job: { ...failed, changed_tasks: { [ref]: 'r2' } } });
  await one.press('Start over');
  assert.equal(one.sent.length, 0);
  assert.match(one.words(), /Its task changed, or was taken back.*A new attempt still works from the text you approved/);
  await one.press('Start over with the old text');
  assert.deepEqual(one.sent.map(([id, action]) => [id, action]), [['jb_1', 'requeue']]);
});

test('a delivered branch shows the commands to look at it and take it, and the machine they are for', () => {
  const events = new Map([[9, { seq: 9, kind: 'job.delivered', detail: { how: 'branch', head_sha: sha, where: '/home/you/code/demo' } }]]);
  const { words } = page({ job: { ...job, status: 'delivered', finishes: [ref] }, events });
  for (const part of ['Run these on buildbox.', 'cd /home/you/code/demo', 'git diff main...lightkeeper/jb_1-1', 'git switch main && git merge lightkeeper/jb_1-1', 'It finished Say why a sign-in failed.']) assert.ok(words().includes(part), part);
});

test('the result says what an agent wrote as text, and that the diff was cut', () => {
  const view = resultView({ ...stored, result: { ...stored.result, summary: '<img src=x onerror=alert(1)>', diff: 'diff --git a/package.json b/package.json\n--- a/package.json\n+++ b/package.json\n@@ -1 +1 @@\n-a\n+<b>b</b>\n' } }, { atOnce: 300, openUpTo: 400 });
  const words = view.textContent;
  for (const part of ['<img src=x onerror=alert(1)>', '1 file can run by itself', 'part of it is not shown', 'Can run by itself', '+<b>b</b>', 'It changed, but the diff here does not show it.']) assert.ok(words.includes(part), part);
  assert.equal(all(view).some((node) => node.nodeName === 'IMG'), false);
});

test('a long file shows its beginning and how much is left', () => {
  const lines = Array.from({ length: 10 }, (_, i) => `+line ${i}`).join('\n');
  const view = resultView({ ...stored, result: { ...stored.result, sensitive_paths: [], files: [], diff: `diff --git a/a.js b/a.js\n--- a/a.js\n+++ b/a.js\n@@ -0,0 +1,10 @@\n${lines}\n` } }, { atOnce: 4, openUpTo: 5 });
  assert.match(view.textContent, /line 2/);
  assert.doesNotMatch(view.textContent, /line 3/);
  const more = all(view).find((node) => node.nodeName === 'BUTTON');
  assert.equal(more.textContent, 'Show the other 7 lines');
  more.remove = () => more.parentNode.removeChild(more);
  more.listeners.click[0]();
  assert.match(view.textContent, /line 9/);
});

test('a merge that something is wrong with waits for a reason, which goes with what was on screen', async () => {
  const concern = { key: 'run:tests', kind: 'run', name: 'tests', state: 'failed', text: 'The tests failed in the run.' };
  const { room, actions, sent, press, words, node } = page({ job: { ...job, graph_version: 0, packet: undefined } });
  room.concerns = async () => ({ head_sha: sha, concerns: [concern] });
  room.view.result = { stored: { ...stored, ways: [{ how: 'merge', ok: true, reason: null }] } };
  actions.render();
  await press('Accept and merge');
  assert.match(words(), /The tests failed in the run\./);
  const submit = () => all(node).find((one) => one.nodeName === 'BUTTON' && one.textContent === 'Send it and merge');
  submit().listeners.click[0]();
  await new Promise((done) => setTimeout(done, 5));
  assert.equal(sent.length, 0);
  const box = all(node).find((one) => one.nodeName === 'INPUT' && one.getAttribute('data-focus-key') === 'reason');
  box.value = 'Known to be flaky';
  box.listeners.input[0]({ target: box });
  submit().listeners.click[0]();
  await new Promise((done) => setTimeout(done, 5));
  assert.deepEqual(sent[0][2].merge_anyway, { reason: 'Known to be flaky', seen: ['run:tests'] });
});
