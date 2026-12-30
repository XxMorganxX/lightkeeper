import test from 'node:test';
import assert from 'node:assert/strict';
import { resolveApiRoute } from '../server/route_allowlist.js';
import { answerText } from '../web/lib/final_report.js';

test('the original explanation and text remain distinct from the summary', () => {
  const text = '<img>\n' + 'é'.repeat(26000) + 'last line';
  assert.equal(answerText({ structured_output: { summary: 'brief', explanation: text } }), text);
  assert.equal(answerText({ fallback: text }), text);
});

test('private history reads use the approver role, workers cannot be proxied', () => {
  const base = '/v1/jobs/jb_0123456789ab/';
  const route = (method, path) => resolveApiRoute(method, base + path, new URLSearchParams());
  for (const path of ['final_reports', 'final_reports/1/0']) {
    assert.equal(route('GET', path).keyRole, 'approver');
    assert.equal(route('POST', path).allowed, false);
  }
  assert.equal(route('PUT', 'answers/0').allowed, false);
});

// An action can hold a whole CI file for the owner to add.
const FILE = '.github/workflows/test.yml\nname: test\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n';

async function withPage(t) {
  class Element {
    constructor(tag, text = '') { this.tag = tag; this.own = text; this.children = []; this.dataset = {}; this.attributes = {}; }
    get textContent() { return this.own + this.children.map(c => c.textContent).join(''); }
    set textContent(value) { this.own = value; }
    append(...children) { this.children.push(...children); }
    setAttribute(name, value) { this.attributes[name] = value; }
    addEventListener() {}
    all(tag) { return this.children.flatMap(c => [...(c.tag === tag ? [c] : []), ...c.all(tag)]); }
  }
  globalThis.Node = Element;
  globalThis.document = { createElement: tag => new Element(tag), createTextNode: text => new Element('#text', text) };
  t.after(() => { delete globalThis.Node; delete globalThis.document; });
  return import('../web/lib/final_report.js');
}
const step = (instruction) => ({ id: 'a1', key: 'k', ref: '', instruction, owner: 'owner', timing: 'before merge', effect: 'blocks_merge', reason: 'A run cannot write it.', state: 'open' });

test('an action that holds a file keeps its lines, and a one-line action reads as before', async t => {
  const { obligations } = await withPage(t);
  const draw = instruction => obligations({ status: 'in_review' }, { merge_blockers: [], actions: [step(instruction)], eligible_refs_after_merge: [] }, { reports: { dataset: {} } });
  assert.deepEqual(draw(FILE).all('pre').map(p => p.textContent), [FILE]);
  const plain = draw('Turn on the check.');
  assert.equal(plain.all('pre').length, 0);
  assert.equal(plain.all('p')[0].textContent, 'Turn on the check. · you · before merge · it holds back the merge · open');
});

test('a run without a graph shows its actions too, once, outside the folded answers', async t => {
  const { reportView } = await withPage(t);
  const answer = { seq: 1, result: 'Done', structured_output: { summary: 'Done', actions: [step(FILE)] } };
  const report = { outcome: 'ready', health: 'ok', capture: 'complete', answers: [answer] };
  const parts = r => reportView({ report: r, digest: 'd' }).children.filter(c => c.tag === 'section' && c.textContent.startsWith('Your part'));
  assert.equal(parts(report).length, 1);
  assert.deepEqual(parts(report)[0].all('pre').map(p => p.textContent), [FILE]);
  assert.equal(parts({ ...report, steps: [{ seq: 1, node: 'implement', output: {} }] }).length, 0);
  assert.equal(parts({ ...report, answers: [{ ...answer, structured_output: null }] }).length, 0);
});

test('the checker says of each point whether it is met, and a run without one says so', async t => {
  const { reportView, verdictOf } = await withPage(t);
  const report = { outcome: 'ready', task_result: 'verified', health: 'finished', capture: 'complete', answers: [], steps: [
    { seq: 1, node: 'understand', output: { criteria: [{ id: 'A', expected: 'A wrong password shows a message' }] } },
    { seq: 2, node: 'verify', output: { summary: 'Fine.', criteria: [{ id: 'A', result: 'met', evidence: 'I read the page.' }] } }] };
  const words = reportView({ report, digest: 'd' }).textContent;
  assert.match(words, /found every point met/);
  assert.match(words, /Met A wrong password shows a messageI read the page\./);
  assert.match(verdictOf({ outcome: 'ready' })[1], /No second agent checked/);
  assert.equal(verdictOf({ ...report, task_result: 'unknown' })[0], 'bad');
});

test('a task of landed work that nobody called done can be finished from its page', async t => {
  const { obligations } = await withPage(t);
  const packet = { report_digest: 'd', packet_digest: 'p', actions: [], merge_blockers: [], eligible_refs_after_merge: ['home:1', 'home:2'], authorized_refs: ['home:1'] };
  const words = (job) => obligations(job, packet, { reports: { dataset: { shown: 'd' } }, taskNow: () => ({ title: 'Say why' }) }).textContent;
  assert.match(words({ status: 'delivered' }), /Its task is still open.*Say why/);
  assert.doesNotMatch(words({ status: 'pr_open' }), /still open/);
});

test('a run that proposed learnings says how many, with a link and none of their words', async t => {
  const { obligations } = await withPage(t);
  const packet = { merge_blockers: [], actions: [], eligible_refs_after_merge: [] };
  const draw = (more) => obligations({ status: 'in_review' }, { ...packet, ...more }, { reports: { dataset: {} } });
  assert.match(draw({ learned: 2 }).textContent, /This run proposed 2 learnings\. Read them/);
  assert.match(draw({ learned: 1 }).textContent, /This run proposed 1 learning\./);
  assert.deepEqual(draw({ learned: 2 }).all('a').map((a) => a.attributes.href), ['#learnings']);
  assert.doesNotMatch(draw({ learned: 0 }).textContent, /proposed/);
});

test('the look back after a run is not taken for its last word, and says when it was left undone', async t => {
  const { reportView } = await withPage(t);
  const report = { outcome: 'parked', task_result: 'parked', health: 'finished', capture: 'complete', answers: [], steps: [
    { seq: 1, node: 'understand', output: { evidence: 'The service it needs is not there.' } },
    { seq: 2, node: 'learn', output: {}, skipped: 'The session ran out of time.' }] };
  const words = reportView({ report, digest: 'd' }).textContent;
  assert.match(words, /The service it needs is not there\./);
  assert.match(words, /The look back was left undone: The session ran out of time\./);
});
