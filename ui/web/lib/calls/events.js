// Who the page acts as, the trace, and what the bell and Needs attention show.
import { call } from '../call.js';

export default {
  whoami: () => call('/api/v1/whoami'),
  events: ({ after, job, limit }) => {
    const query = new URLSearchParams();
    if (after != null) query.set('after', String(after));
    if (job) query.set('job', job);
    if (limit) query.set('limit', String(limit));
    return call(`/api/v1/events?${query}`);
  },
  /** What failed and waits on someone (SPEC, When something fails): `{items, count}`. */
  attention: () => call('/api/v1/attention'),
  /** What happened, newest first (SPEC, Trash, bell and what needs you): `{items, next, seen, unread}`.
   * `before` is an older page's `next`. */
  notifications: (before) => call(`/api/v1/notifications${before ? `?before=${Number(before)}` : ''}`),
  notificationsSeen: (seq) => call('/api/v1/notifications/seen', { method: 'POST', body: { seq } }),
  reportFailedAction: (failure) => call('/api/v1/notifications', { method: 'POST', body: failure }),
  /** A single-use ticket that opens the event stream once (EventSource cannot send headers). */
  streamTicket: () => call('/session/stream-ticket', { method: 'POST', body: {} }).then((r) => r.ticket),
};
