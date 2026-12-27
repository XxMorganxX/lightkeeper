// The Trash.
import { call } from '../call.js';

export default {
  /** The Trash (SPEC, Trash, bell and what needs you): `{items, count}`. */
  trash: () => call('/api/v1/trash'),
  restoreFromTrash: (n) => call(`/api/v1/trash/${Number(n)}/restore`, { method: 'POST', body: {} }),
  emptyTrash: (items) => call('/api/v1/trash/empty', { method: 'POST', body: { items } }),
};
