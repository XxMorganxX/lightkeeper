// The plan check (SPEC, Research, plans and checks): the newest check job of an approved plan and its
// stored report, arranged for the page. The verdict is the service's, never worked out here.
//
// Everything in a check report is a model's text about code no one has reviewed: this only
// arranges it, and the page shows it through el() as text, never as HTML.
import { el } from './dom.js';
import { tags } from './tags.js';

const LIVE_WORDS = { held: 'Waiting', queued: 'Waiting for a machine', claimed: 'Starting', running: 'Checking now' };
const RESULT_WORDS = { met: 'Met', unmet: 'Not met', unverified: 'Could not test' };
const RESULT_TONES = { met: 'good', unmet: 'bad', unverified: 'wait' };

const text = (value) => (typeof value === 'string' ? value : '');
const list = (value) => (Array.isArray(value) ? value : []);

/** The check job made last for this plan, or null. Only the newest one speaks for the plan. */
export function latestCheck(jobs, parentId) {
  return list(jobs).filter((job) => job && job.kind === 'check' && job.parent_job === parentId)
    .reduce((best, job) => (!best || Number(job.created_at) >= Number(best.created_at) ? job : best), null);
}

/**
 * @param {object|null} job The check job.
 * @param {object|null} stored `GET /v1/jobs/{id}/check_report`, once read.
 * @param {object} view The plan (`planView`), for each run's title and criteria.
 * @param {object[]} jobs Every job, to tell whether a run moved on or was sent back since.
 */
export function checkView(job, stored, view, jobs = []) {
  if (!job) return null;
  if (Object.hasOwn(LIVE_WORDS, job.status)) return { state: 'live', word: LIVE_WORDS[job.status], jobId: job.id, runs: [], conflicts: [] };
  if (job.status !== 'checked') return { state: 'broken', word: 'Did not finish', jobId: job.id, note: text(job.note), runs: [], conflicts: [] };
  if (!stored || !stored.report) return { state: 'loading', word: 'Reading', jobId: job.id, runs: [], conflicts: [] };
  const report = stored.report;
  const runs = list(report.runs).filter((run) => run && typeof run === 'object').map((run) => {
    const block = list(view && view.blocks).find((one) => one.number === run.block) || null;
    const target = list(job.targets).find((one) => one && one.block === run.block) || null;
    const child = target ? list(jobs).find((one) => one.id === target.job) || null : null;
    const merge = list(report.merge_conflicts).find((one) => one && one.block === run.block) || null;
    return {
      number: run.block,
      title: block ? block.title : '',
      jobId: child ? child.id : null,
      // The run has a newer commit than the one that was checked: these answers are about the old one.
      moved: Boolean(child && target && child.head_sha !== target.head_sha),
      // The service's send-back names the check job in the feedback it writes.
      sentBack: Boolean(child && text(child.feedback).includes(job.id)),
      criteria: list(run.criteria).filter((one) => one && typeof one === 'object')
        .sort((a, b) => (Number(a.criterion) || 0) - (Number(b.criterion) || 0))
        .map((one) => ({
          text: (block && block.doneWhen[one.criterion - 1]) || `Criterion ${one.criterion}`,
          result: Object.hasOwn(RESULT_WORDS, one.result) ? one.result : 'unverified',
          evidence: text(one.evidence),
        })),
      alerts: list(run.alerts).filter((one) => one && typeof one === 'object')
        .map((one) => ({ high: one.level === 'high', what: text(one.what) })),
      mergeFiles: merge ? list(merge.files).map(text).filter(Boolean) : null,
    };
  });
  const incomplete = stored.verdict === 'incomplete';
  const failed = stored.verdict === 'fail';
  return {
    state: incomplete ? 'incomplete' : failed ? 'failed' : 'passed',
    word: incomplete ? 'Incomplete' : failed ? 'Failed' : 'Passed',
    jobId: job.id,
    summary: text(report.summary),
    runs,
    conflicts: list(report.conflicts).filter((one) => one && typeof one === 'object')
      .map((one) => ({ blocks: list(one.blocks).filter(Number.isInteger), what: text(one.what) })),
    sentBack: runs.filter((run) => run.sentBack).map((run) => run.number),
  };
}

/** One line under the heading: what the verdict led to. What becomes of the results is never decided by it. */
export function checkWords(check) {
  if (check.state === 'live') return 'An independent run is trying to disprove each success criterion.';
  if (check.state === 'broken') return check.note || 'The check run failed. Requeue it from its job page to try again.';
  if (check.state === 'loading') return 'Reading the check report.';
  if (check.state === 'incomplete') return 'Required evidence is missing. Have it checked again before you accept these results.';
  if (check.state === 'passed') return 'No criterion was disproved. What becomes of the results is still yours to say.';
  if (check.sentBack.length) return `Sent back automatically, once: run ${check.sentBack.join(', ')}. The plan is checked again when it returns.`;
  return 'Flagged only: nothing was sent back. What becomes of the results is still yours to say.';
}

function runSays(run) {
  return el('div', { class: 'brief-field', dataset: { key: 'check-run-' + run.number } },
    el('strong', {}, `Run ${run.number}` + (run.title ? ' · ' + run.title : ''),
      run.moved ? el('span', { class: 'quiet', text: ' · changed since this check' }) : null),
    el('ul', { class: 'checks' }, run.criteria.map((one) => el('li', {},
      el('span', { class: 'result', dataset: { tone: RESULT_TONES[one.result] }, text: RESULT_WORDS[one.result] }), ' ', one.text,
      one.evidence ? el('p', { class: 'quiet', text: one.evidence }) : null))),
    run.alerts.length ? el('ul', { class: 'checks' }, run.alerts.map((one) => el('li', {},
      el('span', { class: 'result', dataset: { tone: one.high ? 'bad' : undefined }, text: one.high ? 'High alert' : 'Note' }), ' ', one.what))) : null,
    run.mergeFiles ? el('p', {}, el('span', { class: 'result', dataset: { tone: 'bad' }, text: 'Does not merge' }),
      ' with the runs before it' + (run.mergeFiles.length ? ': ' + run.mergeFiles.join(', ') : '.')) : null);
}

export function checkSays(check) {
  const tone = { passed: 'good', failed: 'bad', broken: 'bad', live: 'live' }[check.state];
  return el('section', { class: 'says plan-check', dataset: { state: check.state } },
    el('h3', {}, 'Plan check', tags([check.word]),
      el('a', { href: '#job=' + check.jobId, text: 'Open check' })),
    el('p', { class: 'result', dataset: { tone: tone || undefined }, text: checkWords(check) }),
    check.summary ? el('p', { text: check.summary }) : null,
    check.conflicts.map((one) => el('p', {},
      el('span', { class: 'result', dataset: { tone: 'bad' }, text: 'Conflict' }), ` between runs ${one.blocks.join(', ')}: ${one.what}`)),
    check.runs.length ? el('details', { class: 'fold', open: check.state === 'failed' ? '' : null },
      el('summary', {}, 'Success criteria by run'), check.runs.map(runSays)) : null);
}
