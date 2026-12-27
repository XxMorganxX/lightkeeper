// The Sources page: the software that sends tasks here, what you let each do, triage, and how to connect one
// from nothing. A source names itself and its trouble, so all of it goes through el() as text. The page of one
// source, with its tasks, is another.
import { whyNotRead } from './api.js';
import { copyable } from './copyable.js';
import { byId, el } from './dom.js';
import { nowSeconds } from './format.js';
import { freeName, isLive } from './key_words.js';
import { morphChildren } from './reconcile.js';
import { closedNote, steps } from './setup_words.js';
import { WAYS, sourceFacts } from './connect_words.js';
import { TRIAGE_CHOICES, liveSources, sourceState } from './source_words.js';

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {object} options.dialog From key_dialog.js.
 * @param {(name: string, values?: object) => string} options.command
 * @param {{machine: string|null, joined: string|null}} options.here
 * @param {string} options.address Where a program finds the service.
 * @param {boolean} options.closed No port is open for programs, by the settings.
 * @param {() => {list: object[], loaded: boolean}} options.sources Every source, as the page last read them, and whether it has.
 * @param {() => Promise} options.reload Reads them again.
 * @param {() => string[]} options.repos The repositories the machines hold.
 * @param {{mode: () => string|null, nodes: () => Node[]}} options.triage Its mode now, and its setting as it is drawn.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 */
export function createSourcesPage({ api, dialog, command, here, address, closed, sources: all, reload, repos, triage, toast, onError }) {
  const held = { keys: null, error: null };
  const busy = new Set();
  const refused = new Map();

  async function load() {
    try {
      Object.assign(held, { keys: await api.keys(), error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  const sources = () => liveSources(all().list);
  const source = (id) => sources().find((one) => one.id === id);

  async function press(id, call, done) {
    if (busy.has(id)) return;
    busy.add(id);
    draw();
    try {
      await call();
      toast(done);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
      refused.set(id, (refused.get(id) || 0) + 1); // its menu is made again, with what is true and not what was picked
    }
    await reload();
    busy.delete(id);
    draw();
  }
  const set = (id, changes, done) => press(id, () => api.changeSource(id, changes), done);

  /** What is changed seldom: its name, the repositories work may be done in for it, and its end. */
  function edit(id) {
    const { name, settings } = source(id);
    const any = settings.repos.includes('*');
    const nameBox = el('input', { maxlength: '60', autocomplete: 'off', value: name });
    const reposBox = el('input', { autocomplete: 'off', spellcheck: 'false', placeholder: 'any repository', value: any ? null : settings.repos.join(', ') });
    const button = (text, act, kind = '') => el('button', { type: 'button', class: `button${kind}`, text, on: { click: act } });
    const question = el('p', { class: 'setup-note', hidden: true, text: `Its open tasks are taken back, its keys end, and the name ${id} is never used again. Work that has started goes on. What it did stays in the record.` });
    let sure = false;
    const remove = button('Remove it', () => {
      if (sure) {
        box.close();
        void press(id, () => api.removeSource(id), `${name} is removed, and its keys no longer work.`);
        return;
      }
      sure = true;
      question.hidden = false;
      remove.textContent = 'Press again to remove it';
    }, ' danger');
    const box = el('dialog', { class: 'add-job', 'aria-labelledby': 'source-edit-title' }, el('form', { method: 'dialog' },
      el('header', {}, el('h2', { id: 'source-edit-title', text: name })),
      el('label', { class: 'field' }, el('span', { text: 'Name' }), nameBox),
      el('label', { class: 'field' }, el('span', {}, 'Work for it only in', el('em', { text: 'optional: owner/name, with commas' })), reposBox), question,
      el('footer', {}, remove, button('Close', () => box.close()), button('Save', () => {
        const only = reposBox.value.split(/[\s,]+/).filter(Boolean);
        box.close();
        void set(id, { name: nameBox.value.trim() || id, repos: only.length ? only : ['*'] }, 'Saved.');
      }, ' primary'))));
    box.addEventListener('close', () => box.remove(), { once: true });
    document.body.append(box);
    box.showModal();
  }

  function row(one) {
    const { id, name, settings } = one;
    const quiet = busy.has(id);
    return el('li', { class: 'setup-row', dataset: { key: `source:${id}` } },
      el('div', { class: 'setup-words' },
        el('p', { class: 'setup-name' }, el('span', { class: 'dot', dataset: { state: sourceState(one).dot } }), el('a', { href: `#source=${id}`, text: name })),
        el('p', { text: one.detail }),
        el('p', { class: 'label', text: sourceFacts(one, nowSeconds()).join(' · ') })),
      el('div', { class: 'setup-buttons' },
        el('label', { class: 'setup-choice' }, el('span', { text: 'Triage' }),
          el('select', { 'aria-label': `What triage may do with the tasks of ${name}`, disabled: quiet, dataset: { key: `triage:${id}:${settings.triage}:${refused.get(id) || 0}` }, on: { change: (event) => set(id, { triage: event.target.value }, TRIAGE_CHOICES.find((choice) => choice.value === event.target.value).about) } },
            TRIAGE_CHOICES.map(({ value, label }) => el('option', { value, text: label, selected: value === settings.triage })))),
        el('button', { type: 'button', class: 'button small', text: settings.paused ? 'Resume' : 'Pause', 'aria-label': `${settings.paused ? 'Resume' : 'Pause'} ${name}`, disabled: quiet, dataset: { key: `pause:${id}:${settings.paused}` },
          on: { click: () => (source(id).settings.paused ? set(id, { paused: false }, `${name} may send tasks again.`) : set(id, { paused: true }, `${name} is paused. Nothing of it starts, and it can send nothing new.`)) } }),
        el('button', { type: 'button', class: 'button small', text: 'Edit', 'aria-label': `Edit ${name}`, disabled: quiet, dataset: { key: `edit:${id}` }, on: { click: () => edit(id) } })));
  }

  function way({ source: id, name, about, command: which, triesKey, then }) {
    const key = held.keys?.keys.find((one) => isLive(one) && one.role === 'source' && one.source === id);
    const file = `${here.keys_folder}/${key?.name || id}.env`;
    const make = () => dialog.openNew({ roles: held.keys.roles, sources: sources().map((one) => one.id) }, { role: 'source', name: freeName(id, held.keys.keys), source: id, can: ['tasks', 'results'] }, { onMade: load });
    return el('details', { class: 'fold setup-way', dataset: { key: `way:${id}` } },
      el('summary', {}, el('strong', { text: name }), el('span', { class: 'label', text: about })),
      steps([
        key ? [`Its key is made: ${key.name}. It is in this file.`, copyable(file, 'the path of the file')]
          : ['Make its key. It can send tasks and read what became of them, and approve nothing.', el('button', { type: 'button', class: 'button small', text: 'Make its key', 'aria-label': `Make the key for ${name}`, disabled: !held.keys, dataset: { key: `make:${id}` }, on: { click: make } })],
        triesKey ? ['Try it. This keeps the key off the command line, where every program could read it.', copyable(command('try_key', { file, address }))] : null,
        [triesKey ? 'Send a task.' : `In the folder you cloned Lightkeeper into${here.joined ? `, on ${here.joined}` : ''}:`, copyable(command(which, { file, address, source: id, repo: repos()[0] || 'octo/demo' }))],
        [then],
      ]));
  }

  const otherWay = (href, name, text) => el('li', { class: 'setup-row' }, el('div', { class: 'setup-words' }, el('p', { class: 'setup-name' }, el('a', { href, text: name })), el('p', { class: 'label', text })));

  function draw() {
    if (byId('sources').hidden) return;
    const { error } = held;
    const { loaded } = all();
    const list = sources();
    const triageOff = triage.mode() === 'off' && list.some((one) => one.settings.triage !== 'never');
    byId('sources-error').textContent = error || '';
    morphChildren(byId('sources-body'), [
      el('p', { class: 'prose', text: 'Software of yours that sends tasks here: a tracker, a folder, a script. A source can only propose. None of its tasks starts before you approve that exact text, unless you let triage do so.' }),
      el('section', { class: 'setup-section', dataset: { key: 'connected' } }, el('h2', { text: 'Connected' }),
        triageOff ? el('p', { class: 'setup-note', text: 'Triage is off, so what you let it do with a source has no effect yet.' }) : null,
        list.length ? el('ul', { class: 'setup-list' }, list.map(row)) : el('p', { class: 'empty', dataset: { key: 'none' }, text: loaded ? 'None. You need no source: write a job yourself, or let a scout look for work.' : 'Loading' })),
      el('section', { class: 'setup-section', dataset: { key: 'connect' } }, el('h2', { text: 'Connect one' }), closed ? closedNote() : null,
        el('div', { class: 'setup-ways' }, WAYS.map(way))),
      el('section', { class: 'setup-section', dataset: { key: 'triage' } }, el('h2', { text: 'Triage' }), triage.nodes()),
      el('section', { class: 'setup-section', dataset: { key: 'built-in' } }, el('h2', { text: 'Built in' }), el('ul', { class: 'setup-list' },
        otherWay('#scouts', 'Scouts', 'Agents that read your projects now and then and propose tasks.'),
        otherWay('#lake', 'Task Lake', 'You write down a thought as it comes. An agent finds the ideas in it and looks into each.'))),
    ].filter(Boolean));
  }

  return { load, draw };
}
