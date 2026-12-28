// Learnings (SPEC, Learnings): reading the queue, and the owner's opinion of one. None of these applies anything.
export default [
  { pattern: /^\/v1\/learnings$/, build: () => '/v1/learnings', methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/learnings\/([1-9][0-9]{0,8})\/(keep|dismiss|reopen)$/, build: (n, verb) => `/v1/learnings/${n}/${verb}`, methods: { POST: { role: 'approver', query: {}, body: true } } },
];
