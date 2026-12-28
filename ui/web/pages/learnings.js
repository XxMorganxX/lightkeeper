// Learnings (SPEC, Learnings). What is on the page is in lib/learnings_page.js.
import { reportFailure } from '../core/connection.js';
import { parts } from '../core/state.js';
import { toast } from '../core/toast.js';
import { api } from '../lib/api.js';
import { createLearnings } from '../lib/learnings_page.js';

export default {
  name: 'learnings',
  address: /^#learnings$/,
  nav: { label: 'Learnings', count: true, group: 'background' },
  setUp() { parts.learnings = createLearnings({ api, toast, onError: reportFailure }); },
  shown: () => parts.learnings.load(),
  start: () => parts.learnings.load(),
  eventArrived(event) {
    if (event.kind.startsWith('learnings.')) parts.learnings.load();
  },
};
