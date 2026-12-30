// The Discuss window (SPEC, Discussions): the conversation, and beside it what goes to the coding agent.
// Everything Claude wrote is untrusted text and goes through el() or the Markdown outline. The details
// are held by the service: a tick is a call, so what is shown picked is what a press sends.
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { icon } from './icons.js';
import { markdownView } from './markdown_view.js';
import { morphChildren } from './reconcile.js';
import { detailCount, discussionAbout, liveTurn, pickedFor, proposalRef, talkFacts, turnWords } from './discussion_words.js';

const POLL_MS = 2000;

/**
 * @param {object} options
 * @param {object} options.api
 * @param {(err: Error) => void} options.onError
 * @param {() => void} options.onChange The list changed: rows and buttons elsewhere show it.
 * @param {(talk: object) => {label: string, note: string, run: () => void}|null} options.startOf What starts the work.
 * @param {() => {repos: string[]}} options.projects What a discussion can be opened about.
 */
export function createDiscussions({ api, onError, onChange, startOf, projects }) {
  const held = { list: [], open: null, choosing: false, error: null };
  let busy = false;
  let editing = null; // the number of the detail being rewritten
  let timer = null;

  const dialog = () => byId('talk-dialog');
  const refsOf = (item) => (item.id ? [item.id, item.task_ref] : [item.taskRef]);

  async function load() {
    try {
      held.list = await api.discussions();
      onChange();
    } catch (err) {
      if (err.status !== 404) onError(err); // a service from before discussions
    }
    if (dialog().open && held.choosing) draw();
  }

  function take(answer) {
    held.open = answer;
    held.choosing = false;
    const at = held.list.findIndex((one) => one.n === answer.discussion.n);
    if (at < 0) held.list.unshift(answer.discussion);
    else held.list[at] = answer.discussion;
    onChange();
  }

  /** One call at a time. Its answer is the whole discussion as it now stands. */
  async function press(call) {
    if (busy) return false;
    busy = true;
    held.error = null;
    draw();
    try {
      take(await call());
      return true;
    } catch (err) {
      onError(err);
      held.error = held.open ? (err.plain || String(err)) : whyNotRead(err);
      return false;
    } finally {
      busy = false;
      draw();
    }
  }

  function show() {
    if (!dialog().open) dialog().showModal();
    clearInterval(timer);
    timer = setInterval(poll, POLL_MS);
  }

  async function poll() {
    if (!dialog().open) return clearInterval(timer);
    if (!busy && held.open && liveTurn(held.open.turns)) await refresh();
  }

  async function refresh() {
    const n = held.open?.discussion.n;
    if (!n) return;
    try {
      const answer = await api.discussion(n);
      if (busy || held.open?.discussion.n !== n) return;
      take(answer);
      draw();
    } catch (err) {
      onError(err);
    }
  }

  async function begin(call) {
    Object.assign(held, { open: null, choosing: false, error: null });
    editing = null;
    byId('talk-body').replaceChildren(); // a discussion's boxes are never another's
    show();
    if (await press(call)) byId('talk-ask')?.focus();
  }
  const openAbout = (about) => begin(() => api.openDiscussion(about));

  /** Choose a project to talk about, or go on with one already open. */
  function choose() {
    Object.assign(held, { open: null, choosing: true, error: null });
    byId('talk-body').replaceChildren();
    show();
    draw();
  }

  async function ask() {
    const box = byId('talk-ask');
    const text = box.value.trim();
    if (!text || liveTurn(held.open.turns)) return;
    const { n } = held.open.discussion;
    if (await press(() => api.actOnDiscussion(n, 'ask', { text }))) box.value = '';
    toEnd();
  }

  async function keepOwn(id, replaces) {
    const box = byId(id);
    const text = box.value.trim();
    if (!text) return;
    const { n } = held.open.discussion;
    if (await press(() => api.actOnDiscussion(n, 'details', { text, replaces }))) {
      box.value = '';
      editing = null;
      draw();
    }
  }

  function start() {
    const action = startOf(held.open.discussion);
    if (!action) return;
    dialog().close();
    action.run();
  }

  const button = (text, key, onClick, { primary = false, disabled = false } = {}) => el('button', {
    type: 'button', class: primary ? 'button small primary' : 'button small', text, disabled: disabled || busy, dataset: { key }, on: { click: onClick },
  });

  function toEnd() {
    const list = byId('talk-turns');
    if (list) list.scrollTop = list.scrollHeight;
  }

  function turnNodes(turn, talk) {
    const waiting = turnWords(turn, talk);
    return el('li', { dataset: { key: turn.id } },
      el('p', { class: 'talk-asked', text: turn.question }),
      turn.answer ? el('div', { class: 'talk-answer' }, markdownView(turn.answer))
        : el('p', { class: 'talk-state', role: 'status', dataset: { state: turn.state }, text: waiting }),
      turn.state === 'failed' ? button('Put it back', `again:${turn.id}`, () => { byId('talk-ask').value = turn.question; byId('talk-ask').focus(); }) : null);
  }

  function detailNode(detail, closed) {
    const { n, state, text, author } = detail;
    if (editing === n) {
      const box = el('textarea', { id: `talk-edit-${n}`, rows: '3', maxlength: '600', 'aria-label': 'Rewrite this detail', dataset: { key: `edit-box:${n}` } });
      box.value = text;
      return el('li', { dataset: { key: `edit:${n}` } }, box, el('div', { class: 'talk-buttons' },
        button('Keep this', `edit-keep:${n}`, () => keepOwn(`talk-edit-${n}`, n), { primary: true }), button('Leave it', `edit-leave:${n}`, () => { editing = null; draw(); })));
    }
    const picked = state === 'kept' || state === 'sent';
    return el('li', { dataset: { key: `detail:${n}` } },
      el('button', { type: 'button', class: 'talk-pick', role: 'checkbox', 'aria-checked': String(picked), disabled: closed || busy || state === 'sent', dataset: { key: `pick:${n}` },
        on: { click: () => press(() => api.pickDetail(n, held.open.details.find((one) => one.n === n).state !== 'kept')) } },
      el('span', { class: 'talk-tick', 'aria-hidden': 'true' }, picked ? icon('check', 13) : null), el('span', { text })),
      el('span', { class: 'talk-by' }, author === 'owner' ? 'Yours' : 'Suggested', state === 'sent' ? ' · sent' : '',
        closed || state === 'sent' ? null : el('button', { type: 'button', class: 'talk-edit', text: 'Rewrite', dataset: { key: `rewrite:${n}` }, on: { click: () => { editing = n; draw(); byId(`talk-edit-${n}`)?.focus(); } } })));
  }

  function agentSide(talk, details, closed) {
    // One the owner rewrote is gone from the list; one only unticked stays, to tick again.
    const replaced = new Set(details.map((one) => one.replaces));
    const shown = details.filter((one) => !replaced.has(one.n));
    const kept = details.filter((one) => one.state === 'kept').length;
    const action = closed ? null : startOf(talk);
    const own = el('textarea', { id: 'talk-own', rows: '2', maxlength: '600', placeholder: 'Add one yourself', 'aria-label': 'A detail of your own', dataset: { key: 'own-box' } });
    return el('aside', { class: 'talk-side', 'aria-label': 'What the coding agent gets', dataset: { key: 'side' } },
      el('h3', { text: 'For the coding agent' }),
      el('p', { class: 'quiet', text: talk.kind === 'project' ? 'Only what you tick goes into a job.' : talk.kind === 'plan' ? 'Every run of this plan gets its own order and all that you tick. Not this conversation.' : 'It gets the task and only what you tick. Not this conversation.' }),
      el('ul', { class: 'talk-details' }, shown.map((one) => detailNode(one, closed))),
      closed ? null : el('div', { class: 'talk-own', dataset: { key: 'own' } }, own, button('Add', 'own-add', () => keepOwn('talk-own', null))),
      talk.kind === 'project' || !talk.about ? null : el('details', { class: 'fold', dataset: { key: 'ticket' } }, el('summary', { text: talk.kind === 'plan' ? 'The runs, as their agents get them' : 'The task, as the agent gets it' }), markdownView(talk.about, { exact: true })),
      el('div', { class: 'talk-start', dataset: { key: 'start' } },
        closed ? el('p', { class: 'quiet', text: 'This discussion is closed.' }) : action
          ? [el('p', { class: 'quiet', text: [kept ? `With ${detailCount(kept)}, which a pull request for ${talk.kind === 'plan' ? 'any of them' : 'it'} would also show.` : 'With no added details.', action.note].filter(Boolean).join(' ') }),
            el('button', { type: 'button', class: 'button primary', text: action.label, disabled: busy, dataset: { key: 'start-button' }, on: { click: start } })]
          : el('p', { class: 'quiet', text: 'This cannot be started from here. What you tick is kept for when it can.' }),
        closed ? null : button('End discussion', 'end', async () => { if (await press(() => api.actOnDiscussion(talk.n, 'close'))) dialog().close(); })));
  }

  function chooser() {
    const { repos } = projects();
    const open = held.list.filter((one) => one.state === 'open');
    return [
      el('div', { class: 'talk-choose', dataset: { key: 'choose' } },
        el('label', { class: 'field' }, el('span', { text: 'Project' }), el('select', { id: 'talk-repo' }, repos.map((repo) => el('option', { value: repo, text: repo })))),
        button('Start', 'choose-go', () => { const repo = byId('talk-repo').value; if (repo) openAbout({ repo }); }, { primary: true, disabled: !repos.length }),
        el('p', { class: 'quiet', text: repos.length ? 'To talk about one task, press Discuss with an agent beside its Approve button.' : 'No machine has checked in with a repository yet, so there is no project to talk about.' })),
      open.length ? el('section', { class: 'talk-open', dataset: { key: 'open' } }, el('h3', { text: 'Still open' }), el('ul', {}, open.map((one) => el('li', { dataset: { key: `open:${one.n}` } },
        el('button', { type: 'button', on: { click: () => begin(() => api.discussion(one.n)) } }, el('b', { text: one.title }),
          el('span', { class: 'quiet', text: [one.kind === 'project' ? 'Project' : String(one.about_ref).split(':').pop(), one.repo && repoName(one.repo), one.kept.length ? `${detailCount(one.kept.length)} picked` : null, ago(one.changed_at, nowSeconds())].filter(Boolean).join(' · ') })))))) : null];
  }

  function draw() {
    const body = byId('talk-body');
    const talk = held.open?.discussion;
    const turns = held.open?.turns || [];
    const list = byId('talk-turns');
    const atEnd = !list || list.scrollHeight - list.scrollTop - list.clientHeight < 60;
    byId('talk-title').textContent = talk ? talk.title : 'Discuss';
    byId('talk-facts').textContent = talk ? talkFacts(talk).join(' · ') : '';
    byId('talk-error').textContent = held.error || '';
    if (!talk) {
      morphChildren(body, held.choosing ? chooser().filter(Boolean) : [el('p', { class: 'quiet', text: held.error ? '' : 'Opening…' })]);
      return;
    }
    const live = liveTurn(turns);
    const closed = talk.state !== 'open';
    const box = el('textarea', { id: 'talk-ask', rows: '3', maxlength: '8000', dataset: { key: 'ask-box' }, 'aria-label': 'Your question',
      placeholder: talk.kind === 'project' ? 'What should we do next here?' : 'What does this change, and how far does it reach?',
      on: { keydown: (event) => { if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); ask(); } } } });
    morphChildren(body, [el('div', { class: 'talk-panes', dataset: { key: `talk:${talk.n}` } },
      el('section', { class: 'talk-main', 'aria-label': 'Conversation', dataset: { key: 'main' } },
        el('ol', { id: 'talk-turns', class: 'talk-turns', dataset: { key: 'turns' }, tabindex: '0' }, turns.length ? turns.map((turn) => turnNodes(turn, talk))
          : el('li', { class: 'quiet', dataset: { key: 'none' }, text: talk.reads_code ? 'Ask anything. Claude reads the code and can change nothing.' : 'Ask anything. No machine holds this code, so Claude answers from the task alone.' })),
        closed ? null : el('div', { class: 'talk-composer', dataset: { key: 'composer' } }, box,
          live ? button('Stop', 'stop', () => press(() => api.actOnDiscussion(talk.n, 'stop'))) : button('Ask', 'ask', ask, { primary: true }))),
      agentSide(talk, held.open.details, closed))]);
    if (atEnd) toEnd();
  }

  /** The same calls that start work, each sending what is picked for it. `jobs` finds a job by id. */
  function startsWithPicked(calls, jobs) {
    return {
      ...calls,
      approveTask: (task) => calls.approveTask(task, pickedFor(held.list, [task.ref])),
      approvePlan: (id, sha256) => calls.approvePlan(id, sha256, pickedFor(held.list, [id])),
      decideScoutTask: (n, verb) => {
        const picked = verb === 'approve' && pickedFor(held.list, [proposalRef(`SC-${n}`)]);
        return calls.decideScoutTask(n, verb, picked ? { details: picked.details } : {});
      },
      act: (id, verb, body = {}) => {
        const job = verb === 'release' ? jobs().find((one) => one.id === id) || { id } : null;
        const picked = job && pickedFor(held.list, refsOf(job));
        return calls.act(id, verb, picked ? { ...body, details: picked.details } : body);
      },
    };
  }

  return {
    load, choose, openAbout, startsWithPicked,
    /** How many details are picked for this task or job, and whether it is being discussed. */
    stateOf: (item) => ({ open: Boolean(discussionAbout(held.list, refsOf(item))), picked: pickedFor(held.list, refsOf(item))?.details.length || 0 }),
    pickedNumbers: (item) => pickedFor(held.list, refsOf(item))?.details || [],
    /** What a page shows of the discussions, so it can tell when to draw again. */
    mark: () => held.list.map((one) => [one.n, one.state, one.kept]),
    pickedOf: (n) => held.list.find((one) => one.n === n)?.kept || [],
    eventArrived: (event) => { load(); if (dialog().open && event.subject === `discussions:DS-${held.open?.discussion.n}`) refresh(); },
  };
}
