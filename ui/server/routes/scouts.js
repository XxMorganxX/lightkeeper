// Scouts and the projects they look at (SPEC, Scouts).
import { DIGITS, REPO } from './values.js';

export default [
  // Scouts (SPEC, Scouts): the registry, their runs, and the owner's decision on each task.
  {
    pattern: /^\/v1\/scouts$/,
    build: () => '/v1/scouts',
    methods: { GET: { role: 'approver', query: {} }, POST: { role: 'approver', query: {}, body: true } },
  },
  {
    pattern: /^\/v1\/scouts\/([0-9]{1,9})\/(update|pause|resume|remove|run)$/,
    build: (n, verb) => `/v1/scouts/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  { pattern: /^\/v1\/projects$/, build: () => '/v1/projects', methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/projects\/(change|folder)$/,
    build: (verb) => `/v1/projects/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  { pattern: /^\/v1\/scout_runs$/, build: () => '/v1/scout_runs', methods: { GET: { role: 'approver', query: { agent: DIGITS, place: /^[a-z_]{1,40}$/, project: REPO } } } },
  {
    pattern: /^\/v1\/scout_runs\/(sr_[0-9a-f]{12})\/cancel$/,
    build: (id) => `/v1/scout_runs/${id}/cancel`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
  {
    pattern: /^\/v1\/scout_runs\/(sr_[0-9a-f]{12})\/transcript$/,
    build: (id) => `/v1/scout_runs/${id}/transcript`,
    methods: { GET: { role: 'approver', query: { session: DIGITS } } },
  },
  { pattern: /^\/v1\/scout_tasks$/, build: () => '/v1/scout_tasks', methods: { GET: { role: 'approver', query: {} } } },
  {
    pattern: /^\/v1\/scout_tasks\/([0-9]{1,9})\/(approve|dismiss)$/,
    build: (n, verb) => `/v1/scout_tasks/${n}/${verb}`,
    methods: { POST: { role: 'approver', query: {}, body: true } },
  },
];
