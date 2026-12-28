// Every call the page can make, by name. The calls themselves are in calls/, one file for each part;
// how one is made, and how it fails, is in call.js.
import jobs from './calls/jobs.js';
import events from './calls/events.js';
import triage from './calls/triage.js';
import machines from './calls/machines.js';
import sources from './calls/sources.js';
import research from './calls/research.js';
import scouts from './calls/scouts.js';
import films from './calls/films.js';
import taskLake from './calls/task_lake.js';
import learnings from './calls/learnings.js';
import trash from './calls/trash.js';
import discussions from './calls/discussions.js';
import keys from './calls/keys.js';

export * from './call.js';

export const api = { ...jobs, ...events, ...triage, ...machines, ...sources, ...research, ...scouts, ...films, ...taskLake, ...learnings, ...trash, ...discussions, ...keys };

/** Reads every page of events after `after` (for one job, or all). */
export async function allEvents({ after = 0, job, limit }) {
  const events = [];
  let cursor = after;
  for (;;) {
    const page = await api.events({ after: cursor, job, limit });
    const batch = Array.isArray(page.events) ? page.events : [];
    events.push(...batch);
    let highest = cursor;
    for (const event of batch) if (Number(event.seq) > highest) highest = Number(event.seq);
    // Stop only when a page brings nothing new. The service caps pages at its own maximum, which
    // may be below `limit`, so a short page does not mean the end.
    if (highest === cursor) return { events, lastSeq: Math.max(highest, Number(page.last_seq) || 0) };
    cursor = highest;
  }
}
