// What stands on a page while Lightkeeper is new: the first steps over Today (lib/first_run.js), until a job has
// come back or you hide them, and on the other pages what they are for (lib/new_pages.js).
import { parts, state } from '../core/state.js';
import { openNewJob } from './new_job.js';
import { byId, el } from '../lib/dom.js';
import { firstRunSteps, firstRunView, hasComeBack } from '../lib/first_run.js';
import { downNote, newPageNote } from '../lib/new_pages.js';
import { liveSources } from '../lib/source_words.js';
import { morphChildren } from '../lib/reconcile.js';

const HIDDEN = 'lightkeeper.first_run_hidden';

function isHidden() {
  try {
    return localStorage.getItem(HIDDEN) === 'yes';
  } catch {
    return false;
  }
}

function hide() {
  try {
    localStorage.setItem(HIDDEN, 'yes');
  } catch { /* it comes back at the next start */ }
  drawFirstRun();
}

export function drawFirstRun() {
  if (state.screen !== 'today') return;
  const shown = state.boardLoaded && state.sourcesLoaded && !hasComeBack(state.jobs) && !isHidden();
  const place = byId('first-run');
  place.hidden = !shown;
  // With nothing to decide on, Today's lists are all zeros: they come with the first job or task.
  const nothing = !state.jobs.length && !state.tasks.length;
  byId('today').dataset.lists = shown && nothing ? 'none' : 'shown';
  if (!shown) return;
  const { here, command, promise } = parts.setup;
  const proposed = state.tasks.length > 0 || liveSources(state.sources).length > 0 || Boolean(parts.scouts?.anyScout() || parts.taskLake?.anyDump());
  morphChildren(place, [firstRunView(firstRunSteps({ here, workers: state.workers, jobs: state.jobs, proposed }), { promise, command, onNewJob: () => openNewJob(), onHide: hide })]);
}

/** The note of a page that has nothing to show yet, or could read nothing. What the page itself draws is hidden with it. */
export function drawNewPage() {
  const screen = byId(state.screen);
  if (!screen) return;
  const isDown = !state.boardLoaded && state.connection === 'unreachable';
  const isRead = state.boardLoaded && state.sourcesLoaded;
  const note = isDown ? downNote(parts.setup.command) : !isRead ? null : newPageNote(state.screen, { jobs: state.jobs, tasks: state.tasks, watching: Boolean(state.watches?.watches?.length) }, () => openNewJob());
  let place = screen.querySelector(':scope > .new-page-place');
  if (!place && !note) return;
  if (!place) {
    place = el('div', { class: 'new-page-place' });
    const head = screen.querySelector(':scope > .page-head');
    if (!head) return;
    head.after(place);
  }
  screen.toggleAttribute('data-new', Boolean(note));
  morphChildren(place, note ? [note] : []);
}
