// The Trash (SPEC, Trash, bell and what needs you). The service restores everything itself, a source's task included.
export default [
  { pattern: /^\/v1\/trash$/, build: () => '/v1/trash', methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/trash\/([1-9][0-9]{0,8})\/restore$/, build: (n) => `/v1/trash/${n}/restore`, methods: { POST: { role: 'approver', query: {}, body: true } } },
  // Emptying the Trash.
  { pattern: /^\/v1\/trash\/empty$/, build: () => '/v1/trash/empty', methods: { POST: { role: 'approver', query: {}, body: true } } },
];
