// Terminals (SPEC, The page): one tab per run, drawn as the Mac's Terminal window, for watching a run
// while it happens. The page manages the tabs (lib/terminal_tabs.js) and reads only the open
// one, by byte offset, from the service's live output. A tab has no input: nothing here leads
// into a run. Every string shown is untrusted text and goes through el().
import { el } from './dom.js';
import { morphChildren } from './reconcile.js';
import { api, ApiError } from './api.js';
import { createTerminalFeed, foldOutput } from './terminal_lines.js';
import { emptyTabs, syncTabs, pickTab, followNewest, closeTab, pinTab, stepTab, openRun, tabDirection, promptOf, tabWords, liveCount } from './terminal_tabs.js';
import { activity, sessionMetrics } from './terminal_status.js';
import { runFailure } from './terminal_ending.js';
import { icon } from './icons.js';
import { nowSeconds, shortDuration, clockTime, fullTime } from './format.js';

// How close to the foot the view must be to keep following new lines.
const FOLLOW_SLACK_PX = 48;
// Reads that find nothing new after a run ended, before the tab stops asking. The transcript
// usually lands before the job changes state; this covers the run whose upload came after.
const QUIET_READS_AFTER_END = 3;
const ERROR_BACKOFF = 4;

const DOTS = { live: 'lit', wait: 'wait', bad: 'bad', done: 'off' };

export function createTerminals({ strip, pane, pageConfig, onSessionEnded }) {
  const page = pageConfig.page || {};
  const pollMs = Math.max(500, Number(page.terminal_poll_ms) || 1500);
  const outputLines = Math.max(1, Number(page.terminal_output_lines) || 8);
  const maxLines = Math.max(200, Number(page.terminal_max_lines) || 4000);
  const options = () => ({
    closeAfterSeconds: Number(page.terminal_close_after_seconds) || 600,
    maxTabs: Math.max(1, Number(page.terminal_max_tabs) || 12),
    watching,
  });

  let tabs = emptyTabs();
  let jobs = [];
  let workers = [];
  // The trace as the page holds it, by job: where a failed run's reason is read.
  let events = new Map();
  let watching = false;
  let reading = false;
  let timer = null;
  // What each tab has read and drawn so far, by tab key. Kept while the tab is open, so
  // coming back to a tab shows it as it was and reads on from where it stopped.
  const screens = new Map();

  // The window, as the Mac's Terminal draws one: a title bar, the tabs, the screen. The
  // three buttons are drawn only; the app's real window buttons are in the sidebar.
  const titleText = el('span', { class: 'term-title' });
  const titlebar = el('div', { class: 'term-titlebar' },
    el('span', { class: 'term-lights', 'aria-hidden': 'true' },
      el('span', { dataset: { light: 'close' } }), el('span', { dataset: { light: 'minimise' } }), el('span', { dataset: { light: 'zoom' } })),
    titleText, el('span', { class: 'term-readonly' }, icon('lock', 13), 'Read only'));
  const view = el('div', { class: 'term-screen', role: 'log', 'aria-label': 'The run, as it happens', tabindex: '0' });
  const metrics = el('div', { class: 'term-metrics' });
  const tail = el('div', { class: 'term-tail', 'aria-hidden': 'true' });
  // How a failed run ended and why: the last entry of its screen.
  const ending = el('div', { class: 'term-line term-ending', role: 'status', hidden: true });
  const windowNode = el('div', { class: 'term-window' }, titlebar, strip, view, metrics);
  const step = (by) => {
    change(stepTab(tabs, by));
    strip.querySelector('[aria-selected="true"]')?.focus({ preventScroll: true });
  };
  const arrow = (by, label) => el('button', { type: 'button', title: label, 'aria-label': label,
    on: { click: () => step(by) } }, by < 0 ? '←' : '→');
  const keys = el('div', { class: 'term-keys' }, el('span', { text: 'Switch tabs' }),
    el('kbd', { text: /Mac/.test(navigator.platform) ? '⌘' : 'Ctrl' }), el('kbd', { text: '⇧' }),
    arrow(-1, 'Previous tab'), arrow(1, 'Next tab'));
  pane.parentElement.querySelector('.page-head').append(keys);
  const status = el('div', { class: 'term-status' });
  const foot = el('p', { class: 'term-foot' });
  const empty = el('div', { class: 'detail-empty term-empty' },
    el('h2', { text: 'No run is at work' }),
    el('p', { text: 'A tab opens here when a run starts, and closes itself a while after it ends.' }));
  const footer = el('div', { class: 'term-footer' }, foot, status);
  pane.replaceChildren(windowNode, footer, empty);

  const jobOf = (tab) => jobs.find((job) => job.id === tab.jobId) || null;
  // A tab still at work has not failed, whatever has arrived: the jobs list ends it first.
  const failureOf = (tab) => (tab.endedAt === null ? null : runFailure(jobOf(tab), events.get(tab.jobId), tab));
  const selectedTab = () => tabs.tabs.find((tab) => tab.key === tabs.selected) || null;

  function screenFor(tab) {
    let screen = screens.get(tab.key);
    if (!screen) {
      const job = jobOf(tab);
      screen = {
        machine: job?.machine, prompt: promptOf(job), scroll: null,
        feed: createTerminalFeed(), node: el('div', { class: 'term-lines' }),
        next: 0, size: 0, source: 'none', error: null, done: false, quiet: 0, trimmed: false,
      };
      screens.set(tab.key, screen);
    }
    return screen;
  }

  function fold(summary, text) {
    return el('details', { class: 'term-fold' }, el('summary', { text: summary }), el('pre', { class: 'term-output', text }));
  }

  function lineNode(line, prompt) {
    const content = el('div', { class: 'term-content' });
    if (line.kind === 'command') {
      content.append(el('pre', { class: 'term-command' }, el('span', { class: 'term-prompt', text: prompt }), line.text));
    } else if (line.kind === 'tool') {
      const label = el('span', { class: 'term-tool-name', text: line.name });
      if (line.summary) {
        content.append(el('details', { class: 'term-fold' },
          el('summary', {}, label, ' ', line.summary), el('pre', { text: line.text })));
      } else content.append(label, el('span', { text: ' ' + line.text }));
    } else if (line.kind === 'say') {
      content.append(el('p', { text: line.text }));
    } else if (line.kind === 'order') {
      const first = line.text.split('\n').find((part) => part.trim()) || '';
      content.append(fold('Task  ' + first.slice(0, 120), line.text));
    } else {
      const cut = foldOutput(line.text, line.quiet && !line.error ? 0 : outputLines);
      if (cut.shown) content.append(el('pre', { class: 'term-output', text: cut.shown }));
      if (cut.hiddenLines) {
        const more = cut.shown ? ' more' : '';
        content.append(fold(cut.hiddenLines + more + (cut.hiddenLines === 1 ? ' line' : ' lines'), cut.hidden));
      }
    }
    return el('div', { class: 'term-line', dataset: { kind: line.kind, error: line.error || null } },
      el('time', { title: fullTime(line.time), text: clockTime(line.time) }),
      el('span', { class: 'term-mark', 'aria-hidden': 'true' }), content);
  }

  function endingNodes(failure) {
    return [
      el('time', { title: fullTime(failure.at), text: clockTime(failure.at) }),
      el('span', { class: 'term-mark', 'aria-hidden': 'true' }),
      el('div', { class: 'term-content' },
        el('strong', { text: [failure.word, failure.mode].filter(Boolean).join(' · ') }),
        failure.note ? el('p', { text: failure.note }) : null,
        failure.keptInReview ? el('p', { class: 'term-ending-kept', text: 'The result before it is as it was.' }) : null),
    ];
  }

  const following = () => view.scrollHeight - view.scrollTop - view.clientHeight < FOLLOW_SLACK_PX;

  function take(tab, screen, got) {
    if (Number(got.after) !== screen.next) return; // an answer to a question this tab no longer asks
    const atFoot = watching && tabs.selected === tab.key && following();
    for (const line of screen.feed.push(typeof got.text === 'string' ? got.text : '')) screen.node.append(lineNode(line, screen.prompt));
    while (screen.node.childElementCount > maxLines) {
      screen.node.firstElementChild.remove();
      screen.trimmed = true;
    }
    screen.next = Number(got.next) || screen.next;
    screen.size = Number(got.size) || 0;
    screen.source = String(got.source || 'none');
    if (atFoot) view.scrollTop = view.scrollHeight;
  }

  function schedule(delay) {
    if (timer !== null) clearTimeout(timer);
    timer = watching ? setTimeout(read, delay) : null;
  }

  async function read() {
    timer = null;
    const tab = selectedTab();
    if (!watching || reading || !tab) return;
    const screen = screenFor(tab);
    if (screen.done) return;
    reading = true;
    let delay = pollMs;
    try {
      const got = await api.live(tab.jobId, tab.attempt, tab.round, screen.next, tab.execution?.seq);
      const before = screen.next;
      take(tab, screen, got);
      screen.error = null;
      const caughtUp = screen.next >= screen.size;
      if (!caughtUp) delay = 0;
      else if (tab.endedAt !== null && !got.running) {
        screen.quiet = screen.next === before ? screen.quiet + 1 : 0;
        if (screen.source === 'transcript' || screen.quiet >= QUIET_READS_AFTER_END) screen.done = true;
      }
    } catch (err) {
      if (err instanceof ApiError && err.sessionEnded) {
        onSessionEnded();
        return;
      }
      screen.error = err instanceof ApiError ? err.plain : 'This run could not be read.';
      if (err instanceof ApiError && err.status === 404) screen.done = true;
      delay = pollMs * ERROR_BACKOFF;
    } finally {
      reading = false;
    }
    renderPane();
    schedule(tabs.selected === tab.key ? delay : 0);
  }

  function change(next) {
    tabs = syncTabs(next, jobs, nowSeconds(), options());
    render();
    schedule(0);
  }

  function tabNode(tab) {
    const job = jobOf(tab);
    const words = tabWords(job, tab.endedAt !== null, tab, failureOf(tab));
    const selected = tab.key === tabs.selected;
    const machine = screens.get(tab.key)?.machine || job?.machine;
    const subtitle = [machine, tab.execution?.node, words.word].filter(Boolean).join(' · ');
    return el('div', { class: 'term-tab', dataset: { key: tab.key, selected: selected ? 'true' : null, state: words.state } },
      el('button', { type: 'button', class: 'term-tab-close', 'aria-label': `Close the tab for ${words.title}`, title: 'Close this tab', on: { click: () => { screens.delete(tab.key); change(closeTab(tabs, tab.key)); } } }, '×'),
      el('button', { type: 'button', class: 'term-tab-main', role: 'tab', 'aria-selected': selected ? 'true' : 'false', title: [words.title, words.word, words.sub].filter(Boolean).join(' · '), on: { click: () => change(pickTab(tabs, tab.key)) } },
        el('span', { class: 'dot', dataset: { state: DOTS[words.state] } }),
        el('span', { class: 'term-tab-label' },
          el('span', { class: 'term-tab-title', text: words.title }),
          el('span', { class: 'term-tab-sub', text: subtitle })), tab.pinned ? icon('pin', 13) : null));
  }

  // The line under the window acts on whichever tab is open when it is pressed.
  const pinSelected = () => { if (tabs.selected) change(pinTab(tabs, tabs.selected)); };

  let displayed = null;
  function renderPane() {
    const tab = selectedTab();
    empty.hidden = Boolean(tab);
    windowNode.hidden = footer.hidden = !tab;
    keys.hidden = tabs.tabs.length < 2;
    if (!tab) {
      displayed = null;
      view.replaceChildren();
      return;
    }
    const job = jobOf(tab);
    const failure = failureOf(tab);
    const words = tabWords(job, tab.endedAt !== null, tab, failure);
    const screen = screenFor(tab);
    const running = tab.endedAt === null && job && Number.isFinite(job.started_at) ? shortDuration(nowSeconds() - job.started_at) : '';
    const worker = workers.find(one => one.machine === screen.machine);
    // The status line stays on screen during scrollback, so it carries the reason as its title.
    const state = { ...activity(words, screen, nowSeconds(), worker), title: failure ? failure.note || null : null };
    const title = [words.title, words.sub].filter(Boolean).join(' — ');
    morphChildren(titleText, [icon('terminals', 16), el('span', { text: title, title })]);
    const switching = displayed !== screen;
    if (switching) {
      if (displayed) displayed.scroll = following() ? null : view.scrollTop;
      metrics.replaceChildren();
      view.replaceChildren(screen.node, ending, tail);
      displayed = screen;
    }
    morphChildren(metrics, sessionMetrics(screen, worker, state, failure ? failure.mode : running, tab.endedAt !== null));
    // Measured before the foot of the screen changes: what appears there is scrolled into view
    // only for someone who was already at the foot.
    const atFoot = following();
    const hiddenBefore = { tail: tail.hidden, ending: ending.hidden };
    morphChildren(ending, failure ? endingNodes(failure) : []);
    ending.hidden = !failure;
    const waiting = !screen.next && !screen.done && !screen.error && tab.endedAt === null;
    tail.hidden = state.state !== 'live' && !waiting;
    tail.dataset.state = state.state;
    tail.textContent = waiting ? 'Waiting for the first output…' : state.word;
    if (screen.scroll !== null) {
      view.scrollTop = screen.scroll;
      screen.scroll = null;
    } else if (switching || (atFoot && ((hiddenBefore.tail && !tail.hidden) || (hiddenBefore.ending && !ending.hidden)))) view.scrollTop = view.scrollHeight;
    morphChildren(status, [
      tabs.picked && liveCount(tabs) > 0
        ? el('button', { type: 'button', class: 'button small', dataset: { key: 'follow' }, title: 'Show whichever run started last', on: { click: () => change(followNewest(tabs)) } }, 'Follow newest')
        : null,
      el('button', { type: 'button', class: 'button small', dataset: { key: 'pin' }, 'aria-pressed': tab.pinned ? 'true' : 'false', title: 'Keep this tab open after the run ends', on: { click: pinSelected } }, icon('pin', 15), tab.pinned ? 'Pinned' : 'Pin'),
      job ? el('a', { class: 'button small', dataset: { key: 'job' }, href: '#job=' + job.id }, 'Open job', icon('open', 15)) : null,
    ].filter(Boolean));
    const notes = [];
    if (screen.trimmed) notes.push('Earlier lines are in the transcript on the job\'s page.');
    if (screen.error) notes.push(screen.error);
    else if (waiting) notes.push('Output appears when each step ends.');
    else if (screen.next === 0 && !screen.done) notes.push('Reading stored output…');
    else if (screen.next === 0) notes.push('This run left no output.');
    else if (screen.source === 'transcript') notes.push('Stored transcript');
    else if (screen.feed.lastActivity) notes.push('Last activity ' + clockTime(screen.feed.lastActivity));
    else notes.push('Output appears when each step ends.');
    foot.dataset.tone = screen.error ? 'bad' : '';
    foot.textContent = notes.join(' ');
  }

  function render() {
    strip.hidden = false;
    const reveal = displayed !== screens.get(tabs.selected);
    morphChildren(strip, tabs.tabs.map(tabNode));
    renderPane();
    if (watching && reveal) revealSelected();
  }

  function revealSelected() {
    const selected = strip.querySelector('[data-selected]');
    if (!selected) return;
    const tab = selected.getBoundingClientRect();
    const row = strip.getBoundingClientRect();
    if (tab.left < row.left) strip.scrollLeft += tab.left - row.left;
    else if (tab.right > row.right) strip.scrollLeft += tab.right - row.right;
  }

  new ResizeObserver(revealSelected).observe(strip);

  // Command-Shift-Left and -Right move between tabs, as in Terminal. Only while this
  // page is on screen and no text field has the focus, where the same keys select text.
  window.addEventListener('keydown', (event) => {
    if (!watching || tabs.tabs.length < 2) return;
    const by = tabDirection(event, event.target instanceof Node && strip.contains(event.target));
    if (!by) return;
    event.preventDefault();
    step(by);
  });

  return {
    /** Bring the tabs in line with the jobs as they are now. */
    sync(currentJobs, currentWorkers = [], eventsByJob = new Map()) {
      workers = currentWorkers;
      events = eventsByJob;
      jobs = Array.isArray(currentJobs) ? currentJobs : [];
      const before = tabs.selected;
      tabs = syncTabs(tabs, jobs, nowSeconds(), options());
      for (const key of [...screens.keys()]) if (!tabs.tabs.some((tab) => tab.key === key)) screens.delete(key);
      render();
      if (tabs.selected !== before) {
        schedule(0);
      } else if (watching && timer === null && !reading) schedule(0);
    },
    /** Whether Terminals is the page on screen: only then is anything read. */
    setWatching(on) {
      watching = Boolean(on);
      if (watching) { revealSelected(); schedule(0); }
      else if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
    },
    /** Show one run's tab. False when it has none: it is not at work, and its tab is gone. */
    show(jobId) {
      const next = openRun(tabs, jobId, jobs, nowSeconds(), options());
      if (next) change(next);
      return Boolean(next);
    },
    /** Runs at work, whether or not their tab is open. */
    count: () => jobs.filter((job) => job.status === 'claimed' || job.status === 'running').length,
  };
}
