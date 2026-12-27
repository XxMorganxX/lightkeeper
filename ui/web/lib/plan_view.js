// A research job's report (SPEC, Research, plans and checks) turned into what the page shows: the summary, each
// block in the plan's order, and what was left out. A task is named by its title from the
// source, with its handle second, so a ticket ID never stands alone when the title is known.
//
// Everything in a report is the model's text and untrusted: this only arranges it. The page
// shows it through el() (text nodes, visible escapes) and markdownView, never as HTML.
import { ownRef } from './task_links.js';
import { countWord } from './today_words.js';

const SIZE_WORDS = { small: 'Small', medium: 'Medium', large: 'Large' };
// Blast radius in words: how far a block's change reaches, said, not listed.
const BLAST_WORDS = { narrow: 'Narrow reach', moderate: 'Moderate reach', broad: 'Broad reach' };

/** `{level, word, why}`, or null for an old report without one or a level the page does not know. */
function blastOf(value) {
  if (!value || typeof value !== 'object' || !Object.hasOwn(BLAST_WORDS, value.level)) return null;
  return { level: value.level, word: BLAST_WORDS[value.level], why: text(value.why) };
}

function text(value) {
  return typeof value === 'string' ? value : '';
}

function list(value) {
  return Array.isArray(value) ? value : [];
}

// Top-level steps. A report stored before them has none, and shows none.
function steps(value) {
  return list(value).map(text).filter((line) => line.trim());
}

/**
 * One cited task: `{ref, handle, title}`. `handle` is the source's own (`ITEM-12`); `title` is
 * null when the service does not list the task (any more).
 */
export function ticketLabel(ref, tasks) {
  const full = text(ref);
  const task = list(tasks).find((one) => one.ref === full);
  return { ref: full, handle: ownRef(full), title: task && task.title ? String(task.title) : null };
}

/** A ticket in one line of words: its title, or, when unknown, saying so with the handle second. */
export function ticketWords(ticket) {
  return ticket.title ? ticket.title : `a task that is no longer listed (${ticket.handle})`;
}

/** The toast after Approve plan. */
export function approvedWords(queued) {
  return `Plan approved: ${queued === 1 ? 'one coding job queued.' : `${countWord(queued)} coding jobs queued, one per block.`}`;
}

/**
 * @param {object} report The stored report (`GET /v1/jobs/{id}/research_report` → `.report`).
 * @param {{tasks: object[]}} context The sources' tasks, to name tickets.
 */
export function planView(report, { tasks = [] } = {}) {
  const safe = report && typeof report === 'object' ? report : {};
  const blocks = list(safe.blocks).filter((block) => block && typeof block === 'object').map((block, index) => ({
    number: index + 1,
    title: text(block.title),
    explanation: text(block.explanation),
    tickets: list(block.tickets).map((ref) => ticketLabel(ref, tasks)),
    touches: list(block.touches).map(text).filter(Boolean),
    leavesAlone: text(block.leaves_alone),
    doneWhen: list(block.done_when).map(text).filter(Boolean),
    size: text(block.size),
    sizeWord: SIZE_WORDS[block.size] || text(block.size),
    risk: text(block.risk),
    blast: blastOf(block.blast_radius),
    workOrder: text(block.work_order),
    todo: steps(block.todo),
  }));
  const leftOut = list(safe.left_out).filter((item) => item && typeof item === 'object')
    .map((item) => ({ ...ticketLabel(item.ticket, tasks), why: text(item.why) }));
  return {
    // Research may say no: no blocks, a reason, every task left out.
    declined: safe.verdict === 'decline',
    reason: text(safe.reason),
    summary: text(safe.summary),
    todo: steps(safe.todo),
    blocks,
    blockCount: blocks.length,
    // The tasks the plan finishes; left out ones are not counted.
    ticketCount: blocks.reduce((sum, block) => sum + block.tickets.length, 0),
    leftOut,
  };
}
