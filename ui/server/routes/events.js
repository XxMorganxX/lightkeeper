// Who the page acts as, the trace, and what the bell and Needs attention show.
import { DIGITS, JOB_ID_PATTERN } from './values.js';

export default [
  { pattern: /^\/v1\/whoami$/, build: () => '/v1/whoami', methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/events$/,
    build: () => '/v1/events',
    methods: { GET: { role: 'approver', query: { after: DIGITS, job: JOB_ID_PATTERN, limit: DIGITS } } },
  },
  {
    pattern: /^\/v1\/events\/stream$/,
    build: () => '/v1/events/stream',
    methods: { GET: { role: 'approver', query: { after: DIGITS, job: JOB_ID_PATTERN }, streaming: true } },
  },
  // What failed and waits on someone. Read only: each item's press is a call listed above.
  { pattern: /^\/v1\/attention$/, build: () => '/v1/attention', methods: { GET: { role: 'approver', query: {} } } },
  // The bell (SPEC, Trash, bell and what needs you): what happened, how far it was read, and a press of the
  // page that failed.
  { pattern: /^\/v1\/notifications$/, build: () => '/v1/notifications',
    methods: { GET: { role: 'approver', query: { before: DIGITS, limit: DIGITS } }, POST: { role: 'approver', query: {}, body: true } } },
  { pattern: /^\/v1\/notifications\/seen$/, build: () => '/v1/notifications/seen', methods: { POST: { role: 'approver', query: {}, body: true } } },
];
