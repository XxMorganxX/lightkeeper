// Review & merge: results that wait to be read, and accepted pull requests that wait to be merged. Nothing
// here accepts: a result is read and accepted on its job's own page. The list is drawn by pages/today.js.
import { useBoard } from './today.js';

export default {
  name: 'merges',
  screen: 'today',
  address: /^#merges$/,
  nav: { label: 'Review & merge', count: true, group: 'move' },
  arrive: () => useBoard('merges'),
};
