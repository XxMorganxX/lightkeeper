// One triage pass (SPEC, Triage).
//
// It lists what the owner would otherwise decide by hand, judges each item once, and records every
// decision in the trace. The mode and the daily cap are the service's, read at the start of each
// pass. In mode `off`, and when the mode cannot be read, no model is asked and nothing is
// decided. Only in mode `act`, not paused by the service and with room under the daily cap (a cap
// of null is no cap), does it act on a `run`: approve (a task) and release (every one). The decision
// is recorded on the job before the release, because the service refuses a triager's release
// without it. A release with no clear answer is read back before it is tried once more.
//
// The service holds the tasks (SPEC, Sources and connectors). It says which can start and what a run would be given,
// and checks everything here a second time: approving makes a job that waits, held, for the release.
import { readSourceTasks } from '../server/source_tasks.js';
import { checkedKey, classifierInput, decisionKey, narrowVerdict } from './verdict.js';

// Why a task may start without the owner's approval. An idea, or a task that does not say, waits.
const DECIDED_PURPOSES = new Set(['protect', 'requested']);

// What a check against the code may say that keeps triage from starting the task.
const SPEAKS_AGAINST = new Set(['already_done', 'disproved', 'blocked']);

// The modes in which an item is judged at all. Any other, known or not, is off.
const JUDGING_MODES = new Set(['shadow', 'act']);

// What is recorded when the classifier could not answer: the most cautious values.
const NO_VERDICT = { confidence: 0, size: 'large', outside_effects: true };

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function oneLine(text) {
  return String(text).replace(/\s+/g, ' ').trim().slice(0, 500);
}

async function postJson(client, path, role, body) {
  try {
    const result = await client.request({ method: 'POST', path, role, body: JSON.stringify(body) });
    let payload = null;
    try {
      payload = JSON.parse(result.body.toString('utf8'));
    } catch {
      payload = null;
    }
    return { status: result.status, payload };
  } catch (err) {
    return { status: null, payload: null, error: err.code || err.message };
  }
}

/** Why triage may not start this task, as a key of the messages, or null when it may. */
function whyYours(task, sources) {
  if (task.sent_before?.unchanged) return 'sent_before';
  const source = sources.find((one) => one.id === task.source);
  if (source?.settings.triage !== 'may_start') return 'source_not_allowed';
  if (!DECIDED_PURPOSES.has(task.purpose) && !task.approved_there) return 'not_decided';
  return task.last_job ? 'worked_on_before' : null;
}

/**
 * What the owner would otherwise decide: held jobs, and the tasks that can start, of each source whose
 * tasks triage is allowed to judge. `yours` marks a task that is judged only so the verdict can be shown beside it.
 */
export function itemsToJudge(jobs, sources, tasks) {
  // Only coding jobs: a research plan is the owner's to approve. A job saved on hold waits for the owner too.
  const items = jobs.filter((job) => job.status === 'held' && !job.manual_release && !job.preflight?.held
    && (!job.kind || job.kind === 'code') && !job.origin).map((job) => ({ kind: 'job', job }));
  const judged = new Set(sources.filter((source) => source.settings.triage !== 'never').map((source) => source.id));
  // A task that a job holds cannot start: it is judged as that job. The order has the same text the job would.
  for (const task of tasks) {
    if (task.can_start && task.order && judged.has(task.source)) items.push({ kind: 'task', task, job: task.order, yours: whyYours(task, sources) });
  }
  return items;
}

/**
 * The orders the service may have checked against the code, those triage may start first, within what one
 * call takes. Each says what approving the task would give the job.
 */
export function ordersToCheck(items, { task_checks_max: most, task_checks_max_bytes: bytes }) {
  const orders = [];
  let size = 0;
  const tasks = items.filter((item) => item.task).sort((a, b) => Number(Boolean(a.yours)) - Number(Boolean(b.yours)));
  for (const { task, job } of tasks) {
    const order = { task_ref: job.task_ref, title: job.title, prompt: job.prompt, repo: job.repo,
      ...(task.base_branch ? { base_branch: task.base_branch } : {}),
      ...(task.done_when?.length ? { required_checks: task.done_when } : {}) };
    size += Buffer.byteLength(JSON.stringify(order));
    if (orders.length >= most || size > bytes) break;
    orders.push(order);
  }
  return orders;
}

/**
 * @param {object} deps
 * @param {object} deps.client The service client, holding triage's key.
 * @param {{model: string, classify: Function}} deps.classifier
 * @param {object} deps.ledger From ledger.js.
 * @param {object} deps.settings ui/triage/config.json.
 * @param {Map<string, number>} deps.failures Classifier failures per key, kept across passes.
 * @param {() => number} deps.now Unix seconds.
 * @param {(line: string) => void} deps.log
 */
export async function runPass({ client, classifier, ledger, settings: configured, failures, now, log, trouble = log }) {
  const messages = configured.messages;
  const told = await client.requestJson({ path: '/v1/triage/mode', role: 'triager' });
  // An answer that does not say whether triage is paused is no answer.
  const known = told.status === 200 && told.payload
    && (told.payload.release_daily_max === null || Number.isInteger(told.payload.release_daily_max))
    && typeof told.payload.misses?.paused === 'boolean';
  if (!known) trouble(`could not read the triage mode, daily cap and misses (status ${told.status}); judging nothing`);
  const settings = { ...configured, mode: known && JUDGING_MODES.has(told.payload.mode) ? told.payload.mode : 'off' };
  const paused = known && told.payload.misses.paused;
  if (paused && settings.mode === 'act') log('triage is paused; judging only');
  const releaseCap = known ? told.payload.release_daily_max : 0;
  if (settings.mode === 'off') return;
  await ledger.refresh();
  const listed = await client.requestJson({ path: '/v1/jobs', role: 'triager' });
  if (listed.status !== 200 || !listed.payload || !Array.isArray(listed.payload.jobs)) {
    trouble(`could not list jobs (status ${listed.status})`);
    return;
  }
  const jobs = listed.payload.jobs;
  // Without the tasks the held jobs are still judged.
  const listing = await client.requestJson({ path: '/v1/sources', role: 'triager' });
  const read = await readSourceTasks(client, 'triager', { orders: true });
  const sources = listing.status === 200 && Array.isArray(listing.payload?.sources) ? listing.payload.sources : null;
  if (!sources || !read.ok) trouble(`could not read the tasks of the sources (status ${sources ? read.status : listing.status}); only held jobs can be judged`);

  /** Under the daily cap, as the service counts. Null is no cap. */
  const roomToday = () => releaseCap === null || ledger.releasesInLastDay(now()) < releaseCap;

  /** Writes one decision to the trace. True when the service recorded it. */
  async function record(item, key, decision, verdict, extra = {}) {
    const body = {
      decision, key, reason: verdict.reason, confidence: verdict.confidence, size: verdict.size,
      recommendation: verdict.decision || 'unavailable',
      outside_effects: verdict.outside_effects, model: classifier.model, ...extra,
      ...(verdict.work_category ? { work_category: verdict.work_category } : {}),
    };
    if (body.note) body.note = oneLine(body.note);
    if (!body.job_id && item.kind !== 'job') body.task_ref = item.task.ref;
    if (item.kind === 'job') body.job_id = item.job.id;
    const answer = await postJson(client, '/v1/triage_reports', 'triager', body);
    if (answer.status !== 200) {
      trouble(`the decision on ${body.job_id || body.task_ref} was not recorded (status ${answer.status})`);
      return false;
    }
    ledger.remember(key, decision);
    return true;
  }

  /** Why this job may not be released, or null. */
  const releaseBlocker = (job) => (job.manual_release || job.preflight?.held ? messages.release_needs_review : null);

  async function recordAndRelease(job, key, verdict, extra = {}) {
    const item = { kind: 'job', job };
    const blocker = releaseBlocker(job);
    if (blocker) {
      await record(item, key, 'ask', verdict, { ...extra, note: blocker });
      return;
    }
    if (!await record(item, key, 'run', verdict, extra)) return;
    await release(job, key, verdict, extra);
    await ledger.refresh();
  }

  /**
   * An answer that did not arrive may still have released the job. It is read back, and tried again only
   * while it is the same job, held as it was judged.
   */
  async function release(job, key, verdict, extra) {
    const path = `/v1/jobs/${job.id}`;
    const judgedAs = decisionKey(job, settings);
    for (let attempt = 1; attempt <= settings.release_attempts; attempt += 1) {
      const answer = await postJson(client, `${path}/release`, 'triager', {});
      if (answer.status === 200) {
        log(`released ${job.id}`);
        return;
      }
      if (answer.status && answer.status < 500) {
        trouble(`could not release ${job.id}: ${answer.payload?.error?.code || answer.status}`);
        return;
      }
      const read = await client.requestJson({ path, role: 'triager' }).catch(() => null);
      const current = read?.status === 200 ? read.payload?.job : null;
      if (!current || current.id !== job.id || current.status !== 'held' || current.released_at
          || current.attempt !== job.attempt || current.round !== job.round || current.task_ref !== job.task_ref
          || decisionKey(current, settings) !== judgedAs) {
        trouble(`the release of ${job.id} had no answer, and the job is not held as it was: not tried again`);
        return;
      }
      const note = releaseBlocker(current) || (attempt === settings.release_attempts ? messages.release_failed_twice : null);
      if (note) {
        trouble(`could not release ${job.id}: ${note}`);
        await record({ kind: 'job', job: current }, key, 'ask', verdict, { ...extra, note });
        return;
      }
    }
  }

  /** Approve exactly the text that was judged, record on the job it makes, release. */
  async function runTask(item, key, verdict) {
    const { task } = item;
    const approved = await postJson(client, `/v1/sources/${task.source}/tasks/${task.own_ref}/approve`, 'triager', { revision: task.revision });
    const code = approved.payload?.error?.code;
    if (code === 'task_changed') {
      log(`${task.ref} changed while it was being judged; it is judged again next pass`);
      return;
    }
    const job = approved.status === 201 && approved.payload && approved.payload.job;
    if (!job || typeof job.id !== 'string') {
      trouble(`${task.ref} could not be approved (${code || approved.status})`);
      if (approved.status === null || approved.status >= 500) return; // nobody answered: next pass
      await record(item, key, 'ask', verdict, { note: fill(messages.approve_refused, { detail: approved.payload?.error?.message || approved.status }) });
      return;
    }
    await recordAndRelease(job, key, verdict, { job_id: job.id });
  }

  const items = itemsToJudge(jobs, sources || [], sources && read.ok ? read.tasks : []);

  // What may be checked against the code. A list made without the tasks would say that nothing waits, so then
  // none is sent. 404: a service without checks.
  if (sources && read.ok) {
    const sent = await postJson(client, '/v1/task_checks', 'triager', { orders: ordersToCheck(items, settings) });
    if (sent.status !== 200 && sent.status !== 404) trouble(`the tasks to check were not taken (status ${sent.status})`);
  }

  let judged = 0;
  for (const item of items) {
    const key = decisionKey(item.job, settings);
    // Found in the code itself, so no model is asked: it waits for the owner with what was found.
    const check = item.task?.check;
    if (check?.current && SPEAKS_AGAINST.has(check.decision)) {
      const found = checkedKey(key, check);
      if (!ledger.hasDecided(found)) {
        const reason = oneLine(fill(messages.check_speaks_against, { found: messages.check_words[check.decision], reason: check.reason }));
        await record(item, found, 'ask', { ...NO_VERDICT, reason });
      }
      continue;
    }
    // A run that was held back by the pause or the cap is judged again, once it could be started.
    if (ledger.hasDecided(key, settings.mode === 'act' && !paused && roomToday())) continue;
    if (judged >= settings.max_classifications_per_pass) break;
    judged += 1;

    const result = await classifier.classify(classifierInput(item.job, settings.input_template));
    if (!result.ok) {
      const count = (failures.get(key) || 0) + 1;
      failures.set(key, count);
      log(`the classifier failed on ${item.job.id || item.task.ref} (${count}): ${result.reason}`);
      if (count < settings.max_failures_per_item) continue;
      failures.delete(key);
      await record(item, key, 'ask', { ...NO_VERDICT, reason: fill(messages.classifier_failed, { count, detail: result.reason }) });
      continue;
    }
    failures.delete(key);

    const { verdict } = result;
    let { decision, note } = narrowVerdict(verdict, settings);
    if (decision === 'run' && item.yours) [decision, note] = ['would_run', fill(messages[item.yours], { source: item.task.source_name })];
    else if (decision === 'run' && settings.mode !== 'act') [decision, note] = ['would_run', messages.shadow];
    else if (decision === 'run' && paused) [decision, note] = ['capped', messages.paused];
    else if (decision === 'run' && !roomToday()) [decision, note] = ['capped', messages.capped];
    log(`${decision} ${item.job.id || item.task.ref}: ${verdict.reason}${note ? ` (${note})` : ''}`);

    if (decision !== 'run') await record(item, key, decision, verdict, note ? { note } : {});
    else if (item.kind === 'job') {
      await recordAndRelease(item.job, key, verdict);
    } else await runTask(item, key, verdict);
  }
}
