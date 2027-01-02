// Needs attention (SPEC, When something fails). What is on the page is in lib/attention_page.js.
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { loadAttention } from '../core/notifications.js';
import { keepFresh } from '../core/refresh.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { createAttention } from '../lib/attention_page.js';
import { onBoard, renderToday } from './today.js';
import { byId } from '../lib/dom.js';

function setUp() {
  byId('nav-attention').dataset.waiting = 'false';
  parts.attention = createAttention({ api, toast, onError: reportFailure, onChanged: loadBoard, onDraw: () => {
    parts.bell?.draw();
    // What an agent asks that is about no run: a run's own news comes from the board.
    if (parts.attention?.wasRead()) parts.scenery?.asks('need', parts.attention.items().filter((item) => !item.job).map((item) => item.key));
    if (onBoard()) renderToday();
  } });
}

export default {
  name: 'attention',
  address: /^#attention$/,
  nav: { label: 'Needs attention', count: true, group: 'move' },
  setUp,
  shown: () => parts.attention.load(),
  start: () => keepFresh(loadAttention, state.config.page.attention_refresh_seconds),
};
