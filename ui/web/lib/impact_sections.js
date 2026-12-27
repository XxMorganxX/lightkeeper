// Change & impact, visual first: what one run's sections and texts are. Pure, so
// the rule (3 to 5 sections, then at most three texts) is tested without a page.
//
// Every fact here comes from the stored report. The research model supplies short labelled
// lines inside `explanation`; the page draws the graphics itself (impact_figures.js), so the
// model's text is only ever shown as text.
import { ticketWords } from './plan_view.js';
import { countWord } from './today_words.js';

export const MIN_SECTIONS = 3;
export const MAX_SECTIONS = 5;

const IMPACT = /(?:^|\r?\n)[ \t]*\**Impact\**[ \t]*:\**[ \t]*/i;
const LABELS = { today: 'Today', after: 'After', audience: 'Who notices' };

const capital = (words) => words.charAt(0).toUpperCase() + words.slice(1);

/** `{change, impact, today, after, audience}`: the explanation with its labelled lines read out. */
export function impactFacts(explanation) {
  const whole = typeof explanation === 'string' ? explanation : '';
  const match = IMPACT.exec(whole);
  const facts = { change: '', impact: match ? whole.slice(match.index + match[0].length).trim() : '', today: '', after: '', audience: '' };
  let head = match ? whole.slice(0, match.index) : whole;
  for (const [key, label] of Object.entries(LABELS)) {
    const line = new RegExp('(?:^|\\r?\\n)[ \\t]*\\**' + label + '\\**[ \\t]*:\\**[ \\t]*([^\\r\\n]*)', 'i').exec(head);
    if (!line) continue;
    facts[key] = line[1].trim();
    head = head.slice(0, line.index) + head.slice(line.index + line[0].length);
  }
  facts.change = head.trim();
  return facts;
}

/**
 * The run's graphics, in the order shown. Reach, tasks and checks are always there, so an older
 * report has three; the diagram and who notices need the model's labelled lines.
 */
export function impactSections(block) {
  const { today, after, audience } = impactFacts(block.explanation);
  const tasks = block.tickets.length;
  const checks = block.doneWhen.length;
  return [
    today && after ? { kind: 'shift', label: 'Today and after', today, after } : null,
    audience ? { kind: 'audience', label: 'Who notices', text: audience } : null,
    { kind: 'reach', level: block.blast ? block.blast.level : 'unknown',
      label: block.blast ? block.blast.word : 'Reach not stated',
      text: block.blast ? block.blast.why : 'This report does not say how far the change reaches.' },
    { kind: 'tasks', count: tasks,
      label: capital(tasks === 1 ? 'one task' : countWord(tasks) + ' tasks') + ', one change',
      items: block.tickets.map(ticketWords) },
    { kind: 'checks', count: checks,
      label: checks ? capital(countWord(checks)) + (checks === 1 ? ' check' : ' checks') + ' before it is done' : 'No checks stated',
      items: block.doneWhen },
  ].filter(Boolean).slice(0, MAX_SECTIONS);
}

/** The texts under the graphics, at most three. One the report did not write is left out. */
export function impactTexts(block) {
  const { change, impact } = impactFacts(block.explanation);
  return [['What changes', change], ['Impact', impact], ['What could go wrong', block.risk]]
    .filter(([, text]) => text).map(([name, text]) => ({ name, text }));
}
