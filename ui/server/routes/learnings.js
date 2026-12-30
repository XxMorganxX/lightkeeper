// Learnings (SPEC, Learnings): reading the queue, the owner's opinion of one, and a held job made from one. None of these
// gives a learning to a session.
export default [
  { pattern: /^\/v1\/learnings$/, build: () => '/v1/learnings', methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/learnings\/([1-9][0-9]{0,8})\/(keep|dismiss|reopen)$/, build: (n, verb) => `/v1/learnings/${n}/${verb}`, methods: { POST: { role: 'approver', query: {}, body: true } } },
  { pattern: /^\/v1\/learnings\/([1-9][0-9]{0,8})\/task$/, build: (n) => `/v1/learnings/${n}/task`, methods: { GET: { role: 'approver', query: {} }, POST: { role: 'approver', query: {}, body: true } } },
  { pattern: /^\/v1\/learnings\/groups\/([1-9][0-9]{0,8})\/(confirm|decline)$/, build: (n, verb) => `/v1/learnings/groups/${n}/${verb}`, methods: { POST: { role: 'approver', query: {}, body: true } } },
];
