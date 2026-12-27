// Making a key, or giving one a new secret (SPEC, API keys): say what it is for, read what it could do, type its name.
// The key itself never comes to the page. The UI server writes it to a private file, and this shows where.
import { byId, el } from './dom.js';
import { copyable } from './copyable.js';
import { CAN_BY_DEFAULT, CAN_WORDS, ENDS, ENDS_BY_DEFAULT, OVERLAPS, READS, specFrom } from './key_words.js';
import { visibleText } from './visible_text.js';

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(name: string, values?: object) => string} options.command
 * @param {string} options.address Where a program finds the service.
 * @param {() => string[]} options.repos The repositories the machines hold, to choose from.
 * @param {(err: Error) => void} options.onError
 */
export function createKeyDialog({ api, command, address, repos, onError }) {
  let dialog = null;
  let told = null; // what this key is asked for, and who is told once it is made

  function close() {
    dialog?.close();
  }

  function show(title, about, body, footer) {
    if (!dialog) {
      dialog = el('dialog', { class: 'add-job', id: 'key-dialog', 'aria-labelledby': 'key-dialog-title' });
      dialog.addEventListener('close', () => dialog.replaceChildren());
      document.body.append(dialog);
    }
    const error = el('p', { class: 'form-error', id: 'key-error', role: 'alert' });
    const form = el('form', { novalidate: true, on: { submit: (event) => event.preventDefault() } },
      el('header', {}, el('h2', { id: 'key-dialog-title', text: title }), about ? el('p', { text: about }) : null), body, error, el('footer', {}, footer));
    dialog.replaceChildren(form);
    if (!dialog.open) dialog.showModal();
    return { form, say: (text) => { error.textContent = visibleText(text); } };
  }

  const button = (text, act, primary) => el('button', { type: primary ? 'submit' : 'button', class: primary ? 'button primary' : 'button', text, on: { click: act } });
  const select = (id, entries, value, onChange) => el('select', { id, on: onChange ? { change: onChange } : {} },
    entries.map(([key, text]) => el('option', { value: key, text, selected: key === value })));
  const field = (label, control, hint) => el('label', { class: 'field' }, el('span', {}, label, hint ? el('em', { text: hint }) : null), control);

  /** Asks the service what this would mean, and goes on to the question. */
  async function goOn(wanted, name, make, say) {
    const next = byId('key-next');
    next.disabled = true;
    try {
      const { confirmation, says } = await api.askForKey(wanted);
      confirm({ name, says, press: () => make(confirmation), again: () => goBack(wanted) });
    } catch (err) {
      onError(err);
      say(err.plain || String(err));
      next.disabled = false;
    }
  }

  const goBack = (wanted) => (wanted.do === 'create' ? form(wanted.key) : replace(wanted.name));

  function confirm({ name, says, press, again }) {
    const typed = el('input', { id: 'key-typed', autocomplete: 'off', spellcheck: 'false', on: { input: () => { make.disabled = typed.value.trim() !== name; } } });
    const make = button(told.replaces ? 'Replace the key' : 'Make the key', async () => {
      if (typed.value.trim() !== name) return;
      make.disabled = true;
      try {
        const answer = await press();
        done(name, answer);
        told.onMade?.(answer);
      } catch (err) {
        onError(err);
        // A confirmation holds for two minutes and one press, so there is nothing left to press again.
        again();
        byId('key-error').textContent = visibleText(err.plain || String(err));
      }
    }, true);
    make.disabled = true;
    show(told.replaces ? `Replace ${name}?` : `Make ${name}?`, 'Read what it could do. A key cannot be changed later: to change it, make another.',
      [el('ul', { class: 'key-says' }, says.map((text) => el('li', { text }))), field(`Type ${name} to confirm`, typed)],
      [button('Back', again), make]);
    typed.focus();
  }

  function done(name, { file, key }) {
    const after = told.replaces ? [el('p', { class: 'label', text: 'Its program has to read this file again. Until the old key stops, both work.' })] : [
      el('p', { text: `A program reads the key from the file and calls ${address}. To try it:` }),
      copyable(command('try_key', { file, address })),
      key.role === 'source' ? el('p', { class: 'label', text: 'Its first call puts it on the Sources page. docs/connections.md has every call it can make.' }) : null];
    show(`${name} is ready`, 'The key is in this file. It is shown nowhere else, and only your account can read the file.',
      [copyable(file, 'the path of the file'), after], [button('Done', close, true)]);
  }

  /** The form of a new key, filled in with `given` as far as that goes. */
  function form(given = {}) {
    const { roles } = told;
    // One that a key of another name speaks for is offered too, also before its first call.
    const sources = given.source && given.source !== given.name && !told.sources.includes(given.source) ? [...told.sources, given.source] : told.sources;
    const role = () => roles.find((one) => one.role === byId('key-role').value);
    const picked = new Set(given.can || CAN_BY_DEFAULT);
    const checks = Object.entries(CAN_WORDS).map(([key, text]) => el('label', { class: 'scout-check' },
      el('input', { type: 'checkbox', checked: picked.has(key), on: { change: (event) => (event.target.checked ? picked.add(key) : picked.delete(key)) } }), el('span', { text })));
    const forSource = el('fieldset', { class: 'scout-checks key-can' }, el('legend', { text: 'It may' }), el('div', {}, checks));
    const speaksFor = field('Speaks for', select('key-source', [['', 'A new source, named like the key'], ...sources.map((id) => [id, id])], sources.includes(given.source) ? given.source : ''));
    const perDay = field('New tasks a day', el('input', { id: 'key-per-day', inputmode: 'numeric', autocomplete: 'off', placeholder: '1000', value: given.tasks_per_day ? String(given.tasks_per_day) : null }), 'at most');
    const onlyRepos = field('Only for', el('input', { id: 'key-repos', autocomplete: 'off', spellcheck: 'false', placeholder: 'any repository', list: 'key-known-repos', value: (given.repos || []).join(', ') || null }), 'optional: owner/name, with commas');
    const reads = field('It may read', select('key-reads', READS, given.role === 'reader' ? given.can?.[0] || '' : ''));
    const about = el('p', { class: 'label', id: 'key-about' });
    const says = () => {
      const { role: id, for: what, cannot } = role();
      forSource.hidden = perDay.hidden = id !== 'source';
      speaksFor.hidden = id !== 'source' || !sources.length;
      onlyRepos.hidden = id === 'reader';
      reads.hidden = id !== 'reader';
      about.textContent = `${what} It cannot: ${cannot.map((text) => text.charAt(0).toLowerCase() + text.slice(1)).join('; ')}.`;
    };
    const { say } = show('New key', 'One key for each program, with the least it needs.', [
      field('It is for', select('key-role', roles.map((one) => [one.role, one.label]), given.role || 'source', says)), about,
      el('div', { class: 'field-row' },
        field('Name', el('input', { id: 'key-name', maxlength: '64', autocomplete: 'off', spellcheck: 'false', placeholder: 'home-tasks', value: given.name || null })),
        field('Ends', select('key-ends', ENDS, ENDS_BY_DEFAULT))),
      speaksFor, reads, forSource, el('div', { class: 'field-row' }, onlyRepos, perDay),
      el('datalist', { id: 'key-known-repos' }, repos().map((repo) => el('option', { value: repo }))),
    ], [button('Close', close), Object.assign(button('Go on', () => {
      const value = (id) => byId(id).value;
      const { spec, problem } = specFrom({ role: value('key-role'), name: value('key-name'), source: value('key-source'), can: Object.keys(CAN_WORDS).filter((key) => picked.has(key)), reads: value('key-reads'),
        repos: value('key-repos'), tasksPerDay: value('key-per-day'), ends: value('key-ends') });
      say(problem || '');
      if (spec) void goOn({ do: 'create', key: spec }, spec.name, (confirmation) => api.makeKey(spec, confirmation), say);
    }, true), { id: 'key-next' })]);
    says();
    byId('key-name').focus();
  }

  /** A new secret for the same key: its program has to be given the new file, or read the file again. */
  function replace(name) {
    const { say } = show(`Replace ${name}`, 'It gets a new secret in the same file. What it may do stays the same.',
      field('The old one stops', select('key-overlap', OVERLAPS, OVERLAPS[0][0])),
      [button('Close', close), Object.assign(button('Go on', () => {
        const seconds = Number(byId('key-overlap').value);
        void goOn({ do: 'rotate', name, overlap_seconds: seconds }, name, (confirmation) => api.replaceKey(name, seconds, confirmation), say);
      }, true), { id: 'key-next' })]);
  }

  return {
    /** `about`: `{roles, sources}`, the service's roles and the ids of the sources there are; `given` fills the form in. */
    openNew(about, given, { onMade } = {}) {
      told = { roles: about.roles.filter((one) => one.page), sources: about.sources, onMade };
      form(given);
    },
    openReplace(name, { onMade } = {}) {
      told = { replaces: true, onMade };
      replace(name);
    },
    close,
  };
}
