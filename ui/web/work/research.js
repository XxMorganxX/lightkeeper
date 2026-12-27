// Research on a repo, started or watched from Scouts: the form, the watch list and their presses. Each of
// them is your press: a watch is what lets research start by itself, and none is on until you turn it on.
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { quantity } from '../lib/dashboard.js';
import { byId, el } from '../lib/dom.js';
import { checkTopic, researchPools, TOPIC_MAX } from '../lib/research_view.js';
import { visibleText } from '../lib/visible_text.js';

export async function loadWatches() {
  try {
    state.watches = await api.watches();
  } catch (err) {
    reportFailure(err);
    state.watches = { error: err.plain || String(err) };
  }
  renderAll();
}

function researchFields() {
  const form = byId('research-form');
  return { repo: form.elements.repo.value, topic: form.elements.topic.value.trim() };
}

function researchError(text) {
  byId('research-error').textContent = visibleText(text || '');
}

async function startResearch(event) {
  event.preventDefault();
  if (state.researching) return;
  const fields = researchFields();
  const problem = !fields.repo ? 'Pick a repo with tasks a press could start.' : checkTopic(fields.topic);
  researchError(problem);
  if (problem) return;
  state.researching = true;
  renderAll();
  try {
    const answer = await api.research(fields);
    toast(answer && answer.released === false ? 'Research added, but it is held: release it to start.' : 'Research started. Its plan will wait for you under Today.');
    byId('research-form').elements.topic.value = '';
    byId('research-dialog').close();
    await loadBoard();
  } catch (err) {
    reportFailure(err);
    researchError(err.plain || String(err));
  }
  state.researching = false;
  renderAll();
}

async function keepWatching() {
  const fields = researchFields();
  const problem = !fields.repo ? 'Pick a repo to watch.' : checkTopic(fields.topic, { optional: true });
  researchError(problem);
  if (problem || state.watchBusy.has('add')) return;
  state.watchBusy.add('add');
  renderAll();
  try {
    await api.addWatch({ repo: fields.repo, topic: fields.topic });
    toast(`Claude will propose consolidations for ${fields.repo}.`);
    byId('research-form').elements.topic.value = '';
    byId('research-dialog').close();
  } catch (err) {
    reportFailure(err);
    researchError(err.plain || String(err));
  }
  state.watchBusy.delete('add');
  await loadWatches();
}

async function stopWatching(watch) {
  const key = `watch:${watch.id}`;
  if (state.watchBusy.has(key)) return;
  state.watchBusy.add(key);
  renderAll();
  try {
    await api.removeWatch(watch.id);
    toast(`Stopped watching ${watch.repo}.`);
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  state.watchBusy.delete(key);
  await loadWatches();
}

function openResearchForm(repo) {
  if (repo) {
    const form = byId('research-form');
    form.elements.repo.value = repo;
    if (form.elements.repo.value !== repo) return;
  }
  researchError('');
  byId('research-dialog').showModal();
}

/** The repo and topic choices of the form, from what is open now. */
export function drawResearchForm() {
  if (byId('research-dialog').open !== true) return;
  const form = byId('research-form');
  const repos = researchPools(state.tasks, state.jobs).map(({ repo, tasks }) => ({ repo, count: tasks.length }));
  // Options are rebuilt only when they change, so a choice in progress is kept.
  const select = form.elements.repo;
  const key = JSON.stringify(repos);
  if (select.dataset.key !== key) {
    const kept = select.value;
    select.dataset.key = key;
    select.replaceChildren(...repos.map((one) => el('option', { value: one.repo, text: `${one.repo} · ${quantity(one.count, 'task')}` })));
    if (repos.some((one) => one.repo === kept)) select.value = kept;
  }
  form.elements.topic.maxLength = TOPIC_MAX;
  const nothing = state.tasks.some((task) => task.state === 'open') ? 'No open task can be started right now.'
    : 'Research groups related tasks. There are no tasks yet: they come from the sources you connect.';
  byId('research-repo-note').textContent = repos.length ? 'Tasks that cannot be started are given as context only.' : nothing;
  byId('research-now').disabled = state.researching || !repos.length;
  byId('research-watch').disabled = state.watchBusy.has('add') || !repos.length;
}

async function watchRepo(repo) {
  const key = `watch:${repo.toLowerCase()}`;
  if (state.watchBusy.has(key)) return;
  state.watchBusy.add(key);
  renderAll();
  try {
    await api.addWatch({ repo, topic: '' });
    toast(`Claude will propose consolidations for ${repo}.`);
  } catch (err) {
    reportFailure(err);
    toast(err.plain || String(err));
  }
  state.watchBusy.delete(key);
  await loadWatches();
}

async function unwatchRepo(repo) {
  for (const watch of (state.watches?.watches || []).filter((one) => one.repo.toLowerCase() === repo.toLowerCase())) await stopWatching(watch);
}

/** What the project list of Scouts needs to show and change which repos are watched. */
export const researchOnProjects = {
  list: () => state.watches?.watches || null,
  busy: (repo) => state.watchBusy.has(`watch:${repo.toLowerCase()}`),
  eligible: (repo) => researchPools(state.tasks, state.jobs).find((pool) => pool.repo.toLowerCase() === repo.toLowerCase())?.tasks.length || 0,
  watch: watchRepo,
  unwatch: unwatchRepo,
  open: (repo) => { openResearchForm(repo); drawResearchForm(); },
};

export function setUpResearch() {
  byId('new-research').addEventListener('click', () => { openResearchForm(); drawResearchForm(); });
  byId('research-cancel').addEventListener('click', () => byId('research-dialog').close());
  byId('research-form').addEventListener('submit', startResearch);
  byId('research-watch').addEventListener('click', keepWatching);
}
