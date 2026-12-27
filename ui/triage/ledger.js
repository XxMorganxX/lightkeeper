// Triage's memory, read from the trace: the keys this triager has decided and when
// triagers released jobs. There is no local state file: on start the whole trace is read once,
// then each refresh reads only what arrived since.
const DAY_SECONDS = 24 * 3600;

export function createLedger({ client, actor, pageLimit }) {
  const decisions = new Map(); // key -> the last decision on it
  const releasedAt = [];
  let lastSeq = 0;

  return {
    /** Reads events after the last one seen. Throws when the trace cannot be read. */
    async refresh() {
      for (;;) {
        const { status, payload } = await client.requestJson({ path: `/v1/events?after=${lastSeq}&limit=${pageLimit}`, role: 'triager' });
        if (status !== 200 || !payload || !Array.isArray(payload.events)) throw new Error(`could not read the trace (status ${status})`);
        for (const event of payload.events) {
          if (event.kind === 'triage.decided' && event.actor === actor && event.detail && typeof event.detail.key === 'string') {
            decisions.set(event.detail.key, event.detail.decision);
          }
          // The service caps releases by every triager key, so they all count here too.
          if (event.kind === 'job.released' && event.actor_role === 'triager') releasedAt.push(event.received_at);
        }
        if (typeof payload.last_seq === 'number') lastSeq = payload.last_seq;
        if (payload.events.length < pageLimit) return;
      }
    },
    /** With `couldStart`, a `capped` decision does not count: the item is judged again. */
    hasDecided: (key, couldStart = false) => decisions.has(key) && !(couldStart && decisions.get(key) === 'capped'),
    /** Remembers a decision made in this pass before the trace is read again. */
    remember: (key, decision) => decisions.set(key, decision),
    /** Releases by triagers in the 24 hours before `now`, as the service counts them. */
    releasesInLastDay: (now) => releasedAt.filter((at) => at > now - DAY_SECONDS).length,
  };
}
