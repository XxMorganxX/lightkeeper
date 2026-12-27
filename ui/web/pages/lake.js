// Task Lake (SPEC, Task Lake). What is on the page is in lib/task_lake_page.js.
import { loadBoard } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { keepFresh } from '../core/refresh.js';
import { renderAll } from '../core/draw.js';
import { parts, state } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { createTaskLake } from '../lib/task_lake_page.js';

export default {
  name: 'lake',
  address: /^#lake$/,
  nav: { label: 'Task Lake', count: true, group: 'move' },
  setUp() { parts.taskLake = createTaskLake({ api, toast, onError: reportFailure, onJobMade: loadBoard, onQueueChange: () => renderAll(),
    sendCommand: parts.setup.command('brain_dump', { file: `${parts.setup.here.keys_folder}/dumps.env` }) }); },
  shown: () => parts.taskLake.load(),
  start: () => keepFresh(parts.taskLake.load, state.config.page.jobs_refresh_seconds),
  draw: () => parts.taskLake?.draw(),
  eventArrived(event) {
    if (event.kind.startsWith('task_lake.') || event.kind === 'trash.restored') parts.taskLake.load();
  },
};
