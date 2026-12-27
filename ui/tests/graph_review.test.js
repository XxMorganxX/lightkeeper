import test from 'node:test';
import assert from 'node:assert/strict';
import { decisionBody } from '../web/lib/accepting.js';
import { decision, checkDecision } from '../web/lib/today_selection.js';

const job = { id: 'jb_0123456789ab', repo: 'org/repo', status: 'merged', graph_version: 1,
  head_sha: '1'.repeat(40), pr_url: 'https://github.com/org/repo/pull/8', attempt: 1, round: 0 };
const key = 'task-tracker:ITEM-1';
const packet = { job_id: job.id, head_sha: job.head_sha, attempt: 1, round: 0, summary: 'Verified import',
  packet_digest: 'a', source_keys: { [key]: 'f'.repeat(64) },
  eligible_refs_after_merge: [key], accept_blockers: [], merge_blockers: [], actions: [], authorized_refs: [] };

test('a merge from a list names the packet it was read with, and finishes what was ticked when it was accepted', () => {
  const item = { ...job, status: 'pr_open', finishes: [key], packet };
  const row = decision(item);
  assert.deepEqual(row.body, { head_sha: job.head_sha, refs: [key], packet_digest: 'a' });
  assert.ok(checkDecision(row, decision({ ...item, packet: { ...packet, packet_digest: 'b' } })).skip);
  assert.deepEqual(decision({ ...item, finishes: [] }).body.refs, []);
  assert.match(decision({ ...item, packet: { ...packet, merge_blockers: ['Look at this.'] } }).skip, /Look at this/);
  assert.throws(() => decisionBody({ ...item, round: 1 }, { packet, refs: [] }));
  assert.throws(() => decisionBody(item, { refs: ['task-tracker:ITEM-2'] }));
});

test('switching to a historical report immediately disarms acceptance, even during a failed load', async t => {
  const { loadReports, obligations } = await import('../web/lib/final_report.js');
  class Element {
    constructor(text) { this.textContent = text; }
    dataset = {};
    children = [];
    value = '0';
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    setAttribute() {}
    addEventListener(name, fn) { this[name] = fn; }
  }
  globalThis.Node = Element;
  globalThis.document = { createElement: () => new Element(), createTextNode: text => new Element(text) };
  t.after(() => { delete globalThis.Node; delete globalThis.document; });
  const reports = new Element();
  const current = { ...job, status: 'disposition_pending', attempt: 2 };
  const calls = [];
  const api = {
    finalReports: async () => ({ reports: [2, 1].map(attempt => ({ attempt, round: 0, digest: 'd' + attempt })) }),
    finalReport: async (_, attempt) => ({ digest: 'd' + attempt, report: { answers: [], capture: 'complete' } }),
    act: async (...args) => calls.push(args),
  };
  await loadReports(reports, current, api);
  const controls = obligations(current, { report_digest: 'd2', packet_digest: 'p2', actions: [] },
    { act: api.act, reload: async () => {}, reports });
  const accept = controls.children.find(node => node.children[0]?.textContent === 'Accept finding');
  const select = reports.children[0];
  assert.equal(reports.dataset.shown, 'd2');
  select.value = '1';
  const loading = select.change();
  await accept.click();
  await loading;
  assert.equal(reports.dataset.shown, 'd1');
  await accept.click();
  select.value = '0';
  const read = api.finalReport;
  api.finalReport = async () => { throw new Error('unreachable'); };
  await select.change();
  await accept.click();
  assert.equal(calls.length, 0);
  api.finalReport = read;
  await select.change();
  await accept.click();
  assert.equal(calls.length, 1);
  assert.equal(calls[0][2].packet_digest, 'p2');
});
