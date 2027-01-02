// Needs attention (SPEC, When something fails): what failed and waits on the owner, each with what happened, why, and the
// one press that deals with it. The service makes the list and its words; `why` can quote an agent, so all of
// it goes through el() as text.
import { mergeSaid } from './merge_stops.js';
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { concernList, mayMerge, mergeAnyway, needsReason, REASON_MAX } from './merge_concerns.js';
import { createLowTide } from './low_tide.js';
import { sceneryOn } from './picture.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';

const ARMED_MS = 8000;
const MERGE_ITEMS = new Set(['merge_failed', 'merge_stopped']);
// A task that is done here and still listed there, and what a source says is wrong, are read on the source's page.
const OF_A_SOURCE = new Set(['task_open', 'task_trouble', 'source_trouble']);
const OPEN = { idea_failed: '#lake', dump_failed: '#lake', scout_failed: '#scouts', key_ending: '#keys', key_ended: '#keys' };

/** Where an item is looked at in full. */
export function placeOf(item) {
  if (item.job) return `#job=${item.job}`;
  // A task's full ref starts with its source, and trouble with a source is about that id alone.
  const source = OF_A_SOURCE.has(item.kind) && /^[a-z0-9][a-z0-9_-]*/.exec(item.ref || '');
  if (source) return `#source=${source[0]}`;
  if (item.kind === 'machine' && /^[a-z0-9-]+$/i.test(item.machine || '')) return `#machine=${item.machine}`;
  return OPEN[item.kind] || '#attention';
}

/** Each action's button, what it calls and what it says once done. `twice` asks for a second press. */
function actionFor(name, item, { api }) {
  const act = (action, done, body) => ({ run: async () => { await api.act(item.job, action, body); return done; } });
  switch (name) {
    case 'requeue': return { label: 'Run again', ...act('requeue', 'Queued again.'),
      // What was accepted is only on its machine, and a new run gives it up.
      ...(/^delivery_/.test(item.kind) ? { quiet: true, twice: 'Press again to give up the result you accepted and start over.' } : {}),
      // Of an open pull request it closes that and starts over.
      ...(item.kind === 'merge_stopped' ? { twice: 'Press again to close this pull request and start the job over. Commits the job did not make stay on its branch.' } : {}) };
    case 'withdraw': return { label: 'Take it back', quiet: true, ...act('withdraw', 'Taken back. Nothing had left the machine.') };
    case 'recheck': return { label: 'Check again', ...act('release', 'It is checked again before it runs.', { preflight_digest: item.digest }) };
    case 'dismiss': return { label: 'Dismiss', quiet: true, ...act('cancel', 'Dismissed.') };
    case 'cancel': return { label: 'Cancel job', quiet: true, twice: 'Press again to cancel it.', ...act('cancel', 'Cancelled.') };
    case 'reject': return { label: 'Reject', quiet: true, twice: 'Press again to reject it.', ...act('reject', 'Rejected.') };
    case 'fix': return { label: 'Fix with a session', run: async () => {
      const answer = await api.startFix([item.job]);
      const [session] = answer.jobs;
      if (!session) throw new Error(answer.left_out[0]?.reason || 'It could not be handed to a session.');
      return session.status === 'held' ? 'Handed to a session, which waits for your release.' : 'A session is on it. What it makes comes back to you to read.';
    } };
    case 'accept_base': return { label: `Accept ${item.base}`, twice: `Press again to settle ${String(item.head_sha).slice(0, 7)} into ${item.base}. This cannot be undone.`,
      run: async (anyway = {}) => mergeSaid(await api.act(item.job, 'merge', { head_sha: item.head_sha, base_branch: item.base, ...anyway })) };
    default: return null;
  }
}

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 * @param {() => void} options.onChanged Something was done about a job.
 * @param {() => void} [options.onDraw] The list, or a button in it, may look different now.
 */
export function createAttention({ api, toast, onError, onChanged, onDraw = () => {} }) {
  const held = { items: [], count: 0, error: null, loaded: false };
  const busy = new Set();
  const refused = new Map(); // item key: why the last press did not work, kept until the next one
  const asked = new Map(); // item key: a merge that wants a reason, `{name, concerns, reason}`
  let armed = null;
  let lifting = false; // The last item has just gone.
  const lowTide = createLowTide(() => { lifting = false; draw(); });

  async function load() {
    const had = held.items.length > 0;
    try {
      Object.assign(held, await api.attention(), { error: null, loaded: true });
      for (const key of refused.keys()) if (!held.items.some((item) => item.key === key)) refused.delete(key);
      for (const key of asked.keys()) if (!held.items.some((item) => item.key === key)) asked.delete(key);
      lifting = !held.items.length && (had || lifting);
    } catch (err) {
      // An old list is not shown as if it were the present one.
      held.error = whyNotRead(err, (plain) => `This list could not be refreshed. ${plain}`);
      if (err.status !== 404) onError(err);
    }
    draw();
    return held.items;
  }

  async function press(item, name, action, anyway) {
    if (busy.has(item.key)) return;
    const key = `${name}:${item.key}`;
    if (action.twice && armed !== key && !anyway) {
      armed = key;
      setTimeout(() => { if (armed === key) { armed = null; draw(); } }, ARMED_MS);
      draw();
      return;
    }
    armed = null;
    busy.add(item.key);
    refused.delete(item.key);
    draw();
    try {
      toast(await action.run(anyway));
      asked.delete(item.key);
    } catch (err) {
      refused.set(item.key, err.plain || err.message || String(err));
      // Nothing failed: the merge wants a reason, which is asked for here.
      if (needsReason(err)) {
        const { concerns } = await api.mergeConcerns(item.job).catch(() => ({ concerns: [] }));
        if (concerns.length) asked.set(item.key, { name, concerns, reason: asked.get(item.key)?.reason || '' });
      } else onError(err);
    }
    onChanged();
    await load();
    busy.delete(item.key);
    draw();
  }

  // A redraw keeps a button's first listener (lib/reconcile.js), so each is keyed by what it does to what.
  function button(item, name, first) {
    if (name === 'open') return el('a', { class: 'button small', href: placeOf(item), dataset: { key: `open:${item.key}` }, text: 'Open' });
    const action = actionFor(name, item, { api });
    if (!action) return null; // a newer service may name one this page does not have
    const key = `${name}:${item.key}`;
    return el('button', { type: 'button', class: first && !action.quiet ? 'button small primary' : 'button small', dataset: { key, armed: armed === key || undefined },
      'aria-label': `${action.label}: ${item.title}`, disabled: busy.has(item.key), text: action.label, on: { click: () => void press(item, name, action) } });
  }

  /** What is not right about a merge, and a box for why it should go ahead. */
  function reasonStep(item) {
    const waiting = asked.get(item.key);
    if (!waiting) return null;
    const action = actionFor(waiting.name, item, { api });
    // Read again at the press: a redraw keeps the first listeners.
    const send = () => { const now = asked.get(item.key); if (now && mayMerge(now.concerns, now.reason)) void press(item, now.name, action, mergeAnyway(now.concerns, now.reason)); };
    return el('div', { class: 'merge-reason', dataset: { key: `reason:${item.key}` } }, concernList(waiting.concerns),
      el('label', { class: 'field' }, el('span', { text: 'Why merge it anyway? This is recorded.' }),
        el('input', { type: 'text', maxlength: REASON_MAX, on: { input: (event) => { const now = asked.get(item.key); if (now) now.reason = event.target.value; draw(); } } })),
      el('button', { type: 'button', class: 'button small primary', dataset: { key: `anyway:${item.key}` }, disabled: busy.has(item.key) || !mayMerge(waiting.concerns, waiting.reason), text: 'Merge anyway', on: { click: send } }));
  }

  function row(item) {
    const actions = item.actions.filter((name) => name !== 'open').concat('open');
    const waiting = actions.map((name) => armed === `${name}:${item.key}` && actionFor(name, item, { api }).twice).find(Boolean);
    return el('li', { class: 'attention-row', dataset: { key: item.key, kind: item.kind } },
      el('div', { class: 'attention-words' },
        el('div', { class: 'attention-head' }, item.title !== item.what ? el('b', { text: item.title }) : null,
          tags([item.repo && repoName(item.repo), item.machine]), el('span', { class: 'quiet', text: ago(item.at, nowSeconds()) })),
        el('p', { class: 'attention-what', text: item.what }),
        item.why ? el('p', { class: 'attention-why', text: item.why }) : null,
        el('p', { class: 'quiet', text: item.next }),
        waiting ? el('p', { class: 'armed-note', role: 'status', text: waiting }) : null,
        refused.has(item.key) ? el('p', { class: 'form-error', role: 'alert', text: asked.has(item.key) ? refused.get(item.key) : `That did not work. ${refused.get(item.key)}` }) : null,
        reasonStep(item)),
      el('div', { class: 'attention-buttons' }, actions.map((name, index) => button(item, name, index === 0))));
  }

  function draw() {
    const { items, count, error, loaded } = held;
    byId('nav-attention-count').textContent = count ? String(count) : error ? '!' : '';
    byId('nav-attention').dataset.waiting = String(count > 0 || Boolean(error));
    byId('attention-error').textContent = error || '';
    morphChildren(byId('attention-body'), items.length
      ? [el('ul', { class: 'attention-list', dataset: { key: 'attention-list' } }, items.map(row)),
        count > items.length ? el('p', { class: 'quiet', dataset: { key: 'attention-more' }, text: `${count - items.length} more are not shown.` }) : null].filter(Boolean)
      : [error || !loaded ? null : none()].filter(Boolean));
    onDraw();
  }

  function none() {
    if (!sceneryOn()) return el('p', { class: 'quiet', dataset: { key: 'attention-none' }, text: 'Nothing needs you. Runs that fail for a passing reason are tried again by themselves.' });
    // The count and its words are the sidebar's, beside Today.
    const today = byId('nav-today-count');
    return lowTide({ lifting, waiting: today.textContent ? today.title : '' });
  }

  /** A job's item as the pane of Review & merge shows it: the same presses, in the same state. */
  function forJob(jobId) {
    const item = held.items.find((one) => one.job === jobId && MERGE_ITEMS.has(one.kind));
    if (!item) return null;
    const names = item.actions.filter((name) => name !== 'open');
    const waiting = names.map((name) => armed === `${name}:${item.key}` && actionFor(name, item, { api }).twice).find(Boolean);
    return { next: item.next, waiting: waiting || '', refused: refused.get(item.key) || '', reason: reasonStep(item),
      buttons: names.map((name, index) => button(item, name, index === 0)).filter(Boolean),
      drawn: JSON.stringify([item.key, names, armed, busy.has(item.key), refused.get(item.key), asked.get(item.key)]) };
  }

  /** An item's first press, for the bell. One that asks for a second press is left to the page, which says why. */
  function quick(item) {
    const [name] = item.actions;
    if (!name || name === 'open' || actionFor(name, item, { api })?.twice) return null;
    return button(item, name, false);
  }

  /**
   * After a merge was refused: where to look when something is left for the owner. What a session can put right
   * the service hands over itself, and then nothing is on the list. Never throws.
   */
  async function afterRefusedMerge(jobId) {
    const listed = (await load()).some((one) => one.job === jobId && MERGE_ITEMS.has(one.kind));
    onChanged();
    return listed ? 'See Needs attention for what you can do.' : '';
  }

  return { load, draw, afterRefusedMerge, quick, forJob, items: () => held.items, wasRead: () => held.loaded && !held.error };
}
