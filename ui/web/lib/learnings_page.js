// The Learnings page (SPEC, Learnings): what agents propose to remember, and on what grounds. It gives none to a
// session. What a kept one can lead to is a held job that writes it into its repository, or text to copy.
// Every text was written by a model, so it goes through el() as text. The page holds its own data.
import { whyNotRead } from './api.js';
import { copyable } from './copyable.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';

export const STATES = [['new', 'New'], ['kept', 'Kept'], ['dismissed', 'Dismissed']];
export const SCOPES = { project: 'This project', kind: 'Projects of a kind', global: 'Every project', flow: 'Agent flow' };
const RELATIONS = { same: 'may say the same thing', contradicts: 'may contradict each other', replaces: 'may be out of date beside the first' };
// A job made from a learning that ended this way left nothing behind, so another may be made.
const DEAD = ['failed', 'rejected', 'cancelled'];
export const BELONGS_IN = { project_instructions: "The project's CLAUDE.md or AGENTS.md", global_instructions: 'Your global CLAUDE.md', lightkeeper: "Lightkeeper's prompts or settings", code: 'A test, a script or a comment', unsure: 'The agent is not sure' };
const STEPS = { understand: 'Understanding a job', cross_check: 'Cross-checking a job', implement: 'Coding', verify: 'Verifying', finalize: 'The last checks', learn: 'Looking back over a run', baseline: 'Checking the base commit', code: 'Coding', fix: 'Repairing a merge',
  research: 'Research', plan_challenge: 'Challenging a plan', check: 'Checking a plan', scout: 'A scout', chooser: 'Choosing what scouts propose', discussion: 'A discussion',
  task_lake_sort: 'Sorting a brain dump', task_lake_research: 'Looking into an idea', task_lake_survey: 'Looking into a proposal' };
const VERBS = { new: [['Keep', 'keep'], ['Dismiss', 'dismiss']], kept: [['Dismiss', 'dismiss'], ['Back to new', 'reopen']], dismissed: [['Keep', 'keep'], ['Back to new', 'reopen']] };
const SAID = { keep: 'Kept. No session is given it.', dismiss: 'Dismissed.', reopen: 'Back among the new ones.' };
const NONE = { new: 'Nothing new. Agents add to this list as they finish their steps, and most steps teach nothing.', kept: 'You have kept none yet.', dismissed: 'You have dismissed none.' };

// The steps a scope can be held to, as config `learnings.settings.steps` of the service lists them.
export const SCOPE_STEPS = ['understand', 'cross_check', 'implement', 'verify', 'research', 'plan_challenge', 'check', 'learn'];

export const stepWords = (step) => STEPS[step] || step.replaceAll('_', ' ');

export function scopeWords({ scope, kind, step, confirmed }) {
  const where = scope === 'kind' && kind ? `${SCOPES.kind}: ${kind}` : SCOPES[scope] || scope;
  return `${where}${step ? `, ${stepWords(step).toLowerCase()}` : ''}${confirmed ? '' : ' (suggested)'}`;
}

/**
 * For a learning that is no one repository's: `{text, where}`, the line to copy and where it would go. The page writes
 * no setting.
 */
export function copyOf({ learning, scope: { scope, kind, step } }) {
  const text = scope === 'kind' && kind ? `In ${kind} projects: ${learning}` : learning;
  const research = step === 'research' || step === 'plan_challenge';
  if (step && step !== 'implement' && !research) return { text, where: "No setting reaches this step. It would be a change to Lightkeeper's own prompts." };
  const setting = research ? 'prompts.research.append' : 'prompts.coding.append';
  const limit = scope !== 'kind' ? '' : ` A setting cannot be limited to a kind, so ${kind ? 'the line names it' : 'name it above and the line will say it'}.`;
  return { text, where: `It would go in the prompts section of your settings.json, as ${setting}.${limit} Put nothing private in it: an agent may repeat it.` };
}

/** The learnings one tab and the filters show, those that most runs met first. */
export const shownOf = (learnings, state, scope, step) => learnings
  .filter((one) => one.state === state && (!scope || one.scope.scope === scope) && (!step || one.scope.step === step))
  .sort((a, b) => b.seen - a.seen || b.last_at - a.last_at);

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 */
export function createLearnings({ api, toast, onError }) {
  const held = { learnings: [], counts: {}, suggestions: [], error: null, state: 'new', scope: '', step: '' };
  const busy = new Set();
  const picks = new Map(); // learning number -> the scope picked on the page and not yet sent
  const drafts = new Map(); // learning number -> the order being read and changed

  const pickOf = (one) => picks.get(one.n) || { scope: one.scope.scope, kind: one.scope.kind || '', step: one.scope.step || '' };
  const change = (one, field, value) => {
    picks.set(one.n, { ...pickOf(one), [field]: value });
    draw();
  };

  async function load() {
    try {
      Object.assign(held, await api.learnings(), { error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  async function decide(one, verb) {
    const { n } = one;
    if (busy.has(n)) return;
    let body;
    if (verb === 'keep') {
      const pick = pickOf(held.learnings.find((item) => item.n === n) || one);
      const kind = pick.scope === 'kind' ? pick.kind.trim() : '';
      if (pick.scope === 'kind' && !kind) return toast('Name the kind of project first.');
      body = { scope: pick.scope, kind: kind || null, step: pick.step || null };
    }
    busy.add(n);
    draw();
    try {
      await api.decideLearning(n, verb, body);
      picks.delete(n);
      toast(SAID[verb]);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    await load();
    busy.delete(n);
    draw();
  }

  async function act(one, work, said) {
    if (busy.has(one.n)) return;
    busy.add(one.n);
    draw();
    try {
      await work();
      if (said) toast(said);
    } catch (err) {
      onError(err);
      toast(err.plain || String(err));
    }
    busy.delete(one.n);
    draw();
  }

  const judge = (group, verb, said) => act({ n: `group:${group}` }, async () => {
    await api.judgeLearningGroup(group, verb);
    await load();
  }, said);

  const openDraft = (one) => act(one, async () => { drafts.set(one.n, (await api.learningTask(one.n))); });
  const makeTask = (one) => act(one, async () => {
    await api.makeLearningTask(one.n, drafts.get(one.n).prompt);
    drafts.delete(one.n);
    await load();
  }, 'Held. Nothing starts until you start it.');

  const show = (change) => { Object.assign(held, change); draw(); };

  // Only a job has a page of its own to open.
  const source = (subject) => (/^jb_[0-9a-f]{12}$/.test(subject) ? el('a', { href: `#job=${subject}`, text: 'Open the job' }) : null);

  function sighting(one, index) {
    return el('li', { dataset: { key: `sighting:${index}:${one.at}` } },
      el('p', { text: one.evidence }),
      el('p', { class: 'quiet' }, [stepWords(one.step), one.repo && repoName(one.repo), one.machine, ago(one.at, nowSeconds())].filter(Boolean).join(', '), ' ', source(one.subject)));
  }

  const options = (entries, picked) => entries.map(([value, text]) => el('option', { value, selected: value === picked, text }));

  /** Where it holds: the agent's suggestion until the owner says, and theirs to change. */
  function scopeFields(one) {
    const pick = pickOf(one);
    const key = `scope:${one.n}`;
    const select = (name, label, entries, field) => el('select', { 'aria-label': label, dataset: { key: `${key}:${field}` },
      on: { change: (event) => change(one, field, event.target.value) } }, options(entries, pick[field]));
    return el('div', { class: 'learning-scope', dataset: { key } },
      select('scope', `Where ${one.ref} holds`, Object.entries(SCOPES), 'scope'),
      pick.scope === 'kind' ? el('input', { type: 'text', maxlength: 80, value: pick.kind, placeholder: 'Which kind of project?',
        'aria-label': `Kind of project for ${one.ref}`, dataset: { key: `${key}:kind` }, on: { input: (event) => change(one, 'kind', event.target.value) } }) : null,
      select('step', `Step for ${one.ref}`, [['', 'Any step'], ...SCOPE_STEPS.map((step) => [step, stepWords(step)])], 'step'));
  }

  const moved = (one) => picks.has(one.n) && JSON.stringify(picks.get(one.n)) !== JSON.stringify({ scope: one.scope.scope, kind: one.scope.kind || '', step: one.scope.step || '' });

  const press = (one, text, name, run) => el('button', { type: 'button', class: 'button small', text, 'aria-label': `${text}: ${one.ref}`,
    dataset: { key: `${name}:${one.n}` }, disabled: busy.has(one.n), on: { click: () => void run(one) } });

  /** What a kept one can lead to. A new or dismissed one leads nowhere. */
  function next(one) {
    const { scope } = one;
    if (one.state !== 'kept' || !scope.confirmed) return null;
    const key = `next:${one.n}`;
    if (scope.scope !== 'project') {
      const { text, where } = copyOf(one);
      return el('div', { class: 'learning-next', dataset: { key: `${key}:copy` } }, el('p', { class: 'quiet', text: where }), copyable(text, `the text of ${one.ref}`));
    }
    const task = one.task && el('p', { class: 'quiet', dataset: { key: `${key}:task` } }, `A task was made from this: ${one.task.status.replaceAll('_', ' ')}. `,
      el('a', { href: `#job=${one.task.job}`, text: 'Open the task' }));
    const offered = one.repo && (!one.task || DEAD.includes(one.task.status));
    const draft = drafts.get(one.n);
    if (!offered || !draft) {
      return el('div', { class: 'learning-next', dataset: { key } }, task, offered ? press(one, 'Make a task from this', 'draft', openDraft) : null);
    }
    const box = el('textarea', { rows: 10, 'aria-label': `The order for ${one.ref}`, dataset: { key: `${key}:box` },
      on: { input: (event) => { drafts.set(one.n, { ...drafts.get(one.n), prompt: event.target.value }); } } });
    box.value = draft.prompt;
    return el('div', { class: 'learning-next', dataset: { key: `${key}:draft` } }, task,
      el('p', { class: 'quiet', text: `A job for ${repoName(draft.repo)}, held until you start it. You read and accept what it changes as with any job. The evidence is left out, because it can hold private detail: add what the agent needs yourself.` }),
      box,
      el('div', { class: 'learning-buttons' }, press(one, 'Create held task', 'make', makeTask),
        press(one, 'Cancel', 'undraft', () => { drafts.delete(one.n); draw(); })));
  }

  const groupButton = (n, text, verb, label, said) => el('button', { type: 'button', class: 'button small', text, 'aria-label': label,
    dataset: { key: `group:${n}:${verb}` }, disabled: busy.has(`group:${n}`), on: { click: () => void judge(n, verb, said) } });

  /** What the pass suggests. Nothing changes until the owner says. */
  function suggestion(group) {
    const refs = group.learnings.map((one) => one.ref);
    const named = `${refs.slice(0, -1).join(', ')} and ${refs.at(-1)}`;
    return el('li', { class: 'learning', dataset: { key: `suggested:${group.n}` } },
      el('div', {},
        el('p', { class: 'learning-text', text: `${named} ${RELATIONS[group.relation] || group.relation}.` }),
        el('ul', { class: 'learning-sightings' }, group.learnings.map((one) => el('li', { dataset: { key: `of:${group.n}:${one.n}` } },
          el('p', { text: one.learning }), el('p', { class: 'quiet', text: `${one.ref}, ${one.state}` }))))),
      el('div', { class: 'learning-buttons' }, groupButton(group.n, 'Confirm', 'confirm', `Confirm: ${named}`, 'Confirmed.'),
        groupButton(group.n, 'Decline', 'decline', `Decline: ${named}`, 'Declined. It is not suggested again.')));
  }

  /** The ones confirmed to say what this row says. */
  const also = (one) => (one.also?.length ? el('details', { dataset: { key: `learning:${one.n}:also` } }, el('summary', { text: `Also said as ${one.also.map((other) => other.ref).join(', ')}` }),
    el('ul', { class: 'learning-sightings' }, one.also.map((other) => el('li', { dataset: { key: `also:${other.n}` } }, el('p', { text: other.learning }),
      groupButton(other.group, 'Split apart', 'decline', `Split apart: ${one.ref} and ${other.ref}`, 'Split apart.'))))) : null);

  const button = (one, text, verb) => el('button', { type: 'button', class: 'button small', text, 'aria-label': `${text}: ${one.ref}`,
    dataset: { key: `${verb}:${one.n}` }, disabled: busy.has(one.n), on: { click: () => void decide(one, verb) } });

  // A redraw keeps a button's first listener (lib/reconcile.js), so each is keyed by what it does to what.
  function row(one) {
    const key = `learning:${one.n}`;
    const older = one.proposed - one.sightings.length;
    return el('li', { class: 'learning', dataset: { key } },
      el('div', {},
        el('p', { class: 'learning-text', text: one.learning }),
        tags([{ text: one.ref, kind: 'ref' }, scopeWords(one.scope), one.repo && { text: repoName(one.repo), kind: 'code', title: one.repo },
          one.seen > 1 && `Seen in ${one.seen} runs`,
          one.contradicts?.length && `Contradicts ${one.contradicts.join(', ')}`,
          one.replaced_by?.length && `Replaced by ${one.replaced_by.join(', ')}`]),
        one.suggest_global ? el('p', { class: 'quiet', text: `Seen in ${one.repos} repositories. Consider Every project.` }) : null,
        el('p', { class: 'quiet', text: `Would go in: ${BELONGS_IN[one.belongs_in] || one.belongs_in}` }),
        el('details', { dataset: { key: `${key}:why` } }, el('summary', { text: 'What it is based on' }),
          el('ul', { class: 'learning-sightings' }, one.sightings.map(sighting)),
          older > 0 ? el('p', { class: 'quiet', text: `And ${older} earlier.` }) : null),
        also(one),
        one.state === 'dismissed' ? null : scopeFields(one),
        one.state === 'kept' && moved(one) ? button(one, 'Save where it holds', 'keep') : null,
        next(one)),
      el('div', { class: 'learning-buttons' }, VERBS[one.state].map(([text, verb]) => button(one, text, verb))));
  }

  function draw() {
    const { learnings, counts, suggestions, error, state, scope, step } = held;
    byId('nav-learnings-count').textContent = counts.new ? String(counts.new) : '';
    byId('learnings-error').textContent = error || '';
    morphChildren(byId('learnings-states'), STATES.map(([key, label]) => el('button', { type: 'button', 'aria-pressed': String(key === state), dataset: { key: `state:${key}` },
      on: { click: () => show({ state: key }) } }, label, ' ', el('span', { text: String(counts[key] || 0) }))));
    const steps = SCOPE_STEPS.filter((one) => one === step || learnings.some((item) => item.scope.step === one));
    morphChildren(byId('learnings-filter'), [el('div', { class: 'learning-filter', role: 'group', 'aria-label': 'Where they hold', dataset: { key: 'filter' } },
      [['', 'All'], ...Object.entries(SCOPES)].map(([key, label]) => el('button', { type: 'button', class: 'button small', text: label, 'aria-pressed': String(key === scope),
        dataset: { key: `applies:${key}` }, on: { click: () => show({ scope: key }) } })),
      steps.length ? el('select', { 'aria-label': 'Step', dataset: { key: 'filter-step' }, on: { change: (event) => show({ step: event.target.value }) } },
        options([['', 'Any step'], ...steps.map((one) => [one, stepWords(one)])], step)) : null)]);
    const shown = shownOf(learnings, state, scope, step);
    const inState = learnings.filter((one) => one.state === state).length;
    const nothing = (scope || step) && inState ? 'None of these apply there.' : NONE[state];
    morphChildren(byId('learnings-body'), [
      suggestions?.length ? el('ul', { class: 'learning-list learning-suggested', 'aria-label': 'Suggested groups', dataset: { key: 'suggested' } }, suggestions.map(suggestion)) : null,
      shown.length ? el('ul', { class: 'learning-list', dataset: { key: 'learning-list' } }, shown.map(row)) : null,
      !shown.length && !error ? el('p', { class: 'quiet', dataset: { key: 'learnings-none' }, text: nothing }) : null,
      counts[state] > inState ? el('p', { class: 'quiet', dataset: { key: 'learnings-more' }, text: `The latest ${inState} of ${counts[state]} are read here.` }) : null,
    ].filter(Boolean));
  }

  return { load, draw, waiting: () => held.counts.new || 0 };
}
