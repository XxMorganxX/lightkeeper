// Event paging must not depend on the UI's page limit matching the service's cap
// (events_page_max in queue_service/config.json may be lower than events_page_limit here).
import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { allEvents } from '../web/lib/api.js';
import { followEvents } from '../server/event_follower.js';

const SERVICE_PAGE_MAX = 2;
const UI_PAGE_LIMIT = 5;
const EVENTS = [1, 2, 3, 4, 5, 6, 7].map((seq) => ({ seq, kind: 'job.enqueued', job_id: 'jb_0123456789ab' }));

// The service's rule: at most events_page_max per page, last_seq is the page's last seq.
function servicePage(after, limit) {
  const events = EVENTS.filter((e) => e.seq > after).slice(0, Math.min(limit, SERVICE_PAGE_MAX));
  return { events, last_seq: events.length ? events[events.length - 1].seq : after };
}

const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });

test('the page reads every event even when the service caps pages below the UI limit', async () => {
  globalThis.fetch = async (url) => {
    const query = new URL(url, 'http://ui.invalid').searchParams;
    const body = servicePage(Number(query.get('after')), Number(query.get('limit')));
    return { ok: true, status: 200, json: async () => body };
  };
  const { events, lastSeq } = await allEvents({ after: 0, limit: UI_PAGE_LIMIT });
  assert.deepEqual(events.map((e) => e.seq), [1, 2, 3, 4, 5, 6, 7]);
  assert.equal(lastSeq, 7);
});

test('the follower starts after the newest event even when the service caps pages below the UI limit', async () => {
  let streamPath = null;
  let stop = () => {};
  const opened = new Promise((resolve) => {
    const client = {
      async requestJson({ path }) {
        const query = new URL(path, 'http://service.invalid').searchParams;
        return { status: 200, payload: servicePage(Number(query.get('after')), Number(query.get('limit'))) };
      },
      async openStream({ path }) {
        streamPath = path;
        resolve();
        throw new Error('not opened in this test');
      },
    };
    stop = followEvents({ client, onEvent: () => {}, pageLimit: UI_PAGE_LIMIT, retryInitialMs: 60000, retryMaxMs: 60000 });
  });
  await opened;
  stop();
  assert.equal(streamPath, '/v1/events/stream?after=7');
});
