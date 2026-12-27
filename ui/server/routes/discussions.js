// Discussions (SPEC, Discussions).
export default [
  // Discussions (SPEC, Discussions). Opening one is not here: the text it is about is built by this server
  // (POST /discussions), never sent by the page.
  { pattern: /^\/v1\/discussions(\/[0-9]{1,9})?$/, build: (n = '') => `/v1/discussions${n}`, methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/discussions\/([0-9]{1,9})\/(ask|stop|close|details)$/,
    build: (n, verb) => `/v1/discussions/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  {
    pattern: /^\/v1\/discussions\/details\/([0-9]{1,9})\/(keep|drop)$/,
    build: (n, verb) => `/v1/discussions/details/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
];
