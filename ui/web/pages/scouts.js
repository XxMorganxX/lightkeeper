// Scouts (SPEC, Scouts). What is on the page is in lib/scouts_page.js.
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { keepFresh } from '../core/refresh.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { proposalRef } from '../lib/discussion_words.js';
import { byId } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { createScoutsPanel } from '../lib/scouts_light.js';
import { createScouts } from '../lib/scouts_page.js';
import { drawResearchForm, loadWatches, researchOnProjects, setUpResearch } from '../work/research.js';

function setUp() {
  parts.scouts = createScouts({ api: parts.starts, research: researchOnProjects,
    discuss: { open: (n) => parts.discussions.openAbout({ proposal: n }), picked: (task) => parts.discussions.stateOf({ taskRef: proposalRef(task.ref) }).picked,
      ongoing: (task) => parts.discussions.stateOf({ taskRef: proposalRef(task.ref) }).open },
    presets: state.config.page.scout_presets, machines: () => state.workers, toast, onError: reportFailure, onJobMade: loadBoard,
    onLoaded: () => renderAll() });
  setUpResearch();
  byId('new-research').prepend(icon('plus'));
  parts.scoutsPanel = createScoutsPanel({ list: byId('side-sources'), panel: byId('scouts-panel') });
}

export default {
  name: 'scouts',
  // `#research` was a page of its own: what it started is started here.
  address: /^#(?:research|scouts(?:=(?!runs)([a-z_]{1,40}))?(?:\?project=[^&]{1,300})?)$/,
  setUp,
  shown(key) {
    const repo = new URLSearchParams(location.hash.split('?')[1] || '').get('project');
    parts.scouts.show(location.hash === '#research' || repo && !key ? 'projects' : key, repo);
    loadWatches();
  },
  start: () => keepFresh(parts.scouts.load, state.config.page.jobs_refresh_seconds),
  draw() {
    parts.scouts?.draw(); // Not made yet while the pages are still being set up.
    if (state.screen === 'scouts') drawResearchForm();
  },
  eventArrived(event) {
    if (event.kind.startsWith('scout')) parts.scouts.load();
  },
};
