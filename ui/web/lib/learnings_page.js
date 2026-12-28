// The Learnings page (SPEC, Learnings): what agents propose to remember, and on what grounds. It applies nothing.
// Every text was written by a model, so it goes through el() as text. The page holds its own data.
import { whyNotRead } from './api.js';
import { byId, el } from './dom.js';
import { ago, nowSeconds, repoName } from './format.js';
import { morphChildren } from './reconcile.js';
import { tags } from './tags.js';

export const STATES = [['new', 'New'], ['kept', 'Kept'], ['dismissed', 'Dismissed']];
export const APPLIES_TO = { this_project: 'This project', lightkeeper: 'Lightkeeper itself', other_projects: 'Other projects', every_project: 'Every project' };
export const BELONGS_IN = { project_instructions: "The project's CLAUDE.md or AGENTS.md", global_instructions: 'Your global CLAUDE.md', lightkeeper: "Lightkeeper's prompts or settings", code: 'A test, a script or a comment', unsure: 'The agent is not sure' };
const STEPS = { understand: 'Understanding a job', cross_check: 'Cross-checking a job', implement: 'Coding', verify: 'Verifying', code: 'Coding', fix: 'Repairing a merge',
  research: 'Research', plan_challenge: 'Challenging a plan', check: 'Checking a plan', scout: 'A scout', chooser: 'Choosing what scouts propose', discussion: 'A discussion',
  task_lake_sort: 'Sorting a brain dump', task_lake_research: 'Looking into an idea', task_lake_survey: 'Looking into a proposal' };
const VERBS = { new: [['Keep', 'keep'], ['Dismiss', 'dismiss']], kept: [['Dismiss', 'dismiss'], ['Back to new', 'reopen']], dismissed: [['Keep', 'keep'], ['Back to new', 'reopen']] };
const SAID = { keep: 'Kept. Nothing was applied.', dismiss: 'Dismissed.', reopen: 'Back among the new ones.' };
const NONE = { new: 'Nothing new. Agents add to this list as they finish their steps, and most steps teach nothing.', kept: 'You have kept none yet.', dismissed: 'You have dismissed none.' };

export const stepWords = (step) => STEPS[step] || step.replaceAll('_', ' ');

/** The learnings one tab and one filter show, those that most sessions proposed first. */
export const shownOf = (learnings, state, appliesTo) => learnings
  .filter((one) => one.state === state && (!appliesTo || one.applies_to === appliesTo))
  .sort((a, b) => b.seen - a.seen || b.last_at - a.last_at);

/**
 * @param {object} options
 * @param {object} options.api The page's API calls.
 * @param {(text: string) => void} options.toast
 * @param {(err: Error) => void} options.onError
 */
export function createLearnings({ api, toast, onError }) {
  const held = { learnings: [], counts: {}, error: null, state: 'new', appliesTo: '' };
  const busy = new Set();

  async function load() {
    try {
      Object.assign(held, await api.learnings(), { error: null });
    } catch (err) {
      held.error = whyNotRead(err);
      if (err.status !== 404) onError(err);
    }
    draw();
  }

  async function decide(n, verb) {
    if (busy.has(n)) return;
    busy.add(n);
    draw();
    try {
      await api.decideLearning(n, verb);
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

  // A redraw keeps a button's first listener (lib/reconcile.js), so each is keyed by what it does to what.
  function row(one) {
    const key = `learning:${one.n}`;
    const older = one.seen - one.sightings.length;
    return el('li', { class: 'learning', dataset: { key } },
      el('div', {},
        el('p', { class: 'learning-text', text: one.learning }),
        tags([{ text: one.ref, kind: 'ref' }, APPLIES_TO[one.applies_to] || one.applies_to, one.repo && { text: repoName(one.repo), kind: 'code', title: one.repo },
          one.seen > 1 && `Proposed ${one.seen} times`]),
        el('p', { class: 'quiet', text: `Would go in: ${BELONGS_IN[one.belongs_in] || one.belongs_in}` }),
        el('details', { dataset: { key: `${key}:why` } }, el('summary', { text: 'What it is based on' }),
          el('ul', { class: 'learning-sightings' }, one.sightings.map(sighting)),
          older > 0 ? el('p', { class: 'quiet', text: `And ${older} earlier.` }) : null)),
      el('div', { class: 'learning-buttons' }, VERBS[one.state].map(([text, verb]) => el('button', { type: 'button', class: 'button small', text,
        'aria-label': `${text}: ${one.ref}`, dataset: { key: `${verb}:${one.n}` }, disabled: busy.has(one.n), on: { click: () => void decide(one.n, verb) } }))));
  }

  function draw() {
    const { learnings, counts, error, state, appliesTo } = held;
    byId('nav-learnings-count').textContent = counts.new ? String(counts.new) : '';
    byId('learnings-error').textContent = error || '';
    morphChildren(byId('learnings-states'), STATES.map(([key, label]) => el('button', { type: 'button', 'aria-pressed': String(key === state), dataset: { key: `state:${key}` },
      on: { click: () => show({ state: key }) } }, label, ' ', el('span', { text: String(counts[key] || 0) }))));
    morphChildren(byId('learnings-filter'), [el('div', { class: 'learning-filter', role: 'group', 'aria-label': 'What they apply to', dataset: { key: 'filter' } },
      [['', 'All'], ...Object.entries(APPLIES_TO)].map(([key, label]) => el('button', { type: 'button', class: 'button small', text: label, 'aria-pressed': String(key === appliesTo),
        dataset: { key: `applies:${key}` }, on: { click: () => show({ appliesTo: key }) } })))]);
    const shown = shownOf(learnings, state, appliesTo);
    const inState = learnings.filter((one) => one.state === state).length;
    const nothing = appliesTo && inState ? 'None of these apply there.' : NONE[state];
    morphChildren(byId('learnings-body'), [
      shown.length ? el('ul', { class: 'learning-list', dataset: { key: 'learning-list' } }, shown.map(row)) : null,
      !shown.length && !error ? el('p', { class: 'quiet', dataset: { key: 'learnings-none' }, text: nothing }) : null,
      counts[state] > inState ? el('p', { class: 'quiet', dataset: { key: 'learnings-more' }, text: `The latest ${inState} of ${counts[state]} are read here.` }) : null,
    ].filter(Boolean));
  }

  return { load, draw };
}
