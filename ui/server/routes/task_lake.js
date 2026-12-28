// Task Lake (SPEC, Task Lake).
export default [
  // Task Lake (SPEC, Task Lake): read, save what was typed here, and the owner's decision on each idea.
  { pattern: /^\/v1\/task_lake$/, build: () => '/v1/task_lake', methods: { GET: { role: 'approver', query: {} }, POST: { role: 'sender', query: {}, body: true } } },
  { pattern: /^\/v1\/task_lake\/decisions$/, build: () => '/v1/task_lake/decisions', methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/task_lake\/ideas\/([0-9]{1,9})\/(approve|reject|redirect|retry)$/,
    build: (n, verb) => `/v1/task_lake/ideas/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  {
    pattern: /^\/v1\/task_lake\/([0-9]{1,9})\/(retry|delete|restore)$/,
    build: (n, verb) => `/v1/task_lake/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
];
