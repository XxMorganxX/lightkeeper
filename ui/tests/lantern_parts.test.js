// The parts of a job's page draw what the room holds now, and keep the rows a person may have opened.
import test from 'node:test';
import assert from 'node:assert/strict';
import { Node } from './tiny_dom.js';

const { createTrace } = await import('../web/lib/lantern/trace.js');
const { createTranscripts } = await import('../web/lib/lantern/transcript.js');
const { createOrder } = await import('../web/lib/lantern/order.js');
const { createResult } = await import('../web/lib/lantern/result.js');

const job = { id: 'jb_1', status: 'in_review', repo: 'octo/demo', machine: 'buildbox', attempt: 1, round: 0, head_sha: 'a'.repeat(40), prompt: 'Say why.', created_at: 1, updated_at: 1, task_ref: null };
const event = (seq, kind) => ({ seq, ts: seq, kind, attempt: 1, round: 0, detail: {} });
function room(view) {
  const panel = new Node('div');
  return { panel, contextFor: () => [], previewChars: 100, diffLimits: { atOnce: 300, openUpTo: 400 }, renderPanel() {}, handleError: String,
    view: { jobId: 'jb_1', job, traceLoaded: true, showAll: false, events: new Map(), transcripts: null, transcriptText: new Map(), result: null, parts: { panel, order: new Node('aside') }, ...view } };
}

test('the trace is newest first under the lamp, and a row stays the same row', () => {
  const one = room({ events: new Map([[1, event(1, 'job.released')], [2, event(2, 'run.ready')]]) });
  const trace = createTrace(one);
  trace.render();
  const rows = () => one.panel.childNodes[0].childNodes;
  assert.match(rows()[0].textContent, /Result to read.*waits for you to read it/);
  assert.match(rows()[1].textContent, /Result ready/);
  const kept = rows()[1];
  one.view.events.set(3, event(3, 'job.accepted'));
  trace.render();
  assert.equal(rows()[2], kept);
});

test('a transcript, the work order and a missing result are drawn from the room', () => {
  const said = room({ transcripts: [{ attempt: 1, round: 0 }], transcriptText: new Map([['1-0', { text: JSON.stringify({ type: 'assistant', message: { content: [{ type: 'text', text: 'Done.' }] } }) }]]) });
  createTranscripts(said).render();
  assert.match(said.panel.textContent, /Round 1.*Done\./);
  const order = room({});
  createOrder(order).render();
  assert.match(order.view.parts.order.textContent, /Work orderSay why\./);
  const result = room({ result: { error: 'No result is stored for this commit.' } });
  createResult(result).render();
  assert.match(result.panel.textContent, /No result is stored/);
});
