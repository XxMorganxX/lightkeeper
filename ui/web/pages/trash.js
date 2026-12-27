// The Trash (SPEC, Trash, bell and what needs you). What is on the page is in lib/trash_page.js.
import { loadBoard, loadSources } from '../core/board.js';
import { reportFailure } from '../core/connection.js';
import { parts } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { createTrash } from '../lib/trash_page.js';

// The noes that put something in the Trash, and the run again that takes it out.
const TRASHED_BY = new Set(['task_sources.declined', 'scout_task.dismissed', 'task_lake.rejected', 'job.rejected', 'job.cancelled', 'job.requeued']);

export default {
  name: 'trash',
  address: /^#trash$/,
  nav: { label: 'Trash', count: true, group: 'background' },
  setUp() {
    parts.trash = createTrash({ api, toast, onError: reportFailure, onRestored: () => { loadBoard(); loadSources(); parts.scouts.load(); parts.taskLake.load(); } });
  },
  shown: () => parts.trash.load(),
  start: () => parts.trash.load(),
  eventArrived(event) {
    if (event.kind.startsWith('trash.') || TRASHED_BY.has(event.kind)) parts.trash.load();
  },
};
