// What a run is given of a task, and the digest of exactly that: its `revision` (SPEC, Sources and connectors). The
// service works it out for every task and is the one that decides by it. This is the same rule for a program
// in JavaScript that wants to know, before it sends a task, whether the text differs from what it sent last.
// queue_service/task_sources/order.py has it in Python, and task_digest_cases.json holds both to one answer.
import { createHash } from 'node:crypto';

// Evidence of any other trust is shown on the page and never given to a run.
const GIVEN = new Set(['owner', 'observed']);

const oneLine = (text) => String(text).replace(/\s+/g, ' ').trim();

export const givenEvidence = (task) => task.evidence.filter((line) => GIVEN.has(line.trust));

/** @param {object} task A task as a source sends it, `ref` being the source's own. */
export function taskRevision(task) {
  const said = [task.repo, task.base_branch, {
    ref: task.ref,
    title: oneLine(task.title),
    outcome: task.outcome.trim(),
    why: task.why.trim(),
    done_when: task.done_when.map(oneLine),
    evidence: givenEvidence(task).map((line) => [line.trust, oneLine(line.text)]),
  }];
  if (task.premise) said.push([task.premise.checked_sha, task.premise.seen.map(({ path, line, quote, shows }) => [path, line, quote, shows])]);
  return createHash('sha256').update(JSON.stringify(said)).digest('hex');
}
