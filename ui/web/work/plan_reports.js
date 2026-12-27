// Research (SPEC, Research, plans and checks): the reports, films and checks of the plans the page shows.
import { reportFailure } from '../core/connection.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { renderFlow } from './plan_map.js';
import { renderToday } from '../pages/today.js';
import { api, ApiError } from '../lib/api.js';
import { el } from '../lib/dom.js';
import { createFilmPlayer } from '../lib/film_player.js';
import { pauseUnseenFilms } from '../lib/one_film.js';
import { planView } from '../lib/plan_view.js';
import { isResearch } from '../lib/research_view.js';

/** Reads a research job's report once; a stored report never changes. */
export async function loadReport(jobId, { retry = false } = {}) {
  const known = state.reports.get(jobId);
  // Drawing asks on every render; only the board's refresh tries a failed read again.
  const current = state.jobs.find(j => j.id === jobId);
  const stale = current?.graph_version && known?.state === 'ok' && current.attempt !== known.attempt;
  if (known && !stale && !(retry && known.state === 'error')) return;
  state.reports.set(jobId, { state: 'loading' });
  try {
    const answer = await api.researchReport(jobId);
    const job = state.jobs.find(j => j.id === jobId);
    let challenge;
    if (job?.graph_version) {
      const { report } = await api.finalReport(jobId, answer.attempt, job.round);
      challenge = report.steps?.at(-1)?.output;
      if (answer.attempt !== job.attempt || report.outcome !== 'research' || challenge?.verdict !== 'sound') {
        throw new Error('Current plan challenge unavailable.');
      }
    }
    state.reports.set(jobId, { state: 'ok', report: answer.report, sha256: answer.sha256,
      attempt: answer.attempt, challenge, film: answer.film });
    if (state.jobs.some(job => job.id === jobId && job.status === 'reported')) loadVisual(jobId, state.reports.get(jobId));
  } catch (err) {
    reportFailure(err);
    const message = err instanceof ApiError && err.status === 404 ? 'No report is stored for this job.' : (err.plain || String(err));
    state.reports.set(jobId, { state: 'error', message });
  }
  renderAll(true);
  if (parts.lantern) parts.lantern.refresh();
}

/** Everywhere a plan's film can be: Today, the expanded plan and the job's own page. */
function drawPlanFilms() {
  renderAll(true);
  if (parts.lantern) parts.lantern.refresh();
}

/** A plan's film comes a minute or two after its report. The report itself is kept as read. */
export async function loadPlanFilm(subject) {
  const jobId = String(subject).replace(/-[0-9]+$/, '');
  const known = state.reports.get(jobId);
  if (known?.state !== 'ok') return; // Not read yet: the film comes with the report.
  try {
    const answer = await api.researchReport(jobId);
    if (answer.sha256 === known.sha256) known.film = answer.film;
  } catch (err) {
    reportFailure(err);
  }
  drawPlanFilms();
}

/** The film's place beside a plan, or null while there is none. */
export function planFilm(jobId) {
  const known = state.reports.get(jobId);
  // A film of another text than the one on the page would explain the wrong plan.
  return known?.film?.subject_sha256 === known?.sha256 && known?.film ? parts.planFilms.view('research_plan', `${jobId}-${known.attempt}`, known.film) : null;
}

// Optional art loads independently. Never delay the plan or replace an armed decision.
export async function loadVisual(jobId, known) {
  if (!known || known.state !== 'ok' || (known.brief?.todo && !known.brief.legacy) || known.checking || !known.report?.blocks?.length) return;
  if (Date.now() < (known.checkAfter || 0)) return;
  known.checking = true;
  try {
    const { scenes, brief } = await api.visualReport(jobId, known.sha256);
    if (scenes?.length === known.report.blocks.length && scenes.every((s, i) => s.run === i + 1)) {
      if (known.brief && (!brief?.todo || brief.legacy)) return;
      known.scenes = scenes;
      known.brief = brief;
      if (!state.planArmed) {
        if (state.flow?.id === jobId) renderFlow();
        if (brief && state.screen === 'today') renderToday(true);
      }
    }
  } catch { /* Keep the report's built-in figures. */ }
  finally {
    known.checking = false;
    known.checkAfter = Date.now() + 10000;
  }
}

/** Reads a finished plan check's report once; like a research report it never changes. */
export async function loadCheck(check) {
  if (!check || check.status !== 'checked' || state.checks.has(check.id)) return;
  state.checks.set(check.id, null);
  try {
    state.checks.set(check.id, await api.checkReport(check.id));
  } catch (err) {
    reportFailure(err);
    return; // Stays unread: the section says so, and a reload asks again.
  }
  renderAll(true);
  if (parts.lantern) parts.lantern.refresh();
}

/** Every job whose plan the page may show: waiting or approved. */
export function loadReports() {
  for (const job of state.jobs) if (isResearch(job) && (job.status === 'reported' || job.status === 'planned' || job.status === 'declined')) loadReport(job.id, { retry: true });
}

/** The plan of a research job as view data, or null while its report is not read. */
export function planOf(job) {
  const known = state.reports.get(job.id);
  if (!known || known.state !== 'ok') return null;
  if (job.graph_version && (!known.challenge || job.attempt !== known.attempt)) return null;
  const plan = planView(known.report, { tasks: state.tasks });
  return known.challenge && plan ? { ...plan, challenge: known.challenge } : plan;
}

/** What stands in for a plan that is not read yet, or could not be. */
export function planPlaceholder(job) {
  const known = state.reports.get(job.id);
  const text = known && known.state === 'error' ? known.message : 'Reading the report.';
  return el('section', { class: 'says' }, el('h3', {}, 'The plan'), el('p', { class: 'quiet', text }));
}

/** The report of each research job the page has read, by job id. */
export function readReports() {
  const out = new Map();
  for (const [jobId, known] of state.reports) if (known.state === 'ok') out.set(jobId, known.report);
  return out;
}

export function setUpPlanFilms() {
  parts.planFilms = createFilmPlayer({ fetchVideo: api.filmVideo, redraw: drawPlanFilms });
  document.addEventListener('play', (event) => { if (event.target.matches?.('video.film')) pauseUnseenFilms(event.target); }, true);
  window.addEventListener('hashchange', () => window.setTimeout(pauseUnseenFilms));
}
