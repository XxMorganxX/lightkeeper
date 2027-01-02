// What is new between two reads of the board, for the lamp (lamp.js). Only a real change counts: the first
// read says nothing, and nothing is said twice.
import { waitsFor } from '../job_states.js';

const RANK = { green: 0, amber: 1, red: 2 };

function newsOf(job) {
  const said = (colour, word, what) => ({ colour, word, key: 'job:' + job.id, once: [job.id, what, job.attempt, job.round].join(':') });
  if (job.status === 'failed') return said('red', 'Failed', 'failed');
  if (job.status === 'merged') return said('green', 'Merged', 'merged');
  if (job.status === 'delivered') return said('green', 'Delivered', 'delivered');
  const waits = waitsFor(job);
  return waits ? said('amber', 'Needs you', waits) : null;
}

/** Of two pieces of news close together the graver one is shown; of two alike, the later. */
export const fold = (shown, next) => (shown && RANK[shown.colour] > RANK[next.colour] ? shown : next);

/** `read(jobs)` gives the one piece of news of that read, `{colour, word, key}`, or null. */
export function createNews() {
  const told = new Set(), known = new Set();
  let first = true, latest = 0;
  const asked = new Map(); // The ids already seen, by kind.
  return {
    /** What asks for the owner besides runs: tasks, proposals, ideas. Call only with a list that was read. */
    asked(kind, ids) {
      const before = asked.get(kind);
      asked.set(kind, new Set([...(before || []), ...ids]));
      const fresh = before && ids.find((id) => !before.has(id));
      return fresh === undefined || fresh === false || fresh === null ? null : { colour: 'amber', word: 'Needs you', key: `${kind}:${fresh}` };
    },
    read(jobs) {
      let found = null;
      const newest = latest;
      for (const job of jobs) {
        const news = newsOf(job);
        // A run never seen counts only if it changed since the last read: an old one can come back to the list.
        const real = !first && (known.has(job.id) || Number(job.updated_at) > newest);
        if (news && !told.has(news.once)) {
          told.add(news.once);
          if (real) found = fold(found, news);
        }
        known.add(job.id);
        latest = Math.max(latest, Number(job.updated_at) || 0);
      }
      first = false;
      return found;
    },
  };
}
