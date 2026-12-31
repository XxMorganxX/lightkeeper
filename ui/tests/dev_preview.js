// Dev only: a fake queue service full of fixtures (every job status, a trace, transcripts) and
// made-up task sources (preview_sources.js), Task Lake and discussions (preview_talks.js), plus the real UI server in front of it,
// so the page can be looked at without a service.
//
//   node tests/dev_preview.js            prints a one-time link to open in a browser
//   LIGHTKEEPER_UI_PREVIEW_SOURCES=none|one|two|silent  how many task sources there are (one); silent: one that stopped
//   LIGHTKEEPER_UI_PREVIEW_MANY=<n>      that many more task sources and machines, to see long lists in the sidebar
//   LIGHTKEEPER_UI_PREVIEW_FAIL_AFTER=<seconds>  the running dark mode job reports failed that
//                                        long after start, to look at a failed terminal tab
//   LIGHTKEEPER_UI_PREVIEW_TRIAGE=off|shadow|act  the mode triage starts in (shadow)
//   LIGHTKEEPER_UI_PREVIEW_TRIAGE_PAUSED=1  triage acts but the service has paused it
//   LIGHTKEEPER_UI_PREVIEW_SERVICE_DOWN=1 the fake service starts not answering; send the
//                                        process SIGUSR2 to bring it up (and again to take it down)
//
//   LIGHTKEEPER_UI_PREVIEW_SCOUTS=up|some|down  how many scouts failed: the light is green, yellow or red
//   LIGHTKEEPER_UI_PREVIEW_STATE=first-run|no-code|one-machine  a Lightkeeper that is new (tests/preview_setup.js)
//   LIGHTKEEPER_UI_PREVIEW_SESSIONS=<n>  that many more sessions at work on the map in Terminals, to see a busy day
//   LIGHTKEEPER_UI_PREVIEW_MOVING=<seconds>  that often one of the four runs of a plan goes on to its next step, for Flow
//   LIGHTKEEPER_UI_PREVIEW_FILM=<mp4>    every plan has this film; without it, a reason for none
// Everything binds ephemeral ports on 127.0.0.1 and uses a temp folder for its key files.
// It is not a test (node --test does not pick it up) and must be stopped with Ctrl-C.
import http from 'node:http';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { start, loadConfig } from '../server.js';
import { previewResults, pressOnResult } from './fixtures/preview_results.js';
import { isNew, newWorkers, setupAnswer } from './preview_setup.js';
import { previewSources } from './preview_sources.js';
import { previewDiscussions, previewTaskLake } from './preview_talks.js';

const FILM = process.env.LIGHTKEEPER_UI_PREVIEW_FILM;
const now = () => Math.floor(Date.now() / 1000);
const T = now();
const sha = (seed) => crypto.createHash('sha1').update(seed).digest('hex');

let seq = 0;
const events = [];
const transcripts = new Map();
const streams = new Set();

function job(id, fields) {
  return {
    id,
    title: 'Untitled',
    prompt: 'Do the work.',
    repo: 'acme/web',
    base_branch: null,
    pin_machine: null,
    task_ref: null,
    source: 'desk-cli',
    status: 'held',
    stalled: false,
    machine: null,
    lease_until: null,
    attempt: 1,
    round: 0,
    branch: null,
    session_id: null,
    pr_url: null,
    head_sha: null,
    base_sha: null,
    delivered_sha: null,
    how: null,
    change: null,
    finishes: null,
    fix_job: null,
    can_deliver: [],
    feedback: null,
    note: null,
    created_at: T - 3600,
    updated_at: T - 600,
    released_at: null,
    started_at: null,
    ...fields,
  };
}

// Work orders written as people and sources write them, so the page's formatting can be seen.
const RATE_LIMIT_ORDER = [
  '# Rate limit the login endpoint',
  '',
  'Add a per-IP limit to `POST /login`.',
  '',
  '## What to build',
  '- A limit of **10 per minute** per IP',
  '  - Counted in the existing Redis client',
  '  - Keyed by the address behind the proxy',
  '    - `X-Forwarded-For` is trusted only from our load balancer',
  '- A `429` answer with a `Retry-After` header',
  '',
  '## Done when',
  '- [ ] The eleventh request in a minute gets `429`',
  '- [ ] Tests cover the limit and the header',
  '',
  '> Leave `/signup` alone. It has its own limit.',
].join('\n');
const SPEED_ORDER = [
  '# Alert when checkout gets slower',
  '',
  '## Outcome',
  'A nightly run times the checkout test and alerts on a slowdown.',
  '',
  '## Why it matters',
  'Checkout got slower for weeks before anyone looked.',
  '',
  '## Done when',
  '- [ ] A nightly run times the checkout test',
  '- [ ] A run slower than the baseline raises an alert',
  '- [ ] Results are only compared like for like',
].join('\n');

const jobs = [
  job('jb_a1a1a1a1a1a1', { title: 'Add rate limiting to the login endpoint', prompt: RATE_LIMIT_ORDER, created_at: T - 240, updated_at: T - 240, task_ref: 'TICKET-41',
    premise: { checked_sha: sha('seen'), seen: [
      { path: 'server/routes/login.js', line: 18, quote: "router.post('/login', login);", shows: 'The login route has no limiter in front of it.' },
      { path: 'server/app.js', line: 42, quote: 'app.use(router);', shows: 'No limit is set for the whole app either.' }] },
    preflight: { decision: 'uncertain', mode: 'enforce', reason: 'The proxy setting could not be confirmed.', checked_sha: sha('now'), digest: 'd', premise: 'changed' } }),
  job('jb_a2a2a2a2a2a2', { title: '<img src=x onerror=alert(1)> Bump docs dependencies', repo: 'acme/docs', created_at: T - 1900, updated_at: T - 1900, source: 'task-tracker' }),
  job('jb_a3a3a3a3a3a3', { title: 'Say which plan a customer is on', prompt: 'Show the plan beside the name.', repo: 'client/portal', created_at: T - 2600, updated_at: T - 2600 }),   // no machine has it
  job('jb_b1b1b1b1b1b1', { title: 'Rewrite the README quickstart', status: 'queued', pin_machine: 'desk', released_at: T - 300, updated_at: T - 300 }),
  job('jb_c1c1c1c1c1c1', { title: 'Fix the flaky checkout test', repo: 'acme/shop', status: 'changes_requested', machine: 'buildbox', round: 1, branch: 'lightkeeper/jb_c1c1c1c1c1c1-1', pr_url: 'https://github.com/acme/shop/pull/88', head_sha: sha('c1'), feedback: 'Do not retry the test; find the race.', released_at: T - 7200 }),
  job('jb_d1d1d1d1d1d1', { title: 'Migrate settings to TOML', repo: 'acme/cli', status: 'claimed', machine: 'buildbox', lease_until: T + 240, branch: 'lightkeeper/jb_d1d1d1d1d1d1-1', released_at: T - 120, updated_at: T - 20 }),
  job('jb_e1e1e1e1e1e1', { title: 'Add dark mode to the dashboard', status: 'running', machine: 'buildbox', lease_until: T + 200, started_at: T - 720, branch: 'lightkeeper/jb_e1e1e1e1e1e1-1', session_id: crypto.randomUUID(), released_at: T - 800 }),
  job('jb_e2e2e2e2e2e2', { title: 'Speed up image resizing', repo: 'acme/media', status: 'running', stalled: true, machine: 'desk', lease_until: T - 360, started_at: T - 2400, branch: 'lightkeeper/jb_e2e2e2e2e2e2-2', attempt: 2, released_at: T - 2500 }),
  // A job that came from a Task Tracker task (preview_sources.js).
  job('jb_52525252525a', { prompt: SPEED_ORDER, title: 'Alert when checkout gets slower', repo: 'acme/stock', status: 'running', machine: 'buildbox', lease_until: T + 220, started_at: T - 840, branch: 'lightkeeper/jb_52525252525a-1', session_id: crypto.randomUUID(), task_ref: 'task-tracker:ITEM-52', source: 'ui-sender', created_at: T - 1000, released_at: T - 900, updated_at: T - 30, prompt: 'Alert when checkout gets slower\n\nOutcome\nA nightly run times the checkout test and alerts on a slowdown.' }),
  job('jb_f3f3f3f3f3f3', { title: 'A job whose pull request URL is not GitHub', status: 'pr_open', machine: 'desk', pr_url: 'javascript:alert(1)', head_sha: sha('f3'), updated_at: T - 3000 }),
  job('jb_f4f4f4f4f4f4', { title: 'Tidy up request logging', status: 'merging', machine: 'buildbox', pr_url: 'https://github.com/acme/web/pull/410', head_sha: sha('f4'), updated_at: T - 5 }),
  job('jb_90909090901a', { title: 'Add a sitemap endpoint', status: 'merged', machine: 'buildbox', pr_url: 'https://github.com/acme/web/pull/400', head_sha: sha('m'), updated_at: T - 86400 }),
  job('jb_90909090902b', { title: 'Replace the date library', status: 'rejected', machine: 'desk', note: 'Too broad; split it up.', pr_url: 'https://github.com/acme/web/pull/401', updated_at: T - 90000 }),
  job('jb_90909090903c', { title: 'Upgrade the test runner', status: 'failed', machine: 'buildbox', note: 'The run ended without a commit.', updated_at: T - 7000 }),
  job('jb_90909090904d', { title: 'Translate the help pages', status: 'cancelled', note: 'Not now.', updated_at: T - 200000 }),
];

// Research (SPEC, Research, plans and checks): a plan waiting with three blocks and tasks left out, one approved
// with its two block jobs, one running and one dismissed.
const PLAN_WAITING = 'jb_e5e5e5e5e5e1';
const PLAN_DONE = 'jb_e5e5e5e5e5e2';
const research = (id, fields) => job(id, { kind: 'research', ticket_refs: [], context_refs: [], note_paths: [], prompt: 'The research order.', source: 'ui-sender', ...fields });
jobs.push(
  research(PLAN_WAITING, { title: 'Research acme/admin: Show the payment provider state and unify admin styles', repo: 'acme/admin', status: 'reported', machine: 'buildbox', created_at: T - 1500, released_at: T - 1490, started_at: T - 1400, updated_at: T - 320, ticket_refs: ['task-tracker:ITEM-55', 'task-tracker:ITEM-79', 'task-tracker:ITEM-70', 'task-tracker:ITEM-63', 'task-tracker:ITEM-99'], context_refs: ['task-tracker:ITEM-62', 'task-tracker:ITEM-64'] }),
  research(PLAN_DONE, { title: 'Research acme/api: the price list', repo: 'acme/api', status: 'planned', machine: 'buildbox', created_at: T - 30000, updated_at: T - 20000, ticket_refs: ['task-tracker:ITEM-58', 'task-tracker:ITEM-57'] }),
  job('jb_e5e5e5e5e5b1', { kind: 'code', title: 'Cache the price list for two seconds', repo: 'acme/api', status: 'merged', machine: 'buildbox', parent_job: PLAN_DONE, block: 1, ticket_refs: ['task-tracker:ITEM-58'], created_at: T - 20000, updated_at: T - 9000, pr_url: 'https://github.com/acme/api/pull/12', head_sha: sha('b1') }),
  job('jb_e5e5e5e5e5b2', { kind: 'code', title: 'Add a JSON flag to orders list', repo: 'acme/api', status: 'queued', parent_job: PLAN_DONE, block: 2, ticket_refs: ['task-tracker:ITEM-57'], created_at: T - 20000, updated_at: T - 20000, released_at: T - 20000 }),
  research('jb_e5e5e5e5e5e3', { title: 'Research acme/stock: checkout speed alerts', repo: 'acme/stock', status: 'running', machine: 'buildbox', created_at: T - 600, released_at: T - 590, started_at: T - 560, updated_at: T - 30, ticket_refs: ['task-tracker:ITEM-76', 'task-tracker:ITEM-77'], input_key: 'a'.repeat(64), source: 'buildbox-researcher' }),
  // Research said no: the set stays separate, with why.
  research('jb_e5e5e5e5e5e6', { title: 'Research acme/stock: sync retries and logging', repo: 'acme/stock', status: 'declined', machine: 'buildbox', created_at: T - 7000, updated_at: T - 6400, ticket_refs: ['task-tracker:ITEM-74', 'task-tracker:ITEM-75'], input_key: 'b'.repeat(64), source: 'buildbox-researcher' }),
  research('jb_e5e5e5e5e5e4', { title: 'Research acme/admin: delivery cut-off', repo: 'acme/admin', status: 'rejected', machine: 'buildbox', created_at: T - 90000, updated_at: T - 80000 }),
);

const reportBlock = (fields) => ({ explanation: '', touches: [], leaves_alone: 'Nothing else.', done_when: [], size: 'small', risk: 'Low.', work_order: 'Do the change described above.', ...fields });
const researchReports = new Map([
  [PLAN_WAITING, {
    summary: 'Flag a silent payment provider, show the last stock count and keep popup styles consistent.\n\nWhy together: All four tasks help staff judge what the admin page shows. The light and timeout share one check. The footer and styling can ship independently.',
    blocks: [
      reportBlock({ blast_radius: { level: 'narrow', why: 'Only the admin page gains a lamp; nothing else reads or writes what it adds.' }, todo: ['Ask the provider once a minute', 'Clear the lamp when a read times out', 'Wire the lamp into the admin page', 'Test fresh, stale and timed-out reads'], title: 'Flag a silent payment provider', explanation: 'A light will show when the payment provider stops responding.\nToday: A silent provider looks fine\nAfter: A lamp goes dark on an outage\nWho notices: Anyone on the admin page\n\nImpact: You can spot an outage before customers do.', tickets: ['task-tracker:ITEM-55', 'task-tracker:ITEM-79'], touches: ['admin/provider_light.js', 'admin/index.html'], leaves_alone: 'The checkout itself and the provider.', done_when: ['The lamp is lit after a good answer', 'The lamp goes dark when the endpoint does not answer'], size: 'small', work_order: '1. Update `admin/provider_light.js` to ask the provider once a minute.\n2. Apply a timeout and clear the last successful status on failure.\n3. Wire the light into `admin/index.html`.\n4. Test a fresh response, a stale response and a timeout.', risk: 'A slow endpoint could stall the panel; it would show as a frozen clock. The read has a timeout.' }),
      reportBlock({ blast_radius: { level: 'narrow', why: 'Only the footer timestamp changes.' }, title: 'Show the last stock count', explanation: 'The footer will show how long ago the stock was counted.\n\nImpact: You can tell whether the data is still current.', tickets: ['task-tracker:ITEM-70'], work_order: '1. Pass the time of the last stock count to `admin/footer.js`.\n2. Format it as relative time. Test missing and stale timestamps.', touches: ['admin/footer.js'], leaves_alone: 'The header and the lamp from block 1.', done_when: ['The footer shows the time of the last answer'], size: 'small', risk: 'None worth naming.' }),
      reportBlock({ blast_radius: { level: 'moderate', why: 'Every popup loads the merged file, so a mistake shows in all three at once.' }, title: 'Share one stylesheet across all popups', explanation: 'All popups will use the same styles.\n\nImpact: Future visual fixes apply to every popup at once.', tickets: ['task-tracker:ITEM-63'], touches: ['admin/popups/*.css'], leaves_alone: 'Every other stylesheet.', done_when: ['One popup stylesheet remains', 'Screenshots of the three popups match before and after'], size: 'medium', risk: 'A popup could change look; the screenshots would show it. (Escaping check: <img src=x onerror="window.__xss=1"> and <script>window.__xss=2</script> must show as text.)', work_order: '## Steps\n\n1. Merge `a.css` and `b.css` into **one** file.\n2. <img src=x onerror="window.__xss=3"> stays text; [a link](javascript:window.__xss=4) stays inert.' }),
    ],
    // The plan's top-level steps: one per run, plus what the owner does.
    todo: ['Run 1: flag a silent payment provider', 'Run 2: show the last stock count', 'Run 3: share one popup stylesheet', 'Compare the popup screenshots before merging run 3'],
    left_out: [
      { ticket: 'task-tracker:ITEM-62', why: 'Another executor has claimed it.' },
      { ticket: 'task-tracker:ITEM-99', why: 'It is no longer listed; it may have been closed by hand.' },
      { ticket: 'task-tracker:ITEM-64', why: 'It waits on your decision in ITEM-60 about which courier to offer.' },
    ],
  }],
  ['jb_e5e5e5e5e5e6', {
    verdict: 'decline',
    reason: 'The retry lives in the sync job and the log file in the server; done together they would share a pull request and nothing else.',
    summary: '',
    blocks: [],
    left_out: [
      { ticket: 'task-tracker:ITEM-74', why: 'A small change to the sync job; fine on its own.' },
      { ticket: 'task-tracker:ITEM-75', why: 'Needs a choice of where the log lives first.' },
    ],
  }],
  [PLAN_DONE, {
    summary: 'Two small changes to the shop API.',
    blocks: [
      reportBlock({ title: 'Cache the price list for two seconds', tickets: ['task-tracker:ITEM-58'], touches: ['api/prices.ts'], done_when: ['Two calls within two seconds read once'] }),
      reportBlock({ title: 'Add a JSON flag to orders list', tickets: ['task-tracker:ITEM-57'], touches: ['cli/orders.ts'], done_when: ['orders list --json prints JSON'] }),
    ],
    left_out: [],
  }],
]);
let watches = [
  { id: 1, repo: 'acme/admin', topic: 'The admin page and its sync', added_by: 'ui-approver', added_at: T - 86400 * 3 },
  { id: 2, repo: 'acme/stock', topic: '', added_by: 'ui-approver', added_at: T - 86400 },
];
let nextWatch = 3;

// Finished results in every state there is (tests/fixtures/preview_results.js).
const finished = previewResults({ job, T });
jobs.push(...finished.jobs);
// Newest first, as the service lists them.
jobs.sort((a, b) => b.created_at - a.created_at);

const preferred = { 'acme/web': 'desk' };
const workers = [
  { machine: 'buildbox', last_seen: T - 4, sessions_at_once: 1000, repos: ['acme/web', 'acme/shop', 'acme/cli', 'acme/docs', 'acme/api', 'acme/admin', 'acme/stock'], online: true, about_at: T - 100,
    about: { logins: [
      { id: 'default', runs: true, state: 'ready', email: 'keeper@example.com', organization: "keeper@example.com's Organization", plan: 'max_20x', method: 'claude.ai', expires_at: T + 25 * 86400, checked_at: T - 100, windows: [{ name: 'five_hour', used: 0.22, resets_at: T + 7000, status: 'allowed' }, { name: 'seven_day', used: 0.86, resets_at: T + 200000, status: 'allowed' }] },
      { id: 'work', runs: false, state: 'expired', email: 'keeper@example.com', organization: 'Acme Lighthouses', plan: 'other', method: 'claude.ai', expires_at: T - 9e5, checked_at: T - 100, windows: [] },
      { id: 'spare', runs: false, state: 'limited', email: 'second@example.com', organization: null, plan: 'pro', method: 'claude.ai', expires_at: T + 90000, checked_at: T - 100, windows: [{ name: 'seven_day', used: 1.02, resets_at: T + 90000, status: 'rejected' }] },
    ], claude_version: '2.1.356', os_version: 'macOS 26.1', commit: sha('lightkeeper'), dirty: false, started_at: T - 90000,
      codex: { state: 'ready', email: 'keeper@example.com', plan: 'plus', method: 'chatgpt', version: '0.167.1', checked_at: T - 100, windows: [{ name: 'seven_day', used: 0.18, resets_at: T + 300000, status: null }] } } },
  { machine: 'desk', last_seen: T - 2400, repos: ['acme/web', 'acme/media'], online: false, about_at: T - 2500, about_stale: true,
    about: { logins: [{ id: 'default', runs: true, state: 'ready', email: 'keeper@example.com', organization: null, plan: 'max_20x', method: 'claude.ai', expires_at: null, checked_at: T - 2500, windows: [] }], claude_version: '2.1.355', os_version: 'macOS 15.5', commit: sha('lightkeeper-old'), dirty: true, started_at: T - 9000,
      codex: { state: 'signed_out', email: null, plan: null, method: null, version: '0.167.1', checked_at: T - 2500, windows: [] } } },
  { machine: 'spare', last_seen: T - 9, repos: [], online: true, about: null, about_at: null },
];
// A long list, to see the sidebar run out of room: the last one is offline.
for (let i = 1; i <= (Number(process.env.LIGHTKEEPER_UI_PREVIEW_MANY) || 0); i += 1) workers.push({ machine: `runner-${i}`, last_seen: T - 9, repos: ['acme/web'], online: i !== Number(process.env.LIGHTKEEPER_UI_PREVIEW_MANY), about: null, about_at: null });

function addEvent(fields) {
  seq += 1;
  const event = { seq, id: crypto.randomUUID(), ts: now(), received_at: now(), job_id: null, actor: 'service', actor_role: 'service', machine: null, attempt: 1, round: 0, kind: 'job.updated', summary: '', detail: {}, ...fields };
  events.push(event);
  for (const res of streams) res.write(`id: ${event.seq}\ndata: ${JSON.stringify(event)}\n\n`);
  return event;
}

// A full trace for the job in review.
const F1 = 'jb_f1f1f1f1f1f1';
const traceSteps = [
  ['job.enqueued', 'desk-cli', 'sender', null, 'Job added: Handle empty carts gracefully', { status: 'held' }],
  ['job.released', 'ui-approver', 'approver', null, 'Released for a machine', {}],
  ['job.claimed', 'buildbox-worker', 'worker', 'buildbox', 'Claimed by buildbox', { lease_until: T - 4500 }],
  ['worker.worktree_created', 'buildbox-worker', 'worker', 'buildbox', 'Worktree created on lightkeeper/jb_f1f1f1f1f1f1-1', { path: '~/.lightkeeper/work/worktrees/jb_f1f1f1f1f1f1-1' }],
  ['run.started', 'buildbox-worker', 'worker', 'buildbox', 'Run started', { session_id: '6f1c…' }],
  ['session.SessionStart', 'buildbox-worker', 'worker', 'buildbox', 'Session started', {}],
  ['tool.denied', 'buildbox-worker', 'worker', 'buildbox', 'Bash refused by the hook: git push', { tool: 'Bash', command: 'git push origin HEAD', reason: 'blocklisted command' }],
  ['session.Stop', 'buildbox-worker', 'worker', 'buildbox', 'Turn finished', { background_tasks: 0 }],
  ['transcript.stored', 'buildbox-worker', 'worker', 'buildbox', 'Transcript stored for attempt 1, round 0', { bytes: 4211 }],
];
traceSteps.forEach(([kind, actor, role, machine, summary, detail], i) => {
  const e = addEvent({ job_id: F1, kind, actor, actor_role: role, machine, summary, detail });
  e.ts = T - 5000 + i * 300;
});
const K52 = 'jb_52525252525a';
[
  ['job.enqueued', 'ui-sender', 'sender', null, 'Job added', { status: 'held' }, 1000],
  ['job.released', 'ui-approver', 'approver', null, 'Released for a machine', {}, 900],
  ['job.claimed', 'buildbox-worker', 'worker', 'buildbox', 'Claimed by buildbox', {}, 880],
  ['worker.worktree_created', 'buildbox-worker', 'worker', 'buildbox', 'Worktree created', { base_branch: 'main' }, 860],
  ['session.SessionStart', 'buildbox-worker', 'worker', 'buildbox', 'Session started', {}, 840],
  ['tool.denied', 'buildbox-worker', 'worker', 'buildbox', 'Bash refused by the hook: git push', { tool_name: 'Bash', input: 'git push origin HEAD', source: 'hook' }, 240],
].forEach(([kind, actor, role, machine, summary, detail, secondsAgo]) => {
  addEvent({ job_id: K52, kind, actor, actor_role: role, machine, summary, detail }).ts = T - secondsAgo;
});
for (const j of jobs) if (j.id !== F1 && j.id !== K52) addEvent({ job_id: j.id, kind: 'job.enqueued', actor: j.source, actor_role: 'sender', summary: `Job added: ${j.title}`, detail: { status: 'held' } }).ts = j.created_at;

for (const [id, kind, detail, ago] of finished.events) addEvent({ job_id: id, kind, actor: 'buildbox-worker', actor_role: 'worker', machine: 'buildbox', summary: '', detail }).ts = T - ago;

// Current suggestions and a recorded approval from a previous active pass.
const triageDecision = (decision, fields, reason, secondsAgo, extra = {}) => {
  addEvent({ kind: 'triage.decided', actor: 'buildbox-triage', actor_role: 'triager', attempt: null, round: null, ...fields, summary: `buildbox-triage decided ${decision}`, detail: { decision, reason, size: 'small', confidence: 0.92, outside_effects: false, model: 'claude-opus-5-5', note: decision === 'would_run' ? 'shadow mode: nothing was done' : null, task_ref: null, ...extra } }).ts = T - secondsAgo;
};
triageDecision('would_run', { job_id: null }, 'A bounded change to orders list with a checkable done-when; the owner asked for it.', 5400, { task_ref: 'task-tracker:ITEM-57' });
triageDecision('ask', { job_id: null }, 'Small and in one repo, but the work order does not say which count time to show.', 5000, { task_ref: 'task-tracker:ITEM-70', confidence: 0.7 });
triageDecision('would_run', { job_id: null }, 'Moving notes between two folders of one repo; small and checkable.', 4800, { task_ref: 'task-tracker:ITEM-71' });
triageDecision('ask', { job_id: null }, 'Changing a DNS record acts on a live service outside the repo.', 4700, { task_ref: 'task-tracker:ITEM-73', size: 'small', confidence: 0.97, outside_effects: true });
triageDecision('would_run', { job_id: 'jb_a1a1a1a1a1a1' }, 'Rate limiting the login endpoint is a focused fix with tests named in the work order.', 200);
triageDecision('ask', { job_id: 'jb_a2a2a2a2a2a2' }, 'The title carries markup; the work order is unclear about which dependencies.', 1800);
triageDecision('would_run', { job_id: 'jb_38383838383a' }, 'A small settings change the owner wrote.', 8900, { task_ref: 'task-tracker:ITEM-38' });
triageDecision('would_run', { job_id: null }, 'A bounded improvement to the admin page.', 180,
  { task_ref: 'task-tracker:ITEM-78', work_category: 'Visual design' });
triageDecision('run', { job_id: 'jb_52525252525a' }, 'This adds a local regression check with a clear pass threshold.', 930, {
  task_ref: 'task-tracker:ITEM-52',
});
addEvent({ kind: 'task_sources.approved', job_id: 'jb_52525252525a', actor: 'buildbox-triage', actor_role: 'triager', attempt: null, round: null, summary: 'Approved task-tracker:ITEM-52', detail: { task_ref: 'task-tracker:ITEM-52' } }).ts = T - 929;

// The proposer's candidates and the decline they led to.
const proposal = (refs, reason, outcome, extra, secondsAgo) => {
  addEvent({ kind: 'research.proposed', job_id: null, actor: 'buildbox-researcher', actor_role: 'researcher', attempt: null, round: null, summary: `buildbox-researcher proposed ${refs.length} tasks`, detail: { watch_id: 2, repo: 'acme/stock', ticket_refs: refs.map((n) => `task-tracker:ITEM-${n}`), key: crypto.createHash('sha256').update(refs.join()).digest('hex'), reason, outcome, ...extra } }).ts = T - secondsAgo;
};
proposal([74, 75], 'Both change how the stock sync reports trouble.', 'added', { job_id: 'jb_e5e5e5e5e5e6' }, 7100);
addEvent({ kind: 'run.declined', job_id: 'jb_e5e5e5e5e5e6', actor: 'buildbox-worker', actor_role: 'worker', machine: 'buildbox', summary: 'Research kept the tasks separate', detail: { reason: 'The retry lives in the sync job and the log file in the server; done together they would share a pull request and nothing else.' } }).ts = T - 6400;
proposal([76, 77], 'Both are small changes to the admin footer and its refresh.', 'added', { job_id: 'jb_e5e5e5e5e5e3' }, 650);
proposal([74, 75], 'Both change how the stock sync reports trouble.', 'skipped', { skip_reason: 'already_evaluated' }, 400);
proposal([75, 78], 'Logging and the accent colour both touch settings.', 'skipped', { skip_reason: 'cap_reached' }, 120);

const transcriptLines = (rows) => rows.map((r) => JSON.stringify(r)).join('\n') + '\n';
transcripts.set(`${F1}/1-0`, transcriptLines([
  { type: 'user', isMeta: true, message: { role: 'user', content: '<command-name>/init</command-name>' } },
  { type: 'user', message: { role: 'user', content: 'When the cart is empty, the checkout page throws. Show an empty state with a link back to the shop instead, and add a test.' } },
  { type: 'assistant', message: { content: [{ type: 'thinking', thinking: 'private reasoning that is not shown' }, { type: 'text', text: "I'll look at the checkout page first." }] } },
  { type: 'assistant', message: { content: [{ type: 'tool_use', id: 't1', name: 'Read', input: { file_path: 'src/checkout/page.tsx' } }] } },
  { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't1', content: "export function Checkout({ cart }) {\n  const total = cart.items.reduce((s, i) => s + i.price, 0);\n  return <Summary first={cart.items[0].name} total={total} />;\n}" }] } },
  { type: 'assistant', isSidechain: true, message: { content: [{ type: 'text', text: 'sidechain chatter that is not shown' }] } },
  { type: 'assistant', message: { content: [{ type: 'text', text: '`cart.items[0]` is undefined for an empty cart. Adding an early return with an empty state.' }, { type: 'tool_use', id: 't2', name: 'Edit', input: { file_path: 'src/checkout/page.tsx', old_string: 'const total', new_string: 'if (cart.items.length === 0) return <EmptyCart />;\n  const total' } }] } },
  { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't2', content: [{ type: 'text', text: 'The file has been updated.' }] }] } },
  { type: 'assistant', message: { content: [{ type: 'tool_use', id: 't3', name: 'Bash', input: { command: 'git push origin HEAD', description: 'Push the branch' } }] } },
  { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't3', is_error: true, content: 'Refused by the Lightkeeper hook: git push is not allowed in a run.' }] } },
  { type: 'assistant', message: { content: [{ type: 'tool_use', id: 't4', name: 'Bash', input: { command: 'npm test -- checkout' } }] } },
  { type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 't4', content: 'PASS src/checkout/page.test.tsx\n  ✓ renders an empty state for an empty cart (12 ms)\n\nTests: 1 passed' }] } },
  { type: 'assistant', message: { content: [{ type: 'text', text: '## Done\n\nThe checkout page now shows an empty state when the cart is empty.\n\n- **Changed**\n  - `checkout/page.tsx`: an early return with the empty state\n  - `checkout/page.test.tsx`: one new test\n- **Not changed**\n  - The cart API\n\n| Check | Result |\n|---|---|\n| Unit tests | 42 pass |\n| Lint | clean |\n\nI committed the change.' }] } },
]) + 'this line is not JSON, to show how unreadable lines are reported\n');
const F2 = 'jb_f2f2f2f2f2f2';
for (const round of [0, 1, 2]) {
  transcripts.set(`${F2}/1-${round}`, transcriptLines([
    { type: 'user', message: { content: round === 0 ? 'Add CSV export to the reports page.' : round === 1 ? 'Feedback: the header row is missing.' : 'Feedback: Quote fields that contain commas.' } },
    { type: 'assistant', message: { content: [{ type: 'text', text: `Round ${round}: done.` }] } },
  ]));
}

function transcriptList(jobId) {
  return [...transcripts.keys()].filter((k) => k.startsWith(`${jobId}/`)).map((k) => {
    const [attempt, round] = k.split('/')[1].split('-').map(Number);
    const body = transcripts.get(k);
    return { attempt, round, session_id: crypto.randomUUID(), bytes: Buffer.byteLength(body), sha256: crypto.createHash('sha256').update(body).digest('hex'), stored_at: T - 900 };
  });
}

function sendJson(res, status, payload) {
  res.writeHead(status, { 'content-type': 'application/json' });
  res.end(JSON.stringify(payload));
}
const fail = (res, status, code, message) => sendJson(res, status, { error: { code, message } });

function act(j, action, body, res) {
  const t = now();
  const transition = (status, kind, summary, extra = {}, detail = extra) => {
    Object.assign(j, { status, updated_at: now(), ...extra });
    addEvent({ job_id: j.id, kind, actor: 'ui-approver', actor_role: 'approver', summary, detail, attempt: j.attempt, round: j.round });
    if (!res.headersSent) sendJson(res, 200, { job: j });
  };
  const refuse = (status, code, message) => { fail(res, status, code, message); return true; };
  if (pressOnResult(j, action, body, { transition, fail: refuse, after: (ms, act) => setTimeout(act, ms).unref() })) return undefined;
  const wrong = () => fail(res, 409, 'wrong_state', `The job is ${j.status}.`);
  switch (action) {
    case 'release':
      return j.status === 'held' ? transition('queued', 'job.released', 'Released for a machine', { released_at: t }) : wrong();
    case 'send_back':
      if (!body.note || !String(body.note).trim()) return fail(res, 400, 'note_required', 'A send-back needs a note.');
      return ['in_review', 'pr_open'].includes(j.status) ? transition('changes_requested', 'job.sent_back', 'Sent back with feedback', { feedback: body.note, round: j.round + 1 }, { note: body.note }) : wrong();
    case 'reject':
      if (j.status === 'reported') return transition('rejected', 'job.rejected', 'Plan dismissed', { note: body.note || null });
      return ['in_review', 'pr_open'].includes(j.status) ? transition('rejected', 'job.rejected', 'Rejected', { note: body.note || null }) : wrong();
    case 'requeue':
      if (!['failed', 'rejected', 'cancelled'].includes(j.status) && !j.stalled) return wrong();
      return transition('queued', 'job.requeued', 'Requeued as a new attempt', { attempt: j.attempt + 1, round: 0, stalled: false, machine: null, pr_url: null, head_sha: null });
    case 'cancel':
      return ['held', 'queued', 'claimed', 'running', 'failed', 'changes_requested'].includes(j.status) ? transition('cancelled', 'job.cancelled', 'Cancelled', { note: body.note || null, stalled: false }) : wrong();
    case 'approve_plan': {
      // One coding job per block, queued in order.
      const report = researchReports.get(j.id);
      if (j.status !== 'reported' || !report) return wrong();
      const made = report.blocks.map((block, index) => {
        const id = `jb_${crypto.randomBytes(6).toString('hex')}`;
        const child = job(id, { kind: 'code', title: block.title, repo: j.repo, status: 'queued', parent_job: j.id, block: index + 1, ticket_refs: block.tickets, created_at: now(), updated_at: now(), released_at: now(), source: 'ui-approver' });
        jobs.unshift(child);
        addEvent({ job_id: id, kind: 'job.enqueued', actor: 'ui-approver', actor_role: 'approver', summary: `queued block ${index + 1}`, detail: { status: 'queued', parent_job: j.id, block: index + 1, ticket_refs: block.tickets } });
        return child;
      });
      Object.assign(j, { status: 'planned', updated_at: now() });
      addEvent({ job_id: j.id, kind: 'job.plan_approved', actor: 'ui-approver', actor_role: 'approver', summary: `approved the plan: ${made.length} blocks queued`, detail: { jobs: made.map((one) => one.id) } });
      return sendJson(res, 200, { job: j, jobs: made });
    }
    default:
      return fail(res, 404, 'not_found', 'No such call.');
  }
}

const misses = { window: 10, allowed: 3, settled: 0, not_worth: 0, paused: false };
let triageMode = process.env.LIGHTKEEPER_UI_PREVIEW_TRIAGE_PAUSED
  ? { mode: 'act', set_by: 'ui-approver', set_at: T - 6 * 86400, release_daily_max: 5, misses: { ...misses, settled: 9, not_worth: 4, paused: true } }
  : { mode: process.env.LIGHTKEEPER_UI_PREVIEW_TRIAGE || (isNew ? 'off' : 'shadow'), set_by: null, set_at: null, release_daily_max: 5, misses };

// A run with no graph that left the owner a CI file to add.
const CI_FILE = ['.github/workflows/test.yml', 'name: test', 'on: push', 'jobs:', '  test:', '    runs-on: ubuntu-latest', '    steps:',
  '      - uses: actions/checkout@v4', '      - run: npm ci', '      - run: npm test', ''].join('\n');
const ciAction = (id, instruction) => ({ id, ref: '', instruction, owner: 'owner', timing: 'before merge', effect: 'blocks_merge', reason: 'A run cannot write a CI file.' });
const ciReport = { outcome: 'ready', health: 'ok', capture: 'complete', note: 'The export is tested. The CI file is left for you.', run: {},
  answers: [{ seq: 1, result: 'Done.', structured_output: { status: 'done', summary: 'The export is tested.', actions: [ciAction('a1', CI_FILE), ciAction('a2', 'Turn on the required check once it is green.')] } }] };

// The scouts: one looking now, one that failed, one no machine holds, one with a folder.
const look = (status, hours, note = null) => ({ id: 'sr_' + 'c'.repeat(12), status, machine: 'buildbox', requested_at: T - hours * 3600, started_at: T - hours * 3600, ended_at: status === 'running' ? null : T - hours * 3600 + 200, note });
const failing = { up: [], some: ['shop'], down: ['web', 'shop', 'cli'] }[process.env.LIGHTKEEPER_UI_PREVIEW_SCOUTS || 'some'];
const scoutProject = (name, fields) => ({ key: `acme/${name}`, name, repo: `acme/${name}`, folder: name, about: `The ${name} of Acme.`, kind: 'software', listed: true, level: 'weekly', intentions: ['security', 'user_flow'], machines: ['buildbox'], start: null, waiting: 0, held_back: false,
  last_look: failing.includes(name) ? look('failed', 5, 'The machine stopped answering, so the run was given up.') : look('done', 30), next_look_at: T + 138 * 3600, ...fields });
const scoutProjects = [
  scoutProject('web', failing.includes('web') ? {} : { last_look: look('running', 0.05) }), scoutProject('shop', { next_look_at: T + 20 * 3600 }), scoutProject('cli', { level: 'monthly', next_look_at: T + 600 * 3600 }),
  scoutProject('internal-tools-with-a-rather-long-name', { machines: [], last_look: null, next_look_at: null }), scoutProject('docs', { level: null, last_look: null, next_look_at: null }),
];
const scoutAgent = (id, fields) => ({ id, name: 'Project scout', by_project: true, machine: '', path: null, exclude: [], system_prompt: 'You look after codebases.', request: 'What would most improve this codebase?', model: 'sonnet', every_hours: null, projects_max: 1, active_days: 14, tasks_max: 2, scouts_max: 3, intentions: [], events: [], film: true, enabled: true, waiting: 1, held_back: false, next_run_at: null, last_run: null, ...fields });
const scoutAgents = [scoutAgent(1), ...(failing.length === 3 ? [] : [scoutAgent(2, { name: 'Codebase health', by_project: false, machine: 'buildbox', path: '~/code', every_hours: 24, next_run_at: T + 9 * 3600, waiting: 0 })])];
const scoutRuns = [{ ...look('done', 30), agent_id: 1, agent_name: 'Project scout', started_by: 'service', project: 'acme/web', survey: null, trigger: null, intentions: ['security'],
  sessions: [{ n: 1, project: 'web', role: 'scout', intention: 'security', findings: [{ finding: 'The session cookie has no expiry.' }], accepted: [], refused: [], summary: 'Read the login flow.', note: null, cost_usd: 0.4, transcript_bytes: 0 },
    { n: 2, project: 'web', role: 'chooser', intention: null, findings: [], accepted: ['SC-1'], refused: [], summary: 'One is worth doing.', note: null, cost_usd: 0.3, transcript_bytes: 0 }] }];
const scoutTask = { n: 1, ref: 'SC-1', title: 'Let a login session end by itself', repo: 'acme/web', project: 'web', size: 'small', importance: 'high', intention: 'security', critical_why: null, outcome: 'A login lasts 30 days.', why: 'A lost desk stays signed in for good.', done_when: ['The cookie has an expiry.'], evidence: [], machines: ['buildbox'], state: 'waiting', agent_name: 'Project scout', created_at: T - 29 * 3600, sha: sha('web'), film: null };

const sources = previewSources({ how: isNew ? 'none' : process.env.LIGHTKEEPER_UI_PREVIEW_SOURCES || 'one', jobs, job, addEvent,
  throwAway: (item) => { trashItems = [{ n: 10 + trashItems.length, ...item }, ...trashItems]; } });

const heldRepos = [...new Set((isNew ? newWorkers : workers).flatMap((worker) => worker.repos))].sort();
const taskLake = isNew ? () => null : previewTaskLake({ jobs, job, addEvent, repos: heldRepos });
const discussions = isNew ? () => null : previewDiscussions({ tasks: sources.all, jobs, repos: heldRepos });
const EMPTY = { '/v1/task_lake': { dumps: [], ideas: [], runs: [], reasons: [], repos: heldRepos }, '/v1/task_lake/decisions': { decisions: [], counts: null }, '/v1/discussions': { discussions: [] } };

function route(req, res, body) {
  const url = new URL(req.url, 'http://fake');
  const p = url.pathname;
  if (!/^Bearer lk_[0-9a-f]{64}$/.test(req.headers.authorization || '')) return fail(res, 401, 'unauthorized', 'No or unknown token.');
  if (p === '/v1/whoami') return sendJson(res, 200, { name: 'desk-page', role: 'approver', machine: null });
  const setUp = setupAnswer(req.method, p, body);
  if (setUp) return sendJson(res, setUp.status, setUp.payload);
  if (p === '/v1/workers') return sendJson(res, 200, { workers: isNew ? newWorkers : workers, preferred });
  if (p === '/v1/workers/preferred') {
    const { repo, machine } = JSON.parse(body || '{}');
    if (machine) preferred[repo] = machine; else delete preferred[repo];
    return sendJson(res, 200, { preferred });
  }
  const given = JSON.parse(body || '{}');
  const answered = sources.answer(req.method, url, given) || taskLake(req.method, p, given) || discussions(req.method, p, given);
  if (answered) return sendJson(res, ...answered);
  if (EMPTY[p] && req.method === 'GET') return sendJson(res, 200, EMPTY[p]);
  if (p === '/v1/jobs' && req.method === 'GET') {
    if (url.searchParams.get('view') !== 'today') return sendJson(res, 200, { jobs });
    // What your press is about comes in the list: each checked job's packet, in short.
    return sendJson(res, 200, { jobs: jobs.map((j) => {
      const packet = finished.packets.get(j.id);
      if (!packet) return j;
      const { parent, summary, ...short } = packet;
      return { ...j, review_summary: { ...short, authorized_refs: j.finishes || [] } };
    }) });
  }
  // What is not right about a merge of the one open pull request that has it.
  const concerned = /^\/v1\/jobs\/(jb_[0-9a-f]{12})\/merge_concerns$/.exec(p);
  if (concerned) {
    const one = jobs.find((j) => j.id === concerned[1]);
    return sendJson(res, 200, { head_sha: one?.head_sha, stops: one?.merge_look?.stops || [], concerns: [{ key: 'check:CI/lint:failed', kind: 'check', name: 'lint', state: 'failed', text: 'The check lint failed on GitHub.' }] });
  }
  // Triage's mode.
  if (p === '/v1/triage/mode' && req.method === 'GET') return sendJson(res, 200, triageMode);
  if (p === '/v1/triage/mode' && req.method === 'POST') {
    const { mode } = JSON.parse(body || '{}');
    if (!['off', 'shadow', 'act'].includes(mode)) return fail(res, 400, 'invalid_field', "Field 'mode' must be off, shadow or act.");
    if (mode === triageMode.mode && mode !== 'act') return fail(res, 409, 'triage_mode_unchanged', `Triage is already in ${mode} mode.`);
    addEvent({ kind: 'triage.mode_set', job_id: null, actor: 'ui-approver', actor_role: 'approver', attempt: null, round: null, summary: `ui-approver set triage to ${mode} mode`, detail: { mode, previous: triageMode.mode } });
    triageMode = { ...triageMode, mode, set_by: 'ui-approver', set_at: Math.floor(Date.now() / 1000), misses };
    return sendJson(res, 200, triageMode);
  }
  if (p === `/v1/jobs/${F1}/final_reports`) return sendJson(res, 200, { reports: [{ attempt: 1, round: 0, digest: 'ci', outcome: 'ready' }] });
  if (p === `/v1/jobs/${F1}/final_reports/1/0`) return sendJson(res, 200, { digest: 'ci', report: ciReport });
  const reported = /^\/v1\/jobs\/(jb_[0-9a-f]{12})\/final_reports(\/\d+\/\d+)?$/.exec(p);
  if (reported) {
    const one = finished.reports.get(reported[1]);
    if (reported[2]) return one ? sendJson(res, 200, one) : fail(res, 404, 'not_found', 'No such report.');
    return sendJson(res, 200, { reports: one ? [{ digest: one.digest, attempt: one.report.attempt, round: one.report.round, outcome: 'ready', task_result: 'verified' }] : [] });
  }
  if (p === '/v1/scouts' && req.method === 'GET') return sendJson(res, 200, { agents: scoutAgents, limits: { models: ['sonnet', 'opus'], events: ['commit', 'failed_run', 'signal'], intentions: [{ key: 'security', name: 'Security', looks_for: 'Ways in.' }, { key: 'user_flow', name: 'User flow', looks_for: 'Dead ends.' }] } });
  if (p === '/v1/projects') return sendJson(res, 200, { projects: scoutProjects, reports: [{ machine: 'desk', folder: '~/code', problem: null, seen_at: T - 600 }], kinds: [{ key: 'software', name: 'Software' }], scout: { id: 1, name: 'Project scout', enabled: true },
    levels: [{ key: 'weekly', name: 'Weekly', every_hours: 168, events: ['commit'] }, { key: 'monthly', name: 'Monthly', every_hours: 720, events: [] }, { key: 'off', name: 'Off', every_hours: null, events: [] }] });
  if (p === '/v1/scout_tasks') return sendJson(res, 200, { tasks: [scoutTask] });
  if (p === '/v1/scout_runs') return sendJson(res, 200, { runs: url.searchParams.get('place') === 'weekly' ? scoutRuns : [] });
  // Needs attention and the bell (SPEC, When something fails; Trash, bell and what needs you).
  if (p === '/v1/attention') return sendJson(res, 200, { items: attentionItems, count: attentionItems.length });
  if (p === '/v1/notifications/seen') {
    bellSeen = Math.max(bellSeen, JSON.parse(body).seq);
    return sendJson(res, 200, { seen: bellSeen, unread: told.filter((item) => item.seq > bellSeen).length });
  }
  if (p === '/v1/notifications' && req.method === 'POST') {
    const { message, explanation, next, job_id: about } = JSON.parse(body);
    tell(0, 'action_failed', 'bad', about || null, message, { why: explanation || '', next: next || null });
    return sendJson(res, 200, { recorded: true });
  }
  if (p === '/v1/notifications') {
    const before = Number(url.searchParams.get('before')) || Infinity;
    const page = told.filter((item) => item.seq < before);
    return sendJson(res, 200, { items: page.slice(0, 8), next: page.length > 8 ? page[7].seq : null, seen: bellSeen, unread: told.filter((item) => item.seq > bellSeen).length });
  }
  // Learnings (SPEC, Learnings).
  if (p === '/v1/learnings') {
    const counts = { new: 0, kept: 0, dismissed: 0 };
    for (const one of learnings) counts[one.state] += 1;
    return sendJson(res, 200, { learnings, counts, suggestions });
  }
  const grouped = /^\/v1\/learnings\/groups\/([0-9]+)\/(confirm|decline)$/.exec(p);
  if (grouped) {
    suggestions = suggestions.filter((group) => group.n !== Number(grouped[1]));
    return sendJson(res, 200, { group: { n: Number(grouped[1]) } });
  }
  const task = /^\/v1\/learnings\/([0-9]+)\/task$/.exec(p);
  if (task) {
    const one = learnings.find((item) => item.n === Number(task[1]));
    if (req.method === 'GET') return sendJson(res, 200, { repo: one.repo, title: 'Add a learned rule', prompt: `Add one rule to the instruction file that this repository already keeps for coding agents: AGENTS.md or CLAUDE.md.\n\n> ${one.learning}` });
    one.task = { job: F1, status: 'held' };
    return sendJson(res, 201, { learning: one });
  }
  const judged = /^\/v1\/learnings\/([0-9]+)\/(keep|dismiss|reopen)$/.exec(p);
  if (judged) {
    const one = learnings.find((item) => item.n === Number(judged[1]));
    const chosen = JSON.parse(body || '{}');
    if (judged[2] === 'keep') one.scope = { ...one.scope, ...chosen, confirmed: true };
    one.state = { keep: 'kept', dismiss: 'dismissed', reopen: 'new' }[judged[2]];
    return sendJson(res, 200, { learning: one });
  }
  // The Trash (SPEC, Trash, bell and what needs you), with a few things already in it.
  if (p === '/v1/trash') return sendJson(res, 200, { items: trashItems, count: trashItems.length });
  const restoring = /^\/v1\/trash\/([0-9]+)\/restore$/.exec(p);
  if ((restoring || p === '/v1/trash/empty') && req.method === 'POST') {
    const gone = restoring ? [Number(restoring[1])] : JSON.parse(body).items;
    const items = trashItems.filter((item) => gone.includes(item.n));
    trashItems = trashItems.filter((item) => !gone.includes(item.n));
    if (restoring) sources.restore(items[0]?.ref);
    return sendJson(res, 200, restoring ? { restored: items[0] } : { emptied: items.map((item) => item.n) });
  }
  if (p === '/v1/fixes' && req.method === 'POST') return sendJson(res, 200, { jobs: [], handed: [], left_out: JSON.parse(body).job_ids.map((id) => ({ job: id, reason: 'The preview starts no session.' })) });
  if (p === '/v1/jobs' && req.method === 'POST') {
    const fields = JSON.parse(body || '{}');
    if (!fields.title || !fields.prompt || !fields.repo) return fail(res, 400, 'bad_body', 'title, prompt and repo are required.');
    const id = `jb_${crypto.randomBytes(6).toString('hex')}`;
    const j = job(id, { ...fields, created_at: now(), updated_at: now(), source: 'ui-sender' });
    jobs.unshift(j);
    addEvent({ job_id: id, kind: 'job.enqueued', actor: 'ui-sender', actor_role: 'sender', summary: `Job added: ${j.title}`, detail: { status: 'held' } });
    return sendJson(res, 201, { job: j });
  }
  // Research's watch list.
  if (p === '/v1/research/watches' && req.method === 'GET') return sendJson(res, 200, { watches, auto_daily_max: 3 });
  if (p === '/v1/research/watches' && req.method === 'POST') {
    const { repo, topic } = JSON.parse(body || '{}');
    if (!repo || !topic) return fail(res, 400, 'bad_body', 'repo and topic are required.');
    const watch = { id: nextWatch, repo, topic, added_by: 'ui-approver', added_at: now() };
    nextWatch += 1;
    watches = [...watches, watch];
    addEvent({ kind: 'research.watch_added', actor: 'ui-approver', actor_role: 'approver', attempt: null, round: null, summary: `ui-approver asked to keep ${repo} researched: ${topic}`, detail: { watch_id: watch.id, repo, topic } });
    return sendJson(res, 201, { watch });
  }
  const unwatch = /^\/v1\/research\/watches\/([0-9]+)\/remove$/.exec(p);
  if (unwatch && req.method === 'POST') {
    const watch = watches.find((w) => w.id === Number(unwatch[1]));
    if (!watch) return fail(res, 404, 'watch_not_found', 'No such watch.');
    watches = watches.filter((w) => w !== watch);
    addEvent({ kind: 'research.watch_removed', actor: 'ui-approver', actor_role: 'approver', attempt: null, round: null, summary: `ui-approver stopped the watch on ${watch.repo}: ${watch.topic}`, detail: { watch_id: watch.id, repo: watch.repo, topic: watch.topic } });
    return sendJson(res, 200, { watch });
  }
  if (p === '/v1/events' || p === '/v1/events/stream') {
    const after = Number(url.searchParams.get('after') || req.headers['last-event-id'] || 0);
    const jobFilter = url.searchParams.get('job');
    const matching = events.filter((e) => e.seq > after && (!jobFilter || e.job_id === jobFilter));
    if (p === '/v1/events') {
      const limit = Number(url.searchParams.get('limit') || 500);
      const page = matching.slice(0, limit);
      return sendJson(res, 200, { events: page, last_seq: page.length ? page[page.length - 1].seq : after });
    }
    res.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store' });
    // Headers go out now, not with the first event, so the page knows the stream is open.
    res.flushHeaders();
    for (const e of matching) res.write(`id: ${e.seq}\ndata: ${JSON.stringify(e)}\n\n`);
    streams.add(res);
    const keepalive = setInterval(() => res.write(': keepalive\n\n'), 15000);
    res.on('close', () => { clearInterval(keepalive); streams.delete(res); });
    return undefined;
  }
  if (FILM && /^\/v1\/films\/research_plan\/[^/]+\/video$/.test(p)) {
    res.writeHead(200, { 'content-type': 'video/mp4' });
    return res.end(fs.readFileSync(FILM));
  }
  if (p === '/v1/sessions' && req.method === 'GET') return sendJson(res, 200, sessionsAtWork());
  const match = /^\/v1\/jobs\/(jb_[0-9a-f]{12})(?:\/([a-z_]+))?$/.exec(p);
  if (match) {
    const j = jobs.find((x) => x.id === match[1]);
    if (!j) return fail(res, 404, 'not_found', 'No such job.');
    if (!match[2] && req.method === 'GET') return sendJson(res, 200, { job: j });
    if (match[2] === 'result' && req.method === 'GET') {
      const stored = finished.results.get(j.id);
      if (!stored || url.searchParams.get('head_sha') !== j.head_sha) return fail(res, 404, 'no_result', 'No result is stored for this commit.');
      return sendJson(res, 200, { ...stored, ways: j.status === 'in_review' ? stored.ways : stored.ways.map((way) => ({ ...way, ok: false, reason: 'This work is not waiting to be accepted.' })) });
    }
    if (match[2] === 'review_packet' && req.method === 'GET') {
      const packet = finished.packets.get(j.id);
      return packet ? sendJson(res, 200, { ...packet, authorized_refs: j.finishes || [] }) : fail(res, 404, 'not_found', 'No packet.');
    }
    if (match[2] === 'research_report' && req.method === 'GET') {
      const report = researchReports.get(j.id);
      if (!report) return fail(res, 404, 'report_not_found', 'No report is stored for this job.');
      const sha256 = crypto.createHash('sha256').update(JSON.stringify(report)).digest('hex');
      const film = { subject_sha256: sha256, model: 'gpt-6.3-astra', stored_at: j.updated_at, ...(FILM ? { outcome: 'made', note: null, seconds: 60 } : { outcome: 'skipped', note: 'Codex is signed out on this machine', seconds: null }) };
      return sendJson(res, 200, { report, attempt: j.attempt, sha256, stored_at: j.updated_at, film });
    }
    if (match[2] === 'live') {
      // Live output: a made-up session that grows a step every few seconds.
      const after = Number(url.searchParams.get('after')) || 0;
      const all = Buffer.from(liveText(j));
      const piece = all.subarray(after).toString();
      const source = endedSessions.has(j.id) ? 'transcript' : all.length ? 'live' : 'none';
      return sendJson(res, 200, { attempt: j.attempt, round: j.round, after, next: after + Buffer.byteLength(piece), size: all.length, text: piece, source, running: j.status === 'running' });
    }
    if (match[2] === 'transcripts') return sendJson(res, 200, { transcripts: transcriptList(j.id) });
    if (match[2] === 'transcript') {
      const list = transcriptList(j.id);
      if (!list.length) return fail(res, 404, 'not_found', 'No transcript stored for this job yet.');
      const latest = list[list.length - 1];
      const key = `${j.id}/${url.searchParams.get('attempt') ?? latest.attempt}-${url.searchParams.get('round') ?? latest.round}`;
      if (!transcripts.has(key)) return fail(res, 404, 'not_found', 'No transcript for that attempt and round.');
      res.writeHead(200, { 'content-type': 'application/x-ndjson' });
      return res.end(transcripts.get(key));
    }
    if (req.method === 'POST') return act(j, match[2], JSON.parse(body || '{}'), res);
  }
  return fail(res, 404, 'not_found', 'No such call.');
}

// Every session at work, for the map in Terminals: the fixtures' own runs, one of each state, a plan with four
// blocks, and a scout.
const SESSION_LINES = [{ kind: 'say', text: 'There is no timeout set today, so I will add one with the retry.' }, { kind: 'change', text: 'server/client.py' }, { kind: 'command', text: 'python3 -m unittest tests.test_client' }];
// The steps that runs on Flow have ended, as the trace tells them: one is on its first repair, one was sent back to
// understand again.
const STEPS_DONE = { jb_c0c0c0c0c0c0: ['understand', 'cross_check'], jb_c0c0c0c0c0c1: ['understand', 'cross_check'], jb_c0c0c0c0c0c2: ['understand', 'cross_check', 'implement', 'verify'],
  jb_c0c0c0c0c0c3: ['understand', 'cross_check', 'implement'], jb_e1e1e1e1e1e1: ['understand', 'cross_check', 'implement'], jb_e5e5e5e5e5e3: ['research'] };
if (!isNew) {
  for (const [id, steps] of Object.entries(STEPS_DONE)) steps.forEach((node, i) => { addEvent({ job_id: id, kind: 'graph.advanced', actor: 'buildbox-worker', actor_role: 'worker', machine: 'buildbox', detail: { seq: i + 1, node, next: steps[i + 1] || null, duration_ms: 70000 + i * 41000, cost_usd: 0.2 } }).ts = T - 600 + i * 100; });
  for (const one of jobs) if (one.id === 'jb_d1d1d1d1d1d1' || one.id === 'jb_e1e1e1e1e1e1') one.graph_version = 2;
}
// With LIGHTKEEPER_UI_PREVIEW_MOVING: each run goes round these steps, one repair and one second look included.
const ROUND = ['understand', 'cross_check', 'understand', 'cross_check', 'implement', 'verify', 'implement', 'verify', 'deliver'];
const moving = [1, 4, 6, 7].map((at, i) => ({ id: `jb_c0c0c0c0c0c${i}`, at, turn: 0 }));
const pace = Number(process.env.LIGHTKEEPER_UI_PREVIEW_MOVING);
if (pace) {
  for (const id of Object.keys(STEPS_DONE)) if (id.startsWith('jb_c0')) for (let i = events.length - 1; i >= 0; i -= 1) if (events[i].job_id === id) events.splice(i, 1);
  const ended = (run, i) => addEvent({ job_id: run.id, kind: 'graph.advanced', round: run.turn, detail: { seq: i + 1, node: ROUND[i], next: ROUND[i + 1], duration_ms: 90000 } });
  for (const run of moving) for (let i = 0; i < run.at; i += 1) ended(run, i);
  let next = 0;
  setInterval(() => {
    const run = moving[next % moving.length];
    next += 1;
    if (run.at === ROUND.length - 1) Object.assign(run, { at: 0, turn: run.turn + 1 });
    else { ended(run, run.at); run.at += 1; }
  }, pace * 1000).unref();
}
// The graph the service tells, read from its own code, so that the preview cannot show another.
const GRAPH = JSON.parse(execFileSync('python3', ['-c', 'import json; from queue_service import execution_graph as g; print(json.dumps(g.told()))'], { cwd: new URL('../..', import.meta.url), encoding: 'utf8' }));
function sessionsAtWork() {
  const at = now();
  if (isNew) return { now: at, sessions: [], checks: [], graph: GRAPH };
  const one = (id, fields) => ({ kind: 'job', id, title: 'Untitled', project: 'acme/web', machine: 'buildbox', state: 'running', claimed_at: T - 900, started_at: T - 880, lease_until: at + 60, attempt: 1, round: 0,
    block: null, parent_job: null, parent_title: null, job_kind: 'code', node: null, last_output_at: at - 5, step: null, lines: SESSION_LINES, ...fields });
  const how = {
    jb_e1e1e1e1e1e1: { node: 'verify' },
    jb_e5e5e5e5e5e3: { node: 'plan_challenge' },
    jb_abababababab: { last_output_at: at - 260, step: { text: 'npm test -- checkout --repeat 50', since: at - 262 } },
    jb_52525252525a: { last_output_at: at - 1140, lines: [{ kind: 'command', text: 'python3 jobs/timing.py' }, { kind: 'error', text: 'Connection refused' }] },
  };
  const own = jobs.filter((j) => j.status === 'running' || j.status === 'claimed').map((j) => one(j.id, { title: j.title, project: j.repo, machine: j.machine, claimed_at: j.started_at || j.updated_at, started_at: j.started_at,
    state: j.stalled ? 'stalled' : j.status === 'claimed' ? 'starting' : 'running', lease_until: j.lease_until, round: j.round, job_kind: j.kind || 'code', ...(j.status === 'claimed' ? { last_output_at: null, lines: [] } : {}), ...how[j.id] }));
  const plan = ['Cache the price list for a minute', 'Add a JSON answer to the stock call', 'Ask the warehouse again when it times out', 'Say in the docs how stock is counted'].map((title, i) => one(`jb_c0c0c0c0c0c${i}`, {
    title, project: 'acme/stock', machine: i % 2 ? 'spare' : 'desk', parent_job: 'jb_c0c0c0c0c0cf', parent_title: 'Research acme/stock: slow answers from the warehouse', block: i + 1, started_at: T - 300 * (i + 1), node: pace ? ROUND[moving[i].at] : ['understand', 'implement', 'implement', 'verify'][i], round: moving[i].turn }));
  const more = Array.from({ length: Number(process.env.LIGHTKEEPER_UI_PREVIEW_SESSIONS) || 0 }, (_, i) => one(`jb_${String(i).padStart(12, '0')}`, { title: `Made-up session number ${i + 1}`, project: `acme/project-${i % 9}`, last_output_at: at - (i % 11 ? 9 : 900), started_at: T - i * 40 }));
  return { now: at, graph: GRAPH, checks: [{ id: 'jb_b1b1b1b1b1b1', machine: 'buildbox', since: T - 40 }], sessions: [...own, ...plan, ...more, one('sr_0123456789ab', { kind: 'scout', title: 'Project scout', project: 'acme/shop', machine: 'spare', last_output_at: null, lines: [] })] };
}

// Whether the fake service answers. Toggled with SIGUSR2, to look at the page while it is down.
let serviceDown = Boolean(process.env.LIGHTKEEPER_UI_PREVIEW_SERVICE_DOWN);
process.on('SIGUSR2', () => {
  serviceDown = !serviceDown;
  if (serviceDown) for (const res of streams) res.destroy();
  process.stdout.write(`fake service ${serviceDown ? 'down' : 'up'}\n`);
});

// What the bell lists: newest first, as the service answers it.
const told = [];
let bellSeen = 1006;
function tell(ago, kind, tone, about, what, fields = {}) {
  const held = jobs.find((one) => one.id === about);
  told.unshift({ seq: 1000 + told.length, at: now() - ago, kind, tone, title: held?.title || null, repo: held?.repo || null, machine: held?.machine || 'buildbox',
    job: held?.id || null, session: null, what, why: '', next: null, ...fields });
}
for (let day = 4; day > 0; day -= 1) tell(day * 86400, 'merged', 'good', 'jb_90909090901a', 'Merged.');
tell(7000, 'run_failed', 'bad', 'jb_90909090903c', 'The run changed nothing.', { why: 'The run ended without a commit.' });
tell(6400, 'machine_waiting', 'bad', null, 'desk takes no new work.', { machine: 'desk', why: 'Little disk space left' });
tell(6000, 'machine_ready', 'good', null, 'desk takes work again.', { machine: 'desk' });
tell(3900, 'plan_reported', 'wait', 'jb_e5e5e5e5e5e3', 'Its plan waits for your approval.');
tell(2200, 'pr_opened', 'good', 'jb_38383838383a', 'Its pull request is open.');
tell(1500, 'merge_failed', 'bad', 'jb_f1f1f1f1f1f5', 'The merge failed after 3 tries.', { why: 'gh exited 1: error connecting to api.github.com' });
tell(1480, 'fix_started', 'work', 'jb_f1f1f1f1f1f5', 'A session took over its failed merge.', { session: 'jb_abababababab' });
tell(900, 'ready', 'wait', 'jb_f1f1f1f1f1f1', 'A result is ready to read.');
tell(590, 'branch_made', 'good', 'jb_a7a7a7a7a7a5', 'Its branch is in your repo.');
tell(310, 'delivery_failed', 'bad', 'jb_a7a7a7a7a7a6', 'You accepted it, but it could not be delivered.', { why: 'gh: not signed in' });
tell(720, 'run_failed', 'work', 'jb_52525252525a', 'The machine restarted in the middle of the run. Lightkeeper is trying it again.');
tell(300, 'action_failed', 'bad', 'jb_a2a2a2a2a2a2', '<img src=x onerror=alert(1)> Merge failed.', { why: 'The branch is probably behind its base.', next: 'Check the pull request for conflicts, failed checks or pending reviews.' });
jobs.push(job('jb_abababababab', { kind: 'fix', title: 'Fix the merge that failed: Keep the cart between visits', repo: 'acme/shop', status: 'running', machine: 'buildbox',
  lease_until: T + 240, started_at: T - 1400, targets: [{ n: 1, job: 'jb_f1f1f1f1f1f5', title: 'Keep the cart between visits', repo: 'acme/shop', pr_url: 'https://github.com/acme/shop/pull/12', reason: 'conflicts' }] }));
Object.assign(jobs.find((one) => one.id === 'jb_52525252525a'), { recovery: { retry: 1, limit: 3, failure_mode: 'worker_restarted' } });
const attentionItems = [
  { key: 'run_failed:c', kind: 'run_failed', at: T - 7000, title: 'Upgrade the test runner', repo: 'acme/web', machine: 'buildbox', job: 'jb_90909090903c', ref: null, what: 'The run changed nothing.',
    why: 'The run ended without a commit.', next: 'Read what it said, then run it again or dismiss it.', action: 'requeue', actions: ['requeue', 'dismiss'] },
  { key: 'delivery_waiting:a2', kind: 'delivery_waiting', at: T - 700, title: 'Speed up the image cache', repo: 'acme/media', machine: 'desk', job: 'jb_a7a7a7a7a7a2', ref: null, what: 'You accepted it. It waits for desk, which is off and is the only machine that has the work.',
    why: '', next: 'Start desk, and it goes out by itself.', action: 'withdraw', actions: ['withdraw', 'requeue', 'open'] },
  { key: 'delivery_failed:a6', kind: 'delivery_failed', at: T - 300, title: 'Keep the sidebar open between visits', repo: 'acme/web', machine: 'buildbox', job: 'jb_a7a7a7a7a7a6', ref: null, what: 'buildbox is not signed in to GitHub.',
    why: 'gh: not signed in', next: 'Run gh auth login there and accept it again, or take it as a branch.', action: 'open', actions: ['open'] },
  { key: 'machine:desk', kind: 'machine', at: T - 90, title: 'desk is taking no new work.', repo: null, machine: 'desk', job: null, ref: null, what: 'desk is taking no new work.',
    why: 'Sign-in ended on this machine.', next: 'It starts again by itself once this is put right.', action: 'open', actions: ['open'] },
];

// One you accepted to be merged while GitHub's checks still run.
jobs.push(job('jb_57575757575c', { title: 'Round prices the same way everywhere', repo: 'acme/web', status: 'pr_open', machine: 'buildbox', branch: 'lightkeeper/jb_57575757575c-1',
  pr_url: 'https://github.com/acme/web/pull/433', head_sha: sha('433'), updated_at: T - 300, merges_when_green: { since: T - 280 }, merge_look: { looked_at: T - 60, stops: [] } }));
// Two pull requests with something in the way of their merge, as the service's last look at GitHub found it.
for (const [id, number, title, stops, item] of [
  ['jb_57575757575a', 431, 'Cache the price list between requests', [['conflicts', 'It conflicts with main.']],
    { what: 'It conflicts with the branch it goes into.', next: 'Hand it to a session. You read the new result before it goes out.', actions: ['fix', 'open'] }],
  ['jb_57575757575b', 432, 'Show the time zone beside each meeting', [['changes_requested', 'robin asked for changes.'], ['checks_failed', 'Required checks failed: tests.']],
    { what: 'A reviewer wants changes first.', next: 'Hand it to a session. You read the new result before it goes out.', actions: ['fix', 'open'] }],
]) {
  const found = stops.map(([kind, text]) => ({ kind, text }));
  jobs.push(job(id, { title, repo: 'acme/web', status: 'pr_open', machine: 'buildbox', branch: `lightkeeper/${id}-1`, pr_url: `https://github.com/acme/web/pull/${number}`,
    head_sha: sha(String(number)), updated_at: T - 900, merge_look: { looked_at: T - 120, stops: found } }));
  attentionItems.push({ key: `merge_stopped:${id}`, kind: 'merge_stopped', at: T - 600, title, repo: 'acme/web', machine: 'buildbox', job: id, ref: null,
    why: found.map((one) => one.text).join(' '), action: item.actions[0], head_sha: sha(String(number)), ...item });
}

const service = http.createServer((req, res) => {
  if (serviceDown) {
    req.socket.destroy();
    return;
  }
  let body = '';
  req.on('data', (c) => { body += c; });
  req.on('end', () => route(req, res, body));
});

// What a running job's session has written so far: one more step every four seconds.
const LIVE_STARTED = Date.now();
const toolUse = (id, name, input) => ({ type: 'assistant', message: { content: [{ type: 'tool_use', id, name, input }] } });
const toolResult = (id, content, isError = false) => ({ type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: id, content, is_error: isError }] } });
const RESEARCH_STEPS = [
  { type: 'assistant', message: { content: [{ type: 'text', text: 'I’ll trace the nightly job and check where it records the timing.' }] } },
  toolUse('r1', 'Glob', { pattern: '**/*timing*' }),
  toolResult('r1', 'tests/timing.py\njobs/timing.py'),
  toolUse('r2', 'Read', { file_path: 'jobs/timing.py' }),
  toolResult('r2', 'def slowdown(today, baseline):\n    return today / baseline'),
  toolUse('r3', 'Agent', { description: 'Check the alert thresholds' }),
  toolResult('r3', 'The existing alert checks errors only.'),
  toolUse('r4', 'mcp__docs__search', { query: 'nightly timing' }),
  toolResult('r4', 'Timing is measured against the previous nightly run.'),
  { type: 'assistant', message: { content: [{ type: 'text', text: 'The job already records a baseline. I’ll check how it handles missing runs.' }] } },
];
const LIVE_STEPS = [
  { type: 'assistant', message: { content: [{ type: 'text', text: 'Starting with the failing test, then the code it covers.' }] } },
  toolUse('t1', 'Bash', { command: 'npm test -- --grep "dark mode"' }),
  toolResult('t1', '  dashboard\n    1) follows the system theme\n\n  0 passing (41ms)\n  1 failing\n\n  AssertionError: expected "day" to equal "night"'),
  toolUse('t2', 'Read', { file_path: 'src/theme.js' }),
  toolResult('t2', Array.from({ length: 40 }, (_, i) => `${i + 1}  // theme line ${i + 1}`).join('\n')),
  { type: 'assistant', message: { content: [{ type: 'text', text: 'The media query is read once at load. <b>It</b> needs a listener.' }] } },
  toolUse('t3', 'Edit', { file_path: 'src/theme.js' }),
  toolResult('t3', 'The file src/theme.js has been updated.'),
  toolUse('t4', 'Bash', { command: 'gh pr create --fill' }),
  toolResult('t4', 'Refused by Lightkeeper: a run opens no pull request.', true),
  toolUse('t5', 'Bash', { command: 'npm test' }),
  toolResult('t5', `${Array.from({ length: 60 }, (_, i) => `  ✓ case ${i + 1}`).join('\n')}\n\n  60 passing (1s)`),
];
// What a run had written when it ended, kept as its stored transcript would be.
const endedSessions = new Map();
function liveText(j) {
  if (endedSessions.has(j.id)) return endedSessions.get(j.id);
  if (j.status !== 'running') return '';
  const timestamp = i => new Date(LIVE_STARTED + (i - 9) * 4000).toISOString();
  let out = JSON.stringify({ type: 'user', timestamp: timestamp(-1), message: { content: j.title } }) + '\n';
  const steps = 9 + Math.floor((Date.now() - LIVE_STARTED) / 4000);
  for (let i = 0; i < steps; i += 1) {
    const entries = j.kind === 'research' ? RESEARCH_STEPS : LIVE_STEPS;
    const entry = entries[i % entries.length];
    const message = { ...entry.message };
    if (entry.type === 'assistant') {
      message.model = 'claude-sonnet-4-6';
      message.usage = { input_tokens: 1240, cache_read_input_tokens: 42100 + i * 550 };
    }
    out += JSON.stringify({ ...entry, timestamp: timestamp(i), message }) + '\n';
  }
  return out;
}

// A run that fails while it is watched. The reason is the worker's, given after the
// session's last line, so it reaches the page as the report's event and never as output.
const failAfterSeconds = Number(process.env.LIGHTKEEPER_UI_PREVIEW_FAIL_AFTER);
if (failAfterSeconds > 0) {
  setTimeout(() => {
    const j = jobs.find((x) => x.id === 'jb_e1e1e1e1e1e1');
    if (j.status !== 'running') return;
    endedSessions.set(j.id, liveText(j));
    const note = 'the run changed CI configuration (.github/workflows/deploy.yml). Lightkeeper never takes one from an agent. Make that change by hand.';
    Object.assign(j, { status: 'failed', note, lease_until: null, updated_at: now() });
    addEvent({ job_id: j.id, kind: 'run.failed', actor: 'buildbox-worker', actor_role: 'worker', machine: 'buildbox', attempt: j.attempt, round: j.round,
      summary: `Run failed: ${note}`, detail: { outcome: 'failed', note, run_status: 'blocked', failure_mode: 'ci_config_changed', kept_in_review: false } });
  }, failAfterSeconds * 1000).unref();
}

// Something live to watch: the running job reports progress now and then.
const heartbeat = setInterval(() => {
  workers[0].last_seen = now();
  addEvent({ job_id: 'jb_e1e1e1e1e1e1', kind: 'session.Notification', actor: 'buildbox-worker', actor_role: 'worker', machine: 'buildbox', summary: 'Still working', detail: {} });
}, 20000);

const learned = (n, state, seen, appliesTo, belongsIn, repo, text, step, evidence) => ({ n, ref: `LN-${n}`, learning: text, applies_to: appliesTo, belongs_in: belongsIn, repo, state, seen, proposed: seen,
  repos: n === 3 ? 2 : 1, suggest_global: false,
  scope: { scope: { this_project: 'project', other_projects: 'kind', every_project: 'global', lightkeeper: 'flow' }[appliesTo], kind: null, step: n === 2 ? 'cross_check' : null, confirmed: state === 'kept' },
  first_at: T - 86400, last_at: T - n * 1800, decided_by: null, decided_at: null,
  sightings: [{ evidence, subject: step === 'scout' ? 'scouts:sr_0123456789ab' : F1, step, repo, machine: 'buildbox', session_id: 's', at: T - n * 1800 }] });
const learnings = isNew ? [] : [
  learned(1, 'new', 3, 'this_project', 'project_instructions', 'acme/web', 'Run the migrations before the tests: they read columns that a fresh database does not have.', 'implement', 'The first test run failed with "no such column: due". It passed after npm run migrate.'),
  learned(2, 'new', 1, 'lightkeeper', 'lightkeeper', 'acme/web', 'An order that names a file should say which commit it was read at, because the file may have moved since.', 'cross_check', 'The order named src/login.js. That file was split in two the day before.'),
  learned(3, 'new', 1, 'every_project', 'global_instructions', 'acme/web', 'Check whether a generated file has a source before you edit it.', 'verify', 'The change was made in docs/api.md, which the build writes again from openapi.yaml.'),
  learned(4, 'kept', 2, 'other_projects', 'code', 'acme/web', 'In projects with a service worker, a test of the page must clear it first.', 'scout', 'tests/offline.js leaves one registered, and the next file reads its cache.'),
  learned(5, 'dismissed', 1, 'this_project', 'unsure', 'acme/web', 'The project uses JavaScript.', 'scout', 'package.json is in the root.'),
  learned(7, 'kept', 3, 'this_project', 'project_instructions', 'acme/web', 'Name a test after the behaviour it checks.', 'implement', 'Two tests had the same name and one hid the other.'),
  { ...learned(8, 'kept', 1, 'every_project', 'global_instructions', 'acme/web', 'Read the lock file before you add a dependency.', 'implement', 'The package was already there under another name.'), task: null },
];
if (learnings.length) Object.assign(learnings[0], { also: [{ n: 9, ref: 'LN-9', learning: 'Migrations come before tests.', state: 'new', group: 2 }], contradicts: ['LN-3'] });

let suggestions = isNew ? [] : [{ n: 1, relation: 'same', learnings: [
  { n: 1, ref: 'LN-1', learning: learnings[0].learning, state: 'new' }, { n: 6, ref: 'LN-6', learning: 'Migrate the database before you run any test.', state: 'dismissed' }] }];
let trashItems = [
  { n: 2, kind: 'idea', ref: 'task-lake:VI-4', title: 'One sign-in for the shop and admin page', repo: null, was: 'ready', put_at: Math.floor(Date.now() / 1000) - 7200, note: 'Good, but not this month.', reason: 'not_now', text: 'should the shop and the admin page share one sign-in' },
  { n: 1, kind: 'plan', ref: 'jb_0123456789ab', title: 'Bring the importer and its retries together', repo: 'acme/web', was: null, put_at: Math.floor(Date.now() / 1000) - 260000, note: null, reason: null, text: 'Look at these tasks together.' },
];
service.listen(0, '127.0.0.1', async () => {
  const serviceUrl = `http://127.0.0.1:${service.address().port}`;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'lk-ui-preview-'));
  const serviceKeyFile = (name) => {
    const file = path.join(dir, `${name}.env`);
    fs.writeFileSync(file, `LIGHTKEEPER_KEY=lk_${crypto.randomBytes(32).toString('hex')}\n`, { mode: 0o600 });
    return file;
  };
  const base = loadConfig();
  const config = {
    ...base,
    service: serviceUrl,
    approver_key_file: serviceKeyFile('ui-approver'),
    sender_key_file: serviceKeyFile('ui-sender'),
    refusal_log_file: path.join(dir, 'refusals.jsonl'),
    this_machine: 'desk',
    joined_host: null,
    issued_keys: path.join(dir, 'issued'),
  };
  const port = process.env.LIGHTKEEPER_UI_PREVIEW_PORT ? Number(process.env.LIGHTKEEPER_UI_PREVIEW_PORT) : 0;
  const ui = await start({ config, port, log: () => {} });
  process.stdout.write(`fake service at ${serviceUrl}\nopen once: ${ui.entryUrl}\n`);
  if (process.env.LIGHTKEEPER_UI_PREVIEW_LINKS) {
    // Extra one-time links for tooling that opens more than one page.
    for (let i = 0; i < Number(process.env.LIGHTKEEPER_UI_PREVIEW_LINKS); i += 1) process.stdout.write(`also: ${ui.mintEntryUrl()}\n`);
  }
  const stop = async () => {
    clearInterval(heartbeat);
    for (const res of streams) res.destroy();
    await ui.close();
    service.closeAllConnections();
    service.close(() => fs.rmSync(dir, { recursive: true, force: true }));
    process.exit(0);
  };
  process.on('SIGINT', stop);
  process.on('SIGTERM', stop);
});
