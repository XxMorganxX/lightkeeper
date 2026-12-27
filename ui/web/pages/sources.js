// The connected task sources. What is on the page is in lib/sources_page.js; one source's own page is source.js.
import { loadSources } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { heldRepos } from '../work/setup.js';
import { triageSetting } from '../work/triage.js';
import { api } from '../lib/api.js';
import { createSourcesPage } from '../lib/sources_page.js';

export default {
  name: 'sources',
  address: /^#sources$/,
  setUp() {
    const { command, here, address, closed, keyDialog: dialog } = parts.setup;
    parts.connections = createSourcesPage({ api, dialog, command, here, address, closed, repos: heldRepos, toast, sources: () => ({ list: state.sources, loaded: state.sourcesLoaded }), reload: loadSources, onError: reportFailure,
      triage: { mode: () => state.triage?.mode || null, nodes: triageSetting } });
  },
  shown() {
    void loadSources();
    void parts.connections.load();
  },
  draw: () => { if (state.screen === 'sources') parts.connections?.draw(); },
  eventArrived(event) {
    if (state.screen === 'sources' && /^keys?\./.test(event.kind)) void parts.connections.load();
  },
};
