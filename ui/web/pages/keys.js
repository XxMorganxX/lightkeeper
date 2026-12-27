// API keys (SPEC, API keys). What is on the page is in lib/keys_page.js.
import { reportFailure } from '../core/connection.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { byId } from '../lib/dom.js';
import { icon } from '../lib/icons.js';
import { createKeysPage } from '../lib/keys_page.js';

export default {
  name: 'keys',
  address: /^#keys$/,
  setUp() {
    const { command, here, address, closed, keyDialog: dialog } = parts.setup;
    parts.keys = createKeysPage({ api, dialog, command, here, address, closed, toast, onError: reportFailure });
    byId('side-keys').prepend(icon('keys'));
  },
  shown: () => parts.keys.load(),
  draw() {
    if (state.screen === 'keys') byId('side-keys').setAttribute('aria-current', 'page');
    else byId('side-keys').removeAttribute('aria-current');
    if (state.screen === 'keys') parts.keys?.draw();
  },
  eventArrived(event) {
    if (/^keys?\./.test(event.kind) && state.screen === 'keys') parts.keys.load();
  },
};
