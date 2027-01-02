// Lightkeeper's page (SPEC, The page). This file only starts it:
//   core/    what the page holds, reading it, the connection, the sidebar and the address
//   pages/   one file for each page; pages/index.js is the list, and says how to add one
//   work/    the presses that several pages share, and what goes with them
//   lib/     what needs none of that: words, rules and views that are given what they show
// Job data comes from the UI server's /api forwarder and live updates from the event stream; tasks
// come from the UI server's /sources calls (SPEC, Sources and connectors).
import { parts, shell, state } from './core/state.js';
import { loadBoard, loadSources, loadWorkers } from './core/board.js';
import { connectStream, endSession, reportFailure, retryNow, showWhoami } from './core/connection.js';
import { renderAll, tickClocks } from './core/draw.js';
import { setUpLook } from './core/look.js';
import { setUpNotificationToggle } from './core/notifications.js';
import { keepFresh } from './core/refresh.js';
import { openJob, route, setUpPages } from './core/router.js';
import { takeSessionKey } from './core/session.js';
import { setUpAddJob } from './work/new_job.js';
import { setUpPlanMap } from './work/plan_map.js';
import { setUpPlanFilms } from './work/plan_reports.js';
import { setUpSetup } from './work/setup.js';
import { setUpTalks } from './work/talks.js';
import { PAGES } from './pages/index.js';
import { api, ApiError, getPageConfig, setActionFailureHandler, setPageMessages } from './lib/api.js';
import { installActionDiagnostics } from './lib/action_diagnostic.js';
import { createBell } from './lib/bell.js';
import { byId } from './lib/dom.js';
import { icon } from './lib/icons.js';
import { createLivingShore } from './lib/shore/living_shore.js';
import { keepSideFitted } from './lib/side_room.js';
import { setUpScenery } from './lib/scenery/scenery.js';
import { setUpSidePanel } from './lib/side_panel.js';

function setUpShore(page) {
  parts.shore = createLivingShore(byId('coast'), { sceneMinutes: page.shore_scene_minutes, rareBirdChance: page.shore_rare_bird_chance,
    overPage: page.shore_over_page, extendedScale: page.shore_extended_scale, nearPixels: page.shore_near_px, outingMinutes: page.shore_outing_minutes,
    idleSeconds: page.shore_idle_seconds, idleGrowthMinutes: page.shore_idle_growth_minutes,
    wipePixels: page.shore_wipe_px, wipeShare: page.shore_wipe_share,
    framesPerSecond: page.shore_frames_per_second });
  setUpSidePanel({ sidebar: byId('coast').closest('.sidebar'), handle: byId('side-handle'), onPulledPast: () => parts.shore.extend({ pulled: true }) });
  keepSideFitted(byId('coast').closest('.sidebar'));
}

function setUpBell() {
  byId('bell').prepend(icon('bell', 19));
  parts.bell = createBell({ button: byId('bell'), badge: byId('bell-count'), panel: byId('bell-panel'), api, attention: parts.attention, jobs: () => state.jobs,
    onError: reportFailure, onSamePlace: route });
  setActionFailureHandler(parts.bell.raise);
}

async function main() {
  setUpPages(PAGES);
  takeSessionKey();
  const checkLook = setUpLook();
  try {
    state.config = await getPageConfig();
  } catch (err) {
    state.config = { messages: {} };
    if (err instanceof ApiError && err.sessionEnded) endSession();
    return;
  }
  const { page, messages } = state.config;
  setPageMessages(messages);
  document.documentElement.dataset.scenery = page.scenery || 'off'; // Before anything is drawn: pictures ask it.
  setUpShore(page);
  parts.scenery = setUpScenery({ lamp: () => parts.shore?.lamp?.() ?? null });
  checkLook();

  setUpSetup();
  setUpTalks(); // Before the pages: they start work through it.
  setUpPlanFilms();
  setUpPlanMap();
  for (const one of PAGES) one.setUp?.();
  setUpBell();
  installActionDiagnostics();
  setUpAddJob();
  setUpNotificationToggle();
  window.addEventListener('hashchange', route);
  if (shell && typeof shell.onFocusJob === 'function') shell.onFocusJob((id) => { if (id === 'attention') location.hash = '#attention'; else openJob(id); });
  byId('retry-now').addEventListener('click', retryNow);
  await showWhoami();

  route();
  await Promise.all([loadBoard(), loadSources()]);

  if (!state.sessionEnded && state.connection !== 'unreachable') connectStream();
  for (const one of PAGES) one.start?.();
  keepFresh(parts.bell.load, page.attention_refresh_seconds);
  keepFresh(parts.discussions.load, page.jobs_refresh_seconds);
  setInterval(loadBoard, page.jobs_refresh_seconds * 1000);
  setInterval(loadWorkers, page.workers_refresh_seconds * 1000);
  setInterval(loadSources, page.sources_refresh_seconds * 1000);
  // Nothing is redrawn for the clock's sake while the page is hidden; it is right again as soon as it shows.
  const clocks = () => {
    renderAll();
    parts.lantern.tick();
  };
  setInterval(() => document.hidden || clocks(), page.clock_tick_seconds * 1000);
  setInterval(() => document.hidden || tickClocks(), 1000);
  document.addEventListener('visibilitychange', () => document.hidden || clocks());
}

main();
