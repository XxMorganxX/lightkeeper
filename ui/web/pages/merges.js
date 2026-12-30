// Review & merge: results that wait to be read, and accepted pull requests that wait to be merged. A result
// is read on its job's own page. Several can be accepted and merged from here at once (lib/today_batch.js). The list is drawn by pages/today.js.
import { useBoard } from './today.js';

export default {
  name: 'merges',
  screen: 'today',
  address: /^#merges$/,
  nav: { label: 'Review & merge', count: true, group: 'move' },
  arrive: () => useBoard('merges'),
};
