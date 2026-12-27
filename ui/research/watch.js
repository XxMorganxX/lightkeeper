// One pass of the proposer.
//
// For each watch the owner keeps, it gives the proposer model the repo's plannable tasks, the owner's
// own open tasks that may be named as prerequisites, the watch's optional topic and the
// sets already evaluated with how each ended. The model answers with candidate sets. Then, in code and not by the model, each candidate is:
//   - skipped `already_evaluated` when a research job carries its key in any state,
//   - skipped `task_held` when a live job, plan or research holds one of its tasks (a
//     prerequisite is not held by a set and holds nothing, so one ruling may sit in several),
//   - skipped `cap_reached` once the service says the daily cap is reached,
//   - otherwise added as a research job of exactly those tasks, with the researcher key.
// Every candidate added or skipped is recorded with `POST /v1/research_proposals`; one whose add
// fails is only logged (the service traces its own refusals). The service
// checks the rest whatever this does. --preview asks the model and adds and records
// nothing. Every decision is one plain log line.
import { buildResearchOrder, isPlannable, isPrerequisite } from './order.js';
import { candidateKey } from './key.js';
import { jobHolding } from '../web/lib/task_links.js';
import { byRef, readSourceTasks } from '../server/source_tasks.js';

// How a research job ended, in the words the model is given (config `proposer.words.ends`).
const END_OF = {
  held: 'being_researched', queued: 'being_researched', claimed: 'being_researched', running: 'being_researched',
  reported: 'waiting', planned: 'planned', declined: 'declined', rejected: 'dismissed', failed: 'failed', cancelled: 'failed',
};

function fill(template, values) {
  return String(template).replace(/\{([a-z_]+)\}/g, (_, name) => (values[name] == null ? '' : String(values[name])));
}

function errorCode(result) {
  try {
    const payload = JSON.parse(result.body.toString('utf8'));
    return (payload && payload.error && payload.error.code) || String(result.status);
  } catch {
    return String(result.status);
  }
}

function sameRepo(a, b) {
  return typeof a === 'string' && typeof b === 'string' && a.toLowerCase() === b.toLowerCase();
}

/** The sets already researched for this repo, newest first, with how each ended. */
async function evaluatedSets({ jobs, repo, client, settings }) {
  const researched = jobs
    .filter((job) => job.kind === 'research' && sameRepo(job.repo, repo) && Array.isArray(job.ticket_refs))
    .slice(0, settings.proposer.max_evaluated_in_prompt);
  const sets = [];
  for (const job of researched) {
    const set = { tasks: job.ticket_refs, prerequisites: job.prerequisite_refs || [], end: END_OF[job.status] || job.status, key: job.input_key || null };
    if (job.status === 'declined') {
      const read = await client.requestJson({ path: `/v1/jobs/${job.id}/research_report`, role: 'researcher' });
      const reason = read.status === 200 && read.payload && read.payload.report && read.payload.report.reason;
      if (typeof reason === 'string' && reason.trim()) set.reason = reason;
    }
    sets.push(set);
  }
  return sets;
}

/**
 * @param {object} deps
 * @param {object} deps.client The service client holding the researcher key.
 * @param {{propose: Function}} deps.proposer See proposer.js.
 * @param {object} deps.settings research/config.json.
 * @param {() => number} deps.now Unix seconds.
 * @param {(line: string) => void} deps.log
 * @param {boolean} [deps.preview] Ask the model and say what would happen; add and record nothing.
 */
export async function runProposePass({ client, proposer, settings, log, preview = false }) {
  const words = settings.messages;
  const listed = await client.requestJson({ path: '/v1/research/watches', role: 'researcher' });
  if (listed.status !== 200 || !listed.payload || !Array.isArray(listed.payload.watches)) {
    log(fill(words.watches_unreadable, { status: listed.status }));
    return;
  }
  const { watches } = listed.payload;
  if (!watches.length) {
    log(words.no_watches);
    return;
  }
  const read = await readSourceTasks(client, 'researcher');
  if (!read.ok) {
    log(fill(words.tasks_unreadable, { status: read.status }));
    return;
  }
  const { tasks } = read;
  const jobsRead = await client.requestJson({ path: '/v1/jobs', role: 'researcher' });
  if (jobsRead.status !== 200 || !jobsRead.payload || !Array.isArray(jobsRead.payload.jobs)) {
    log(fill(words.jobs_unreadable, { status: jobsRead.status }));
    return;
  }
  // Newest first, as the service lists them. Jobs added in this pass go in front.
  const jobs = [...jobsRead.payload.jobs];
  let capReached = false;
  // Several watches may name one repository. A group whose review failed uses one attempt a pass.
  const reviewed = new Set();

  for (const watch of watches) {
    const about = { watch: watch.id, repo: watch.repo };
    if (capReached) {
      log(fill(words.cap_reached, about));
      continue;
    }
    const plannable = tasks
      .filter((task) => sameRepo(task.repo, watch.repo) && isPlannable(task, jobs))
      .sort(byRef);
    // The owner's own open tasks for the repo, which a set may name as prerequisites.
    const prerequisites = tasks
      .filter((task) => sameRepo(task.repo, watch.repo) && isPrerequisite(task, jobs, settings.proposer.prerequisite_actors))
      .sort(byRef);
    if (plannable.length < settings.proposer.min_plannable || plannable.length + prerequisites.length < settings.proposer.min_set_size) {
      log(fill(words.skip_too_few, { ...about, plannable: plannable.length, prerequisites: prerequisites.length, min: settings.proposer.min_set_size }));
      continue;
    }
    const evaluated = await evaluatedSets({ jobs, repo: watch.repo, client, settings });
    const answer = await proposer.propose({
      repo: watch.repo, topic: watch.topic || '', tasks: plannable, prerequisites, evaluated, reviewed,
      researchedKeys: new Set(jobs.filter((job) => job.kind === 'research' && job.input_key).map((job) => job.input_key)),
      keyOf: candidateKey,
    });
    for (const failure of answer.failures || []) {
      const said = failure.attempt >= failure.limit ? words.review_exhausted : words.review_failed;
      log(fill(said, { ...about, ...failure, tasks: failure.tasks.join(', ') }));
    }
    if (!answer.ok) {
      if (!answer.failures?.length) log(fill(words.propose_failed, { ...about, reason: answer.reason }));
      continue;
    }
    log(fill(words.proposed, { ...about, count: answer.candidates.length, dropped: answer.dropped, cost: answer.cost_usd == null ? '-' : answer.cost_usd }));

    // Groups the reviewer judged not one initiative: recorded once, never researched.
    for (const veto of answer.vetoed || []) {
      const named = Array.isArray(veto.prerequisites) ? veto.prerequisites : [];
      const vetoTasks = Array.isArray(veto.tasks) ? veto.tasks : [];
      const setTasks = vetoTasks.map((ref) => plannable.find((task) => task.ref === ref));
      const setPrerequisites = named.map((ref) => prerequisites.find((task) => task.ref === ref));
      const said = { ...about, tasks: [...vetoTasks, ...named].join(', ') };
      // A veto is recorded only for tasks this pass handed over; a key made from anything else
      // would not be the key of any set the pass could propose.
      if (!vetoTasks.length || [...setTasks, ...setPrerequisites].some((found) => !found)) {
        log(fill(words.veto_unknown, said));
        continue;
      }
      const key = candidateKey(setTasks, setPrerequisites);
      log(fill(words.vetoed, { ...said, why: veto.reason }));
      if (!preview) {
        const recorded = await recordProposal({ client, log, words, said, body: {
          watch_id: watch.id, repo: watch.repo, ticket_refs: vetoTasks, prerequisite_refs: named, key, reason: veto.reason, outcome: 'skipped', skip_reason: 'judged_incoherent',
        } });
        // A veto that is not in the trace is not settled: the group is reviewed again next pass.
        if (!recorded && proposer.forget) proposer.forget(key);
      }
    }

    let watchGone = false;
    for (const candidate of answer.candidates) {
      const named = candidate.prerequisites || [];
      const setTasks = candidate.tasks.map((ref) => plannable.find((task) => task.ref === ref));
      const setPrerequisites = named.map((ref) => prerequisites.find((task) => task.ref === ref));
      const ticketRefs = candidate.tasks;
      const prerequisiteRefs = named;
      const key = candidateKey(setTasks, setPrerequisites);
      const taskWords = candidate.tasks.join(', ');
      const said = { ...about, tasks: named.length ? fill(words.with_prerequisites, { tasks: taskWords, prerequisites: named.join(', ') }) : taskWords };
      const record = (fields) => recordProposal({ client, log, words, said, body: { watch_id: watch.id, repo: watch.repo, ticket_refs: ticketRefs, prerequisite_refs: prerequisiteRefs, key, reason: candidate.reason, ...fields } });

      if (watchGone) continue;
      let skip = null;
      if (jobs.some((job) => job.kind === 'research' && job.input_key === key)) skip = 'already_evaluated';
      else if (candidate.tasks.some((ref) => jobHolding(jobs, ref))) skip = 'task_held';
      else if (capReached) skip = 'cap_reached';
      let order = null;
      if (!skip) {
        order = buildResearchOrder({ tasks, jobs, repo: watch.repo, topic: candidate.reason, settings, ticketRefs, prerequisiteRefs });
        if (!order.ok) skip = order.reason === 'not_plannable' || order.reason === 'not_prerequisite' ? 'task_held' : 'over_limit';
        else if (order.over_limit.length) skip = 'over_limit';
      }
      if (skip) {
        log(fill(preview ? words.would_skip : words.skipped, { ...said, why: skip }));
        if (!preview) await record({ outcome: 'skipped', skip_reason: skip });
        continue;
      }
      const counts = { ...said, context: order.job.context_refs.length, notes: order.job.note_paths.length };
      if (preview) {
        log(fill(words.would_add, counts));
        continue;
      }
      let result;
      try {
        result = await client.request({ method: 'POST', path: '/v1/jobs', role: 'researcher', body: JSON.stringify({ ...order.job, watch_id: watch.id }) });
      } catch (err) {
        log(fill(words.add_failed, { ...said, code: err.code || err.message }));
        continue;
      }
      if (result.status === 201) {
        let job = null;
        try {
          job = JSON.parse(result.body.toString('utf8')).job;
        } catch {
          job = null;
        }
        if (!job || typeof job.id !== 'string') {
          log(fill(words.add_failed, { ...said, code: 'unreadable_answer' }));
          continue;
        }
        jobs.unshift({ ...order.job, ...job, kind: 'research', ticket_refs: order.job.ticket_refs, prerequisite_refs: prerequisiteRefs, input_key: key, status: job.status || 'queued' });
        log(fill(words.added, { ...counts, job: job.id }));
        await record({ outcome: 'added', job_id: job.id });
        continue;
      }
      const code = errorCode(result);
      if (code === 'research_cap_reached') {
        // Quiet: the cap is the service's limit doing its job. Nothing else can be added today.
        capReached = true;
        log(fill(words.cap_reached, about));
        await record({ outcome: 'skipped', skip_reason: 'cap_reached' });
        continue;
      }
      if (code === 'candidate_already_researched') {
        // The service's own check of the key, for a job this pass could not yet see.
        log(fill(words.skipped, { ...said, why: 'already_evaluated' }));
        await record({ outcome: 'skipped', skip_reason: 'already_evaluated' });
        continue;
      }
      if (code === 'no_such_watch') {
        // The watch is gone: the service traced its refusal of the add, and would refuse a
        // proposal for it too. The rest of this watch's candidates are not tried.
        log(fill(words.no_such_watch, about));
        watchGone = true;
        continue;
      }
      // A failed add is not one of the proposal outcomes the service records; it is
      // logged here, and any refusal is traced by the service.
      log(fill(words.add_failed, { ...said, code }));
    }
  }
}

async function recordProposal({ client, log, words, said, body }) {
  let result;
  try {
    result = await client.request({ method: 'POST', path: '/v1/research_proposals', role: 'researcher', body: JSON.stringify(body) });
  } catch (err) {
    log(fill(words.record_failed, { ...said, code: err.code || err.message }));
    return false;
  }
  if (result.status !== 201) log(fill(words.record_failed, { ...said, code: errorCode(result) }));
  return result.status === 201;
}
