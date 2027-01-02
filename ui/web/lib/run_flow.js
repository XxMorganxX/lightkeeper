// Where every agent stands in the graph of its run, and what waits in line for one (SPEC, The page). Plain
// functions over what `GET /v1/sessions` answers and the jobs and trace the page holds; the service alone decides
// what comes next (queue_service/execution_graph.py), and this only names it.
import { duration } from './format.js';
import { noMachineHas } from './job_words.js';
import { verdict } from './session_state.js';

// What a step is called here and what it does. The steps themselves, their order and the ways between them come from
// the service with every answer: one that is new there stands on the page at once, under its own name.
const WORDS = {
  understand: ['Understand', 'Finds the cause, writes the order'], cross_check: ['Cross-check', 'Tries to prove that wrong'],
  implement: ['Implement', 'Writes the code'], verify: ['Verify', 'Checks it in a fresh copy'], finalize: ['Finalize', 'Runs the CI checks, accounts for what is open'],
  refresh: ['Update', 'Puts the finished change on its branch as it is now'],
  learn: ['Learn', 'Looks back over the whole run for what others should know. Changes nothing'],
  research: ['Research', 'Reads the code, writes a plan'], plan_challenge: ['Challenge', 'Tries to prove the plan wrong'],
};
// Why a run goes back, said on the way there. A way that is new in the service is drawn without words.
const BACK = { 'cross_check>understand': 'they disagree', 'verify>implement': 'not proven, repair', 'finalize>implement': 'a CI check failed', 'plan_challenge>research': 'the plan does not hold' };
export const whyBack = (from, to) => (Object.hasOwn(BACK, `${from}>${to}`) ? BACK[`${from}>${to}`] : '');
const KINDS = { code: ['Coding', ['in_review', 'parked', 'partial', 'disposition_pending']], research: ['Research', ['reported']] };

/**
 * The service's graph as tracks: `{key, name, steps: [{key, name, does}], back: [[from, to]], states}`. A kind of one
 * step is none. `back` is every way to an earlier step.
 */
export function tracksOf(graph) {
  return (graph || []).filter((one) => one.steps.length > 1).map(({ kind, steps }) => {
    const order = steps.map((step) => step.node);
    return { key: kind, name: KINDS[kind]?.[0] || plain(kind), states: KINDS[kind]?.[1] || [],
      steps: order.map((node) => ({ key: node, name: stepName(node), does: Object.hasOwn(WORDS, node) ? WORDS[node][1] : '' })),
      back: steps.flatMap(({ node, next }, i) => next.filter((to) => order.includes(to) && order.indexOf(to) < i).map((to) => [node, to])) };
  });
}

/** Work that is one session from start to end. */
export const SINGLES = Object.freeze({ code: 'Coding in one step', check: 'Plan check', fix: 'Merge repair', scout: 'Scouts' });

// The steps of version 1 of the coding graph, at the step of today's that does the same.
const EARLIER = { relevance: 'understand', reinvestigate: 'understand', challenge: 'cross_check', define: 'cross_check', refresh: 'implement' };
// What the service names as the next step of a run that has none left: its machine is handing the result in.
const OVER = { deliver: 'code', no_change: 'code', partial: 'code', parked: null, research_report: 'research' };

const text = (value) => (typeof value === 'string' ? value : '');
const plain = (node) => (text(node).charAt(0).toUpperCase() + text(node).slice(1)).replaceAll('_', ' ');

/** `{track, step}` for a node's name, or null for one that is in no track. */
function placeOf(node, kind, tracks) {
  if (Object.hasOwn(OVER, node)) return { track: OVER[node] || (kind === 'research' ? 'research' : 'code'), step: 'end' };
  const key = Object.hasOwn(EARLIER, node) ? EARLIER[node] : node;
  const track = tracks.find((one) => one.steps.some((step) => step.key === key));
  return track ? { track: track.key, step: key } : null;
}

/** What a step is called on the page. */
export function stepName(node) {
  if (Object.hasOwn(OVER, node)) return 'Handing in';
  return Object.hasOwn(WORDS, node) ? WORDS[node][0] : plain(node);
}

function placeOfSession(session, job, tracks) {
  const kind = session.kind === 'scout' ? 'scout' : session.job_kind || 'code';
  const found = session.node ? placeOf(session.node, kind, tracks) : null;
  if (found) return found;
  // Not begun: it says no step yet. Whether it will have steps is written on the job.
  const track = !session.node && session.state === 'starting' && job?.graph_version ? tracks.find((one) => one.key === kind) : null;
  if (track) return { track: track.key, step: track.steps[0].key };
  if (kind === 'research') return { track: 'research', step: 'research' };
  return { track: null, step: Object.hasOwn(SINGLES, kind) ? kind : 'code' };
}

/**
 * The steps a round has ended, oldest first, from the trace.
 * @returns {{node: string, step: string|null, took: number|null}[]}
 */
export function stepsDone(events, { attempt, round }, tracks) {
  const bySeq = new Map();
  for (const event of events || []) {
    if (event.kind !== 'graph.advanced' || event.attempt !== attempt || event.round !== round) continue;
    bySeq.set(Number(event.detail?.seq), event.detail);
  }
  return [...bySeq].sort(([a], [b]) => a - b).map(([, detail]) => ({ node: text(detail.node), step: placeOf(text(detail.node), '', tracks)?.step ?? null,
    took: Number.isFinite(detail.duration_ms) ? detail.duration_ms / 1000 : null }));
}

/** The ways between steps that a run has gone, as `from>to`. A step that followed itself is no way. */
export function waysTaken(steps) {
  return new Set(steps.slice(1).map((step, i) => [steps[i], step]).filter(([from, to]) => from && to && from !== to).map((pair) => pair.join('>')));
}

function agentOf(session, { jobsById, eventsByJob, now, limits, tracks }) {
  const job = jobsById.get(session.id);
  const { track, step } = placeOfSession(session, job, tracks);
  const done = session.kind === 'job' && track ? stepsDone(eventsByJob.get(session.id), session, tracks) : [];
  return { id: session.id, scout: session.kind === 'scout', title: session.title, project: session.project, machine: session.machine, round: session.round || 0,
    lines: session.lines || [], node: session.node, track, step, done, ways: waysTaken([...done.map((one) => one.step), step]),
    repeats: done.filter((one) => one.step === step).length, ...verdict(session, now, limits) };
}

/** Why a job in line is not taken by the next machine that is free, or '' when it would be. */
export function whyWaiting(job, workers, now) {
  const later = Math.max(Number(job.preflight?.not_before) || 0, Number(job.recovery?.not_before) || 0);
  if (later > now) return `Tried again in ${duration(later - now)}`;
  if (noMachineHas(job, workers)) return job.pin_machine ? `${job.pin_machine} does not have this repository` : 'No machine has this repository';
  const only = job.status === 'changes_requested' ? job.machine : job.pin_machine;
  if (!only) return '';
  const off = workers.some((worker) => worker.machine === only && !worker.online);
  return `${job.status === 'changes_requested' ? (job.refresh ? 'Update, for' : 'Sent back, for') : 'For'} ${only}${off ? ', which is off' : ''}`;
}

/** Oldest first, as the service hands them out (JobService.claim): what was sent back before what is new. */
function inLine(jobs) {
  const oldest = jobs.slice().reverse().sort((a, b) => a.created_at - b.created_at); // the board is newest first
  return [...oldest.filter((job) => job.status === 'changes_requested'), ...oldest.filter((job) => job.status === 'queued')];
}

const WAITS = new Set(Object.values(KINDS).flatMap(([, states]) => states));
const DAY = 86400;
/** What was accepted and went out: how many on each of the last `days` days, oldest first, today last. */
export function landedByDay(jobs, now, days = 7) {
  const midnight = new Date(now * 1000).setHours(24, 0, 0, 0) / 1000;
  const counts = Array(days).fill(0);
  for (const job of jobs) {
    if (!['merged', 'delivered'].includes(job.status)) continue;
    const ago = Math.floor((midnight - job.updated_at) / DAY);
    if (ago >= 0 && ago < days) counts[days - 1 - ago] += 1;
  }
  return counts;
}

/** What stands for a run while the service has not yet answered how it is going: the board knows its step. */
const fromBoard = (job) => ({ kind: 'job', id: job.id, title: job.title, project: job.repo, machine: job.machine, job_kind: job.kind, node: job.execution?.node ?? null,
  state: job.stalled ? 'stalled' : job.status === 'claimed' ? 'starting' : 'running', claimed_at: job.updated_at, started_at: job.started_at, lease_until: job.lease_until,
  attempt: job.attempt, round: job.round, last_output_at: null, step: null, lines: [] });

/**
 * @param {object} input
 * @param {{sessions: object[], checks?: object[]}|null} input.answer What `GET /v1/sessions` said, or null before it did.
 * @param {object[]} input.jobs Every job the page holds, newest first.
 * @param {object[]} input.workers
 * @param {Map<string, object[]>} input.eventsByJob
 * @param {number} input.now The service's clock.
 * @param {object} input.limits See session_state.js.
 */
export function flowModel({ answer, jobs, workers, eventsByJob, now, limits }) {
  const tracks = tracksOf(answer?.graph);
  const jobsById = new Map(jobs.map((job) => [job.id, job]));
  const sessions = answer ? answer.sessions : jobs.filter((job) => ['claimed', 'running'].includes(job.status)).map(fromBoard);
  const agents = sessions.map((session) => agentOf(session, { jobsById, eventsByJob, now, limits, tracks }));
  const atWork = new Set(agents.map((agent) => agent.id));
  const checking = (answer?.checks || []).filter((check) => jobsById.has(check.id) && !atWork.has(check.id))
    .map((check) => ({ ...check, job: jobsById.get(check.id) }));
  const busy = new Set([...atWork, ...checking.map((check) => check.id)]);
  const waiting = jobs.filter((job) => !busy.has(job.id));

  const at = (track, step) => agents.filter((agent) => agent.track === track && agent.step === step);
  return {
    agents,
    checking,
    line: inLine(waiting).map((job) => ({ job, why: whyWaiting(job, workers, now) })),
    held: waiting.filter((job) => job.status === 'held').length,
    tracks: tracks.map((track) => ({ ...track, count: agents.filter((agent) => agent.track === track.key).length,
      steps: track.steps.map((step) => ({ ...step, agents: at(track.key, step.key) })), handing: at(track.key, 'end') })),
    waits: waiting.filter((job) => WAITS.has(job.status) && !job.fix_job).sort((a, b) => b.updated_at - a.updated_at),
    landed: landedByDay(jobs, now),
    singles: Object.entries(SINGLES).map(([key, name]) => ({ key, name, agents: at(null, key) })).filter((one) => one.agents.length),
  };
}
