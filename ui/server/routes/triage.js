// Triage's mode.
export default [
  {
    // Triage's mode: read for the page's words, set by the owner's press.
    pattern: /^\/v1\/triage\/mode$/,
    build: () => '/v1/triage/mode',
    methods: { GET: { role: 'approver', query: {} }, POST: { role: 'approver', query: {}, body: true } },
  },
];
