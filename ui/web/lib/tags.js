// Small tags for the short facts beside a title: a handle, a kind, a repo, a date. They replace
// facts strung into one dotted sentence, which has to be read to be understood.
import { el } from './dom.js';

/**
 * tags(['fix', { text: 'ITEM-12', kind: 'ref' }, { text: 'acme/web', kind: 'code' }])
 * Kinds: `ref` (a handle), `code` (a repo or branch), `quiet` (plain words), or none.
 * Empty entries are left out; with nothing to show, nothing is made.
 */
export function tags(entries, className = 'tags') {
  const shown = entries.map((entry) => (typeof entry === 'string' ? { text: entry } : entry)).filter((entry) => entry && entry.text);
  if (!shown.length) return null;
  return el('span', { class: className }, shown.map((entry) => el('span', { class: 'tag', dataset: { kind: entry.kind }, title: entry.title, text: entry.text })));
}
