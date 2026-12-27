// The confirmed batches and how far each has got. It knows nothing of the page, so a
// batch goes on whether its window is open or not. Batches run one after another, in the order
// they were confirmed: two at once could act on a board the other was changing.
import { runBatch } from './today_selection.js';

const NOT_CHECKED = 'Could not verify the queue. Nothing was sent. Try again.';
const NOT_STARTED = 'Not started.';

/**
 * @param {object} deps
 * @param {() => Promise<boolean>} deps.refresh Reads the board again; false when it could not.
 * @param {Function} [deps.run] Applies one batch's rows in order (runBatch).
 * @param {() => void} deps.onChange After any entry or the running state changed.
 * @param {(entries: object[]) => void} deps.onSettled After a batch ended and the board was read again.
 */
export function createBatchQueue({ refresh, run = runBatch, onChange, onSettled, ...effects }) {
  let entries = [];
  const waiting = [];
  let running = false;
  let checking = false;

  function add(rows, current) {
    const batch = {
      current,
      // A row left out in the confirmation stays listed with its reason, and is never counted.
      entries: rows.map(row => ({ row, counted: !row.skip, settled: Boolean(row.skip),
        outcome: row.skip ? 'skip' : 'waiting', message: row.skip ? 'Skipped · ' + row.skip : '' })),
    };
    entries.push(...batch.entries);
    waiting.push(batch);
    onChange();
    return running ? undefined : drain();
  }

  async function drain() {
    running = true;
    while (waiting.length) await apply(waiting.shift());
    running = false;
    onChange();
  }

  async function apply(batch) {
    const byKey = new Map(batch.entries.map(entry => [entry.row.key, entry]));
    checking = true;
    onChange();
    const fresh = await refresh().catch(() => false);
    checking = false;
    if (fresh) {
      try {
        const { done, failed } = await run(batch.entries.map(entry => entry.row), {
          ...effects, current: batch.current,
          progress(row, outcome, message) {
            Object.assign(byKey.get(row.key), { outcome, message });
            onChange();
          },
        });
        if (done || failed) await refresh().catch(() => false);
      } catch (error) {
        // The page's own fault, not an action's: the queue must still end and say so.
        const entry = batch.entries.find(one => one.outcome === 'pending');
        if (entry) Object.assign(entry, { outcome: 'error', message: String(error) });
      }
    }
    for (const entry of batch.entries) {
      if (entry.outcome === 'waiting') Object.assign(entry, { outcome: 'skip', message: fresh ? NOT_STARTED : NOT_CHECKED });
      entry.settled = true;
    }
    onSettled(batch.entries);
    onChange();
  }

  return {
    add,
    /** True from the confirmation until the board shows what became of the row. */
    holds: key => entries.some(entry => !entry.settled && entry.row.key === key),
    held: () => entries.filter(entry => !entry.settled).map(entry => entry.row.key),
    /** Forgets what was read. Never while something is still to be applied. */
    clear() {
      if (running) return;
      entries = [];
      onChange();
    },
    get entries() { return entries; },
    get running() { return running; },
    get checking() { return checking; },
  };
}

/** What the queue says about itself, the same in the window and on the sidebar. */
export function queueWords({ entries, running, checking }) {
  const counted = entries.filter(entry => entry.counted);
  const total = counted.length;
  const count = outcome => entries.filter(entry => entry.outcome === outcome).length;
  const over = counted.filter(entry => !['waiting', 'pending'].includes(entry.outcome)).length;
  const now = counted.find(entry => entry.outcome === 'pending');
  const failed = count('error');
  const skipped = count('skip');
  if (running) {
    return { tone: 'busy', over, total, title: now?.row.title || '',
      line: now ? 'Applying action ' + (over + 1) + ' of ' + total + '…' : checking || !over ? 'Checking the latest queue…' : 'Finishing…',
      short: now ? 'Applying ' + (over + 1) + ' of ' + total : checking || !over ? 'Checking the queue' : 'Finishing' };
  }
  const parts = [count('done') + ' completed', failed && failed + ' failed', skipped && skipped + ' skipped'].filter(Boolean);
  return { tone: failed || counted.some(entry => entry.outcome === 'skip') ? 'trouble' : 'done', over, total, title: '',
    line: count('done') + ' completed · ' + failed + ' failed · ' + skipped + ' skipped', short: parts.join(' · ') };
}
