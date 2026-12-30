// The Learnings page (SPEC, Learnings): what agents propose to remember, and on what grounds. It applies nothing.
// Every text was written by a model, so it goes through el() as text. The page holds its own data.
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';

export const STATES = [['new', 'New'], ['kept', 'Kept'], ['dismissed', 'Dismissed']];
export const SCOPES = { project: 'This project', kind: 'Projects of a kind', global: 'Every project', flow: 'Agent flow' };
export const BELONGS_IN = { project_instructions: "The project's CLAUDE.md or AGENTS.md", global_instructions: 'Your global CLAUDE.md', lightkeeper: "Lightkeeper's prompts or settings", code: 'A test, a script or a comment', unsure: 'The agent is not sure' };
const STEPS = { understand: 'Understanding a job', cross_check: 'Cross-checking a job', implement: 'Coding', verify: 'Verifying', code: 'Coding', fix: 'Repairing a merge',
  research: 'Research', plan_challenge: 'Challenging a plan', check: 'Checking a plan', scout: 'A scout', chooser: 'Choosing what scouts propose', discussion: 'A discussion',
  task_lake_sort: 'Sorting a brain dump', task_lake_research: 'Looking into an idea', task_lake_survey: 'Looking into a proposal' };
const VERBS = { new: [['Keep', 'keep'], ['Dismiss', 'dismiss']], kept: [['Dismiss', 'dismiss'], ['Back to new', 'reopen']], dismissed: [['Keep', 'keep'], ['Back to new', 'reopen']] };
const SAID = { keep: 'Kept. Nothing was applied.', dismiss: 'Dismissed.', reopen: 'Back among the new ones.' };
const NONE = { new: 'Nothing new. Agents add to this list as they finish their steps, and most steps teach nothing.', kept: 'You have kept none yet.', dismissed: 'You have dismissed none.' };

// The steps a scope can be held to, as config `learnings.settings.steps` of the service lists them.
export const SCOPE_STEPS = ['understand', 'cross_check', 'implement', 'verify', 'research', 'plan_challenge', 'check', 'learn'];

export const stepWords = (step) => STEPS[step] || step.replaceAll('_', ' ');

export function scopeWords({ scope, kind, step, confirmed }) {
  const where = scope === 'kind' && kind ? `${SCOPES.kind}: ${kind}` : SCOPES[scope] || scope;
  return `${where}${step ? `, ${stepWords(step).toLowerCase()}` : ''}${confirmed ? '' : ' (suggested)'}`;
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
  const held = { learnings: [], counts: {}, error: null, state: 'new', scope: '', step: '' };
  const busy = new Set();
  const picks = new Map(); // learning number -> the scope picked on the page and not yet sent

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
          one.seen > 1 && `Seen in ${one.seen} runs`]),
        one.suggest_global ? el('p', { class: 'quiet', text: `Seen in ${one.repos} repositories. Consider Every project.` }) : null,
        el('p', { class: 'quiet', text: `Would go in: ${BELONGS_IN[one.belongs_in] || one.belongs_in}` }),
        el('details', { dataset: { key: `${key}:why` } }, el('summary', { text: 'What it is based on' }),
          el('ul', { class: 'learning-sightings' }, one.sightings.map(sighting)),
          older > 0 ? el('p', { class: 'quiet', text: `And ${older} earlier.` }) : null),
        one.state === 'dismissed' ? null : scopeFields(one),
        one.state === 'kept' && moved(one) ? button(one, 'Save where it holds', 'keep') : null),
      el('div', { class: 'learning-buttons' }, VERBS[one.state].map(([text, verb]) => button(one, text, verb))));
  }

  function draw() {
    const { learnings, counts, error, state, scope, step } = held;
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
      shown.length ? el('ul', { class: 'learning-list', dataset: { key: 'learning-list' } }, shown.map(row)) : null,
      !shown.length && !error ? el('p', { class: 'quiet', dataset: { key: 'learnings-none' }, text: nothing }) : null,
      counts[state] > inState ? el('p', { class: 'quiet', dataset: { key: 'learnings-more' }, text: `The latest ${inState} of ${counts[state]} are read here.` }) : null,
    ].filter(Boolean));
  }

  return { load, draw };
}
