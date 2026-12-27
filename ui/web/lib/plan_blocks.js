// A research job's plan as the page draws it (SPEC, The page; Research, plans and checks): the summary, each
// block in order, then what was left out. Built from lib/plan_view.js's view data, in the same
// outline style as what a source says about a task (lib/context_blocks.js).
//
// All of it is the model's text and untrusted: the summary and work orders go through
// markdownView, everything else through el() as text.
import { el } from './dom.js';
import { planChoices, planBrief, todoList } from './plan_versions.js';
import { tags } from './tags.js';
import { plural } from './today_words.js';
import { markdownView } from './markdown_view.js';

/** A task named by its title, its handle second; the handle alone only when the title is unknown. */
export function ticketLine(ticket) {
  if (!ticket.title) {
    return el('li', { class: 'ticket' }, el('span', { class: 'ticket-title quiet', text: 'A task that is no longer listed' }), tags([{ text: ticket.handle, kind: 'ref', title: ticket.ref }]));
  }
  return el('li', { class: 'ticket' }, el('span', { class: 'ticket-title', text: ticket.title }), tags([{ text: ticket.handle, kind: 'ref', title: ticket.ref }]));
}

function point(label, extra, body) {
  return el('li', {}, el('span', { class: 'point' }, label, extra || null), el('div', { class: 'sub' }, body));
}

function blockCard(block) {
  const reach = block.blast?.level || 'unknown';
  return el('li', { class: 'plan-block', dataset: { key: 'block:' + block.number } },
    el('details', { class: 'run' },
      el('summary', { class: 'plan-block-head' },
        el('span', { class: 'plan-block-number', text: String(block.number) }),
        el('span', { class: 'run-title', text: block.title }),
        el('span', { class: 'reach', dataset: { reach }, title: block.blast?.why || 'No reach estimate in this report' },
          el('i', { 'aria-hidden': 'true' }), block.blast?.word || 'Unknown reach')),
      runBody(block)));
}

function runBody(block) {
  return el('div', { class: 'run-body' },
    block.sizeWord ? tags([block.sizeWord + ' change']) : null,
    block.explanation ? el('p', { class: 'plan-explain', text: block.explanation }) : null,
    el('ul', { class: 'outline' },
      point('Finishes', tags([plural(block.tickets.length, 'task', 'tasks')]), el('ul', { class: 'tickets' }, block.tickets.map(ticketLine))),
      // Blast radius is told in words; the list of components it touches stays in the
      // report and the work order, and the card does not list it.
      block.blast ? point('Reach', tags([{ text: block.blast.word, kind: 'quiet', title: 'Blast radius' }]), block.blast.why ? el('p', { text: block.blast.why }) : null) : null,
      block.leavesAlone ? point('Leaves alone', null, el('p', { text: block.leavesAlone })) : null,
      block.todo.length ? point('To-do', tags([String(block.todo.length)]), el('ol', { class: 'todo-list' }, block.todo.map((line) => el('li', { text: line })))) : null,
      block.doneWhen.length ? point('Success criteria', tags([String(block.doneWhen.length)]), el('ul', { class: 'checks' }, block.doneWhen.map((line) => el('li', { text: line })))) : null,
      block.risk ? point('Risk', null, el('p', { text: block.risk })) : null,
      block.workOrder ? el('li', {}, el('details', { class: 'fold' },
        el('summary', { class: 'point' }, 'Work order', tags([{ text: 'what the agent is told', kind: 'quiet' }])),
        el('div', { class: 'sub' }, markdownView(block.workOrder, { exact: true })))) : null));
}

/**
 * The whole plan, as sections for a pane or a job page.
 * @param {object} view From planView().
 */
export function planSays(view, { compact = false, approved = false, map = null, choose = null } = {}) {
  if (view.declined) return declinedSays(view);
  const { lead, why } = planBrief(view);
  const shortened = compact && (lead !== view.summary || lead.length > 200);
  const intro = lead.length > 200 ? lead.slice(0, 197).replace(/\s+\S*$/, '') + '…' : lead;
  const sections = [
    el('section', { class: 'says plan-summary' },
      view.summary ? markdownView(shortened ? intro : view.summary) : el('p', { class: 'quiet', text: 'No summary provided.' }),
      todoList(view.todo, 'Plan to-do')),
    choose ? planChoices(choose) : null,
    map || el('section', { class: 'says run-list' },
      el('h3', {}, approved ? 'Approved runs' : 'Proposed runs', tags([String(view.blockCount)])),
      el('ol', { class: 'plan-blocks' }, view.blocks.map(blockCard))),
  ];
  if (shortened) sections.push(el('details', { class: 'fold more' },
    el('summary', {}, why ? 'Why these tasks belong together' : 'Research findings'),
    markdownView(why || view.summary),
    why ? el('details', { class: 'fold findings' }, el('summary', {}, 'Full research findings'), markdownView(view.summary)) : null));
  if (view.leftOut.length) sections.push(el('details', { class: 'fold more' },
    el('summary', {}, 'Excluded tasks', tags([String(view.leftOut.length)])),
    leftOutSays(view.leftOut, 'Why these stay separate')));
  return sections.filter(Boolean);
}

export function leftOutSays(leftOut, heading) {
  return el('section', { class: 'says' },
    el('h3', {}, heading, tags([plural(leftOut.length, 'task', 'tasks')])),
    el('ul', { class: 'outline' }, leftOut.map((item) => el('li', {},
      el('span', { class: 'point' }, item.title || 'A task that is no longer listed', tags([{ text: item.handle, kind: 'ref', title: item.ref }])),
      item.why ? el('div', { class: 'sub' }, el('p', { text: item.why })) : null))));
}

/** A research run that said no: why the tasks stay separate. Nothing here can be approved. */
function declinedSays(view) {
  const sections = [el('section', { class: 'says plan-summary' },
    el('h3', {}, 'Kept separate', tags([{ text: 'no plan', kind: 'quiet' }])),
    el('p', { text: view.reason || 'The report gives no reason.' }),
    view.summary ? markdownView(view.summary) : null,
    el('p', { class: 'quiet', text: 'Research chose not to combine these tasks. Each one waits on its own; this set is not researched again unless its tasks change.' }))];
  if (view.leftOut.length) sections.push(leftOutSays(view.leftOut, 'Each task'));
  return sections.filter(Boolean);
}

/** Where a block's coding job came from (lib/research_view.js blockOrigin), for its page and pane. */
export function blockOriginSays(origin) {
  return el('section', { class: 'says' },
    el('h3', {}, 'From a plan', tags([origin.block ? `block ${origin.block}` : null])),
    el('p', {}, origin.block ? `Block ${origin.block} of ` : 'A block of ',
      el('a', { href: `#job=${origin.parentId}`, text: origin.parentTitle || `the plan of ${origin.parentId}` }), '.'),
    origin.tickets.length
      ? el('ul', { class: 'outline' }, el('li', {},
        el('span', { class: 'point' }, 'The tasks it is for', tags([plural(origin.tickets.length, 'task', 'tasks')])),
        el('div', { class: 'sub' }, el('ul', { class: 'tickets' }, origin.tickets.map(ticketLine)))))
      : null);
}
