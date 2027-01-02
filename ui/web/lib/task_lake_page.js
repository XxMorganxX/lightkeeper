// The Task Lake page (SPEC, Task Lake): what the owner said, the ideas found in it, what research made of
// each, and the owner's decision. All shown text was spoken or written by a model, so it goes through el() as
// text. The page holds its own data; app.js only says when to load and when to draw.
import { whyNotRead } from './api.js';
import { copyable } from './copyable.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { icon } from './icons.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';
import { ADVICE_WORDS, DUMP_STATE_WORDS, KIND_WORDS, approveMeans, ideaStateWords, lakeQueueItem, scoreWords, splitDumpIdeas, voiceMark } from './task_lake_words.js';

// The title of one that was typed is its first line.
const TITLE_CHARS = 80;

/** The Voice tag for a job, or null for one that did not come from a brain dump. */
export function voiceTag(job) {
  const mark = voiceMark(job);
  return mark && el('span', { class: 'tag voice-tag', title: mark.title }, icon('mic', 12), mark.text);
}

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 * @param {() => void} options.onJobMade An approval queued a job: the board needs reading again.
 * @param {string} options.sendCommand How a program sends one, to copy.
 */
export function createTaskLake({ api, toast, onError, onJobMade, onQueueChange = () => {}, sendCommand = '' }) {
  const held = { dumps: [], deleted: [], ideas: [], runs: [], reasons: [], repos: [], counts: null, error: null };
  const busy = new Set();
  let asking = null; // `reject:3`, `move:3` or `delete:3`: the one question open on the page

  /** The ideas one press would start, for Today. Nothing while the last read failed. */
  const queueItems = () => (held.error ? [] : held.ideas.map(lakeQueueItem).filter(Boolean));

  const wasRead = () => held.counts !== null && !held.error;

  function refresh() {
    draw();
    onQueueChange();
  }

  async function load() {
    try {
      const [all, record] = await Promise.all([api.taskLake(), api.taskLakeDecisions()]);
      Object.assign(held, all, { counts: record.counts, error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    refresh();
  }

  async function press(key, call, done) {
    if (busy.has(key)) return;
    busy.add(key);
    refresh();
    try {
      const answer = await call();
      asking = null;
      toast(typeof done === 'function' ? done(answer) : done);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    await load();
    busy.delete(key);
    refresh();
  }

  // A redraw keeps the node already shown with its first listener (lib/reconcile.js), so a button is keyed
  // by what it does and its listener closes over a number, never over something that changes.
  const button = (text, key, onClick, { primary = false, danger = false, disabled = false } = {}) => el('button', {
    type: 'button', dataset: { key: `${key}:${text}` }, class: primary ? 'button small primary' : danger ? 'button small danger' : 'button small', text, disabled: disabled || busy.has(key), on: { click: onClick },
  });
  const ask = (what) => () => { asking = asking === what ? null : what; draw(); };
  const part = (title, ...content) => el('section', {}, el('h4', { text: title }), ...content);
  const list = (items) => el('ul', {}, items.map((text) => el('li', { text })));

  function evidence(entries) {
    return entries.length ? part('Seen in the code', entries.map((entry) => el('figure', {},
      el('figcaption', {}, el('code', { text: `${entry.path}:${entry.line}` }), ` ${entry.shows}`), el('pre', { text: entry.quote })))) : null;
  }

  function resultOf(idea) {
    const { result } = idea;
    if (!result) return [];
    if (idea.kind === 'change') {
      return result.verdict === 'ready' ? [
        part('Why', el('p', { text: result.why })), part('What will be true', el('p', { text: result.outcome })),
        part('How', el('p', { text: result.approach })), part('What could go wrong', el('p', { text: result.risk })),
        part('Done when', list(result.done_when)), evidence(result.evidence)] : [evidence(result.evidence)];
    }
    return [
      el('p', { class: 'dump-lead', text: result.summary }),
      part('Its recommendation', el('p', {}, el('b', { text: `${ADVICE_WORDS[result.recommendation]}. ` }), result.choice)),
      part('What exists today', el('p', { text: result.today })),
      result.options.length ? part('Ways to do it', el('div', { class: 'dump-options' }, result.options.map((option) => el('div', {},
        el('h5', { text: option.name }), el('p', { text: option.what }),
        el('p', {}, el('b', { text: 'Gains ' }), option.gains), el('p', {}, el('b', { text: 'Costs ' }), option.costs))))) : null,
      result.risks.length ? part('Risks', list(result.risks)) : null,
      result.questions.length ? part('Questions for you', list(result.questions)) : null,
      result.steps.length ? part('First steps', el('ol', {}, result.steps.map((step) => el('li', {}, el('b', { text: step.title }), step.repo ? ` (${repoName(step.repo)})` : '', el('p', { text: step.ask }))))) : null,
      evidence(result.evidence)];
  }

  function rejectForm(n) {
    const note = () => byId(`dump-note-${n}`).value;
    return el('div', { class: 'dump-ask', dataset: { key: `reject-form:${n}` } }, el('p', { text: 'Why? This is kept, to tune how ideas are found and researched.' }),
      el('input', { id: `dump-note-${n}`, maxlength: '500', autocomplete: 'off', placeholder: 'Anything to add (optional)', 'aria-label': 'A note on the rejection' }),
      el('div', { class: 'scout-buttons' }, held.reasons.map((reason) => button(reason.label, `idea:${n}`, () => press(`idea:${n}`, () => api.decideIdea(n, 'reject', { reason: reason.key, note: note() || null }), 'Moved to the Trash, and the reason is kept.')))));
  }

  function moveForm(idea) {
    const { n } = idea;
    const pick = (id, label, options, chosen) => el('label', { class: 'field' }, el('span', { text: label }),
      el('select', { id }, options.map(([value, text]) => el('option', { value, text, selected: value === chosen || null }))));
    return el('div', { class: 'dump-ask', dataset: { key: `move-form:${n}` } },
      el('div', { class: 'field-row' }, pick(`dump-kind-${n}`, 'What it is', Object.entries(KIND_WORDS), idea.kind),
        pick(`dump-repo-${n}`, 'Project', [['', 'None yet'], ...held.repos.map((repo) => [repo, repoName(repo)])], idea.repo || '')),
      el('div', { class: 'scout-buttons' }, button('Look at it again as this', `idea:${n}`, () => press(`idea:${n}`,
        () => api.decideIdea(n, 'redirect', { kind: byId(`dump-kind-${n}`).value, repo: byId(`dump-repo-${n}`).value || null }), 'Moved.'), { primary: true })));
  }

  // The result that this press was drawn beside goes with it: the service refuses when there is a newer one.
  function approve({ n, result_run }, input = `dump-approve-note-${n}`) {
    const note = byId(input)?.value || null;
    press(`idea:${n}`, () => api.decideIdea(n, 'approve', { result_run, note }), (answer) => {
      if (!answer.job) return 'Approved. Its first steps are being researched.';
      onJobMade();
      return answer.job.status === 'held' ? `Approved, and held for you on Today. ${answer.job.preflight?.reason || ''}` : 'Approved. An agent starts on it when a machine is free.';
    });
  }

  /** The pane of one idea on Today: what was found, a note, and the one press. */
  function renderQueuePane(node, item) {
    const idea = held.ideas.find((one) => one.n === item.id);
    const current = lakeQueueItem(idea);
    if (held.error || !current || current.version !== item.version) {
      morphChildren(node, [el('p', { class: 'pane-note', dataset: { key: 'gone' }, text: 'This idea changed. Select it again.' })]);
      return;
    }
    const input = `queue-approve-note-${idea.n}`;
    const header = el('header', { class: 'pane-head' },
      el('div', { class: 'eyebrow' }, el('span', { class: 'type', dataset: { kind: 'approve' } }, icon('approve', 15), 'Needs approval'),
        el('a', { href: '#lake' }, 'Task Lake', icon('open', 15))),
      el('h2', { text: idea.title }),
      el('div', { class: 'pick-meta' }, idea.repo ? el('span', {}, icon('repo', 15), idea.repo) : null, el('span', { text: idea.ref }), el('span', { text: KIND_WORDS[idea.kind] })));
    const body = el('div', { class: 'inspector' }, header, el('div', { class: 'scout-task-body' }, resultOf(idea)),
      el('details', { class: 'fold more' }, el('summary', {}, 'What you said'), el('div', { class: 'expanded' }, idea.said.map((quote) => el('blockquote', { text: quote })))));
    const foot = el('div', { class: 'pane-foot' }, el('span', { class: 'label', text: approveMeans(idea) }),
      el('input', { id: input, dataset: { key: input + current.version }, maxlength: '500', autocomplete: 'off', placeholder: 'A note for the agent (optional)', 'aria-label': 'A note for the agent' }),
      el('div', { class: 'action-buttons' }, button(current.actionLabel, `idea:${idea.n}:${current.version}`, () => approve(idea, input), { primary: true, disabled: busy.has(`idea:${idea.n}`) })));
    morphChildren(node, [el('div', { class: 'pane-inner', dataset: { key: `lake:${idea.n}:${current.version}` } }, body, foot)]);
  }

  function actions(idea) {
    const { n, state } = idea;
    const undecided = !['approved', 'rejected', 'looking'].includes(state);
    if (!undecided) return idea.job_id ? el('div', { class: 'scout-buttons' }, el('a', { href: `#job=${idea.job_id}`, text: 'Open the job' })) : null;
    const key = `idea:${n}`;
    const canStart = state === 'ready' && (idea.kind === 'change' || idea.result.steps.length > 0);
    return el('div', { class: 'dump-actions' },
      state === 'ready' ? el('p', { class: 'quiet', text: approveMeans(idea) }) : null,
      canStart ? el('input', { id: `dump-approve-note-${n}`, dataset: { key: `approve-note:${n}` }, maxlength: '500', autocomplete: 'off', placeholder: idea.kind === 'change' ? 'Anything the agent should know (optional)' : 'Your answers or limits, passed on to each step (optional)', 'aria-label': 'A note for the agent' }) : null,
      el('div', { class: 'scout-buttons' },
        canStart ? button('Approve', key, () => approve(idea), { primary: true }) : null,
        ['failed', 'set_aside'].includes(state) ? button('Look again', key, () => press(key, () => api.decideIdea(n, 'retry'), 'It will be looked at again.')) : null,
        button(state === 'needs_repo' ? 'Choose the project' : 'Move', `ask-move:${n}`, ask(`move:${n}`), { primary: state === 'needs_repo' }),
        button('Reject', `ask-reject:${n}`, ask(`reject:${n}`))),
      asking === `reject:${n}` ? rejectForm(n) : asking === `move:${n}` ? moveForm(idea) : null);
  }

  function ideaCard(idea) {
    const dump = held.dumps.find((one) => one.ref === idea.dump);
    const reason = held.reasons.find((one) => one.key === idea.reason)?.label;
    return el('li', { class: 'dump-idea', dataset: { key: `idea:${idea.n}` } },
      el('details', { class: 'fold' },
        el('summary', {}, voiceTag({ origin: { channel: idea.channel, dump: idea.dump, idea: idea.ref } }), el('span', { class: 'scout-task-title', text: idea.title }),
          tags([{ text: KIND_WORDS[idea.kind] }, idea.repo ? { text: repoName(idea.repo), kind: 'code' } : null, { text: ideaStateWords(idea), kind: 'quiet' }])),
        el('div', { class: 'scout-task-body' },
          idea.note ? el('p', { class: 'dump-note', text: idea.note }) : null,
          idea.state === 'rejected' ? el('p', { class: 'dump-note', text: [reason, idea.decision_note].filter(Boolean).join('. ') }) : null,
          ...resultOf(idea),
          part('What you said', idea.said.map((quote) => el('blockquote', { text: quote })),
            el('p', { class: 'quiet', text: `${idea.ref}, from ${idea.dump}${dump ? ` "${dump.title}", ${ago(dump.saved_at, nowSeconds())}` : ''}${idea.parent ? `, a first step of ${idea.parent}` : ''}` })),
          actions(idea))));
  }

  function dumpCard(dump) {
    const ideas = held.ideas.filter((idea) => idea.dump === dump.ref);
    const refused = held.runs.filter((run) => run.dump === dump.ref && !run.idea).flatMap((run) => run.refused);
    return el('li', { class: 'dump-idea', dataset: { key: dump.ref } },
      el('details', { class: 'fold' },
        el('summary', {}, voiceTag({ origin: { channel: dump.channel, dump: dump.ref, idea: 'all of it' } }), el('span', { class: 'scout-task-title', text: dump.title }),
          tags([{ text: DUMP_STATE_WORDS[dump.state] || `${ideas.length} ${ideas.length === 1 ? 'idea' : 'ideas'}`, kind: 'quiet' }, { text: ago(dump.saved_at, nowSeconds()), kind: 'quiet' }])),
        el('div', { class: 'scout-task-body' },
          dump.note ? el('p', { class: 'dump-note', text: dump.note }) : null,
          dump.state === 'failed' ? el('div', { class: 'scout-buttons' }, button('Read it again', `dump:${dump.n}`, () => press(`dump:${dump.n}`, () => api.retryDump(dump.n), 'It will be read again.'))) : null,
          dump.summary ? el('p', { text: dump.summary }) : null,
          ideas.length ? part('Ideas found', list(ideas.map((idea) => `${idea.title}: ${ideaStateWords(idea).toLowerCase()}`))) : null,
          refused.length ? part('Left out', list(refused.map((entry) => `${entry.title}: ${entry.reason}`))) : null,
          part('The words, as saved', el('pre', { class: 'dump-text', text: dump.text })),
          deletion(dump, ideas))));
  }

  /** Deleting one, asked about first, as its ideas go with it. */
  function deletion({ n }, ideas) {
    const open = ideas.filter((idea) => !['approved', 'rejected'].includes(idea.state)).length;
    const key = `dump:${n}`;
    return el('div', { class: 'dump-actions' },
      el('div', { class: 'scout-buttons' }, button('Delete', `ask-delete:${n}`, ask(`delete:${n}`))),
      asking === `delete:${n}` ? el('div', { class: 'dump-ask', dataset: { key: `delete-form:${n}` } },
        el('p', { text: `${open ? `${open === 1 ? 'The idea' : `The ${open} ideas`} in it that you have not decided on ${open === 1 ? 'goes' : 'go'} too. ` : ''}Agents stop working on it. Jobs you approved go on. You can restore it from Deleted, below.` }),
        el('div', { class: 'scout-buttons' }, button('Delete this brain dump', key, () => press(key, () => api.deleteDump(n), 'Deleted. It is under Deleted, below.'), { danger: true }))) : null);
  }

  function deletedCard(dump) {
    const key = `dump:${dump.n}`;
    return el('li', { class: 'dump-idea', dataset: { key: `deleted:${dump.ref}` } },
      el('details', { class: 'fold' },
        el('summary', {}, el('span', { class: 'scout-task-title', text: dump.title }), tags([{ text: `deleted ${ago(dump.deleted_at, nowSeconds())}`, kind: 'quiet' }])),
        el('div', { class: 'scout-task-body' }, part('The words, as saved', el('pre', { class: 'dump-text', text: dump.text })))),
      el('div', { class: 'scout-buttons' }, button('Restore', key, () => press(key, () => api.restoreDump(dump.n), 'Restored, with its ideas.'))));
  }

  const titleOf = (text) => {
    const line = text.split('\n').find((one) => one.trim()).trim();
    return line.length > TITLE_CHARS ? `${line.slice(0, TITLE_CHARS - 1)}…` : line;
  };

  async function save() {
    const box = byId('dump-new');
    const text = box.value.trim();
    if (!text) return box.focus();
    await press('dump:new', () => api.saveDump({ title: titleOf(text), text }).then((answer) => { box.value = ''; return answer; }),
      (answer) => (answer.duplicate ? 'It is here already.' : 'Saved. An agent finds the ideas in it when a machine is free.'));
    return undefined;
  }

  /** A thought typed here, as it comes. */
  function writeOne() {
    return el('section', { class: 'dump-write', dataset: { key: 'write' } }, el('h2', { text: 'Write one down' }),
      el('textarea', { id: 'dump-new', rows: '4', maxlength: '20000', dataset: { key: 'dump-box' }, 'aria-label': 'What you thought of', placeholder: 'As it comes: what bothers you, what you would like to have, for which project' }),
      el('div', { class: 'scout-buttons' }, button('Save', 'dump:new', () => void save(), { primary: true })),
      el('p', { class: 'label', text: 'An agent finds the ideas in it and looks into each, reading only. Nothing is built before you approve an idea.' }),
      sendCommand ? el('details', { class: 'fold', dataset: { key: 'send' } }, el('summary', { class: 'label', text: 'Send one from a program, such as a voice recorder' }),
        el('p', { class: 'label' }, 'It needs a key that may send brain dumps, and nothing else. ', el('a', { class: 'link', href: '#keys', text: 'Make one' }), ', name it dumps, then:'), copyable(sendCommand)) : null);
  }

  function draw() {
    const lists = splitDumpIdeas(held.ideas);
    const count = lists.yours.length;
    byId('nav-lake-count').textContent = count ? String(count) : '';
    if (byId('lake').hidden) return;
    byId('lake-error').textContent = held.error || '';
    byId('lake-score').textContent = scoreWords(held.counts);
    const group = (title, items, card, { empty = '', folded = false } = {}) => {
      if (!items.length && !empty) return null;
      const rows = items.length ? el('ol', {}, items.map(card)) : el('p', { class: 'quiet', text: empty });
      return folded ? el('details', { class: 'fold', dataset: { key: title } }, el('summary', {}, el('h2', {}, title, ' ', el('span', { class: 'num', text: String(items.length) }))), rows)
        : el('section', { dataset: { key: title } }, el('h2', { text: title }), rows);
    };
    morphChildren(byId('lake-body'), [
      held.error ? null : writeOne(),
      group('Waiting on you', lists.yours, ideaCard, { empty: held.dumps.length ? 'Nothing waits on you.' : 'Nothing yet. What you save comes back here as ideas to decide on.' }),
      group('Being worked out', lists.working, ideaCard),
      group('Set aside by research', lists.aside, ideaCard, { folded: true }),
      group('Notes', lists.notes, ideaCard, { folded: true }),
      group('Decided', lists.decided, ideaCard, { folded: true }),
      group('Every brain dump', held.dumps, dumpCard),
      group('Deleted', held.deleted, deletedCard, { folded: true }),
    ].filter(Boolean));
  }

  return { load, draw, wasRead, queueItems, renderQueuePane, anyDump: () => held.dumps.length > 0 };
}
