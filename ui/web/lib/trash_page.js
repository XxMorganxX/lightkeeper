// The Trash page (SPEC, Trash, bell and what needs you): what the owner said no to, to restore or to empty.
// Titles and texts were
// written by a model or by a source, so they go through el() as text. The page holds its own data.
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';

export const KIND_WORDS = { task: 'Task', proposal: 'Proposal', idea: 'Idea', plan: 'Plan', job: 'Job' };
const BACK_TO = { task: 'It waits for your decision.', proposal: 'It waits on Scouts.', idea: 'It waits in Task Lake.',
  plan: 'It waits for your approval.', job: 'It is held. Release it from Today.' };

export const quantity = (count) => `${count} item${count === 1 ? '' : 's'}`;

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 * @param {() => void} options.onRestored Something is back on another page.
 */
export function createTrash({ api, toast, onError, onRestored }) {
  const held = { items: [], count: 0, error: null };
  const busy = new Set();

  async function load() {
    try {
      Object.assign(held, await api.trash(), { error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  async function press(keys, call) {
    if (keys.some((key) => busy.has(key))) return;
    keys.forEach((key) => busy.add(key));
    draw();
    try {
      toast(await call());
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    await load();
    keys.forEach((key) => busy.delete(key));
    draw();
  }

  const restore = (n) => press([n], async () => {
    const { restored } = await api.restoreFromTrash(n);
    onRestored();
    return `Restored ${restored.title || restored.ref}. ${BACK_TO[restored.kind] || ''}`.trim();
  });

  /** Asks first, then empties exactly the items that were on the page when it asked. */
  function confirmEmpty(items) {
    if (!items.length) return;
    const one = items.length === 1 ? items[0] : null;
    const dialog = el('dialog', { class: 'add-job', id: 'trash-dialog', 'aria-labelledby': 'trash-dialog-title' },
      el('form', { method: 'dialog' },
        el('header', {}, el('h2', { id: 'trash-dialog-title', text: one ? 'Delete this for good?' : `Empty ${quantity(items.length)} from the Trash?` }),
          one ? el('p', { text: one.title || one.ref }) : null),
        el('p', { text: `You can't restore ${one ? 'it' : 'them'} after this. The record of your decision${one ? '' : 's'} stays.` }),
        el('footer', {},
          el('button', { type: 'button', class: 'button', autofocus: true, text: 'Cancel', on: { click: () => dialog.close() } }),
          el('button', { type: 'button', class: 'button danger solid', text: one ? 'Delete for good' : 'Empty Trash', on: { click: () => {
            dialog.close();
            const numbers = items.map((item) => item.n);
            void press(numbers, async () => `Emptied ${quantity((await api.emptyTrash(numbers)).emptied.length)}.`);
          } } }))));
    dialog.addEventListener('close', () => dialog.remove(), { once: true });
    document.body.append(dialog);
    dialog.showModal();
  }

  // A redraw keeps a button's first listener (lib/reconcile.js), so each is keyed by what it does to what.
  function row(item) {
    const name = item.title || item.ref;
    const button = (text, act, danger) => el('button', { type: 'button', class: danger ? 'button small danger' : 'button small', text,
      'aria-label': `${text}: ${name}`, dataset: { key: `${text}:${item.n}` }, disabled: busy.has(item.n), on: { click: act } });
    return el('li', { class: 'trash-row', dataset: { key: `trash:${item.n}` } },
      el('details', { dataset: { key: `trash-body:${item.n}` } },
        el('summary', {}, el('span', { class: 'trash-title', text: name }), tags([KIND_WORDS[item.kind], item.repo && repoName(item.repo)]),
          el('span', { class: 'quiet', text: ago(item.put_at, nowSeconds()) })),
        el('div', { class: 'trash-text' },
          item.note ? el('p', {}, el('b', { text: 'You said: ' }), item.note) : null,
          el('p', { text: item.text || 'Nothing more was kept about this one.' }),
          item.title && item.kind === 'task' ? el('p', { class: 'quiet', text: item.ref }) : null)),
      el('div', { class: 'trash-buttons' }, button('Restore', () => void restore(item.n)), button('Delete for good', () => confirmEmpty([item]), true)));
  }

  function draw() {
    const { items, count, error } = held;
    byId('nav-trash-count').textContent = count ? String(count) : '';
    byId('trash-error').textContent = error || '';
    byId('trash-empty').hidden = !items.length;
    byId('trash-empty').disabled = busy.size > 0;
    morphChildren(byId('trash-body'), items.length
      ? [el('ul', { class: 'trash-list', dataset: { key: 'trash-list' } }, items.map(row))]
      : [error ? null : el('p', { class: 'quiet', dataset: { key: 'trash-none' }, text: 'The Trash is empty. What you decline, dismiss or reject comes here.' })].filter(Boolean));
  }

  byId('trash-empty').addEventListener('click', () => confirmEmpty(held.items));
  return { load, draw };
}
