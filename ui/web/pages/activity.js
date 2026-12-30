// Activity: one row per project over everything that runs in the background. What is on the page is in
// lib/activity_page.js. It shows and links; it starts, stops and approves nothing.
import { reportFailure } from '../core/connection.js';
import { keepFresh } from '../core/refresh.js';
import { parts, state } from '../core/state.js';
import { loadWatches } from '../work/research.js';
import { createActivityPage } from '../lib/activity_page.js';
import { activityRoute } from '../lib/addresses.js';
import { api } from '../lib/api.js';
import { nowSeconds } from '../lib/format.js';

let page = null;

function setUp() {
  const read = () => {
    const { projects, intentionName } = parts.scouts.registry();
    return { tasks: state.tasks, jobs: state.jobs, eventsByJob: state.eventsByJob, now: nowSeconds(), registry: projects, intentionName,
      watches: state.watches?.watches || [], researchEvents: state.researchEvents,
      proposalsShown: state.config.page.proposals_shown, ready: state.boardLoaded };
  };
  page = createActivityPage({ defaultDays: state.config.page.log_default_days, api: parts.starts, onError: reportFailure, read });
}

const open = () => state.screen === 'activity';

export default {
  name: 'activity',
  // The second line: pages that Activity replaced, whose links still open it on what they showed.
  address: /^#(?:activity(?:=[^?]{1,300})?(?:\?.*)?|work|overview|log|jobs|scouts=runs(?:\?.*)?)$/,
  nav: { label: 'Activity', count: true, group: 'background' },
  setUp,
  shown() {
    page.route(activityRoute(location.hash));
    page.load();
    loadWatches();
  },
  start: () => keepFresh(() => { if (open()) page.load(); }, state.config.page.jobs_refresh_seconds),
  draw: () => page?.draw(),
  eventArrived(event) {
    if (open() && event.kind.startsWith('scout')) page.load();
  },
};
