// A job's page (the lantern room): one job followed closely. Its title and four facts, what its checks
// found, where its result is and what may become of it, then the change itself, its trace newest first
// under the lamp and its transcripts, and beside them the context it came with and its work order.
//
// Every event for the shown job re-renders it, and during a run that is every few seconds. A
// re-render keeps what the person is using: the confirm step (with its textarea, caret and undo
// history) and any focused button are the same nodes unless what they say changed, the change is
// drawn once for each result, the trace keeps one item per event, and the facts are patched in place
// (lib/reconcile.js). Handlers read the current view when clicked, never a copy from an older
// render, so a kept button always acts on the job as it is shown now.
//
// The parts are in lib/lantern/. Each is given the room: the view that is shown now, and what the parts share.
import { jobFacts } from './board_job.js';
import { hasLanded, leftOpen } from './accepting.js';
import { loadReports, obligations } from './final_report.js';
import { el, clear, append } from './dom.js';
import { voiceTag } from './task_lake_page.js';
import { morphChildren, placeChildren } from './reconcile.js';
import { api, allEvents } from './api.js';
import { isStalled } from './job_states.js';
import { roundNumber } from './job_words.js';
import { statusLabel, statusTone, fullTime, shortDuration, repoName, ago, nowSeconds } from './format.js';
import { createActions } from './lantern/actions.js';
import { createOrder } from './lantern/order.js';
import { createResult } from './lantern/result.js';
import { createTrace } from './lantern/trace.js';
import { createTranscripts } from './lantern/transcript.js';

const HAS_PACKET = new Set(['in_review', 'delivering', 'pr_open', 'merging', 'merged', 'delivered', 'partial', 'parked', 'disposition_pending', 'archived', 'failed']);
const TABS = [['change', 'Change'], ['trace', 'Trace'], ['transcript', 'Transcript']];

/**
 * @param {object} options
 * @param {(job: object) => Node[]} [options.contextFor] What the page knows of the job's task, for the side.
 * @param {(ref: string) => object|null} [options.taskNow] A source's task as it is now, by its full ref.
 * @param {(machine: string) => boolean|null} [options.machineOnline] Null when that is not known.
 * @param {(jobId: string) => Promise<string>} [options.afterRefusedMerge] What was done about it, in words.
 * @param {(job: object) => Node|null} [options.discussButton] Talking the job through, where that can be done.
 */
export function createLanternRoom({ container, emptyNode, pageConfig, onJobChanged, onSessionEnded, contextFor = () => [], taskNow = () => null,
  machineOnline = () => null, afterRefusedMerge = async () => '', act = api.act,
  isBusy = () => false, concerns = api.mergeConcerns, discussButton = () => null }) {
  const { page } = pageConfig;
  const room = {
    view: null,
    previewChars: Math.max(40, Math.min(200, Number(page.transcript_tool_preview_chars) || 120)),
    diffLimits: { atOnce: Number(page.diff_lines_at_once) || 300, openUpTo: Number(page.diff_open_up_to_lines) || 400 },
    contextFor, taskNow, machineOnline, afterRefusedMerge, act, isBusy, concerns, discussButton,
    handleError(err) {
      if (err && err.sessionEnded) onSessionEnded();
      return err && err.plain ? err.plain : String(err);
    },
    renderPanel,
    /** A press went through or was refused: the job is read again, and so is everything that lists it. */
    changed() {
      renderJobParts();
      onJobChanged();
      loadJob();
    },
    resultArrived() {
      actions.render();
      if (room.view.tab === 'change') renderPanel();
    },
  };
  const trace = createTrace(room);
  const transcripts = createTranscripts(room);
  const order = createOrder(room);
  const result = createResult(room);
  const actions = createActions(room);

  function freshView(jobId) {
    return {
      jobId,
      job: null,
      loadError: null,
      events: new Map(),
      traceLoaded: false,
      traceError: null,
      // null until the job is read: a job with a result opens on its change, any other on its trace.
      tab: null,
      // false: the story of the run; true: every event.
      showAll: false,
      // {key, stored, error}: what `GET /result` answered for the job's present commit.
      result: null,
      transcripts: null,
      transcriptError: null,
      chosenTranscript: null,
      transcriptText: new Map(),
      pending: null,
      // Notes typed into a step that was closed, by action, so none is lost.
      drafts: {},
      message: null,
      busy: false,
      parts: {},
    };
  }

  // ---------- loading ----------

  async function loadJob() {
    const current = room.view;
    try {
      const job = await api.job(current.jobId);
      if (room.view !== current) return;
      if (job.graph_version && HAS_PACKET.has(job.status)) {
        job.packet = await api.packet(job.id).catch(() => null);
        if (room.view !== current) return;
      }
      actions.dropStaleStep(job);
      current.job = job;
      current.loadError = null;
      if (current.tab === null) current.tab = job.head_sha ? 'change' : 'trace';
      void result.load();
    } catch (err) {
      if (room.view !== current) return;
      current.loadError = room.handleError(err);
      if (current.tab === null) current.tab = 'trace';
    }
    renderJobParts();
    renderTabs();
  }

  async function loadTrace() {
    const current = room.view;
    try {
      const { events } = await allEvents({ after: 0, job: current.jobId, limit: page.events_page_limit });
      if (room.view !== current) return;
      for (const event of events) current.events.set(Number(event.seq), event);
      current.traceLoaded = true;
      current.traceError = null;
    } catch (err) {
      if (room.view !== current) return;
      current.traceError = room.handleError(err);
    }
    if (current.tab === 'trace') renderPanel();
    if (current.job) actions.render();
  }

  // ---------- rendering ----------

  function renderShell() {
    clear(container);
    const { parts } = room.view;
    parts.head = el('div', { class: 'job-head' });
    parts.facts = el('dl', { class: 'facts' });
    parts.actions = el('div', { class: 'actions', 'aria-live': 'polite' });
    parts.tabs = el('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Job record' });
    parts.panel = el('div', { class: 'panel', role: 'tabpanel' });
    parts.order = el('aside', { class: 'order', 'aria-label': 'Work order and details' });
    parts.decisions = el('div');
    parts.reports = el('section', { class: 'run-history', 'aria-label': 'What the run reported' });
    append(container, [parts.head, parts.facts, parts.actions, parts.reports, parts.decisions,
      el('div', { class: 'record' }, el('div', { class: 'record-main' }, parts.tabs, parts.panel), parts.order)]);
    renderTabs();
  }

  function renderJobParts() {
    const current = room.view;
    if (!current) return;
    const { parts, job } = current;
    renderHead();
    renderFacts();
    const syncSelection = () => {
      if (current !== room.view) return;
      const { shown } = parts.reports.dataset;
      parts.decisions.hidden = !shown || shown !== current.job?.packet?.report_digest;
      if (current.pending?.packet && parts.decisions.hidden) {
        current.pending = null;
        actions.render();
      }
    };
    if (job) loadReports(parts.reports, job, api, syncSelection);
    syncSelection();
    const packet = job?.packet;
    const key = JSON.stringify([packet?.packet_digest, packet && hasLanded(job) && leftOpen(job), job?.status]);
    if (parts.decisions.dataset.key !== key) {
      parts.decisions.dataset.key = key;
      clear(parts.decisions);
      if (packet) parts.decisions.append(obligations(job, packet, { act: api.act, reload: loadJob, reports: parts.reports, taskNow }));
    }
    actions.render();
    order.render();
    // The lamp row at the head of the trace shows the job's state.
    if (current.tab === 'trace' && current.traceLoaded) trace.render();
  }

  function renderHead() {
    const { parts: { head }, job, loadError } = room.view;
    if (!job) {
      morphChildren(head, [
        el('h2', { id: 'lantern-title-job', text: loadError ? 'This job could not be loaded' : 'Loading…' }),
        el('p', { class: 'notice', dataset: { tone: 'bad' }, text: loadError || '' }),
      ]);
      return;
    }
    morphChildren(head, [el('h2', { id: 'lantern-title-job', text: job.title }), voiceTag(job)].filter(Boolean));
  }

  function fact(label, value, tone) {
    return el('div', { class: 'fact', dataset: { tone: tone || undefined } }, el('dt', { text: label }), el('dd', {}, value));
  }

  /** The four facts that say where the job is: machine, repo, round, and its state with a time. */
  function renderFacts() {
    const { parts: { facts }, job } = room.view;
    if (!job) {
      placeChildren(facts, []);
      return;
    }
    const now = nowSeconds();
    const live = (job.status === 'claimed' || job.status === 'running') && Number.isFinite(job.started_at) && !isStalled(job);
    // data-since marks a clock the page keeps ticking once a second.
    const stateTime = live
      ? el('span', { dataset: { since: String(job.started_at) }, text: shortDuration(now - job.started_at) })
      : el('time', { title: fullTime(job.updated_at), text: ago(job.updated_at, now) });
    morphChildren(facts, [
      fact('Machine', job.machine || (job.pin_machine ? `waits for ${job.pin_machine}` : 'none yet')),
      fact('Repo', el('span', { title: job.repo, text: repoName(job.repo) })),
      fact('Round', job.attempt > 1 ? `${roundNumber(job.round)}, attempt ${job.attempt}` : roundNumber(job.round)),
      fact(statusLabel(job), stateTime, statusTone(job)),
    ]);
  }

  function renderTabs() {
    const { view } = room;
    const { tabs } = view.parts;
    // Built once per job; switching only updates aria-selected, so the clicked tab keeps focus.
    if (!tabs.childNodes.length) {
      for (const [key, label] of TABS) {
        append(tabs, el('button', { type: 'button', class: 'tab', role: 'tab', 'data-tab': key, text: label, on: { click: () => selectTab(key) } }));
      }
      // The story of the run by default; every event when asked.
      view.parts.allToggle = el('button', {
        type: 'button',
        class: 'all-toggle',
        'aria-pressed': 'false',
        text: 'All events',
        on: { click: () => { room.view.showAll = !room.view.showAll; renderTabs(); } },
      });
      append(tabs, view.parts.allToggle);
    }
    // A new attempt starts with no commit, so the change that was read is gone with the old one.
    const hasChange = Boolean(view.job?.head_sha);
    if (view.tab === 'change' && !hasChange) view.tab = 'trace';
    for (const tab of tabs.querySelectorAll('[data-tab]')) {
      tab.setAttribute('aria-selected', String(view.tab === tab.dataset.tab));
      tab.hidden = tab.dataset.tab === 'change' && !hasChange;
    }
    view.parts.allToggle.hidden = view.tab !== 'trace';
    view.parts.allToggle.setAttribute('aria-pressed', String(view.showAll));
    renderPanel();
  }

  function selectTab(key) {
    room.view.tab = key;
    if (key === 'transcript' && room.view.transcripts === null) transcripts.load();
    renderTabs();
  }

  function renderPanel() {
    const { view } = room;
    if (!view) return;
    if (view.tab === null) placeChildren(view.parts.panel, []);
    else if (view.tab === 'change') result.render();
    else if (view.tab === 'trace') trace.render();
    else transcripts.render();
  }

  // ---------- public ----------

  return {
    get jobId() {
      return room.view ? room.view.jobId : null;
    },
    /** The presses again, for what the page holds beside the job: an open discussion. */
    redraw() {
      if (room.view?.job) actions.render();
    },
    show(jobId) {
      if (room.view && room.view.jobId === jobId) return;
      room.view = freshView(jobId);
      emptyNode.hidden = true;
      container.hidden = false;
      renderShell();
      renderJobParts();
      loadJob();
      loadTrace();
    },
    hide() {
      room.view = null;
      clear(container);
      container.hidden = true;
      emptyNode.hidden = false;
    },
    /** A newer copy of the shown job arrived from the board's refresh. */
    jobUpdated(job) {
      if (!room.view || job.id !== room.view.jobId || room.view.busy) return;
      if (room.view.job && jobFacts(room.view.job) === jobFacts(job)) return;
      loadJob();
    },
    /** A live event: add it to the trace if it is about the shown job. */
    eventArrived(event) {
      const { view } = room;
      if (!view || event.job_id !== view.jobId) return;
      view.events.set(Number(event.seq), event);
      if (view.tab === 'trace' && view.traceLoaded) trace.render();
      if (event.kind === 'transcript.stored') {
        view.chosenTranscript = null;
        if (view.transcripts !== null || view.tab === 'transcript') transcripts.load();
      }
      loadJob();
    },
    /** Something the page knows beside the job changed: a source answered, or a machine went on or off. */
    refresh() {
      if (!room.view || !room.view.job) return;
      order.render();
      actions.render();
    },
    /** Times shown as "x min ago" move on. */
    tick() {
      const { view } = room;
      if (!view || !view.job) return;
      renderFacts();
      order.render();
      actions.render();
      if (view.tab === 'trace' && view.traceLoaded) trace.render();
    },
  };
}
