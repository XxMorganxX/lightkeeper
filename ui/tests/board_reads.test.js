// How the board is read: one list with the review summaries in it, never two reads over each other.
import test from 'node:test';
import assert from 'node:assert/strict';

import { serializeRefresh } from '../web/lib/refresh.js';
import { packetMatches } from '../web/lib/job_states.js';
import { boardJob } from '../web/lib/board_job.js';

const job = { id: 'jb_0123456789ab', graph_version: 2, status: 'in_review', head_sha: 'a'.repeat(40), attempt: 1, round: 0 };
const summary = { job_id: job.id, head_sha: job.head_sha, attempt: 1, round: 0, packet_digest: 'p', report_digest: 'r', merge_blockers: [], actions: [] };

test('a_burst_of_reads_during_a_read_becomes_one_more_read', async () => {
  let reads = 0;
  let finish;
  const read = serializeRefresh(() => { reads += 1; return new Promise((resolve) => { finish = resolve; }); });
  const first = read();
  const second = read();
  const third = read();
  await Promise.resolve();
  assert.equal(reads, 1);
  assert.equal(second, third);
  finish(true);
  await first;
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(reads, 2);
  finish(true);
  await second;
});

test('a_summary_counts_only_for_the_work_it_was_made_for', () => {
  assert.equal(packetMatches(job, summary), true);
  for (const change of [{ head_sha: 'b'.repeat(40) }, { round: 1 }, { job_id: 'jb_000000000000' }, { packet_digest: '' }]) {
    assert.equal(packetMatches(job, { ...summary, ...change }), false, JSON.stringify(change));
  }
  assert.equal(packetMatches(job, null), false);
});

test('a_job_of_the_board_takes_its_packet_from_the_list_and_says_what_is_left_open', () => {
  const read = boardJob({ ...job, review_summary: summary });
  assert.equal(read.packet, summary);
  assert.equal(read.openActions, false);
  assert.equal(boardJob({ ...job, review_summary: { ...summary, round: 3 } }).packet, null);
  const open = { ...summary, actions: [{ id: 'A1', state: 'open' }] };
  assert.equal(boardJob({ ...job, status: 'merged', review_summary: open }).openActions, true);
  assert.equal(boardJob({ id: 'jb_111111111111', status: 'queued' }).packet, undefined);
});
