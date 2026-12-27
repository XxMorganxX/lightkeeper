// Follows the service's event stream from Node (used by the Electron main process for native
// notifications). It starts after the latest event that exists when it begins, so opening the
// app does not replay old notifications, then resumes from the last seq it saw on reconnect.
import { createSseParser } from './sse_parser.js';

export function followEvents({ client, onEvent, onStatus = () => {}, pageLimit, retryInitialMs, retryMaxMs }) {
  let stopped = false;
  let lastSeq = null;
  let retryDelay = retryInitialMs;
  let retryTimer = null;
  let current = null;

  async function findLatestSeq() {
    let after = 0;
    for (;;) {
      const { status, payload } = await client.requestJson({ path: `/v1/events?after=${after}&limit=${pageLimit}`, role: 'approver' });
      if (status !== 200 || !payload || !Array.isArray(payload.events)) throw new Error('events unavailable');
      let highest = after;
      for (const event of payload.events) if (Number(event.seq) > highest) highest = Number(event.seq);
      if (Number(payload.last_seq) > highest) highest = Number(payload.last_seq);
      // Stop only on a page that brings nothing new: the service may cap pages below pageLimit.
      if (highest === after) return highest;
      after = highest;
    }
  }

  function scheduleReconnect() {
    if (stopped || retryTimer) return;
    onStatus('unreachable', retryDelay);
    retryTimer = setTimeout(() => {
      retryTimer = null;
      connect();
    }, retryDelay);
    retryDelay = Math.min(retryDelay * 2, retryMaxMs);
  }

  async function connect() {
    if (stopped) return;
    let opened;
    try {
      if (lastSeq === null) lastSeq = await findLatestSeq();
      opened = await client.openStream({ path: `/v1/events/stream?after=${lastSeq}`, role: 'approver', lastEventId: String(lastSeq) });
    } catch {
      scheduleReconnect();
      return;
    }
    const { req, res } = opened;
    if (stopped) {
      req.destroy();
      return;
    }
    if (res.statusCode !== 200) {
      res.resume();
      req.destroy();
      scheduleReconnect();
      return;
    }
    current = req;
    retryDelay = retryInitialMs;
    onStatus('live');
    const parser = createSseParser((message) => {
      let event;
      try {
        event = JSON.parse(message.data);
      } catch {
        return;
      }
      const seq = Number(event.seq != null ? event.seq : message.id);
      if (!Number.isFinite(seq) || seq <= lastSeq) return;
      lastSeq = seq;
      onEvent(event);
    });
    let ended = false;
    const onEnd = () => {
      if (ended) return;
      ended = true;
      current = null;
      scheduleReconnect();
    };
    res.setEncoding('utf8');
    res.on('data', (chunk) => parser.push(chunk));
    res.on('end', onEnd);
    res.on('error', onEnd);
    res.on('close', onEnd);
    req.on('error', onEnd);
  }

  connect();

  return function stop() {
    stopped = true;
    if (retryTimer) clearTimeout(retryTimer);
    if (current) current.destroy();
  };
}
