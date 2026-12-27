// The machines that have checked in.
export default [
  { pattern: /^\/v1\/workers$/, build: () => '/v1/workers', methods: { GET: { role: 'approver', query: {} } } },
  // Which machine works on a repo that several hold.
  { pattern: /^\/v1\/workers\/preferred$/, build: () => '/v1/workers/preferred', methods: { POST: { role: 'approver', query: {}, body: true } } },
];
