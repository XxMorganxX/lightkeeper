// What each source says about a task, as the same two outlines wherever they appear: Today's
// pane, a job's page and the source pages (SPEC, The page).
//
// An outline is a heading, its points, and their sub-points. Depth is drawn (an indent and a
// rail), so the structure is seen before a word is read.
//
// Everything a source sends is untrusted text; it is shown through el(), as text.
import { el } from './dom.js';
import { whenLabel } from './format.js';
import { plural } from './today_words.js';
import { tags } from './tags.js';

// Where an evidence line comes from, in the order shown. `given` says whether a run gets it.
// Who said it is the source's word, so each label says so: a stranger can write in a public tracker.
const EVIDENCE_GROUPS = [
  { trust: 'owner', label: (source) => `${source} says you wrote this`, given: true },
  { trust: 'observed', label: (source) => `${source} says it was seen in a repo, not checked against today’s code`, given: true },
  { trust: 'derived', label: (source) => `Worked out by ${source}`, given: false },
];

/** "spec", "19 Nov": what kind of note it is and when it last changed, as far as either is known. */
function noteTags(entry, now) {
  return [entry.kind, entry.when ? whenLabel(entry.when, now) : ''].filter(Boolean);
}

function point(label, extra, body) {
  return el('li', {}, el('span', { class: 'point' }, label, extra || null), el('div', { class: 'sub' }, body));
}

function evidencePoint(task) {
  if (!task.evidence.length) return null;
  const groups = EVIDENCE_GROUPS.map((group) => ({ ...group, lines: task.evidence.filter((line) => line.trust === group.trust) })).filter((group) => group.lines.length);
  return el('li', {}, el('details', { class: 'fold' },
    el('summary', { class: 'point' }, 'Evidence', tags([plural(task.evidence.length, 'line', 'lines')])),
    el('ul', { class: 'sub outline' }, groups.map((group) => el('li', {},
      el('span', { class: 'point minor' }, group.label(task.source_name), group.given ? null : tags([{ text: 'not given to the agent', kind: 'held' }])),
      el('ul', { class: 'sub lines' }, group.lines.map((line) => el('li', { text: line.text }))))))));
}

const IDEA_POINTS = [['insight', 'The insight'], ['today', 'Today'], ['proposed', 'Proposed'], ['first_test', 'First test']];

const WEB_ADDRESS = /^https?:\/\//;

/** The task as its source describes it: outcome, why, done when, and the evidence behind it. */
export function taskSays(task) {
  const outcome = task.outcome.trim();
  const why = task.why.trim();
  return el('section', { class: 'says' },
    el('h3', {}, 'The task', tags([task.source_name, { text: task.own_ref, kind: 'ref' }])),
    el('ul', { class: 'outline' },
      outcome ? point('Outcome', null, el('p', { text: outcome })) : null,
      why ? point('Why it matters', null, el('p', { text: why })) : null,
      IDEA_POINTS.map(([part, label]) => (task.idea?.[part] ? point(label, null, el('p', { text: task.idea[part] })) : null)),
      task.done_when.length ? point('Done when', tags([String(task.done_when.length)]), el('ul', { class: 'checks' }, task.done_when.map((line) => el('li', { text: line })))) : null,
      evidencePoint(task)),
    outcome || why || task.done_when.length || task.evidence.length ? null : el('p', { class: 'quiet', text: 'The task says nothing more.' }),
    task.ref?.startsWith('followups:') && task.links?.[0] ? el('p', {}, el('a', { href: `#job=${encodeURIComponent(task.links[0])}`, text: 'Open the job it came from' })) : null,
    WEB_ADDRESS.test(task.url || '') ? el('p', {}, el('a', { href: task.url, target: '_blank', rel: 'noopener noreferrer', text: `Open it in ${task.source_name}` })) : null);
}

/**
 * The notes the task points to, and the plain fact that the run does not get them.
 */
export function readingSays(task, now) {
  if (!task.reading.length) {
    return el('section', { class: 'says' },
      el('h3', {}, 'Notes'),
      el('p', { class: 'quiet', text: 'The task points to no notes.' }));
  }
  return el('section', { class: 'says' },
    el('h3', {}, 'Notes', tags([plural(task.reading.length, 'note', 'notes')])),
    el('ul', { class: 'outline' }, task.reading.map((entry) => el('li', {},
      el('span', { class: 'point', title: entry.path }, entry.title, tags(noteTags(entry, now))),
      entry.why ? el('div', { class: 'sub' }, el('p', { text: entry.why })) : null))),
    el('p', { class: 'quiet', text: 'For you only. The agent is not given these notes.' }));
}
