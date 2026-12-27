// Jobs: reading them, what a run left, adding one, and the owner's decisions on them.
import { COMMIT, DIGITS, MACHINE_NAME, STATUS_LIST } from './values.js';

const JOB_ACTIONS = ['actions', 'disposition', 'closure_intents', 'release', 'accept', 'withdraw', 'merge', 'send_back', 'reject', 'requeue', 'cancel'];

export default [
  { pattern: /^\/v1\/jobs\/([^/]+)\/preflight$/, build: id => `/v1/jobs/${id}/preflight`,
    jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  // What is not right about a result before it is merged.
  { pattern: /^\/v1\/jobs\/([^/]+)\/merge_concerns$/, build: id => `/v1/jobs/${id}/merge_concerns`,
    jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/jobs\/([^/]+)\/plan_assessment$/, build: id => `/v1/jobs/${id}/plan_assessment`,
    jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/jobs\/([^/]+)\/review_packet$/, build: id => `/v1/jobs/${id}/review_packet`,
    jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  { pattern: /^\/v1\/jobs\/([^/]+)\/final_reports(\/[0-9]{1,9}\/[0-9]{1,9})?$/,
    build: (id, suffix = '') => `/v1/jobs/${id}/final_reports${suffix}`,
    jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/jobs$/,
    build: () => '/v1/jobs',
    methods: {
      GET: { role: 'approver', query: { status: STATUS_LIST, machine: MACHINE_NAME, view: /^today$/ } },
      POST: { role: 'sender', query: {}, body: true },
    },
  },
  { pattern: /^\/v1\/jobs\/([^/]+)$/, build: (id) => `/v1/jobs/${id}`, jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: new RegExp(`^/v1/jobs/([^/]+)/(${JOB_ACTIONS.join('|')})$`),
    build: (id, action) => `/v1/jobs/${id}/${action}`,
    jobId: true,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  // The merges a batch could not make, to one session (SPEC, Results and delivery).
  { pattern: /^\/v1\/fixes$/, build: () => '/v1/fixes', methods: { POST: { role: 'approver', query: {}, body: true } } },
  // What a run made, as it is read before anything becomes of it (SPEC, Results and delivery).
  { pattern: /^\/v1\/jobs\/([^/]+)\/result$/, build: (id) => `/v1/jobs/${id}/result`, jobId: true, methods: { GET: { role: 'approver', query: { head_sha: COMMIT } } } },
  { pattern: /^\/v1\/jobs\/([^/]+)\/transcripts$/, build: (id) => `/v1/jobs/${id}/transcripts`, jobId: true, methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/jobs\/([^/]+)\/transcript$/,
    build: (id) => `/v1/jobs/${id}/transcript`,
    jobId: true,
    methods: { GET: { role: 'approver', query: { attempt: DIGITS, round: DIGITS, seq: DIGITS } } },
  },
  // Every session at work and how it is going.
  { pattern: /^\/v1\/sessions$/, build: () => '/v1/sessions', methods: { GET: { role: 'approver', query: {} } } },
  // Live output of a running round: read only. Posting it is the worker's call.
  {
    pattern: /^\/v1\/jobs\/([^/]+)\/live$/,
    build: (id) => `/v1/jobs/${id}/live`,
    jobId: true,
    methods: { GET: { role: 'approver', query: { attempt: DIGITS, round: DIGITS, seq: DIGITS, after: DIGITS } } },
  },
];
