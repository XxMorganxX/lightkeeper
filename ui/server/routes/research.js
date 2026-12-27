// Research (SPEC, Research, plans and checks): reports, plan checks and the watch list.
import { DIGITS } from './values.js';

export default [
  // A research job's report (SPEC, Research, plans and checks), and the press that approves its plan. The service
  // approves every task the plan cites in the same act, or none of them.
  {
    pattern: /^\/v1\/jobs\/([^/]+)\/research_report$/,
    build: (id) => `/v1/jobs/${id}/research_report`,
    jobId: true,
    methods: { GET: { role: 'approver', query: { attempt: DIGITS } } },
  },
  {
    pattern: /^\/v1\/jobs\/([^/]+)\/approve_plan$/,
    build: (id) => `/v1/jobs/${id}/approve_plan`,
    jobId: true,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  // A plan check's stored report (SPEC, Research, plans and checks). Read only: nothing about a check is pressed.
  {
    pattern: /^\/v1\/jobs\/([^/]+)\/check_report$/,
    build: (id) => `/v1/jobs/${id}/check_report`,
    jobId: true,
    methods: { GET: { role: 'approver', query: { attempt: DIGITS } } },
  },
  // The research watch list: read, added to and removed from by the owner's presses.
  {
    pattern: /^\/v1\/research\/watches$/,
    build: () => '/v1/research/watches',
    methods: { GET: { role: 'approver', query: {} }, POST: { role: 'approver', query: {}, body: true } },
  },
  {
    pattern: /^\/v1\/research\/watches\/([0-9]{1,15})\/remove$/,
    build: (n) => `/v1/research/watches/${n}/remove`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
];
