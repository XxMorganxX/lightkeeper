// What a page says while there is nothing it could show yet: what it is for, and the next step. In place of
// empty tables and zeros, which tell a newcomer nothing. A page not listed here says it itself.
import { copyable } from './copyable.js';
import { el } from './dom.js';

const FROM = [['#sources', 'Connect a source'], ['#scouts', 'Let scouts look'], ['#lake', 'Note down an idea']];

const PAGES = {
  overview: { isNew: ({ tasks }) => !tasks.length, links: FROM,
    text: 'Every open task stands here once, by project. There are none yet. Tasks come from the software you connect; scouts and Task Lake keep what they find on their own pages.' },
  jobs: { isNew: ({ jobs }) => !jobs.length, newJob: true, links: [],
    text: 'No jobs yet. A job is one piece of work for one agent in one repository. It waits until you start it, and what the agent made waits until you accept it.' },
  log: { isNew: ({ jobs }) => !jobs.length, newJob: true, links: [],
    text: 'Nothing has finished yet. Each finished job gets a line here: what became of it, how long it took and how many rounds it needed.' },
  research: { isNew: ({ jobs, tasks, watching }) => !tasks.length && !watching && !jobs.some((job) => job.kind === 'research'), links: FROM.slice(0, 1),
    text: 'Research reads the code and finds tasks that belong together, then writes one plan for them. It changes nothing, and its plan waits for you. It needs two or more tasks for the same repository, from the software you connect.' },
};

/** The note for this page, or null when it has something to show. `seen` is `{jobs, tasks, watching}`. */
export function newPageNote(name, seen, onNewJob) {
  const page = PAGES[name];
  if (!page?.isNew(seen)) return null;
  return el('div', { class: 'new-page', dataset: { key: `new:${name}` } }, el('p', { class: 'prose', text: page.text }),
    el('div', { class: 'setup-buttons' }, page.newJob ? el('button', { type: 'button', class: 'button', text: 'Write a job', on: { click: onNewJob } }) : null,
      page.links.map(([href, text]) => el('a', { class: 'button', href, text }))));
}

/** In place of any page that could read nothing at all: Lightkeeper itself does not run, or not yet. */
export function downNote(command) {
  return el('div', { class: 'new-page', dataset: { key: 'down' } }, el('p', { class: 'prose', text: 'Lightkeeper does not answer. This page tries again by itself. What it does now, and how to start it:' }),
    copyable(`${command('status')}\n${command('up')}`));
}
