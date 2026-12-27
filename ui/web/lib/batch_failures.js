// What a batch could not merge goes to one session, with no press (SPEC, Results and delivery). The
// service decides what is handed over and reads why from GitHub; the page only names the jobs.
import { quantity } from './dashboard.js';

const HANDED_AT_ONCE = 10; // `fixes.targets_max` of the service

/** The jobs of a finished batch whose merge was refused. */
export function failedMerges(entries) {
  return entries.filter(({ outcome, row }) => outcome === 'error' && row.action === 'merge').map(({ row }) => row.id);
}

/**
 * Hands them over and says on each entry what became of it. Never throws: the results it is
 * called from must be shown whatever happens here.
 * @returns {Promise<string>} One line about the whole, or '' when there was nothing to hand over.
 */
export async function handOver(entries, { api, reportFailure }) {
  const ids = failedMerges(entries);
  if (!ids.length) return '';
  const add = (id, words) => {
    const entry = entries.find(({ row }) => row.id === id);
    if (entry) entry.message = [entry.message, words].filter(Boolean).join(' ');
  };
  // The service takes a limited number at a time; a longer list becomes more than one session.
  const answers = [];
  for (let start = 0; start < ids.length; start += HANDED_AT_ONCE) {
    const some = ids.slice(start, start + HANDED_AT_ONCE);
    try {
      answers.push(await api.startFix(some));
    } catch (error) {
      reportFailure(error);
      for (const id of some) add(id, 'It was not handed to a session: ' + (error.plain || String(error)));
    }
  }
  if (!answers.length) return 'The failures were not handed to a session.';
  // One session for each machine that has some of the work.
  const sessions = answers.flatMap((one) => one.jobs);
  const answer = { handed: answers.flatMap((one) => one.handed), left_out: answers.flatMap((one) => one.left_out) };
  const held = sessions.some((one) => one.status === 'held');
  for (const entry of entries) if (answer.handed.includes(entry.row.id)) entry.handed = true;
  for (const id of answer.handed) add(id, held ? 'Handed to a session, which waits for your release.' : 'Handed to a session.');
  for (const { job, reason } of answer.left_out) add(job, 'Not handed to a session: ' + reason);
  if (!sessions.length) return '';
  return quantity(answer.handed.length, 'failure') + ' handed to ' + (sessions.length === 1 ? 'one session' : sessions.length + ' sessions') + (held ? ', which waits for your release.' : '.');
}
