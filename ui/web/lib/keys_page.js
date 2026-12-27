// The API keys page (SPEC, API keys): every key, what it may do, its limits and when it was last used; making one,
// replacing one, taking one away. Names and notes were typed by a person or a program, so all of it goes
// through el() as text. No key is ever here, only the path of the file that holds one.
import { whyNotRead } from './api.js';
import { copyable } from './copyable.js';
import { byId, el } from './dom.js';
import { doesWords, keyFacts, keyGroups } from './key_words.js';
import { nowSeconds } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';
import { closedNote } from './setup_words.js';
import { liveSources } from './source_words.js';

const STATE_TAGS = { expiring: { text: 'Ends soon', kind: 'held' }, expired: 'Ended', revoked: 'Taken away' };

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {object} options.dialog From key_dialog.js.
 * @param {(name: string, values?: object) => string} options.command
 * @param {{machine: string|null, joined: string|null, port: number|null}} options.here Which machine this page is on.
 * @param {string} options.address Where a program finds the service.
 * @param {boolean} options.closed No port is open for programs, by the settings.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 */
export function createKeysPage({ api, dialog, command, here, address, closed, toast, onError }) {
  const held = { keys: null, roles: [], sources: [], error: null };
  const busy = new Set();

  async function load() {
    try {
      const [listed, sources] = await Promise.all([api.keys(), api.sources()]);
      Object.assign(held, listed, { sources: liveSources(sources).map((one) => one.id), error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  const openNew = (given) => dialog.openNew({ roles: held.roles, sources: held.sources }, given, { onMade: load });

  /** One press and one question: it only takes access away. */
  function confirmTakeAway(name) {
    const question = el('dialog', { class: 'add-job', 'aria-labelledby': 'key-away-title' },
      el('form', { method: 'dialog' },
        el('header', {}, el('h2', { id: 'key-away-title', text: `Take away ${name}?` })),
        el('p', { text: 'Whatever uses this key is refused from now on. What it did stays in the record, and the name is never used again.' }),
        el('footer', {},
          el('button', { type: 'button', class: 'button', autofocus: true, text: 'Cancel', on: { click: () => question.close() } }),
          el('button', { type: 'button', class: 'button danger solid', text: 'Take it away', on: { click: () => { question.close(); void takeAway(name); } } }))));
    question.addEventListener('close', () => question.remove(), { once: true });
    document.body.append(question);
    question.showModal();
  }

  async function takeAway(name) {
    if (busy.has(name)) return;
    busy.add(name);
    draw();
    try {
      await api.takeKeyAway(name);
      toast(`${name} no longer works.`);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    busy.delete(name);
    await load();
  }

  // A redraw keeps a button's first listener (lib/reconcile.js), so each is keyed by what it does to which key.
  function row(key, { buttons = false, onHost = false } = {}) {
    const { name } = key;
    const press = (text, act, danger) => el('button', { type: 'button', class: danger ? 'button small danger' : 'button small', text,
      'aria-label': `${text}: ${name}`, dataset: { key: `${text}:${name}` }, disabled: busy.has(name), on: { click: act } });
    return el('li', { class: 'setup-row', dataset: { key: `key:${name}` } },
      el('div', { class: 'setup-words' },
        el('p', { class: 'setup-name' }, el('strong', { text: name }),
          tags([STATE_TAGS[key.state], key.machine ? `On ${key.machine}` : null, (held.used_here || []).includes(name) ? 'This page' : null])),
        el('p', { text: doesWords(key, held.roles) }),
        el('p', { class: 'label', text: keyFacts(key, nowSeconds()).join(' · ') }),
        key.note ? el('p', { class: 'label', text: key.note }) : null,
        onHost ? el('details', { class: 'fold', dataset: { key: `end:${name}` } }, el('summary', { class: 'label', text: 'Take it away' }),
          el('p', { class: 'label', text: key.role === 'worker' ? 'On the host. That machine is then given no work.' : 'On the host. That part then stops. To give it a new key, delete the file of this one in the keys folder of Lightkeeper\'s state, and run lightkeeper restart.' }),
          copyable(command('revoke_key', { name }))) : null),
      buttons ? el('div', { class: 'setup-buttons' }, press('Replace', () => dialog.openReplace(name, { onMade: load })), press('Take away', () => confirmTakeAway(name), true)) : null);
  }

  const rows = (keys, options) => el('ul', { class: 'setup-list' }, keys.map((key) => row(key, options)));
  const fold = (title, keys, words, options) => (keys.length ? el('details', { class: 'fold setup-fold', dataset: { key: title } },
    el('summary', {}, el('h2', {}, title, ' ', el('span', { class: 'num', text: String(keys.length) }))), words ? el('p', { class: 'label', text: words }) : null, rows(keys, options)) : null);

  function howTo() {
    const file = `${here.keys_folder}/home-tasks.env`;
    const host = here.joined || here.machine || 'buildbox';
    return el('section', { class: 'setup-section', dataset: { key: 'how' } }, el('h2', { text: 'How a program uses its key' }),
      el('p', {}, 'It reads the key from the file and calls ', el('code', { text: address }), here.joined ? ` on ${here.joined}, the host.` : ' on this machine.', ' To try one:'),
      copyable(command('try_key', { file, address })),
      closed ? closedNote() : null,
      el('p', { text: 'Lightkeeper answers nothing on a network. A program on another computer goes through ssh, and then uses the same address there:' }),
      copyable(command('forward_port', { port: here.port ?? 8747, host })),
      el('p', { class: 'label', text: 'Every call, and a connector to copy: docs/connections.md and examples/, in the folder you cloned.' }));
  }

  function draw() {
    if (byId('keys').hidden) return;
    const loading = held.keys === null;
    const { yours, own, over } = keyGroups(held.keys || [], held.roles);
    byId('new-key').disabled = loading;
    byId('keys-error').textContent = held.error || '';
    morphChildren(byId('keys-body'), [
      el('p', { class: 'prose', text: 'A key lets one program of yours talk to Lightkeeper. No key you can make here approves, starts or accepts anything: that stays with you, on this page.' }),
      loading ? (held.error ? null : el('p', { class: 'empty', text: 'Loading' })) : el('section', { class: 'setup-section', dataset: { key: 'yours' } }, el('h2', { text: 'Your programs' }),
        yours.length ? rows(yours, { buttons: true }) : el('p', { class: 'empty', dataset: { key: 'none' }, text: 'None yet. You need a key only to connect other software: a task list, a dashboard, a script of your own.' })),
      loading ? null : howTo(),
      fold("Lightkeeper's own keys", own, 'Its own parts use these: the page, each machine, the command line. Setup made them.', { onHost: true }),
      fold('No longer in use', over, null),
    ].filter(Boolean));
  }

  byId('new-key').addEventListener('click', () => openNew());
  return { load, draw };
}
