// What the page says about triage (SPEC, Triage): one sentence for each of its three modes,
// and the ways to the others. Letting it start work takes two presses, like Merge; going back to
// suggesting or to off takes one, at any time. When too much of what it started was not worth it the
// service pauses it, and the same two presses let it act again.
import { ago } from './format.js';

const isPaused = (mode) => mode.mode === 'act' && mode.misses?.paused === true;

const SUGGEST = { mode: 'shadow', label: 'Suggest only', twice: false };
const OFF = { mode: 'off', label: 'Turn off', twice: false };
const act = (armed, again = '') => ({ mode: 'act', label: `${armed ? 'Confirm: let' : 'Let'} it start work${again}`, twice: true });

/**
 * @param {{mode: string, set_by: string|null, set_at: number|null, release_daily_max: number|null} | null} mode As GET /v1/triage/mode answers.
 * @returns {{chip: string|null, text: string, buttons: {mode: string, label: string, twice: boolean}[], note: string|null} | null}
 *   `chip` is what stands beside Today's title, null while triage is off: a thing nobody
 *   turned on says nothing there. Null altogether when the mode is not known.
 */
export function triageView(mode, { armed, armedSeconds, now }) {
  if (!mode) return null;
  const most = mode.release_daily_max; // null: no daily limit.
  const cap = most === null ? 'with no daily limit' : `up to ${most} ${most === 1 ? 'job' : 'jobs'} a day`;
  if (mode.mode === 'off') {
    return { chip: null, text: 'Triage is off: no model looks at new tasks.',
      buttons: [{ ...SUGGEST, label: 'Let it suggest' }], note: null };
  }
  if (isPaused(mode)) {
    return {
      chip: 'Triage: paused',
      text: `Paused: ${mode.misses.not_worth} of the last ${mode.misses.settled} it started were not worth it. It still says what it would run, and starts nothing.`,
      buttons: [act(armed, ' again'), SUGGEST, OFF],
      note: armed ? `Press again within ${armedSeconds} s. Triage will then start ${cap} on its own, and the count starts again. It never accepts a result.` : null,
    };
  }
  if (mode.mode === 'act') {
    const since = Number.isFinite(mode.set_at) ? `, since ${ago(mode.set_at, now)}` : '';
    const who = mode.set_by ? ` (set by ${mode.set_by})` : '';
    return { chip: 'Triage: may start work', text: `Triage starts work on its own, ${cap}${since}${who}. Its decisions are in each job's trace. It never accepts a result.`,
      buttons: [SUGGEST, OFF], note: null };
  }
  if (mode.mode === 'shadow') {
    return {
      chip: 'Triage: suggest only',
      text: 'Triage suggests only: it says which new tasks it would start, and starts nothing.',
      buttons: [act(armed), OFF],
      note: armed ? `Press again within ${armedSeconds} s. Triage will then approve and start ${cap} on its own. It never accepts a result.` : null,
    };
  }
  return null;
}

/** What each mode means, beside the presses that change it: what triage does then, and what it never does. */
export function triageModes({ release_daily_max: most, misses }) {
  return [
    { mode: 'off', name: 'Off', lines: ['No model judges your tasks, and nothing starts by itself. This is how Lightkeeper comes.'] },
    { mode: 'shadow', name: 'Suggest only', lines: [
      'A model reads each job that waits for you, and each task of a source you let it judge, and says beside it whether it would start it. It starts nothing.',
      'Each reading is a short call on your Claude plan.'] },
    { mode: 'act', name: 'May start work', lines: [
      `It can start ${most === null ? 'with no daily limit' : `up to ${most} a day`}: jobs that wait for you, and tasks of a source you set to the same. Only when the work is small or medium, stays inside the repository, and the model is sure.`,
      'It cannot accept, merge or publish anything, approve a plan, or start a task that a job has worked on before.',
      misses ? `It pauses itself when more than ${misses.allowed} of the last ${misses.window} it started were not worth it.` : null].filter(Boolean) },
  ];
}
