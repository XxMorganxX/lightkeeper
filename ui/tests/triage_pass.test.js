// One triage pass (SPEC, Triage) against a stand-in queue, which holds the tasks of the sources too,
// and a stand-in classifier. The queue enforces the service's rules for a triager (no approval without
// your word for that source, no release without a recorded `run` on the job), so a pass that takes
// a step too early fails here.
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { runPass } from '../triage/pass.js';
import { createLedger } from '../triage/ledger.js';
import { decisionKey } from '../triage/verdict.js';
import { serviceTask } from './service_tasks.js';

const baseSettings = JSON.parse(fs.readFileSync(new URL('../triage/config.json', import.meta.url), 'utf8'));
const NOW = 1_800_000_000;
const ME = 'buildbox-triage';

const RUN = { decision: 'run', confidence: 0.95, size: 'small', outside_effects: false, reason: 'A clear small fix the owner asked for.' };
const ASK = { decision: 'ask', confidence: 0.9, size: 'large', outside_effects: false, reason: 'A redesign; the owner decides.' };

function fakeQueue() {
  const jobs = [];
  const events = [];
  const calls = [];
  let n = 0;
  const event = (fields) => events.push({ seq: events.length + 1, received_at: NOW, ts: NOW, ...fields });
  const answer = (status, payload) => ({ status, body: Buffer.from(JSON.stringify(payload)) });
  return {
    jobs, events, calls, tasks: [], sources: [{ id: 'task-tracker', name: 'Task Tracker', settings: { paused: false, triage: 'may_start', repos: ['*'] } }], sourcesStatus: 200, approveAnswer: null, mode: 'act', cap: 5, modeStatus: 200, misses: { window: 10, allowed: 3, settled: 0, not_worth: 0, paused: false },
    addHeld(fields) {
      const job = { id: `jb_${String(++n).padStart(12, '0')}`, status: 'held', attempt: 1, task_ref: null, source: 'cli-sender', ...fields };
      jobs.unshift(job);
      return job;
    },
    async requestJson({ path, role }) {
      calls.push({ method: 'GET', path, role });
      if (path === '/v1/jobs') return { status: 200, payload: { jobs: jobs.map((j) => ({ ...j })) } };
      if (path === '/v1/triage/mode') return { status: this.modeStatus, payload: this.modeStatus === 200 ? { mode: this.mode, set_by: null, set_at: null, release_daily_max: this.cap, misses: this.misses } : null };
      if (path === '/v1/whoami') return { status: 200, payload: { name: ME, role: 'triager', machine: null } };
      if (path === '/v1/sources') return { status: this.sourcesStatus, payload: { sources: this.sources } };
      if (path === '/v1/sources/tasks?orders=1') return { status: this.sourcesStatus, payload: { tasks: this.tasks } };
      const m = /^\/v1\/events\?after=(\d+)&limit=(\d+)$/.exec(path);
      if (m) {
        const page = events.filter((e) => e.seq > Number(m[1])).slice(0, Number(m[2]));
        return { status: 200, payload: { events: page, last_seq: page.length ? page[page.length - 1].seq : Number(m[1]) } };
      }
      return { status: 404, payload: null };
    },
    async request({ method, path, role, body }) {
      const parsed = body ? JSON.parse(body) : {};
      calls.push({ method, path, role, body: parsed });
      assert.equal(role, 'triager');
      const approved = /^\/v1\/sources\/([\w-]+)\/tasks\/([\w-]+)\/approve$/.exec(path);
      if (method === 'POST' && approved) {
        if (this.approveAnswer) return answer(...this.approveAnswer);
        const held = this.tasks.find((t) => t.source === approved[1] && t.ref === approved[2]);
        if (held.revision !== parsed.revision) return answer(409, { error: { code: 'task_changed', message: 'It changed.' } });
        assert.equal(this.sources.find((one) => one.id === held.source).settings.triage, 'may_start');
        const job = this.addHeld({ ...held.order, source: ME, ...(this.hold ? { preflight: { held: true } } : {}) });
        return answer(201, { job, task: held });
      }
      if (method === 'POST' && path === '/v1/task_checks') return this.checksStatus ? answer(this.checksStatus, {}) : answer(200, { waiting: parsed.orders.length });
      if (method === 'POST' && path === '/v1/triage_reports') {
        const job = parsed.job_id ? jobs.find((j) => j.id === parsed.job_id) : null;
        event({ kind: 'triage.decided', actor: ME, actor_role: 'triager', job_id: job ? job.id : null, attempt: job ? job.attempt : null, detail: { ...parsed, task_ref: job ? job.task_ref : parsed.task_ref } });
        return answer(200, { recorded: true });
      }
      const release = /^\/v1\/jobs\/(jb_\w+)\/release$/.exec(path);
      if (method === 'POST' && release) {
        const job = jobs.find((j) => j.id === release[1]);
        const decided = events.some((e) => e.kind === 'triage.decided' && e.job_id === job.id && e.actor === ME && e.detail.decision === 'run');
        if (!decided) return answer(409, { error: { code: 'no_triage_decision' } });
        job.status = 'queued';
        event({ kind: 'job.released', actor: ME, actor_role: 'triager', job_id: job.id });
        return answer(200, { job });
      }
      return answer(404, { error: { code: 'not_found' } });
    },
  };
}

function task(ref, fields = {}) {
  const held = serviceTask({
    ref, title: `Task ${ref}`, kind: 'build', repo: 'acme/admin', base_branch: null,
    outcome: `The outcome of ${ref}.`, why: 'It matters.', done_when: ['It is done'], evidence: [], reading: [],
    purpose: 'protect', updated_at: NOW, ...fields,
  });
  const order = held.can_start ? { task_ref: held.task_ref, repo: held.repo, title: held.title, revision: held.revision, prompt: `# ${held.title}\n\n## Outcome\n${held.outcome}` } : null;
  return { ...held, order };
}

const approvals = () => queue.calls.filter((c) => c.path.endsWith('/approve')).map((c) => c.path.split('/')[5]);

function fakeClassifier(answerFor) {
  const seen = [];
  return {
    model: 'claude-opus-5-5', seen,
    async classify(text) { seen.push(text); return answerFor(text); },
  };
}

let queue;
let failures;

beforeEach(() => {
  queue = fakeQueue();
  failures = new Map();
});

async function pass({ tasks = [], triage = 'may_start', classifier = fakeClassifier(() => ({ ok: true, verdict: RUN, cost_usd: 0.01 })), mode = 'act', cap = 5, settings: extra = {} } = {}) {
  queue.mode = mode;
  queue.cap = cap;
  queue.tasks = tasks;
  queue.sources[0].settings.triage = triage;
  const settings = { ...baseSettings, ...extra };
  const ledger = createLedger({ client: queue, actor: ME, pageLimit: 2 });
  await ledger.refresh();
  await runPass({ client: queue, classifier, ledger, settings, failures, now: () => NOW, log: () => {} });
  return { classifier };
}

const decisions = () => queue.events.filter((e) => e.kind === 'triage.decided');
// The orders that may be checked against the code are told every pass, whatever triage decides.
const writes = () => queue.calls.filter((c) => c.method === 'POST' && c.path !== '/v1/task_checks').map((c) => c.path.replace(/jb_\w+/, 'JOB'));

test('runs_a_held_job_it_judges_run_recording_before_releasing', async () => {
  const job = queue.addHeld({ title: 'Fix the typo', prompt: 'Fix it.', repo: 'acme/admin' });
  await pass();
  assert.deepEqual(writes(), ['/v1/triage_reports', '/v1/jobs/JOB/release']);
  const [decided] = decisions();
  assert.equal(decided.job_id, job.id);
  assert.equal(decided.detail.decision, 'run');
  assert.equal(decided.detail.reason, RUN.reason);
  assert.equal(decided.detail.model, 'claude-opus-5-5');
  assert.equal(decided.detail.key, decisionKey(job, { ...baseSettings, mode: 'act' }));
  assert.equal(job.status, 'queued');
});

test('in_shadow_mode_records_would_run_and_touches_nothing', async () => {
  const job = queue.addHeld({ title: 'Fix', prompt: 'Fix it.', repo: 'acme/admin' });
  await pass({ mode: 'shadow', tasks: [task('ITEM-1')] });
  assert.deepEqual(decisions().map((e) => e.detail.decision), ['would_run', 'would_run']);
  assert.deepEqual(writes(), ['/v1/triage_reports', '/v1/triage_reports']);
  assert.equal(job.status, 'held');
  assert.match(decisions()[0].detail.note, /suggest only/);
});

test('ask_is_recorded_and_nothing_is_released', async () => {
  queue.addHeld({ title: 'Redesign', prompt: 'Redesign it.', repo: 'acme/admin' });
  await pass({ classifier: fakeClassifier(() => ({ ok: true, verdict: ASK })) });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.equal(decisions()[0].detail.decision, 'ask');
});

test('code_holds_back_a_run_the_bars_do_not_allow', async () => {
  queue.addHeld({ title: 'Big', prompt: 'Big.', repo: 'acme/admin' });
  await pass({ classifier: fakeClassifier(() => ({ ok: true, verdict: { ...RUN, size: 'large' } })) });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.equal(decisions()[0].detail.decision, 'ask');
  assert.equal(decisions()[0].detail.recommendation, 'run');
  assert.equal(decisions()[0].detail.confidence, RUN.confidence);
  assert.match(decisions()[0].detail.note, /sized it large/);
});

test('approves_the_text_it_judged_and_releases_the_job_that_makes', async () => {
  const { classifier } = await pass({ tasks: [task('ITEM-7')] });
  assert.deepEqual(writes(), ['/v1/sources/task-tracker/tasks/ITEM-7/approve', '/v1/triage_reports', '/v1/jobs/JOB/release']);
  assert.deepEqual(queue.calls.find((c) => c.path.endsWith('/approve')).body, { revision: queue.tasks[0].revision });
  const [decided] = decisions();
  assert.equal(decided.job_id, queue.jobs[0].id);
  assert.equal(queue.jobs[0].status, 'queued');
  assert.equal(classifier.seen.length, 1);
});

test('a_task_and_the_job_made_from_it_share_a_key', async () => {
  const ready = task('ITEM-8');
  await pass({ tasks: [ready], classifier: fakeClassifier(() => ({ ok: true, verdict: ASK })) });
  assert.equal(decisions()[0].detail.key, decisionKey(ready.order, { ...baseSettings, mode: 'act' }));
  assert.equal(decisions()[0].detail.task_ref, 'task-tracker:ITEM-8');
  assert.equal(decisions()[0].job_id, null);
});

test('leaves_alone_a_task_that_cannot_start_and_a_source_it_may_not_judge', async () => {
  const blocked = task('ITEM-3', { why_not: 'A job already has it.' });
  assert.equal((await pass({ tasks: [blocked] })).classifier.seen.length, 0);
  assert.equal((await pass({ tasks: [task('ITEM-4')], triage: 'never' })).classifier.seen.length, 0);
  assert.deepEqual(writes(), []);
});

test('jobs_that_are_not_held_are_not_judged', async () => {
  queue.addHeld({ title: 'Running', prompt: 'p', repo: 'acme/admin', status: 'running' });
  const { classifier } = await pass();
  assert.equal(classifier.seen.length, 0);
});

test('a_key_is_judged_once_even_across_a_restart', async () => {
  queue.addHeld({ title: 'Redesign', prompt: 'p', repo: 'acme/admin' });
  const asking = fakeClassifier(() => ({ ok: true, verdict: ASK }));
  await pass({ classifier: asking });
  await pass({ classifier: asking });
  // A new ledger reads the decisions back from the trace, as on a restart.
  const again = fakeClassifier(() => ({ ok: true, verdict: ASK }));
  await pass({ classifier: again });
  assert.equal(asking.seen.length, 1);
  assert.equal(again.seen.length, 0);
  assert.equal(decisions().length, 1);
});

test('a_changed_mode_is_judged_again', async () => {
  queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  await pass({ mode: 'shadow' });
  const { classifier } = await pass({ mode: 'act' });
  assert.equal(classifier.seen.length, 1);
  assert.deepEqual(decisions().map((e) => e.detail.decision), ['would_run', 'run']);
});

test('at_the_daily_cap_records_capped_and_touches_nothing', async () => {
  for (let i = 0; i < 2; i += 1) queue.events.push({ seq: queue.events.length + 1, kind: 'job.released', actor: ME, actor_role: 'triager', received_at: NOW - 3600, detail: {} });
  await pass({ cap: 2, tasks: [task('ITEM-7')] });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.equal(decisions()[0].detail.decision, 'capped');
});

test('a_paused_triage_judges_and_records_with_its_own_note_and_touches_nothing', async () => {
  queue.misses = { ...queue.misses, settled: 6, not_worth: 4, paused: true };
  await pass({ tasks: [task('ITEM-7')] });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.deepEqual([decisions()[0].detail.decision, decisions()[0].detail.note], ['capped', baseSettings.messages.paused]);
});

test('a_service_that_does_not_say_whether_triage_is_paused_is_treated_as_off', async () => {
  for (const misses of [undefined, null, {}, { paused: 'no' }]) {
    queue.misses = misses;
    queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
    const { classifier } = await pass({});
    assert.equal(classifier.seen.length, 0);
    assert.equal(decisions().length, 0);
  }
});

test('releases_older_than_a_day_do_not_count_toward_the_cap', async () => {
  queue.events.push({ seq: 1, kind: 'job.released', actor: ME, actor_role: 'triager', received_at: NOW - 86401, detail: {} });
  queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  await pass({ cap: 1 });
  assert.equal(decisions()[0].detail.decision, 'run');
});

test('a_classifier_failure_is_retried_then_recorded_as_ask', async () => {
  queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  const failing = fakeClassifier(() => ({ ok: false, reason: 'claude exited 1' }));
  await pass({ classifier: failing });
  await pass({ classifier: failing });
  assert.deepEqual(decisions(), []);
  await pass({ classifier: failing });
  assert.equal(failing.seen.length, 3);
  assert.equal(decisions()[0].detail.recommendation, 'unavailable');
  assert.equal(decisions().length, 1);
  assert.equal(decisions()[0].detail.decision, 'ask');
  assert.match(decisions()[0].detail.reason, /failed 3 times \(claude exited 1\)/);
});

test('judges_at_most_the_configured_number_per_pass', async () => {
  for (let i = 0; i < 4; i += 1) queue.addHeld({ title: `Fix ${i}`, prompt: 'p', repo: 'acme/admin' });
  const { classifier } = await pass({ settings: { max_classifications_per_pass: 3 } });
  assert.equal(classifier.seen.length, 3);
});

test('a_refused_approve_is_recorded_as_ask_with_the_reason_and_nothing_is_released', async () => {
  queue.approveAnswer = [409, { error: { code: 'task_cannot_start', message: 'ITEM-7 cannot be started: Task Tracker is paused.' } }];
  await pass({ tasks: [task('ITEM-7')] });
  assert.equal(writes().some((path) => path.endsWith('/release')), false);
  assert.equal(decisions()[0].detail.decision, 'ask');
  assert.match(decisions()[0].detail.note, /Task Tracker is paused/);
});

test('a_task_that_changed_while_it_was_judged_or_a_service_that_failed_is_tried_again_next_pass', async () => {
  for (const answered of [[409, { error: { code: 'task_changed', message: 'It changed.' } }], [500, { error: { code: 'internal', message: 'x' } }]]) {
    queue.approveAnswer = answered;
    await pass({ tasks: [task('ITEM-7')] });
    assert.deepEqual(decisions(), []);
  }
  queue.approveAnswer = null;
  await pass({ tasks: [task('ITEM-7')] });
  assert.equal(queue.jobs[0].status, 'queued');
});

test('held_jobs_are_judged_while_the_tasks_cannot_be_read', async () => {
  queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  queue.sourcesStatus = 503;
  const { classifier } = await pass({ tasks: [task('ITEM-7')] });
  assert.equal(classifier.seen.length, 1);
});

test('the_classifier_sees_the_order_a_run_would_be_given', async () => {
  const { classifier } = await pass({ tasks: [task('ITEM-7')] });
  assert.match(classifier.seen[0], /The outcome of ITEM-7\./);
});

test('off_or_a_mode_that_cannot_be_read_or_is_not_known_asks_no_model_and_decides_nothing', async () => {
  for (const [mode, status] of [['off', 200], ['act', 503], ['shadow', 503], ['full', 200], [null, 200]]) {
    const job = queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
    queue.modeStatus = status;
    const { classifier } = await pass({ mode, tasks: [task('ITEM-7')] });
    assert.equal(classifier.seen.length, 0, String(mode));
    assert.equal(decisions().length, 0);
    assert.equal(job.status, 'held');
  }
});

// Research: triage never judges a research job, and a task a block or a live plan
// carries counts as sent.
test('a_held_research_job_is_never_judged_or_released', async () => {
  queue.addHeld({ kind: 'research', title: 'Research acme/admin', prompt: 'Study it.', repo: 'acme/admin', ticket_refs: ['task-tracker:ITEM-1'] });
  const { classifier } = await pass();
  assert.equal(classifier.seen.length, 0);
  assert.deepEqual(writes(), []);
});

test('an agent can suggest a work category in shadow mode without starting the task', async () => {
  const classifier = fakeClassifier(() => ({ ok: true, verdict: { ...RUN, work_category: 'Accessibility' } }));
  await pass({ tasks: [task('ITEM-7')], mode: 'shadow', classifier });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.equal(decisions()[0].detail.work_category, 'Accessibility');
});

test('a new pre-flight hold keeps the model score and releases nothing', async () => {
  queue.hold = true;
  await pass({ tasks: [task('ITEM-7')] });
  const { detail } = decisions()[0];
  assert.equal(detail.recommendation, 'run');
  assert.equal(detail.confidence, RUN.confidence);
  assert.equal(detail.decision, 'ask');
  assert.deepEqual(writes(), ['/v1/sources/task-tracker/tasks/ITEM-7/approve', '/v1/triage_reports']);
});

test('triage skips a job held for pre-flight review', async () => {
  const { itemsToJudge } = await import('../triage/pass.js');
  const held = { kind: 'code', status: 'held', preflight: { held: true } };
  assert.deepEqual(itemsToJudge([held], [], []), []);
});

test('what_is_yours_to_approve_is_judged_so_the_verdict_can_be_shown_and_never_started', async () => {
  const { messages } = baseSettings;
  for (const [fields, triage, note] of [
    ...['surface', 'idea', 'own', null].map((purpose) => [{ purpose }, 'may_start', messages.not_decided]),
    [{ last_job: { id: 'jb_0123456789ab', status: 'rejected', kind: 'code' } }, 'may_start', messages.worked_on_before],
    [{}, 'judge', messages.source_not_allowed.replace('{source}', 'Task Tracker')],
  ]) {
    queue = fakeQueue();
    await pass({ tasks: [task('ITEM-1', fields)], triage });
    assert.deepEqual(writes(), ['/v1/triage_reports'], note);
    assert.deepEqual([decisions()[0].detail.decision, decisions()[0].detail.note], ['would_run', note]);
    assert.equal(decisions()[0].detail.task_ref, 'task-tracker:ITEM-1');
  }
});

test('what_was_asked_for_and_what_was_approved_in_its_source_may_start', async () => {
  await pass({ tasks: [task('ITEM-1', { purpose: 'requested' }), task('ITEM-2', { purpose: 'surface', approved_there: { by: 'you', at: 5 } })] });
  assert.deepEqual(approvals(), ['ITEM-1', 'ITEM-2']);
  assert.equal(writes().filter((w) => w.endsWith('/release')).length, 2);
});

test('with_no_daily_number_it_stays_on_and_releases_past_any_count', async () => {
  for (let i = 0; i < 40; i += 1) queue.events.push({ seq: queue.events.length + 1, kind: 'job.released', actor: ME, actor_role: 'triager', received_at: NOW - 3600, detail: {} });
  const job = queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  await pass({ cap: null });
  assert.equal(job.status, 'queued');
});

test('a_daily_number_of_none_still_starts_nothing', async () => {
  const job = queue.addHeld({ title: 'Fix', prompt: 'p', repo: 'acme/admin' });
  await pass({ cap: 0 });
  assert.equal(decisions()[0].detail.decision, 'capped');
  assert.equal(job.status, 'held');
});

for (const [name, hold, lift] of [
  ['the_pause_ends', () => { queue.misses = { ...queue.misses, paused: true }; }, () => { queue.misses = { ...queue.misses, paused: false }; }],
  ['the_day_has_room_again', () => { queue.events.push({ seq: 1, kind: 'job.released', actor: ME, actor_role: 'triager', received_at: NOW - 3600, detail: {} }); }, () => { queue.events[0].received_at = NOW - 90000; }],
]) {
  test(`a_run_held_back_is_judged_again_only_once_${name}`, async () => {
    const job = queue.addHeld({ title: 'Fix', prompt: 'Fix it.', repo: 'acme/admin' });
    hold();
    await pass({ cap: 1 });
    assert.equal((await pass({ cap: 1 })).classifier.seen.length, 0);
    assert.equal(job.status, 'held');
    lift();
    await pass({ cap: 1 });
    assert.deepEqual(decisions().map((e) => e.detail.decision), ['capped', 'run']);
    assert.equal(job.status, 'queued');
  });
}

test('a_job_saved_on_hold_or_one_that_is_not_coding_is_never_judged', async () => {
  queue.addHeld({ manual_release: true, title: 'Hold', prompt: 'Work', repo: 'acme/admin' });
  queue.addHeld({ kind: 'fix', title: 'Answers', prompt: 'Work', repo: 'acme/admin' });
  const { classifier } = await pass();
  assert.equal(classifier.seen.length, 0);
  assert.deepEqual(writes(), []);
});

for (const scenario of ['interrupted', 'lost reply', 'new attempt', 'preflight hold', 'saved on hold', 'unavailable', 'refusal', 'repeated failure']) {
  test('a_release_with_no_clear_answer_is_checked_before_one_retry: ' + scenario, async () => {
    const job = queue.addHeld({ title: 'Fix', prompt: 'Fix it.', repo: 'acme/admin' });
    const send = queue.request.bind(queue);
    const read = queue.requestJson.bind(queue);
    const url = `/v1/jobs/${job.id}`;
    let attempts = 0;
    queue.request = async (asked) => {
      if (asked.path !== `${url}/release`) return send(asked);
      attempts += 1;
      if (attempts === 2 && scenario === 'interrupted') return send(asked);
      if (scenario === 'lost reply') await send(asked);
      if (scenario === 'new attempt') job.attempt += 1;
      if (scenario === 'preflight hold') job.preflight = { held: true };
      if (scenario === 'saved on hold') job.manual_release = true;
      if (scenario === 'refusal') return { status: 409, body: Buffer.from('{"error":{"code":"triage_in_shadow"}}') };
      throw new Error('timeout');
    };
    queue.requestJson = async (asked) => {
      if (asked.path !== url) return read(asked);
      if (scenario === 'unavailable') throw new Error('offline');
      return { status: 200, payload: { job: { ...job } } };
    };
    await pass();
    assert.equal(attempts, ['interrupted', 'repeated failure'].includes(scenario) ? 2 : 1);
    assert.equal(job.status, ['interrupted', 'lost reply'].includes(scenario) ? 'queued' : 'held');
    if (['preflight hold', 'saved on hold'].includes(scenario)) assert.equal(decisions().at(-1).detail.note, baseSettings.messages.release_needs_review);
    if (scenario === 'repeated failure') assert.equal(decisions().at(-1).detail.note, baseSettings.messages.release_failed_twice);
  });
}

// ---------- checks against the code, and orders that came to nothing before ----------

const sent = () => queue.calls.filter((c) => c.path === '/v1/task_checks');
const checked = (decision, current = true) => ({ decision, current, reason: 'src/x.py:12: it is there' });

test('the_orders_to_check_are_the_ones_it_may_start_first_each_as_the_service_would_build_the_job', async () => {
  const idea = task('ITEM-1', { purpose: 'idea' });
  const fix = task('ITEM-2', { base_branch: 'main', done_when: ['It works'] });
  await pass({ mode: 'shadow', tasks: [idea, fix, task('ITEM-3', { why_not: 'No machine of yours has it.' })] });
  assert.deepEqual(sent()[0].body.orders.map((one) => one.task_ref), ['task-tracker:ITEM-2', 'task-tracker:ITEM-1']);
  assert.deepEqual(sent()[0].body.orders[0], { task_ref: 'task-tracker:ITEM-2', title: fix.order.title, prompt: fix.order.prompt,
    repo: 'acme/admin', base_branch: 'main', required_checks: ['It works'] });
});

test('the_orders_to_check_stay_within_what_one_call_takes', async () => {
  const tasks = [task('ITEM-1'), task('ITEM-2'), task('ITEM-3')];
  await pass({ mode: 'shadow', tasks, settings: { task_checks_max: 2 } });
  assert.equal(sent()[0].body.orders.length, 2);
  queue = fakeQueue();
  await pass({ mode: 'shadow', tasks, settings: { task_checks_max_bytes: 10 } });
  assert.deepEqual(sent()[0].body.orders, []);
});

test('no_order_is_sent_while_triage_is_off_or_the_tasks_cannot_be_read', async () => {
  await pass({ mode: 'off', tasks: [task('ITEM-1')] });
  assert.equal(sent().length, 0);
  queue.sourcesStatus = 503;
  await pass({ tasks: [task('ITEM-1')] });
  assert.equal(sent().length, 0);
});

test('a_service_that_takes_no_orders_does_not_stop_a_pass', async () => {
  for (const status of [404, 500]) {
    queue = fakeQueue();
    queue.checksStatus = status;
    await pass({ tasks: [task('ITEM-1')] });
    assert.equal(decisions()[0].detail.decision, 'run');
  }
});

test('a_current_check_that_speaks_against_a_task_leaves_it_to_you_with_no_model_call_and_once', async () => {
  for (const decision of ['already_done', 'disproved', 'blocked']) {
    queue = fakeQueue();
    const tasks = [task('ITEM-2', { check: checked(decision) })];
    const { classifier } = await pass({ tasks });
    await pass({ tasks });
    assert.equal(classifier.seen.length, 0);
    assert.deepEqual(writes(), ['/v1/triage_reports']);
    assert.equal(decisions()[0].detail.decision, 'ask');
    assert.equal(decisions()[0].detail.task_ref, 'task-tracker:ITEM-2');
    assert.match(decisions()[0].detail.reason, /^Checked against the code: .*src\/x\.py:12/);
  }
});

test('a_task_judged_before_its_check_is_answered_again_when_the_check_speaks_against_it', async () => {
  await pass({ mode: 'shadow', tasks: [task('ITEM-2')] });
  await pass({ mode: 'shadow', tasks: [task('ITEM-2', { check: checked('already_done') })] });
  assert.deepEqual(decisions().map((e) => e.detail.decision), ['would_run', 'ask']);
});

test('a_sound_check_or_one_about_another_order_changes_nothing', async () => {
  for (const check of [checked('sound'), checked('uncertain'), checked('already_done', false), null]) {
    queue = fakeQueue();
    await pass({ tasks: [task('ITEM-2', { check })] });
    assert.equal(decisions()[0].detail.decision, 'run');
  }
});

test('the_same_order_sent_before_for_nothing_is_judged_and_never_started', async () => {
  await pass({ tasks: [task('ITEM-2', { sent_before: { unchanged: true, status: 'failed' } })] });
  assert.deepEqual(writes(), ['/v1/triage_reports']);
  assert.deepEqual([decisions()[0].detail.decision, decisions()[0].detail.note], ['would_run', baseSettings.messages.sent_before]);
  queue = fakeQueue();
  await pass({ tasks: [task('ITEM-2', { sent_before: { unchanged: false, status: 'failed' } })] });
  assert.equal(queue.jobs[0].status, 'queued');
});
