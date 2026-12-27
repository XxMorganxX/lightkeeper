// Tasks as `GET /v1/sources/tasks` answers them (SPEC, Sources and connectors), from the few fields a test cares about.
import { taskRevision } from '../../lightkeeper/common/task_digest.js';
import { byFullRef } from '../web/lib/task_links.js';

const NOW = 1_800_000_000;

/** A task that can be started, unless `why_not` says otherwise. `ref` is the source's own. */
export function serviceTask(fields, source = 'task-tracker', sourceName = 'Task Tracker') {
  const task = {
    title: `Task ${fields.ref}`, repo: 'acme/admin', base_branch: null, outcome: '', why: '', done_when: [], evidence: [], premise: null,
    actor: 'agent', work: 'code', blocked: null, closed: false, purpose: null, approved_there: null, stage: null, kind: null,
    work_category: null, project: null, idea: null, priority: null, links: [], blocked_by: [], note_ids: [], reading: [], url: null, updated_at: NOW,
    source, source_name: sourceName, task_ref: `${source}:${fields.ref}`, state: 'open', job: null, last_job: null, working: false,
    why_not: null, lapsed: false, changed_after_approval: false, approved_by: null, approved_at: null, approved_revision: null,
    declined_at: null, reason: null, finished_at: null, problem: null, still_listed: true, first_seen_at: NOW - 100, changed_at: NOW - 100, ...fields,
  };
  return { revision: taskRevision(task), can_start: task.state === 'open' && task.why_not === null, ...task };
}

/** The same as the page, triage and research hold it: under its full ref. */
export const pageTask = (...given) => byFullRef(serviceTask(...given));

const BLOCKED = 'It is not coding work, and Lightkeeper only runs coding work.';

/** One source's open tasks: some that can start, and one for each usual reason why not. */
export function trackerTasks() {
  return [
    { ref: 'ITEM-58', title: 'Cache the price list behind the product page', kind: 'fix', repo: 'acme/api', outcome: 'The shop answers a repeat price request from a short cache.', why: 'Every page view fetches the whole price list twice.', done_when: ['A second call within ten seconds does not reach the server'], project: 'api' },
    { ref: 'ITEM-62', title: 'Rename the admin module', base_branch: 'main', blocked: 'Someone works on it there.', why_not: 'Someone works on it there.' },
    { ref: 'ITEM-55', title: 'Show the payment provider light on the admin page', base_branch: 'main', outcome: 'The admin page shows whether the payment provider is reachable, as the checkout page already does.', why: 'A failed payment provider went unnoticed because the page said nothing.',
      done_when: ['The page shows reachable, unreachable or checking', 'Clicking it checks again'],
      evidence: [{ text: 'next step: show the provider state on the page', trust: 'observed' }, { text: 'The page should show when the provider is down', trust: 'owner' }, { text: 'Someone asked whether the light could be bigger', trust: 'derived' }],
      reading: [{ title: 'Admin page spec', kind: 'spec', when: NOW - 777600, path: 'Projects/admin/docs/spec.md', why: 'Where the provider light is specified.' },
        { title: 'Payment outage: what went unseen', kind: 'task-log', when: NOW - 1382400, path: 'Projects/admin/tasks/payment-outage.md', why: 'What the outage looked like from the admin page.' }],
      project: 'admin', links: ['ACME-12'], note_ids: ['note-1', 'note-2'] },
    { ref: 'ITEM-71', title: 'Move the release notes into the client repo', repo: 'client/portal', base_branch: 'main', why_not: 'No machine of yours has client/portal yet.' },
    { ref: 'ITEM-72', title: 'Renew the domain name', repo: null, actor: 'owner', why_not: 'Task Tracker says this one is for you, not for an agent.' },
    { ref: 'ITEM-73', title: 'Change the DNS record for the help page', base_branch: 'main', work: 'other', why_not: BLOCKED },
    { ref: 'ITEM-38', title: 'Add a delivery cut-off time to checkout', base_branch: 'main', outcome: 'Orders placed after the cut-off ship the next day.', why: 'Late orders miss the courier.', done_when: ['A late order shows the next day', 'Checkout still works'],
      reading: [{ title: 'Admin page spec', kind: 'spec', when: NOW - 777600, path: 'Projects/admin/docs/spec.md', why: 'The order list this has to mark.' }], project: 'admin', note_ids: ['note-1'] },
    { ref: 'ITEM-60', title: 'Decide which courier to offer first', base_branch: 'main', kind: 'decide', actor: 'owner_decides', why_not: 'Task Tracker says you have to decide something first.' },
    { ref: 'ITEM-64', title: 'Offer the chosen courier at checkout', base_branch: 'main', blocked_by: ['ITEM-60'], blocked: 'It is blocked by ITEM-60.', why_not: 'It is blocked by ITEM-60.' },
    { ref: 'ITEM-63', title: 'Tidy the popup stylesheet', base_branch: 'main', outcome: 'One stylesheet for the popups.', why: 'Three files drift apart.', done_when: ['One file remains'] },
    { ref: 'ITEM-57', title: 'Add a JSON output flag to orders list', repo: 'acme/cli', base_branch: 'main', outcome: 'orders list --json prints one JSON object per order.', done_when: ['orders list --json prints valid JSON lines'] },
    { ref: 'ITEM-70', title: 'Show the last stock count in the admin footer', base_branch: 'main', outcome: 'The footer says when the stock was last counted.', why: 'A stale count looks the same as a fresh one.', done_when: ['The footer shows the time of the last count'] },
  ].map((task) => serviceTask(task));
}
