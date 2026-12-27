// The New job form.
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { heldRepos } from './setup.js';
import { changeQueue } from '../pages/today.js';
import { addedWords, createJob } from '../lib/new_job.js';
import { keyOf } from '../lib/dashboard.js';
import { detailCount } from '../lib/discussion_words.js';
import { byId } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { visibleText } from '../lib/visible_text.js';

// The project discussion whose picked details the New job form will send with the job, or null.
let jobDiscussion = null;

export function openNewJob(talk = null) {
  const form = byId('add-job-form');
  jobDiscussion = talk;
  const picked = talk ? parts.discussions.pickedOf(talk.n).length : 0;
  byId('add-job-error').textContent = '';
  byId('add-job-details').hidden = !picked;
  byId('add-job-details').textContent = picked ? detailCount(picked) + ' from your discussion will be added to the work order.' : '';
  const repos = heldRepos();
  if (talk) form.elements.repo.value = talk.repo;
  else if (repos.length === 1 && !form.elements.repo.value) [form.elements.repo.value] = repos;
  byId('add-job-no-repo').hidden = repos.length > 0;
  // With one machine there is nothing to choose.
  byId('add-job-machine').hidden = state.workers.length < 2;
  byId('add-job-more').open = false;
  byId('add-job').showModal();
  form.elements.title.focus();
}

export function setUpAddJob() {
  const dialog = byId('add-job');
  const form = byId('add-job-form');
  const error = byId('add-job-error');
  byId('add-job-open').prepend(icon('plus'));
  byId('add-job-open').addEventListener('click', () => openNewJob());
  byId('add-job-cancel').addEventListener('click', () => dialog.close());
  byId('add-job-no-repo').addEventListener('click', (event) => { if (event.target.closest('a')) dialog.close(); });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    error.textContent = '';
    const value = (name) => form.elements[name].value.trim();
    const fields = { title: value('title'), prompt: form.elements.prompt.value, repo: value('repo') };
    if (!fields.title || !fields.prompt.trim() || !fields.repo) {
      error.textContent = 'Title, work order and repo are needed.';
      return;
    }
    if (!/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(fields.repo)) {
      error.textContent = 'Give the repository as owner/name.';
      return;
    }
    for (const optional of ['base_branch', 'pin_machine', 'task_ref']) if (value(optional)) fields[optional] = value(optional);
    const picked = jobDiscussion ? parts.discussions.pickedOf(jobDiscussion.n) : [];
    if (picked.length) fields.details = picked;
    // The button that was pressed says which of the two this is; Enter in a field saves on hold.
    const run = e.submitter?.value === 'run';
    const buttons = [...form.querySelectorAll('[type="submit"]')];
    for (const button of buttons) button.disabled = true;
    try {
      const made = await createJob(parts.starts, fields, run);
      const { job } = made;
      if (made.releaseError) reportFailure(made.releaseError);
      form.reset();
      jobDiscussion = null;
      parts.discussions.load();
      dialog.close();
      toast(addedWords(made, run), job?.id);
      await loadBoard();
      if (job?.id && job.status === 'held') {
        changeQueue('needs', keyOf(job));
        if (location.hash && location.hash !== '#today') location.hash = '#today';
        else renderAll(true);
      }
    } catch (err) {
      reportFailure(err);
      error.textContent = visibleText(err.plain || String(err));
    } finally {
      for (const button of buttons) button.disabled = false;
    }
  });
}
