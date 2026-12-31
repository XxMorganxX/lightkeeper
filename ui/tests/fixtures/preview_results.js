// The preview's finished results, one job for each state a result can be in (SPEC, Results and delivery). All
// of it is made up.
import crypto from 'node:crypto';

const sha = (seed) => crypto.createHash('sha1').update(seed).digest('hex');
const changed = (path, hunk) => `diff --git a/${path} b/${path}\nindex 1111111..2222222 100644\n--- a/${path}\n+++ b/${path}\n${hunk}`;
const added = (path, lines, mode = '100644') => `diff --git a/${path} b/${path}\nnew file mode ${mode}\nindex 0000000..1111111\n--- /dev/null\n+++ b/${path}\n@@ -0,0 +1,${lines.length} @@\n${lines.map((line) => `+${line}`).join('\n')}\n`;

const CART = changed('src/checkout/page.tsx', [
  '@@ -4,9 +4,12 @@ import { Summary } from \'./summary\';',
  ' ',
  ' export function Checkout({ cart }) {',
  '-  const total = cart.items.reduce((s, i) => s + i.price, 0);',
  '+  if (cart.items.length === 0) return <EmptyCart />;',
  '+  const total = cart.items.reduce((sum, item) => sum + item.price, 0);',
  '   return <Summary first={cart.items[0].name} total={total} />;',
  ' }',
  '+',
  '+const EmptyCart = () => <p>Your cart is empty. <a href="/">Back to the shop</a></p>;',
  ''].join('\n')) + added('src/checkout/page.test.tsx', ["import { render } from '@testing-library/react';", "import { Checkout } from './page';", '', "test('an empty cart shows a way back to the shop', () => {", '  const page = render(<Checkout cart={{ items: [] }} />);', "  expect(page.getByText('Back to the shop')).toBeVisible();", '});']);

const PACKAGE = changed('package.json', '@@ -8,3 +8,4 @@\n   "scripts": {\n     "test": "vitest",\n+    "postinstall": "node scripts/fetch-fonts.js",\n     "build": "vite build"\n');
const FONTS = added('scripts/fetch-fonts.js', ["import fs from 'node:fs';", '', '// Copies the fonts the reports use into public/.', "fs.cpSync('node_modules/@acme/fonts', 'public/fonts', { recursive: true });"], '100755');
const EXPORT = added('src/reports/export.ts', Array.from({ length: 380 }, (_, i) => (i % 9 === 8 ? '' : `  row(${i + 1}, quote(report.lines[${i}]));`)));

const REF = 'task-tracker:ITEM-38';

/**
 * @param {object} given
 * @param {(id: string, fields: object) => object} given.job Makes a job of the preview.
 * @param {number} given.T When the preview started, in seconds.
 * @returns {{jobs, results: Map, packets: Map, reports: Map, events: Array<[string, string, object, number]>}}
 */
export function previewResults({ job, T }) {
  const jobs = [];
  const results = new Map();
  const packets = new Map();
  const reports = new Map();
  const events = [];

  function make(id, fields, { diff, summary, remaining = [], sensitive = [], truncated = false, checked = true, files, ways, packet = {}, base = 'main' }) {
    const head = sha(id);
    const counts = files || diff.split(/^diff --git /m).slice(1).map((part) => ({ path: / b\/(\S+)/.exec(part)[1],
      added: (part.match(/^\+(?!\+\+ )/gm) || []).length, removed: (part.match(/^-(?!-- )/gm) || []).length }));
    const one = job(id, { status: 'in_review', machine: 'buildbox', kind: 'code', branch: `lightkeeper/${id}-1`, head_sha: head, base_sha: sha('main'), delivered_sha: null, how: null, finishes: null, fix_job: null,
      released_at: T - 5000, started_at: T - 4800, updated_at: T - 900, ...(checked ? { graph_version: 2 } : {}),
      prompt: `# ${fields.title}\n\n## Outcome\n${summary.split('\n')[0]}`,
      change: { files: counts.length, added: counts.reduce((sum, file) => sum + file.added, 0), removed: counts.reduce((sum, file) => sum + file.removed, 0), sensitive: sensitive.length, truncated }, ...fields });
    one.can_deliver = one.status === 'in_review' ? (ways || GITHUB).filter((way) => way.ok).map((way) => way.how) : [];
    jobs.push(one);
    results.set(id, { result: { attempt: one.attempt, round: one.round, base_branch: base, base_sha: one.base_sha, head_sha: head, title: one.title, message: `${one.title}\n\nLightkeeper ${id}, attempt ${one.attempt}, round ${one.round}`,
      summary, remaining, files: counts, sensitive_paths: sensitive, diff, diff_truncated: truncated, made_by_job: one.made_by || null, sha256: sha(`result ${id}`).padEnd(64, '0'), stored_at: T - 900 },
    branch: one.branch, current: true, ways: ways || GITHUB, default_how: null });
    if (checked) {
      const digest = sha(`report ${id}`).padEnd(64, '0');
      const refs = one.task_ref ? [one.task_ref] : one.ticket_refs || [];
      packets.set(id, { job_id: id, attempt: one.attempt, round: one.round, head_sha: head, verified_base: one.base_sha, report_digest: digest, action_revision: 0, accept_blockers: [], merge_blockers: [], changed_tasks: {},
        lifted_by_reading: [], eligible_refs_after_merge: refs, packet_digest: sha(`packet ${id}`).padEnd(64, '0'), actions: [], parent: null, summary: summary.split('\n')[0], closure_states: {}, authorized_refs: one.finishes || [], reconcile_refs: [], ...packet });
      reports.set(id, { digest, report: { outcome: 'ready', health: 'finished', capture: 'complete', task_result: 'verified', note: null, attempt: one.attempt, round: one.round, head_sha: head,
        answers: [{ seq: 3, result: summary, structured_output: { summary } }], run: { final_response: summary, self_report: { follow_ups: [], blockers: [] } },
        steps: [
          { seq: 1, node: 'understand', output: { criteria: [{ id: 'A', expected: 'It does what the task asks' }, { id: 'B', expected: 'A test fails without the change' }] } },
          { seq: 3, node: 'implement', output: { summary, remaining_work: remaining, risks: remaining.length ? ['A report of more than a million lines was not tried.'] : [], tests: ['npm test'] } },
          { seq: 4, node: 'verify', output: { summary: 'Both hold.', criteria: [{ id: 'A', result: 'met', evidence: 'I opened the page with an empty cart and saw the way back.' }, { id: 'B', result: 'met', evidence: 'I took the change away and the new test failed.' }] } }] } });
    }
    events.push([id, 'run.ready', { head_sha: head, change: one.change }, 900]);
    return one;
  }

  // Waits to be read, and can go every way.
  make('jb_f1f1f1f1f1f1', { title: 'Handle empty carts gracefully', repo: 'acme/shop', prompt: 'When the cart is empty, the checkout page throws. Show an empty state with a link back to the shop instead, and add a test.' },
    { diff: CART, summary: 'The checkout page shows an empty state when the cart is empty.\n\n- `checkout/page.tsx` returns early, with a link back to the shop\n- One new test covers it', checked: false });
  // One file runs by itself, the diff was cut, and only a branch is possible: the repo is not on GitHub.
  make('jb_f2f2f2f2f2f2', { title: 'Add CSV export to reports', repo: 'local.buildbox/reports', round: 2, feedback: 'Quote fields that contain commas.', released_at: T - 90000, updated_at: T - 400, task_ref: REF },
    { diff: PACKAGE + FONTS + EXPORT, files: [{ path: 'package.json', added: 1, removed: 0 }, { path: 'scripts/fetch-fonts.js', added: 4, removed: 0 }, { path: 'src/reports/export.ts', added: 380, removed: 0 }, { path: 'src/reports/quote.ts', added: 910, removed: 12 }, { path: 'public/logo.png', added: null, removed: null }],
      summary: 'Reports can be saved as CSV. Fields with commas are quoted.', remaining: ['The export has no progress bar for very long reports.'], sensitive: ['package.json'], truncated: true, ways: LOCAL });
  // Newer than the pull request that is already open.
  make('jb_a7a7a7a7a7a1', { title: 'Show when a report was last opened', status: 'in_review', round: 1, pr_url: 'https://github.com/acme/web/pull/412', delivered_sha: sha('older'), how: 'pull_request', updated_at: T - 1300, feedback: 'Use the reader\'s own time zone.' },
    { diff: changed('src/reports/row.tsx', '@@ -3,1 +3,2 @@\n   <td>{report.title}</td>\n+  <td>{ago(report.opened_at)}</td>\n'), summary: 'Each report says when it was last opened, in the reader\'s time zone.', ways: [{ how: 'branch', ok: false, reason: 'It already has a pull request, so accepting it updates that.' }, ...GITHUB.slice(1)] });
  // Accepted; the machine that has it is off.
  make('jb_a7a7a7a7a7a2', { title: 'Speed up the image cache', repo: 'acme/media', status: 'delivering', machine: 'desk', how: 'branch', lease_until: null, updated_at: T - 1500 },
    { diff: changed('cache/images.py', '@@ -10,1 +10,1 @@\n-    return load(path)\n+    return CACHE.get(path) or load(path)\n'), summary: 'Images are read from the cache first.', ways: NOT_WAITING });
  // Accepted, and on its way this moment.
  make('jb_a7a7a7a7a7a3', { title: 'Name the export after the report', status: 'delivering', how: 'pull_request', lease_until: T + 86400, updated_at: T - 8 },
    { diff: changed('src/reports/name.ts', '@@ -1,1 +1,1 @@\n-export const name = "export";\n+export const name = (report) => slug(report.title);\n'), summary: 'The file is named after the report.', ways: NOT_WAITING });
  // An open pull request, ready to merge.
  make('jb_38383838383a', { title: 'Add a delivery cut-off time to checkout', repo: 'acme/admin', status: 'pr_open', how: 'pull_request', pr_url: 'https://github.com/acme/admin/pull/48', delivered_sha: sha('jb_38383838383a'), finishes: [REF], task_ref: REF, source: 'ui-sender',
    created_at: T - 9000, updated_at: T - 700, prompt: 'Add a delivery cut-off time to checkout\n\nOutcome\nOrders placed after the cut-off ship the next day.' },
  { diff: added('admin/cutoff.js', ['export const late = (now, cutoff) => now >= cutoff;']), summary: 'Late orders ship the next day.', ways: NOT_WAITING });
  // An open pull request whose task was rewritten after it was approved.
  make('jb_a7a7a7a7a7a4', { title: 'Sort the admin list by last order', repo: 'acme/admin', status: 'pr_open', how: 'pull_request', pr_url: 'https://github.com/acme/admin/pull/51', task_ref: 'task-tracker:ITEM-55', updated_at: T - 2200 },
    { diff: changed('admin/list.js', '@@ -1,1 +1,1 @@\n-items.sort(byName);\n+items.sort(byLastOrder);\n'), summary: 'The list is sorted by last order.', ways: NOT_WAITING, packet: { merge_blockers: [CHANGED], lifted_by_reading: [CHANGED], changed_tasks: { 'task-tracker:ITEM-55': sha('rev 2').padEnd(64, '0') }, eligible_refs_after_merge: [] } });
  // Taken as a branch, with its task still open.
  make('jb_a7a7a7a7a7a5', { title: 'Write the importer\'s errors to a file', repo: 'acme/cli', status: 'delivered', how: 'branch', delivered_sha: sha('jb_a7a7a7a7a7a5'), finishes: [], task_ref: 'task-tracker:ITEM-75', updated_at: T - 7200 },
    { diff: changed('cli/import.py', '@@ -20,1 +20,2 @@\n     except ValueError as error:\n+        log.write(str(error))\n'), summary: 'Errors go to import.log.', ways: NOT_WAITING });
  events.push(['jb_a7a7a7a7a7a2', 'job.accepted', { head_sha: sha('jb_a7a7a7a7a7a2'), how: 'branch', machine: 'desk', machine_online: false }, 700],
    ['jb_a7a7a7a7a7a5', 'job.accepted', { head_sha: sha('jb_a7a7a7a7a7a5'), how: 'branch', machine: 'buildbox', machine_online: true, refs: [] }, 600],
    ['jb_a7a7a7a7a7a5', 'job.delivered', { head_sha: sha('jb_a7a7a7a7a7a5'), how: 'branch', where: '/home/you/code/cli', branch: 'lightkeeper/jb_a7a7a7a7a7a5-1', refs: [] }, 590]);
  // Its merge was refused, and a session is on it.
  make('jb_f1f1f1f1f1f5', { title: 'Keep the cart between visits', repo: 'acme/shop', status: 'pr_open', how: 'pull_request', pr_url: 'https://github.com/acme/shop/pull/12', delivered_sha: sha('jb_f1f1f1f1f1f5'), fix_job: 'jb_abababababab', updated_at: T - 1480 },
    { diff: changed('src/cart/store.ts', '@@ -1,1 +1,1 @@\n-let cart = [];\n+let cart = JSON.parse(localStorage.cart || "[]");\n'), summary: 'The cart is there again on the next visit.', ways: NOT_WAITING });
  // Accepted, and the machine could not get it out.
  make('jb_a7a7a7a7a7a6', { title: 'Keep the sidebar open between visits', updated_at: T - 300, note: 'gh: not signed in' },
    { diff: changed('src/sidebar.ts', '@@ -1,1 +1,1 @@\n-let open = true;\n+let open = localStorage.sidebar !== "closed";\n'), summary: 'The sidebar remembers whether it was open.', ways: [GITHUB[0], ...['pull_request', 'merge'].map((how) => ({ how, ok: false, reason: 'buildbox cannot open pull requests in acme/web: it has no gh that is signed in.' }))] });
  events.push(['jb_a7a7a7a7a7a6', 'job.delivery_failed', { head_sha: sha('jb_a7a7a7a7a7a6'), how: 'pull_request', problem: 'no_gh', reason: 'gh: not signed in' }, 300]);
  return { jobs, results, packets, reports, events };
}

const way = (how, reason = null) => ({ how, ok: !reason, reason });
const GITHUB = [way('branch'), way('pull_request'), way('merge')];
const LOCAL = [way('branch'), way('pull_request', 'This repo is not on GitHub.'), way('merge', 'This repo is not on GitHub.')];
const NOT_WAITING = ['branch', 'pull_request', 'merge'].map((how) => way(how, 'This work is not waiting to be accepted.'));
const CHANGED = 'The task changed, or was taken back, since this work was approved.';

/**
 * What the presses on a result do in the preview. Null when `action` is none of them.
 * @param {(status: string, kind: string, summary: string, extra?: object, detail?: object) => void} transition
 */
export function pressOnResult(job, action, body, { transition, fail, after }) {
  const wrong = (states) => !states.includes(job.status) && fail(409, 'wrong_state', `The job is ${job.status}.`);
  const stale = () => body.head_sha !== job.head_sha && fail(409, 'stale_head_sha', 'The result has a newer commit than the one you read. Read it again, then decide.');
  const now = Math.floor(Date.now() / 1000);
  switch (action) {
    case 'accept': {
      if (wrong(['in_review']) || stale()) return true;
      const online = job.machine !== 'desk';
      transition('delivering', 'job.accepted', 'Accepted', { how: body.how, lease_until: null, finishes: body.refs || null, note: null, can_deliver: [] }, { how: body.how, head_sha: job.head_sha, machine: job.machine, machine_online: online });
      if (!online) return true;
      after(1500, () => job.status === 'delivering' && transition('delivering', 'job.delivery_started', 'Going out', { lease_until: now + 60 }));
      after(4000, () => {
        if (job.status !== 'delivering') return;
        const pull = body.how === 'branch' ? null : job.pr_url || `https://github.com/${job.repo}/pull/99`;
        transition(body.how === 'branch' ? 'delivered' : body.how === 'merge' ? 'merged' : 'pr_open', 'job.delivered', 'Delivered', { lease_until: null, pr_url: pull, delivered_sha: job.head_sha },
          { how: body.how, where: `/home/you/code/${job.repo.split('/')[1]}`, branch: job.branch, pr_url: pull, head_sha: job.head_sha, refs: [] });
      });
      return true;
    }
    case 'withdraw':
      if (job.merges_when_green) transition('pr_open', 'job.merge_called_off', 'Called off the merge', { merges_when_green: null });
      else if (!wrong(['delivering'])) transition(job.pr_url && job.delivered_sha === job.head_sha ? 'pr_open' : 'in_review', 'job.delivery_withdrawn', 'Taken back', { can_deliver: ['branch', 'pull_request', 'merge'] });
      return true;
    case 'merge':
      if (wrong(['pr_open']) || stale()) return true;
      transition('merged', 'job.merged', 'Merged', { finishes: body.refs || job.finishes }, { head_sha: job.head_sha });
      return true;
    default:
      return false;
  }
}
