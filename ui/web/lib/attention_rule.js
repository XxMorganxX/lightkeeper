// Which items of Needs attention notify. Shared by the Electron main process and the page in a
// plain browser. The list is read again and again, so an item notifies once, by its key.
import { visibleText } from './visible_text.js';

// These already notify from their own events (lib/notification_rule.js).
const ANNOUNCED_ELSEWHERE = new Set(['merge_failed', 'delivery_failed']);

/**
 * @param {Array<object>} items The list as the service has it now.
 * @param {Set<string>|null} seen The keys at the last look; null at the first.
 * @returns {{seen: Set<string>, note: {jobId: string|null, kind: 'attention', title: string, body: string}|null}}
 */
export function attentionNote(items, seen) {
  const now = new Set(items.map((item) => item.key));
  const fresh = items.filter((item) => (seen ? !seen.has(item.key) && !ANNOUNCED_ELSEWHERE.has(item.kind) : true));
  if (!fresh.length) return { seen: now, note: null };
  const [one] = fresh;
  const note = fresh.length === 1
    ? { jobId: one.job || null, title: one.what, body: [one.title !== one.what && one.title, one.next].filter(Boolean).join('. ') }
    : { jobId: null, title: `${fresh.length} things need your attention`, body: fresh.slice(0, 3).map((item) => item.title).join(', ') + (fresh.length > 3 ? ', …' : '') };
  return { seen: now, note: { kind: 'attention', jobId: note.jobId, title: visibleText(note.title), body: visibleText(note.body) } };
}
