import { roundNumber } from './job_words.js';
import { leftOpen } from './accepting.js';
import { el } from './dom.js';

export function answerText(answer) {
  return answer.structured_output?.explanation || (answer.result?.trim() && answer.result) || answer.fallback ||
    answer.structured_output?.summary || '';
}

function fold(title, text) {
  return el('details', {}, el('summary', {}, title), el('pre', { text }));
}

const EFFECT_WORDS = { blocks_merge: 'it holds back the merge', blocks_closure: 'it keeps the task open', follow_up: 'for later' };

// An instruction can hold a whole file for the owner to add: its lines are kept, so it
// can be copied as it is. A one-line instruction stays a sentence with its facts after it.
function actionWords(item) {
  const facts = [item.ref, item.owner === 'owner' ? 'you' : item.owner, item.timing, EFFECT_WORDS[item.effect] || item.effect, item.state].filter(Boolean).join(' · ');
  if (!item.instruction.trim().includes('\n')) return [el('p', {}, item.instruction, ' · ', facts), el('p', {}, item.reason)];
  return [el('p', {}, facts), el('p', {}, item.reason),
    el('pre', { class: 'action-file', tabindex: '0', 'aria-label': 'What to add', text: item.instruction })];
}

const CHECKED = {
  verified: ['good', 'A second agent checked this work and found every point met.'],
  partial: ['wait', 'Only a part of this work could be confirmed.'],
  parked: ['wait', 'The run stopped, because it needs something first.'],
  no_change: ['wait', 'The run found nothing that had to change.'],
  unknown: ['bad', 'The run ended before its work was checked.'],
};
const CI_WORDS = { passed: ['good', 'Passed'], failed: ['bad', 'Failed'], failed_before: ['wait', 'Already broken'], not_run: ['wait', 'Not run'] };
const GAP_WORDS = { done: 'done', not_needed: 'not needed', follow_up: 'proposed as a follow-up', unaccounted: 'not accounted for', owner: 'only you can do it' };
const RESULT_WORDS = { met: ['good', 'Met'], unmet: ['bad', 'Not met'], unverified: ['wait', 'Could not test'] };

/** What the run came to, in one sentence: `[tone, words]`. */
export function verdictOf(report) {
  if (!report.steps) return report.outcome === 'ready' ? ['wait', 'No second agent checked this work.'] : ['wait', `The run ended: ${report.outcome || 'unknown'}.`];
  return CHECKED[report.task_result] || ['wait', `The run ended: ${report.task_result || report.outcome}.`];
}

function criterion(one, order) {
  const [tone, word] = RESULT_WORDS[one.result] || ['wait', one.result];
  return el('li', {}, el('span', { class: 'result', dataset: { tone }, text: word }), ' ',
    order?.criteria.find((item) => item.id === one.id)?.expected || one.id,
    one.evidence ? el('p', { class: 'quiet', text: one.evidence }) : null);
}

/**
 * What the last check before handing in came to: the CI checks, what became of every open point, what it proposes
 * and which other tasks it says are resolved. Every text in it came from an agent, so it is only ever shown as text.
 */
export function finalChecks(final) {
  const part = el('section', { class: 'final-checks' }, el('strong', {}, 'CI checks'));
  if (final.not_done) part.append(el('p', { class: 'step-warning' }, 'These checks were not made. ', final.not_done));
  else if (!final.ci.length) part.append(el('p', { class: 'quiet', text: 'No CI check was found for this commit.' }));
  if (final.ci.length) part.append(el('ul', { class: 'criteria' }, final.ci.map((check) => {
    const [tone, word] = CI_WORDS[check.result] || CI_WORDS.not_run;
    return el('li', {}, el('span', { class: 'result', dataset: { tone }, text: word }), ' ', check.name,
      check.command ? el('p', { class: 'quiet' }, el('code', { text: check.command })) : null,
      check.why ? el('p', { class: 'quiet', text: check.why }) : null);
  })));
  if (final.ci.some((check) => check.result === 'failed_before')) part.append(el('p', { class: 'step-warning' }, 'Already broken before this change: it fails on the base commit too. Your CI will fail on it when a pull request is open.'));
  if (final.ci.some((check) => check.result === 'not_run')) part.append(el('p', { class: 'quiet', text: 'A check that did not run here has not passed. It runs where your CI runs, once a pull request is open.' }));
  if (final.follow_ups.length) part.append(el('strong', {}, 'Proposed follow-ups'),
    el('ul', { class: 'plain-list' }, final.follow_ups.map((item) => el('li', {}, item.title, el('span', { class: 'quiet', text: ` · ${item.kind}` }),
      el('p', { class: 'quiet', text: item.reason })))),
    el('p', { class: 'quiet' }, 'They wait for your yes with the other tasks of ', el('a', { href: '#source=followups', text: 'Follow-ups' }), '. Nothing starts by itself.'));
  if (final.related?.length) part.append(el('strong', {}, 'Other tasks it may also resolve'),
    el('ul', { class: 'plain-list' }, final.related.map((task) => el('li', {}, task.title, el('p', { class: 'quiet', text: task.evidence })))),
    el('p', { class: 'quiet', text: 'None is closed unless you tick it when you accept.' }));
  const lost = final.gaps.filter((gap) => gap.status === 'unaccounted');
  if (lost.length && !final.not_done) part.append(el('p', { class: 'step-warning' }, lost.length === 1 ? 'One open point was not accounted for.' : `${lost.length} open points were not accounted for.`));
  if (final.gaps.length) part.append(el('details', { open: lost.length ? true : null },
    el('summary', {}, `Open points of the run · ${final.gaps.length}`),
    el('ul', { class: 'plain-list' }, final.gaps.map((gap) => el('li', {}, gap.text,
      el('p', { class: 'quiet', text: [GAP_WORDS[gap.status] || gap.status, gap.why].filter(Boolean).join(': ') }))))));
  if (final.dropped?.length) part.append(el('details', {}, el('summary', {}, `Follow-ups left out · ${final.dropped.length}`),
    el('ul', { class: 'plain-list' }, final.dropped.map((item) => el('li', { text: `${item.title || 'Untitled'}: ${item.why}` })))));
  return part;
}

/** @param {Node[]} [records] More of what was kept of the run, for the fold at the end. */
export function reportView({ report, digest, supplements = [] }, records = []) {
  const nodes = report.steps || [];
  const order = nodes.findLast(step => ['define', 'understand'].includes(step.node))?.output;
  const assessment = nodes.findLast(step => step.node === 'verify')?.output;
  const outcome = nodes.findLast(step => step.node === 'implement')?.output;
  // The look back after a run says nothing about the work, so the last word is the step's before it.
  const summary = report.run?.final_response || report.note || nodes.findLast(step => step.node !== 'learn')?.output?.evidence;
  const leftUndone = nodes.find(step => step.node === 'learn')?.skipped;
  // What a result says it did and left undone stands with its change, where it is read before anything is accepted.
  const besideChange = report.outcome === 'ready';
  const remaining = [...(outcome?.risks || []), ...(besideChange ? [] : [...(outcome?.remaining_work || []), ...(report.run?.self_report?.follow_ups || [])])];
  // A graph job's actions are in its obligations, with their buttons.
  const actions = report.steps ? [] : report.answers.findLast(a => a.structured_output)?.structured_output.actions || [];
  const items = report.answers.map(answer => {
    // The last step's second session keeps its answer far up in the numbering (execution_graph.BASE_SEQ).
    const node = answer.seq >= 10000 ? 'the check of the base commit' : nodes.find(step => step.seq === answer.seq)?.node;
    const text = answerText(answer);
    return el('details', {}, el('summary', {}, node ? 'Agent response · ' + node : 'Original agent response'),
      el('pre', { text }), answer.result && text !== answer.result && fold('Full text', answer.result),
      answer.structured_output && fold('Structured answer', JSON.stringify(answer.structured_output, null, 2)));
  });
  const [tone, verdict] = verdictOf(report);
  return el('article', { class: 'run-report' },
    el('p', { class: 'run-verdict', dataset: { tone }, text: verdict }),
    report.capture_error && el('p', {}, report.capture_error),
    report.capture !== 'complete' && el('p', {}, 'Original answer ', report.capture, '. Verify the available evidence.'),
    !besideChange && el('p', {}, summary || 'No summary supplied.'),
    report.run?.failure_mode && el('p', {}, 'Failure · ', report.run.failure_mode),
    report.missing_evidence?.map(text => el('p', {}, 'Needed to resume · ', text)),
    report.run?.self_report?.blockers?.map(text => el('p', {}, 'Blocked · ', text)),
    assessment && el('ul', { class: 'criteria' }, assessment.criteria.map((one) => criterion(one, order))),
    actions.length > 0 && el('section', {}, el('strong', {}, 'Your part'), actions.map(actionWords)),
    remaining.length > 0 && el('section', {}, el('strong', {}, besideChange ? 'Risks it named' : 'Outstanding work and risks'),
      el('ul', { class: 'plain-list' }, remaining.map(text => el('li', { text })))),
    // A result's open points are with its change, in what the last check came to. A run that ended early has them here.
    !besideChange && report.gaps?.length > 0 && el('details', {}, el('summary', {}, `Everything left open · ${report.gaps.length}`),
      el('ul', { class: 'plain-list' }, report.gaps.map((gap) => el('li', { text: gap.text })))),
    report.note && report.run?.final_response && el('p', {}, report.note),
    el('details', { class: 'run-records' }, el('summary', {}, 'What the run recorded'),
      nodes.length > 0 && el('p', {}, nodes.map(s => s.node).join(' → ')),
      assessment?.summary && el('p', {}, 'The checker said: ', assessment.summary),
      leftUndone && el('p', {}, 'The look back was left undone: ', leftUndone),
      outcome?.tests?.length > 0 && el('details', {}, el('summary', {}, 'Checks reported by the implementer'),
        el('ul', { class: 'plain-list' }, outcome.tests.map(text => el('li', { text })))),
      items, supplements.map(item => fold('Recovered response · outside the original assessment · step ' + item.seq,
        JSON.stringify(item, null, 2))), records, fold('Execution evidence', JSON.stringify({ ...report, answers: undefined, digest }, null, 2))));
}

// Keep selection and open disclosures across repeated trace refreshes.
export async function loadReports(target, job, api, changed = () => {}) {
  const key = JSON.stringify([job.id, job.attempt, job.round, job.status, job.head_sha]);
  if (target.dataset.key === key) return;
  target.dataset.key = key;
  function markShown(digest) {
    if (digest) target.dataset.shown = digest;
    else delete target.dataset.shown;
    changed();
  }
  markShown(null);
  try {
    const { reports } = await api.finalReports(job.id);
    if (target.dataset.key !== key) return;
    target.replaceChildren();
    if (!reports.length) {
      if (!['claimed', 'running', 'held', 'queued'].includes(job.status)) target.append(el('p', { class: 'quiet' }, 'This run left no report. Its transcript has what it said.'));
      return;
    }
    const content = el('div');
    const attempts = new Set(reports.map((r) => r.attempt)).size > 1;
    const select = el('select', { 'aria-label': 'Which round', hidden: reports.length < 2 },
      reports.map((r, i) => el('option', { value: String(i) },
        'Round ' + roundNumber(r.round) + (attempts ? ', attempt ' + r.attempt : '') + ' · ' + (r.task_result || r.outcome))));
    async function show() {
      const index = select.value;
      const row = reports[Number(index)];
      if (target.dataset.key !== key) return;
      if (!row) return;
      markShown(null);
      content.replaceChildren();
      try {
        const data = await api.finalReport(job.id, row.attempt, row.round);
        if (select.value === index && data.digest === row.digest && target.dataset.key === key) {
          const transcripts = (data.report.steps || []).map((step) => {
            const text = el('pre');
            const section = el('details', {}, el('summary', {}, 'Transcript · ' + step.seq + ' · ' + step.node), text);
            section.addEventListener('toggle', async () => {
              if (section.open && !text.textContent) text.textContent = await api.nodeTranscript(job.id, row.attempt,
                row.round, step.seq).catch(() => 'Transcript unavailable.');
            });
            return section;
          });
          content.replaceChildren(reportView(data, transcripts));
          markShown(data.digest);
        }
      } catch {
        if (select.value === index && target.dataset.key === key) content.replaceChildren(el('button', { class: 'button small', on: { click: show } }, 'Retry loading report'));
      }
    }
    select.addEventListener('change', show);
    target.append(select, content);
    await show();
  } catch {
    if (target.dataset.key === key) {
      delete target.dataset.key;
      target.replaceChildren(el('p', {}, 'Run history unavailable.'), el('button', { class: 'button small', on: { click: () => loadReports(target, job, api, changed) } }, 'Try again'));
    }
  }
}

/**
 * What the owner still has to answer about checked work: what stops it, what the run left to them, a finding to
 * accept, and the tasks of landed work that nobody has said are done.
 * @param {object} given
 * @param {(id: string, action: string, body: object) => Promise<object>} given.act
 * @param {() => Promise<void>} given.reload Reads the job again.
 * @param {HTMLElement} given.reports Where the reports are shown: an answer counts only for the one on screen.
 * @param {(ref: string) => object|null} [given.taskNow]
 */
export function obligations(job, packet, { act: send, reload, reports, taskNow = () => null }) {
  const group = el('section', { class: 'run-report' });
  const state = el('p', { role: 'status' });
  const isCurrent = () => Boolean(packet.report_digest && reports.dataset.shown === packet.report_digest);
  let busy = false;
  const act = async (action, body) => {
    // One answer at a time: a second press while the first is out is nothing.
    if (!isCurrent() || busy) return;
    busy = true;
    state.textContent = 'Working…';
    try {
      await send(job.id, action, { packet_digest: packet.packet_digest, ...body });
      state.textContent = '';
      await reload();
    } catch (err) {
      state.textContent = err.plain || err.message || 'The decision changed. Reload this report.';
    } finally {
      busy = false;
    }
  };
  function missingReason(reason) {
    state.textContent = 'Enter a reason or evidence for this decision.';
    reason.focus();
  }
  if (['in_review', 'pr_open'].includes(job.status)) {
    const stops = packet.accept_blockers || [];
    for (const message of stops) group.append(el('p', { class: 'step-warning' }, message));
    const merges = packet.merge_blockers.filter((message) => !stops.includes(message));
    for (const message of merges) group.append(el('p', { class: 'step-warning' }, message, el('span', { class: 'quiet', text: ' This is about merging it.' })));
  }
  if (packet.final) group.append(finalChecks(packet.final));
  // How many, and where they are read. Their words are not for everyone who reads a job.
  if (packet.learned > 0) group.append(el('p', { class: 'learned' }, `This run proposed ${packet.learned} ${packet.learned === 1 ? 'learning' : 'learnings'}. `, el('a', { href: '#learnings', text: 'Read them' })));
  if (packet.parent) group.append(fold('Combined plan assessment', JSON.stringify(packet.parent, null, 2)));
  const open = packet.actions.filter(a => !['resolved', 'superseded'].includes(a.state));
  if (open.length) group.append(el('strong', {}, 'Your part'));
  for (const item of open) {
    const reason = el('input', { placeholder: 'Evidence or reason', 'aria-label': 'Evidence or reason' });
    const buttons = [['acknowledged', 'Acknowledge'], ['resolved', 'Resolve'], ['superseded', 'Supersede']];
    group.append(el('div', {}, actionWords(item), reason, buttons.map(([value, label]) => el('button', {
        on: { click: () => reason.value.trim() ? act('actions', { id: item.id, key: item.key,
          state: value, reason: reason.value.trim() }) : missingReason(reason) } }, label))));
  }
  if (job.status === 'disposition_pending') {
    group.append(el('p', {}, 'Accepting this finding leaves the source task open. Start over to investigate again.'),
      el('button', { on: { click: () => act('disposition', { state: 'accept' }) } }, 'Accept finding'),
      el('button', { on: { click: () => act('disposition', { state: 'keep_open' }) } }, 'Keep open'));
  }
  if (job.status === 'archived') group.append(el('p', {}, 'Finding accepted here. Its task stays open in its source.'));
  const refs = leftOpen({ ...job, packet });
  if (refs.length) {
    const one = refs.length === 1;
    group.append(el('strong', {}, one ? 'Its task is still open' : 'These tasks are still open'),
      el('p', { class: 'quiet', text: `Nobody has said that this work finished ${one ? 'it' : 'them'}. ${one ? 'It' : 'They'} can be started again until then.` }));
    const boxes = refs.map((ref) => el('input', { type: 'checkbox', value: ref, name: 'closure', checked: one }));
    refs.forEach((ref, i) => group.append(el('label', { class: 'step-task' }, boxes[i], ' ', taskNow(ref)?.title || ref)));
    group.append(el('button', { class: 'button small', on: { click: () => {
      const ticked = refs.filter((_, i) => boxes[i].checked);
      if (ticked.length) act('closure_intents', { refs: ticked });
      else state.textContent = 'Tick a task first.';
    } } }, one ? 'It is finished' : 'The ticked ones are finished'));
  }
  group.append(state);
  return group;
}
